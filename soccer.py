"""Futbol: maç önü model (Poisson + faktörler + piyasa) ve canlı uyarı motoru."""
from __future__ import annotations

__version__ = "v36"

import math
import re
from datetime import datetime

from espn import CUPS, local_dt

RHO = -0.06
LEAGUE_GOALS = 1.35  # takım başı maç ortalaması (veri yoksa)


# ============================================================ olasılık
def _pois(k, lam):
    return math.exp(-lam) * lam**k / math.factorial(k)


def score_matrix(lh, la, n=10, rho=None):
    rho = RHO if rho is None else rho
    m = [[_pois(i, lh) * _pois(j, la) for j in range(n + 1)] for i in range(n + 1)]
    for (i, j), t in {(0, 0): 1 - lh * la * rho, (0, 1): 1 + lh * rho, (1, 0): 1 + la * rho, (1, 1): 1 - rho}.items():
        m[i][j] *= max(t, 0.0)
    s = sum(map(sum, m))
    return [[v / s for v in r] for r in m]


def simulate(lh, la, rho=None, sigma=0.12, share=0.45, n=100_000, seed=0):
    """Maçı n kez oynatır (Monte Carlo). Her simülasyonda takımların gol beklentisi de belirsizdir (log-normal, sigma):
    kadro, form, tahmin hatası payı. İlk/ikinci yarı ayrı oynanır; düşük skor düzeltmesi (Dixon-Coles) ağırlıkla uygulanır.
    → olasılıklar (market_probs anahtarları + yarı pazarları) ve dağılım özeti."""
    import numpy as np
    rho = RHO if rho is None else rho
    rng = np.random.default_rng(seed)
    s1 = share or 0.45
    fh = np.exp(rng.normal(-sigma ** 2 / 2, sigma, n)) if sigma > 0 else np.ones(n)
    fa = np.exp(rng.normal(-sigma ** 2 / 2, sigma, n)) if sigma > 0 else np.ones(n)
    h1, a1 = rng.poisson(lh * fh * s1), rng.poisson(la * fa * s1)
    h2, a2 = rng.poisson(lh * fh * (1 - s1)), rng.poisson(la * fa * (1 - s1))
    hg, ag = h1 + h2, a1 + a2
    w = np.ones(n)
    lhe, lae = lh * fh, la * fa
    w[(hg == 0) & (ag == 0)] *= np.maximum(0, 1 - lhe * lae * rho)[(hg == 0) & (ag == 0)]
    w[(hg == 0) & (ag == 1)] *= np.maximum(0, 1 + lhe * rho)[(hg == 0) & (ag == 1)]
    w[(hg == 1) & (ag == 0)] *= np.maximum(0, 1 + lae * rho)[(hg == 1) & (ag == 0)]
    w[(hg == 1) & (ag == 1)] *= 1 - rho
    w /= w.sum()
    P = lambda m: float(w[m].sum())
    tot = hg + ag
    p = {"1": P(hg > ag), "X": P(hg == ag), "2": P(hg < ag), "KG Var": P((hg > 0) & (ag > 0))}
    p["KG Yok"] = 1 - p["KG Var"]
    p["1X"], p["X2"], p["12"] = p["1"] + p["X"], p["X"] + p["2"], p["1"] + p["2"]
    for ln in (0.5, 1.5, 2.5, 3.5, 4.5):
        p[f"Ü{ln}"] = P(tot > ln)
        p[f"A{ln}"] = 1 - p[f"Ü{ln}"]
    p["Ev gol atar"], p["Dep gol atar"] = P(hg > 0), P(ag > 0)
    t1, t2 = h1 + a1, h2 + a2
    spc = {"İY 0.5 Üst": P(t1 >= 1), "İY 1.5 Üst": P(t1 >= 2), "2Y 1.5 Üst": P(t2 >= 2),
           "İki yarıda da gol olur": P((t1 >= 1) & (t2 >= 1)), "İki yarı da 1.5 Üst": P((t1 >= 2) & (t2 >= 2)),
           "İY KG Var": P((h1 >= 1) & (a1 >= 1)), "2Y KG Var": P((h2 >= 1) & (a2 >= 1)),
           "İki takım da iki yarıda gol atar": P((h1 >= 1) & (a1 >= 1) & (h2 >= 1) & (a2 >= 1)),
           "Ev iki yarıda da gol atar": P((h1 >= 1) & (h2 >= 1)), "Dep iki yarıda da gol atar": P((a1 >= 1) & (a2 >= 1)),
           "2. yarı daha gollü": P(t2 > t1), "KG Var & 2.5 Üst": P((hg > 0) & (ag > 0) & (tot >= 3)),
           "1 & 1.5 Üst": P((hg > ag) & (tot >= 2)), "2 & 1.5 Üst": P((ag > hg) & (tot >= 2))}
    key = np.minimum(hg, 9) * 10 + np.minimum(ag, 9)
    sc = np.bincount(key, w, 100)
    top = [(f"{k // 10}-{k % 10}", float(sc[k])) for k in np.argsort(-sc)[:6]]
    dist = np.bincount(np.minimum(tot, 7), w, 8)
    cdf = np.cumsum(dist)
    lo = int(np.searchsorted(cdf, 0.05))
    hi = int(np.searchsorted(cdf, 0.95))
    return {"n": n, "sigma": sigma, "p": p, "special": spc, "top": top, "dist": [float(x) for x in dist],
            "range90": (lo, hi), "mean": (float((w * hg).sum()), float((w * ag).sum()))}


def fit_lams(lh, la, rho, d_target, o_target=None, iters=5):
    """Gol beklentilerini, P(1)−P(2) = d_target ve (varsa) P(Üst 2.5) = o_target olacak şekilde ayarlar (tüm pazarlar tutarlı kalsın)."""
    def mp(x, y):
        return market_probs(score_matrix(x, y, rho=rho))
    for _ in range(iters):
        if o_target is not None:  # toplamı ayarla, oran sabit
            r = lh / (lh + la)
            lo, hi = 0.8, 5.5
            for _ in range(22):
                t = (lo + hi) / 2
                lo, hi = (t, hi) if mp(t * r, t * (1 - r))["Ü2.5"] < o_target else (lo, t)
            t = (lo + hi) / 2
            lh, la = t * r, t * (1 - r)
        tot = lh + la  # oranı ayarla, toplam sabit
        lo, hi = 0.05, 0.95
        for _ in range(22):
            r = (lo + hi) / 2
            q = mp(tot * r, tot * (1 - r))
            lo, hi = (r, hi) if q["1"] - q["2"] < d_target else (lo, r)
        r = (lo + hi) / 2
        lh, la = tot * r, tot * (1 - r)
        if o_target is None:
            break
    return lh, la


def market_probs(m):
    p = {"1": 0.0, "X": 0.0, "2": 0.0, "KG Var": 0.0}
    tot = {}
    for i, row in enumerate(m):
        for j, v in enumerate(row):
            p["1" if i > j else ("X" if i == j else "2")] += v
            if i and j:
                p["KG Var"] += v
            tot[i + j] = tot.get(i + j, 0) + v
    p["KG Yok"] = 1 - p["KG Var"]
    p["1X"], p["X2"], p["12"] = p["1"] + p["X"], p["X"] + p["2"], p["1"] + p["2"]
    for ln in (0.5, 1.5, 2.5, 3.5, 4.5):
        o = sum(v for g, v in tot.items() if g > ln)
        p[f"Ü{ln}"], p[f"A{ln}"] = o, 1 - o
    p["Ev gol atar"] = 1 - sum(m[0])
    p["Dep gol atar"] = 1 - sum(r[0] for r in m)
    return p


def top_scores(m, n=5):
    return sorted((((i, j), m[i][j]) for i in range(6) for j in range(6)), key=lambda x: -x[1])[:n]


def fit_market(fair):
    if not all(k in fair for k in ("1", "2")):
        return None
    target = [(k, v) for k, v in fair.items() if k in ("1", "X", "2") or re.fullmatch(r"Ü\d\.5", k)]

    def err(h, a):
        p = market_probs(score_matrix(h, a, 8))
        return sum((p[k] - v) ** 2 for k, v in target if k in p)

    _, bh, ba = min((err(h / 10, a / 10), h / 10, a / 10) for h in range(2, 41, 2) for a in range(2, 41, 2))
    _, bh, ba = min((err(bh + x / 100, ba + y / 100), bh + x / 100, ba + y / 100)
                    for x in range(-20, 21, 5) for y in range(-20, 21, 5) if bh + x / 100 > 0.05 and ba + y / 100 > 0.05)
    return bh, ba


# ============================================================ yardımcılar
def teams(summary, ev=None):
    comp = ((summary or {}).get("header") or {}).get("competitions", [{}])[0] if summary else (ev["competitions"][0])
    out = {}
    for c in comp.get("competitors") or []:
        t = c.get("team") or {}
        sc = c.get("score")
        if isinstance(sc, dict):
            sc = sc.get("displayValue")
        logo = t.get("logo") or ((t.get("logos") or [{}])[0].get("href"))
        out[c.get("homeAway")] = {"id": str(t.get("id")), "name": t.get("displayName") or t.get("name"), "score": sc, "logo": logo}
    return out, comp


def _float(x, d=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def last_five(summary, tid):
    for e in (summary or {}).get("lastFiveGames") or []:
        if str((e.get("team") or {}).get("id")) == tid:
            rows = []
            for g in e.get("events") or []:
                home = str(g.get("homeTeamId")) == tid
                hs, as_ = _float(g.get("homeTeamScore")), _float(g.get("awayTeamScore"))
                if hs is None or as_ is None:
                    continue
                rows.append({"date": g.get("gameDate"), "res": g.get("gameResult"), "gf": hs if home else as_, "lgname": g.get("leagueName"),
                             "ga": as_ if home else hs, "home": home, "lg": g.get("leagueAbbreviation") or g.get("leagueName"),
                             "opp": (g.get("opponent") or {}).get("displayName"), "id": g.get("id")})
            return rows
    return []


def h2h(summary):
    seen, rows = set(), []
    for e in (summary or {}).get("headToHeadGames") or []:
        for g in e.get("events") or []:
            if g.get("id") in seen:
                continue
            seen.add(g.get("id"))
            hs, as_ = _float(g.get("homeTeamScore")), _float(g.get("awayTeamScore"))
            if hs is not None and as_ is not None:
                rows.append({"date": g.get("gameDate"), "score": g.get("score"), "tot": hs + as_})
    return rows


def lineups(summary):
    out = {}
    for r in (summary or {}).get("rosters") or []:
        starters = [p for p in r.get("roster") or [] if p.get("starter")]
        out[r.get("homeAway")] = {"formation": r.get("formation"), "ids": {str((p.get("athlete") or {}).get("id")) for p in starters},
                                  "ids_list": [str((p.get("athlete") or {}).get("id")) for p in starters],
                                  "names": [(p.get("athlete") or {}).get("displayName") for p in starters]}
    return out


def _poscat(p):
    p = (p or "").upper()
    if p in ("G", "GK"):
        return "gk"
    if p in ("D", "CB", "CD", "LB", "RB", "LWB", "RWB", "SW", "CD-L", "CD-R") or p.endswith("B"):
        return "def"
    if p in ("F", "ST", "CF", "LW", "RW", "FW", "SS") or "F" in p:
        return "fwd"
    return "mid"


def lineup_effect(lu_side, past, tid, roster=None):
    """Açıklanan ilk 11'i takımın son maçlardaki düzenli 11'iyle karşılaştırır.
    Düzenli oyuncu = son 5 maçın en az 3'ünde ilk 11. Eksik düzenli oyuncunun etkisi gol+asist payına ve mevkisine göre.
    → {'missing': [...], 'new': [...], 'att': çarpan, 'opp': rakip gol çarpanı, 'n': maç sayısı} ya da None"""
    if not lu_side or len(lu_side.get("ids") or []) < 11:
        return None
    starts, info = {}, {}
    n = 0
    for P in past or []:
        for r in (P or {}).get("rosters") or []:
            if str((r.get("team") or {}).get("id")) != str(tid):
                continue
            st_ = [p for p in r.get("roster") or [] if p.get("starter")]
            if len(st_) < 11:
                continue
            n += 1
            for p in st_:
                a = p.get("athlete") or {}
                pid = str(a.get("id"))
                starts[pid] = starts.get(pid, 0) + 1
                info[pid] = (a.get("displayName") or "?", (p.get("position") or {}).get("abbreviation"))
    if n < 3:
        return None
    ros = {v.get("id"): v for v in (roster or {}).values()}
    tot_ga = sum((v.get("goals") or 0) + (v.get("ast") or 0) for v in ros.values()) or 1
    regular = {pid for pid, c in starts.items() if c >= max(3, n * 0.6)}
    xi = set(lu_side["ids"])
    missing = []
    for pid in regular - xi:
        nm, pos = info[pid]
        r_ = ros.get(pid) or {}
        ga = (r_.get("goals") or 0) + (r_.get("ast") or 0)
        cat = _poscat(pos or r_.get("pos"))
        missing.append({"name": nm, "pos": cat, "starts": f"{starts[pid]}/{n}", "share": ga / tot_ga, "ga": int(ga)})
    new = [nm for pid, nm in zip(lu_side.get("ids_list") or [], lu_side.get("names") or []) if starts.get(pid, 0) <= 1]
    share = sum(m["share"] for m in missing)
    att = 1 - min(0.20, 0.55 * share + 0.012 * sum(1 for m in missing if m["pos"] in ("fwd", "mid")))
    opp = 1 + min(0.12, 0.06 * sum(1 for m in missing if m["pos"] == "gk") + 0.03 * sum(1 for m in missing if m["pos"] == "def"))
    return {"missing": sorted(missing, key=lambda m: -m["share"]), "new": new, "att": att, "opp": opp, "n": n}


def round_note(ev, comp):
    for src in (ev or {}).get("competitions", [{}])[0], comp or {}:
        if src.get("altGameNote"):
            return src["altGameNote"]
        for n in src.get("notes") or []:
            if n.get("headline"):
                return n["headline"]
    return ""


# ============================================================ oranlar
def build_odds(books):
    """[{bm, mk:{pazar: oran}}] → {pazar: {'all': [(bm, oran)], 'best', 'best_bm', 'avg', 'n'}}"""
    out = {}
    for bk in books:
        for k, v in (bk.get("mk") or {}).items():
            if v and v > 1.0:
                out.setdefault(k, {"all": []})["all"].append((bk["bm"], float(v)))
    for d in out.values():
        d["best_bm"], d["best"] = max(d["all"], key=lambda x: x[1])
        d["avg"] = sum(v for _, v in d["all"]) / len(d["all"])
        d["n"] = len(d["all"])
    return out


def fair_probs(odds):
    fair = {}
    groups = [("1", "X", "2")] + [(k, "A" + k[1:]) for k in odds if re.fullmatch(r"Ü\d+\.5", k) and "A" + k[1:] in odds]
    for g in groups:
        if all(k in odds for k in g):
            inv = [1 / odds[k]["avg"] for k in g]
            s = sum(inv)
            for k, v in zip(g, inv):
                fair[k] = v / s
    if all(k in fair for k in ("1", "X", "2")):
        fair["1X"], fair["X2"], fair["12"] = fair["1"] + fair["X"], fair["X"] + fair["2"], fair["1"] + fair["2"]
    return fair


def total_dist(m):
    d = {}
    for i, row in enumerate(m):
        for j, v in enumerate(row):
            d[i + j] = d.get(i + j, 0) + v
    return d


def asian_total(dist, line, over, odd):
    """Asya/çeyrek gol çizgisi (3.0, 3.25 ...): (beklenen değer, tam kazanma olasılığı, adil oran)."""
    comps = [line - 0.25, line + 0.25] if round(line * 4) % 2 == 1 else [line]
    win = lose = 0.0
    for c in comps:
        for g, p in dist.items():
            diff = (g - c) if over else (c - g)
            if diff > 0:
                win += p / len(comps)
            elif diff < 0:
                lose += p / len(comps)
    ev = win * (odd - 1) - lose
    fair = 1 + lose / win if win > 0 else None
    return ev, win, fair


# ============================================================ maç önü
def motivation(group, tid, name):
    row = next((r for r in group if r["id"] == tid), None)
    if not row:
        return 0.0, None
    n = len(group)
    gp = row.get("gamesPlayed") or 0
    progress = gp / max(1, (n - 1) * 2)
    pts, rank = row.get("points") or 0, row.get("rank") or 99
    leader = max(r.get("points") or 0 for r in group)
    tags = []
    if rank <= 4 and leader - pts <= 6:
        tags.append("şampiyonluk yarışı")
    euro, prev = [], 0
    for r in sorted(group, key=lambda r: r.get("rank") or 99):  # yalnız tepeden kesintisiz Avrupa bölgesi
        if re.search(r"champions|europa|conference", r["note"], re.I) and (r.get("rank") or 99) == prev + 1:
            euro.append(r)
            prev = r["rank"]
        elif r.get("rank") == prev + 1:
            break
    if euro and "şampiyonluk yarışı" not in tags:
        last = max(euro, key=lambda r: r.get("rank") or 0)
        if abs((last.get("points") or 0) - pts) <= 4 and rank <= (last.get("rank") or 0) + 3:
            tags.append("Avrupa yarışı")
    rel = [r for r in group if "relegation" in r["note"].lower()]
    if rel:
        first = min(rel, key=lambda r: r.get("rank") or 99)
        if rank >= (first.get("rank") or 99) or pts - (first.get("points") or 0) <= 4:
            tags.append("düşme hattı")
    txt = f"{name}: {rank:.0f}. sıra, {pts:.0f} puan"
    if tags:
        return 0.03, txt + " — " + ", ".join(tags)
    if progress > 0.7:
        return -0.04, txt + " — sezon sonu, hedefsiz"
    return 0.0, txt


def analyze(ev, summary, standings, books, weather=None, market_w=0.6, prev_starters=None, xg=None, absn=None, ref=None, dc=None, rho=None, elo=None, sigma=0.12, share=None, lineup_fx=None, xgb=None):
    lg = ev.get("_lg")
    T, comp = teams(summary, ev)
    H, A = T.get("home", {}), T.get("away", {})
    kickoff = local_dt(comp.get("date") or ev.get("date"))
    factors = []

    def add(f, side, txt, yon=0):
        factors.append({"Faktör": f, "Taraf": side, "Etki": txt, "yon": yon})

    # 1) taban: puan durumundan attığı/yediği gol ------------------------
    group = next((g for g in standings if any(r["id"] == H.get("id") for r in g)), None) or \
        next((g for g in standings if any(r["id"] == A.get("id") for r in g)), None) or []
    rowH = next((r for r in group if r["id"] == H.get("id")), None)
    rowA = next((r for r in group if r["id"] == A.get("id")), None)
    tot_gf = sum(r.get("pointsFor") or 0 for r in group)
    tot_gp = sum(r.get("gamesPlayed") or 0 for r in group)
    lg_avg = tot_gf / tot_gp if tot_gp > 20 else LEAGUE_GOALS
    neutral = bool(comp.get("neutralSite"))
    home_adv = 1.0 if neutral else 1.12
    away_adv = 1.0 if neutral else 0.89

    def strength(row):
        if not row or not row.get("gamesPlayed"):
            return 1.0, 1.0, 0
        gp = row["gamesPlayed"]
        w = gp / (gp + 5)
        att = (row.get("pointsFor") or 0) / gp / lg_avg
        de = (row.get("pointsAgainst") or 0) / gp / lg_avg
        return w * att + (1 - w), w * de + (1 - w), gp

    aH, dH, nH = strength(rowH)
    aA, dA, nA = strength(rowA)
    lh = lg_avg * home_adv * aH * dA
    la = lg_avg * away_adv * aA * dH
    if rowH and rowA:
        add("Sezon gol ortalamaları (puan tablosu)", "Maç",
            f"{H['name']} {rowH.get('pointsFor', 0):.0f}-{rowH.get('pointsAgainst', 0):.0f}, {A['name']} {rowA.get('pointsFor', 0):.0f}-{rowA.get('pointsAgainst', 0):.0f} "
            f"→ taban {lh:.2f} – {la:.2f}" + (" (tarafsız saha)" if neutral else ""))
    else:
        add("Sezon verisi", "Maç", "Puan tablosu bulunamadı, lig ortalaması kullanıldı", -1)

    # 1a) rakip gücüne göre düzeltilmiş, zaman ağırlıklı sezon modeli ---------
    if dc:
        w = min(dc["nh"], dc["na"]) / (min(dc["nh"], dc["na"]) + 4)
        lh = w * dc["lh"] + (1 - w) * lh
        la = w * dc["la"] + (1 - w) * la
        add("Sezon güç modeli (rakip gücüne göre, son maçlar ağır)", "Maç",
            f"{H['name']} hücum ×{dc['att_h']:.2f} savunma ×{dc['def_h']:.2f} · {A['name']} hücum ×{dc['att_a']:.2f} savunma ×{dc['def_a']:.2f} · "
            f"ligin ev avantajı ×{dc['home_adv']:.2f} → {dc['lh']:.2f} – {dc['la']:.2f} ({dc['games']} maç, ağırlık %{w * 100:.0f})", 0)

    # 1b) xG (Understat) ----------------------------------------------------
    xh, xa = (xg or (None, None))
    if xh and xa:
        hx = xh["xg_home"] or xh["xg"]
        ha = xh["xga_home"] or xh["xga"]
        ax = xa["xg_away"] or xa["xg"]
        aa = xa["xga_away"] or xa["xga"]
        lx_h = math.sqrt(max(hx, 0.2) * max(aa, 0.2))
        lx_a = math.sqrt(max(ax, 0.2) * max(ha, 0.2))
        fh = max(0.88, min(1.12, (xh["l_xg"] / max(0.3, xh["xg"])) ** 0.35))
        fa = max(0.88, min(1.12, (xa["l_xg"] / max(0.3, xa["xg"])) ** 0.35))
        w = min(xh["gp"], xa["gp"]) / (min(xh["gp"], xa["gp"]) + 5) * 0.6
        lh = (1 - w) * lh + w * lx_h * fh
        la = (1 - w) * la + w * lx_a * fa
        add("xG (Understat)", "Maç", f"{H['name']} {hx:.2f} xG üretiyor / {ha:.2f} veriyor (iç saha) · {A['name']} {ax:.2f} / {aa:.2f} (dış) "
            f"→ xG beklentisi {lx_h * fh:.2f} – {lx_a * fa:.2f}, ağırlık %{w * 100:.0f}", 0)
        for side, x, f in (("Ev", xh, fh), ("Dep", xa, fa)):
            if abs(f - 1) >= 0.03:
                add("Son 6 maç xG formu", side, f"{x['l_xg']:.2f} xG/maç (sezon {x['xg']:.2f}) → {(f - 1) * 100:+.0f}%", 1 if f > 1 else -1)

    # 1c) Elo (ClubElo): tüm Avrupa'yı tek ölçekte karşılaştırır; özellikle Avrupa kupalarında lig tablosu kıyaslanamaz
    if elo:
        (hn_, eh), (an_, ea) = elo["home"], elo["away"]
        hfa = 0 if neutral else 65
        e_target = 1 / (1 + 10 ** (-(eh - ea + hfa) / 400))  # Elo beklenen skoru: G + B/2

        def e_of(f):
            mp = market_probs(score_matrix(lh * f, la / f, rho=rho or -0.08))
            return mp["1"] + mp["X"] / 2
        lo_, hi_ = 0.5, 2.0
        for _ in range(18):
            mid_ = (lo_ + hi_) / 2
            lo_, hi_ = (mid_, hi_) if e_of(mid_) < e_target else (lo_, mid_)
        f = (lo_ + hi_) / 2
        w = 0.45 if lg in CUPS else 0.25
        k = f ** w
        e_model = e_of(1.0)
        lh, la = lh * k, la / k
        add("Elo gücü (ClubElo)", "Maç", f"{H['name']} {eh:.0f} · {A['name']} {ea:.0f} (fark {eh - ea:+.0f}"
            + ("" if neutral else ", ev avantajı +65") + f") → Elo beklentisi %{e_target * 100:.0f}, model %{e_model * 100:.0f}; "
            f"ağırlık %{w * 100:.0f} → gol oranı ev {(k - 1) * 100:+.0f}%", 1 if k > 1.01 else (-1 if k < 0.99 else 0))

    # 1c) sakat / cezalı (ilk 11 açıklandıysa bunun yerine kadro etkisi kullanılır; çift sayım olmasın) -----
    if absn and not (lineup_fx and all(lineup_fx.get(x) for x in ("home", "away"))):
        import extra
        for side, lst in (("home", absn[0]), ("away", absn[1])):
            if not lst:
                continue
            att, opp = extra.absence_factor(lst)
            miss = [a for a in lst if not a.get("uyari")]
            if side == "home":
                lh, la = lh * att, la * opp
            else:
                la, lh = la * att, lh * opp
            if miss:
                key = sorted(miss, key=lambda a: -a["share"])[:4]
                add("Sakat / cezalı", "Ev" if side == "home" else "Dep",
                    ", ".join(f"{a['Oyuncu']} ({a['G+A']})" for a in key) + (f" +{len(miss) - 4}" if len(miss) > 4 else "") +
                    f" → hücum {(att - 1) * 100:+.0f}%" + (f", rakip {(opp - 1) * 100:+.0f}%" if opp > 1 else ""), -1 if att < 0.99 else 0)
    if ref and ref.get("n"):
        add("Hakem", "Maç", f"{ref['name']}: {ref['n']} maçta ort. {ref['cards']:.1f} kart (lig {ref['lg_cards']:.1f}) → kart {(ref['k'] - 1) * 100:+.0f}%",
            1 if ref["k"] > 1.03 else (-1 if ref["k"] < 0.97 else 0))

    # 2) son 5 maç formu ------------------------------------------------
    form = {}
    for side, t in (("home", H), ("away", A)):
        rows = [r for r in last_five(summary, t.get("id")) if not kickoff or (local_dt(r["date"]) or kickoff) < kickoff][:5]
        form[side] = rows
        if len(rows) >= 3:
            ppg = sum({"W": 3, "D": 1}.get(r["res"], 0) for r in rows) / len(rows)
            gf = sum(r["gf"] for r in rows) / len(rows)
            ga = sum(r["ga"] for r in rows) / len(rows)
            k_att = max(0.88, min(1.12, 1 + (ppg - 1.4) / 1.6 * 0.05 + (gf / lg_avg - 1) * 0.06))
            k_def = max(0.90, min(1.10, 1 + (ga / lg_avg - 1) * 0.05))
            if side == "home":
                lh, la = lh * k_att, la * k_def
            else:
                la, lh = la * k_att, lh * k_def
            seq = "".join({"W": "G", "D": "B", "L": "M"}.get(r["res"], "?") for r in rows)
            add("Son 5 maç formu", "Ev" if side == "home" else "Dep",
                f"{seq} · {gf:.1f} attı / {ga:.1f} yedi → hücum {(k_att - 1) * 100:+.0f}%, rakibe {(k_def - 1) * 100:+.0f}%",
                1 if k_att > 1.01 else (-1 if k_att < 0.99 else 0))

    # 3) H2H ----------------------------------------------------------------
    hh = h2h(summary)[:6]
    if len(hh) >= 3:
        avg = sum(r["tot"] for r in hh) / len(hh)
        k = max(0.94, min(1.06, 1 + 0.08 * (avg / (lh + la) - 1)))
        lh, la = lh * k, la * k
        add("Aralarındaki son maçlar", "Maç", f"{len(hh)} maçta ort. {avg:.1f} gol → toplam {(k - 1) * 100:+.0f}%")

    # 4) motivasyon ---------------------------------------------------------
    if group and lg not in CUPS:
        for side, t in (("home", H), ("away", A)):
            k, txt = motivation(group, t.get("id"), t.get("name"))
            if txt:
                add("Puan durumu / motivasyon", "Ev" if side == "home" else "Dep", txt + (f" → {k * 100:+.0f}%" if k else ""),
                    1 if k > 0 else (-1 if k < 0 else 0))
            if side == "home":
                lh *= 1 + k
            else:
                la *= 1 + k
    note = round_note(ev, comp)
    if re.search(r"final|semi|quarter|round of|play-?off|knockout|leg", note, re.I):
        lh, la = lh * 0.96, la * 0.96
        add("Eleme turu", "Maç", f"{note}: kontrollü oyun → toplam -4%", -1)

    # 5) dinlenme -----------------------------------------------------------
    for side, t in (("home", H), ("away", A)):
        rows = form.get(side) or []
        if rows and kickoff:
            last = local_dt(rows[0]["date"])
            if last:
                d = (kickoff - last).total_seconds() / 86400
                k = -0.04 if d < 3 else (-0.02 if d < 4 else 0.0)
                add("Dinlenme süresi", "Ev" if side == "home" else "Dep",
                    f"Son maç {d:.1f} gün önce ({rows[0]['lg'] or ''})" + (f" → {k * 100:+.0f}%" if k else ""), -1 if k else 0)
                if side == "home":
                    lh *= 1 + k
                else:
                    la *= 1 + k

    # 5b) fikstür yoğunluğu: son 10 günde oynanan maç sayısı (tüm turnuvalar) ----
    for side in ("home", "away"):
        rows = form.get(side) or []
        if kickoff and rows:
            n10 = sum(1 for r in rows if (d := local_dt(r["date"])) and 0 < (kickoff - d).total_seconds() / 86400 <= 10)
            if n10 >= 3:
                if side == "home":
                    lh *= 0.97
                else:
                    la *= 0.97
                add("Fikstür yoğunluğu", "Ev" if side == "home" else "Dep", f"Son 10 günde {n10} maç → yorgunluk/rotasyon −3%", -1)

    # 5c) derbi / rekabet maçı ---------------------------------------------
    derby = False
    try:
        import extra
        derby = extra.is_derby(H.get("name", ""), A.get("name", ""))
    except Exception:
        pass
    if derby:
        lh, la = lh * 0.96, la * 0.96
        add("Derbi / rekabet maçı", "Maç", "Gerginlik yüksek: genelde daha az net pozisyon, daha çok faul ve kart → gol −4%, kart +15%; "
            "form ve sıralamanın etkisi azalır", 0)

    # 6) kadro / rotasyon -----------------------------------------------------
    lu = lineups(summary)
    confirmed = all(len((lu.get(s) or {}).get("ids") or []) >= 11 for s in ("home", "away"))
    if confirmed and lineup_fx and all(lineup_fx.get(x) for x in ("home", "away")):
        for side in ("home", "away"):
            fx = lineup_fx[side]
            nm = H["name"] if side == "home" else A["name"]
            if side == "home":
                lh, la = lh * fx["att"], la * fx["opp"]
            else:
                la, lh = la * fx["att"], lh * fx["opp"]
            if fx["missing"]:
                txt = ", ".join(f"{m['name']} ({m['starts']} ilk 11" + (f", {m['ga']} G+A" if m["ga"] else "") + ")" for m in fx["missing"][:4])
                add("İlk 11: eksik düzenli oyuncu", "Ev" if side == "home" else "Dep",
                    f"{nm}: {txt} → hücum {(fx['att'] - 1) * 100:+.0f}%" + (f", rakip golü {(fx['opp'] - 1) * 100:+.0f}%" if fx["opp"] > 1 else ""),
                    -1 if fx["att"] < 0.99 or fx["opp"] > 1.01 else 0)
            else:
                add("İlk 11: tam kadro", "Ev" if side == "home" else "Dep", f"{nm} son {fx['n']} maçın düzenli 11'iyle çıkıyor", 1)
    elif confirmed and prev_starters:
        for side in ("home", "away"):
            prev = prev_starters.get(side)
            if prev:
                n = len(lu[side]["ids"] - prev)
                k = -0.06 if n >= 5 else (-0.03 if n >= 3 else 0.0)
                add("İlk 11 değişikliği", "Ev" if side == "home" else "Dep", f"Önceki maça göre {n} değişiklik" + (f" → {k * 100:+.0f}%" if k else ""),
                    -1 if k else 0)
                if side == "home":
                    lh *= 1 + k
                else:
                    la *= 1 + k

    # 7) hava -----------------------------------------------------------------
    if weather:
        k, notes = 1.0, [f"{weather['sicaklik']:.0f}°C, yağış {weather['yagis']:.1f} mm, rüzgâr {weather['ruzgar']:.0f} km/s"]
        if weather["yagis"] >= 2 or (weather.get("kar") or 0) > 0.2:
            k *= 0.95
            notes.append("ağır zemin")
        if weather["ruzgar"] >= 35:
            k *= 0.96
            notes.append("sert rüzgâr")
        if weather["sicaklik"] >= 30:
            k *= 0.96
            notes.append("sıcak")
        lh, la = lh * k, la * k
        add("Hava durumu", "Maç", ", ".join(notes) + (f" → toplam {(k - 1) * 100:+.0f}%" if k != 1 else ""), -1 if k < 1 else 0)

    lam_model = (max(lh, 0.15), max(la, 0.15))

    # 8) piyasa ---------------------------------------------------------------
    odds = build_odds(books)
    fair = fair_probs(odds)
    pin = next((b for b in books if "pinnacle" in (b.get("bm") or "").lower()), None)
    sharp = fair_probs(build_odds([pin])) if pin else {}
    lam_mkt = fit_market(fair)
    lam = lam_model
    early = bool(rowH and rowA) and min(nH, nA) < 6 and not (dc and min(dc["nh"], dc["na"]) >= 6)
    cup = lg in CUPS
    mw = max(market_w, 0.75) if (early or derby or cup) else market_w
    if cup and lam_mkt:
        add("Avrupa kupası", "Maç", "Takımlar farklı liglerden; lig gücü doğrudan karşılaştırılamaz → piyasaya %75 yaslanıldı", 0)
    if early:
        add("Sezon başı belirsizliği", "Maç", "Takımların bu sezon az maçı var; tahmin piyasaya daha çok yaslandı (%75)", -1)
    if lam_mkt:
        lam = tuple(math.exp(mw * math.log(m) + (1 - mw) * math.log(o)) for m, o in zip(lam_mkt, lam_model))
    rho_v = (rho or {}).get("rho")
    if rho and abs(rho_v - RHO) >= 0.02:
        add("Ligin beraberlik eğilimi", "Maç", f"Bu sezon maçların %{rho['draw'] * 100:.0f}'i berabere bitti ({rho['n']} maç); "
            f"düşük skor ve beraberlik olasılıkları buna göre ayarlandı", 0)
    mat = score_matrix(*lam, rho=rho_v)
    sim = simulate(lam[0], lam[1], rho_v, sigma, share, seed=int(str(ev.get("id") or 0)[-6:] or 0) if str(ev.get("id") or "").isdigit() else 0)
    probs = dict(sim["p"])  # 100.000 simülasyon (belirsizlik payıyla) — formülün tam sonucu yerine
    if xgb and all(k in xgb for k in ("1", "X", "2")):
        # 🤖 XGBoost: testte bu ligde daha isabetli çıktıysa (tek başına ya da mevcut modelle yarı yarıya) sonuç ona çekilir
        w = 1.0 if xgb["mode"] == "xgb" else 0.5 if xgb["mode"] == "ens" else 0.0
        wo = 1.0 if xgb.get("mode_ou") == "xgb" else 0.5 if xgb.get("mode_ou") == "ens" else 0.0
        t1 = w * xgb["1"] + (1 - w) * probs["1"]
        t2 = w * xgb["2"] + (1 - w) * probs["2"]
        to = (wo * xgb["Ü2.5"] + (1 - wo) * probs["Ü2.5"]) if ("Ü2.5" in xgb and wo) else None
        if w or to is not None:
            before = (probs["1"], probs["X"], probs["2"])
            lam = fit_lams(lam[0], lam[1], rho_v, t1 - t2, to)
            mat = score_matrix(*lam, rho=rho_v)
            sim = simulate(lam[0], lam[1], rho_v, sigma, share, seed=1)
            probs = dict(sim["p"])
            add("🤖 XGBoost", "Maç", f"Geçmiş maç testinde bu ligde {'XGBoost' if w == 1 else 'XGBoost + mevcut model karışımı'} daha isabetli "
                f"çıktı → 1/X/2 %{before[0] * 100:.0f}/%{before[1] * 100:.0f}/%{before[2] * 100:.0f} → "
                f"%{probs['1'] * 100:.0f}/%{probs['X'] * 100:.0f}/%{probs['2'] * 100:.0f}"
                + (f", 2.5 üst %{probs['Ü2.5'] * 100:.0f}" if to is not None else ""), 0)
    if sigma > 0:
        add("100.000 maç simülasyonu", "Maç", f"Gol beklentisine ±%{sigma * 100:.0f} belirsizlik payıyla maç 100.000 kez oynatıldı; "
            f"uç olasılıklar törpülendi (ev kazanır %{market_probs(mat)['1'] * 100:.0f} → %{probs['1'] * 100:.0f})", 0)
    if sharp:  # gösterilen olasılıklar ile değer hesabı aynı olsun
        probs = {k: (0.75 * sharp[k] + 0.25 * v if k in sharp else v) for k, v in probs.items()}
    p_model = market_probs(score_matrix(*lam_model, rho=rho_v))

    # 9) analiz güveni: bir bahsin tutma ihtimali DEĞİL, verinin sağlamlığı ----------
    parts = [("Temel", 0.30)]
    if min(nH, nA) >= 6 or dc:
        parts.append(("Yeterli sezon verisi", 0.20))
    elif rowH and rowA:
        parts.append(("Az sezon verisi", 0.10))
    if form.get("home") and form.get("away"):
        parts.append(("Son 5 maç formu", 0.10))
    if early:
        parts.append(("Sezon başı belirsizliği", -0.10))
    if derby:
        parts.append(("Derbi (öngörülebilirlik düşük)", -0.05))
    if len(books) >= 2:
        parts.append((f"{len(books)} sitenin oranı", 0.20))
    elif books:
        parts.append(("Tek sitenin oranı", 0.10))
    else:
        parts.append(("Oran yok", 0.0))
    if confirmed:
        parts.append(("İlk 11'ler belli", 0.10))
    if lam_mkt:
        gap = abs(sum(lam_model) - sum(lam_mkt)) / sum(lam_mkt) + abs(p_model["1"] - fair.get("1", p_model["1"]))
        pen = min(0.25, gap * 0.6)
        if pen >= 0.02:
            parts.append(("Model ile oranlar ayrışıyor", -pen))
        if gap > 0.25:
            add("Model ↔ oranlar ayrışıyor", "Maç", "Oranlar bizim görmediğimiz bir bilgiyi (sakatlık, kadro) fiyatlıyor olabilir", -1)
    if sharp:
        parts.append(("Pinnacle referansı", 0.10))
        add("Keskin referans", "Maç", "Pinnacle'ın marjsız oranları değer hesabına %75 ağırlıkla katıldı", 1)
    conf = max(0.1, min(0.95, sum(v for _, v in parts)))

    recs = rate(odds, probs, conf, total_dist(mat), sharp)
    mv = []
    for b in books:
        op, now = b.get("open") or {}, b.get("mk") or {}
        for k in ("1", "X", "2"):
            if op.get(k) and now.get(k) and abs(op[k] - now[k]) >= 0.05:
                mv.append({"Site": b["bm"], "Pazar": k, "Açılış": op[k], "Şimdi": now[k],
                           "Yorum": "▼ düştü (para bu tarafa)" if now[k] < op[k] else "▲ yükseldi"})
    gi = (summary or {}).get("gameInfo") or {}
    ref = next((o.get("displayName") for o in gi.get("officials") or [] if "referee" in ((o.get("position") or {}).get("name") or "").lower()), None)
    return {"home": H, "away": A, "kickoff": kickoff, "lam": lam, "lam_model": lam_model, "lam_market": lam_mkt,
            "probs": probs, "fair": fair, "odds": odds, "recs": recs, "factors": factors, "confidence": conf,
            "scores": top_scores(mat), "lineups": lu, "confirmed": confirmed, "moves": mv, "note": note,
            "venue": (gi.get("venue") or {}).get("fullName"), "city": ((gi.get("venue") or {}).get("address") or {}).get("city"),
            "referee": ref, "form": form, "h2h": hh, "books": [b["bm"] for b in books], "conf_parts": parts,
            "derby": derby, "rho": rho_v, "mat": mat, "sim": sim}


def rate(odds, probs, conf, dist=None, sharp=None):
    """Değer: en iyi oran × olasılık − 1. Pinnacle varsa olasılık = %75 Pinnacle (marjsız) + %25 model."""
    recs = []
    sharp = sharp or {}
    for k, d in odds.items():
        others = [x for x in d["all"] if "pinnacle" not in x[0].lower()]
        if sharp and not others:
            continue  # yalnız Pinnacle'da olan pazar: referanstır, oynanacak oran değil
        if "pinnacle" in (d["best_bm"] or "").lower() and others:
            alt = max(others, key=lambda x: x[1])
            d = {**d, "best_bm": alt[0], "best": alt[1]}
        p = probs.get(k)
        fair_odd = 1 / p if p else None
        edge = p * d["best"] - 1 if p else None
        mm = re.fullmatch(r"([ÜA])(\d+(?:\.\d+)?)", k)
        if p is None and mm and dist:
            edge, p, fair_odd = asian_total(dist, float(mm[2]), mm[1] == "Ü", d["best"])
        if not p or edge is None:
            continue
        stars = 5 if edge >= 0.08 and conf >= 0.6 else 4 if edge >= 0.05 else 3 if edge >= 0.03 else 2 if edge >= 0.01 else 1
        if conf < 0.45 or p < 0.25:
            stars = min(stars, 3)
        name = k if k in probs else f"{k} (Asya çizgisi)"
        kod = (mm[1], float(mm[2])) if mm else (k,)
        recs.append({"Bahis": name, "Olasılık": p, "Adil oran": fair_odd, "En iyi oran": d["best"], "Site": d["best_bm"],
                     "Değer": edge, "Yıldız": stars, "Ref": "Pinnacle" if k in sharp else "model", "kod": kod,
                     "Risk": "Düşük" if p >= 0.65 else "Orta" if p >= 0.45 else "Yüksek" if p >= 0.25 else "Çok yüksek"})
    recs.sort(key=lambda r: (-r["Yıldız"], -r["Değer"]))
    return recs


# ============================================================ canlı
STAT = {"shotsOnTarget": "on", "totalShots": "total", "blockedShots": "blocked", "wonCorners": "corners",
        "possessionPct": "poss", "foulsCommitted": "fouls", "yellowCards": "yc", "redCards": "rc", "saves": "saves",
        "totalCrosses": "crosses", "offsides": "offsides"}
KEYS = list(dict.fromkeys(STAT.values())) + ["xg", "big", "inside", "touch"]
BASE10 = 8.0


# ESPN'in Opta anlatımındaki her şutun konumundan xG (Sofascore yerine; aynı kaynak, ek istek yok)
_XG_LOC = [("penalty", 0.76), ("very close range", 0.38), ("six yard box", 0.36), ("centre of the box", 0.13),
           ("difficult angle", 0.04), ("side of the box", 0.06), ("more than 35 yards", 0.015), ("long range", 0.02),
           ("outside the box", 0.035), ("direct free kick", 0.06)]


def _shot_xg(t):
    tl = t.lower()
    x = next((v for k, v in _XG_LOC if k in tl), 0.07)
    if "header" in tl and "penalty" not in tl:
        x *= 0.65
    if "fast break" in tl:
        x *= 1.3
    return min(0.8, x)


def _tok(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("&", " and ")).encode("ascii", "ignore").decode()
    return {w for w in re.split(r"[^a-z0-9]+", s) if w and w not in ("fc", "cf", "and", "the", "de", "ac", "sc", "afc")}


def _side_of(team, names):
    t = _tok(team)
    if not t:
        return None
    sc = {x: len(t & _tok(names[x])) / max(1, min(len(t), len(_tok(names[x])))) for x in ("home", "away")}
    best = max(sc, key=sc.get)
    return best if sc[best] >= 0.5 and sc[best] > sc["away" if best == "home" else "home"] else None


def shots_from_commentary(summary, T):
    """→ {'home': [(dk, xg)], 'away': [...]} ya da None (anlatım yoksa)."""
    com = (summary or {}).get("commentary") or []
    if not com:
        return None
    names = {s: (T.get(s) or {}).get("name") or "" for s in ("home", "away")}
    out, seen = {"home": [], "away": []}, 0
    for c in com:
        t = c.get("text") or ""
        tl = t.lower()
        shot = (t.startswith("Attempt") or t.startswith("Goal!") or t.startswith("Penalty saved") or t.startswith("Penalty missed")
                or " hits the " in tl and ("post" in tl or "bar" in tl))
        if not shot or "own goal" in tl:
            continue
        seen += 1
        m = re.search(r"\(([^()]+)\)", t)
        team = m.group(1) if m else ""
        side = _side_of(team, names)
        if not side:
            continue
        mins = [int(x) for x in re.findall(r"\d+", ((c.get("time") or {}).get("displayValue") or "0"))] or [0]
        out[side].append((sum(mins[:2]), _shot_xg(t)))
    return out if seen else None


_RED = re.compile(r"(^|-)red-card($|-)|second-yellow|yellow-red")


def is_red(e):
    """Yalnız gerçek kırmızı kart olayları. Eski kontrol 'red' harflerini arıyordu: 'penalty---scored'
    (scoRED) gibi olaylar kırmızı kart sanılıyordu."""
    t = ((e.get("type") or {}).get("type") or "").lower()
    txt = ((e.get("type") or {}).get("text") or "").lower()
    if "overturn" in t or "cancel" in t or "var" in t.split("-")[:1]:
        return False
    return bool(_RED.search(t)) or txt in ("red card", "second yellow card", "yellow red card")


def red_overturned(e):
    t = ((e.get("type") or {}).get("type") or "").lower()
    return "red" in t.split("-") and ("overturn" in t or "cancel" in t)


def live_state(summary):
    T, comp = teams(summary)
    st = comp.get("status") or {}
    name = (st.get("type") or {}).get("name") or ""
    clock = st.get("displayClock") or ""
    nums = [int(x) for x in re.findall(r"\d+", clock)]
    minute = (nums[0] + (nums[1] if len(nums) > 1 else 0)) if nums else int((st.get("clock") or 0) // 60)
    short = "HT" if "HALF" in name and "TIME" in name else ("FT" if (st.get("type") or {}).get("state") == "post" else
                                                          "2H" if (st.get("period") or 1) >= 2 else "1H")
    if short == "HT":
        minute = 45
    stats = {"home": {k: 0.0 for k in KEYS}, "away": {k: 0.0 for k in KEYS}}
    box_rc = set()
    for t in ((summary or {}).get("boxscore") or {}).get("teams") or []:
        side = t.get("homeAway") or ("home" if str((t.get("team") or {}).get("id")) == T.get("home", {}).get("id") else "away")
        for s in t.get("statistics") or []:
            k = STAT.get(s.get("name"))
            if k:
                stats[side][k] = _float(str(s.get("displayValue")).replace("%", ""), 0.0)
                if k == "rc":
                    box_rc.add(side)
    reds = {"home": 0, "away": 0}
    for e in (summary or {}).get("keyEvents") or []:
        if is_red(e):
            tid = str((e.get("team") or {}).get("id"))
            side = next((x for x in ("home", "away") if T.get(x, {}).get("id") == tid), None)
            if side:  # takımı belli olmayan olay sayılmaz
                reds[side] += 1
        elif red_overturned(e):
            tid = str((e.get("team") or {}).get("id"))
            side = next((x for x in ("home", "away") if T.get(x, {}).get("id") == tid), None)
            if side:
                reds[side] = max(0, reds[side] - 1)
    for side in ("home", "away"):
        s = stats[side]
        if side not in box_rc:  # resmi istatistik varsa o esas alınır; olay listesi yalnız yedek
            s["rc"] = reds[side]
        off = max(0.0, s["total"] - s["on"] - s["blocked"])
        s["xg"] = 0.12 * s["on"] + 0.035 * off + 0.02 * s["blocked"]  # yedek: şut türlerinden kaba tahmin
    has, src = False, "ESPN (kaba xG)"
    try:
        sh = shots_from_commentary(summary, T)
    except Exception:
        sh = None
    if sh and sum(len(v) for v in sh.values()) >= 0.6 * sum(stats[x]["total"] for x in stats):
        has, src = True, "ESPN şut konumu xG"
        for side in ("home", "away"):
            v = sh[side]
            stats[side]["xg"] = sum(x for _, x in v)
            stats[side]["big"] = float(sum(1 for _, x in v if 0.3 <= x < 0.7))
            stats[side]["inside"] = float(sum(1 for _, x in v if x >= 0.06))
    try:
        fouls_by, booked, last_card = player_discipline(summary, T)
    except Exception:
        fouls_by, booked, last_card = {}, set(), None
    sc = (int(_float(T.get("home", {}).get("score"), 0)), int(_float(T.get("away", {}).get("score"), 0)))
    return {"minute": minute, "short": short, "score": sc, "stats": stats, "teams": T, "clock": clock, "has_xg": has, "src": src,
            "fouls_by": fouls_by, "booked": booked, "last_card": last_card}


def _cmin(c):
    v = [int(x) for x in re.findall(r"\d+", ((c.get("time") or {}).get("displayValue") or "0"))] or [0]
    return sum(v[:2])


def player_discipline(summary, T):
    """Anlatımdan oyuncu bazında faul (dakikalarıyla) ve kart görenler. → ({oyuncu: (taraf, [dk])}, {kart görenler}, son kart dk)"""
    names = {s: (T.get(s) or {}).get("name") or "" for s in ("home", "away")}
    fouls, booked, last = {}, set(), None
    for c in (summary or {}).get("commentary") or []:
        t = c.get("text") or ""
        m = re.match(r"Foul by (.+?) \(([^()]+)\)", t)
        if m:
            side = _side_of(m.group(2), names)
            if side:
                fouls.setdefault(m.group(1), (side, []))[1].append(_cmin(c))
            continue
        m = re.match(r"(.+?) \(([^()]+)\) is shown the (yellow|red) card", t)
        if m:
            booked.add(m.group(1))
            last = max(last or 0, _cmin(c))
    return fouls, booked, last


def refine_proxy(state):
    """Sofascore'dan ceza sahası şutu/büyük pozisyon geldiyse ama xG gelmediyse daha iyi tahmini xG."""
    if state.get("has_xg"):
        return state
    for side in ("home", "away"):
        s = state["stats"][side]
        if s.get("inside"):
            s["xg"] = 0.09 * s["inside"] + 0.03 * max(0.0, s["total"] - s["inside"]) + 0.15 * s.get("big", 0)
    return state


# Maç içinde gol hızı sabit değildir: ilk dakikalar temkinli, son 15 dakika (yorgunluk, risk alma, uzatmalar) en gollü.
CURVE = [(15, 0.85), (30, 0.95), (46, 1.05), (60, 0.98), (75, 1.05), (200, 1.20)]


def curve_avg(m0, m1):
    """m0–m1 dakikaları arasındaki ortalama gol hızı çarpanı."""
    if m1 <= m0:
        return 1.0
    tot, prev = 0.0, 0
    for end, k in CURVE:
        a, b = max(m0, prev), min(m1, end)
        if b > a:
            tot += (b - a) * k
        prev = end
    return tot / (m1 - m0) / _CURVE_NORM


_CURVE_NORM = 1.0
_CURVE_NORM = curve_avg(0, 95)  # 95 dakikanın ortalaması 1 olsun


def pressure(d):
    return (3 * d["on"] + 1.0 * d["total"] + 1.2 * d["corners"] + 1.0 * d["blocked"] + 0.3 * d["crosses"]
            + 4 * d.get("big", 0) + 0.5 * d.get("inside", 0) + 0.15 * d.get("touch", 0) + 6 * d.get("xg_d", 0))


def update_history(hist, s):
    snap = {"m": s["minute"], "h": s["stats"]["home"], "a": s["stats"]["away"], "g": list(s["score"])}
    if not hist or hist[-1]["m"] != snap["m"] or hist[-1]["h"] != snap["h"] or hist[-1]["a"] != snap["a"]:
        hist.append(snap)
    return hist


def _pcdf(k, mu):
    return sum(math.exp(-mu) * mu**i / math.factorial(i) for i in range(k + 1))


def backfill(summary, s):
    """Uygulama maç ortasında açılınca geçmiş boş kalmasın: anlatımdaki dakikalı olaylardan geriye dönük ölçümler kurar.
    Değerler mevcut resmi toplamlara ölçeklenir, böylece sonraki gerçek ölçümlerle farklar tutarlı olur."""
    m = s["minute"]
    if m < 10:
        return []
    T = s["teams"]
    names = {x: (T.get(x) or {}).get("name") or "" for x in ("home", "away")}
    ev = {"home": [], "away": []}
    for c in (summary or {}).get("commentary") or []:
        t = c.get("text") or ""
        mm = _cmin(c)
        k = None
        if t.startswith("Corner,"):
            side = _side_of(t[7:].split(".")[0], names)
            k = "corners"
        else:
            g = re.search(r"\(([^()]+)\)", t)
            side = _side_of(g.group(1), names) if g else None
            if t.startswith("Foul by"):
                k = "fouls"
            elif t.startswith(("Attempt", "Goal!")) or " hits the " in t:
                k = "shot"
        if k and side:
            ev[side].append((mm, k, _shot_xg(t) if k == "shot" else 0, t))
    if not ev["home"] and not ev["away"]:
        return []
    snaps = []
    for t_ in range(max(1, m - 20), m, 2):
        snap = {"m": t_, "g": list(s["score"])}
        for side, key in (("home", "h"), ("away", "a")):
            cur = s["stats"][side]
            evs = ev[side]
            def frac(pred):
                tot = sum(1 for e in evs if pred(e))
                return (sum(1 for e in evs if pred(e) and e[0] <= t_) / tot) if tot else t_ / max(1, m)
            fs = frac(lambda e: e[1] == "shot")
            v = {k: cur.get(k, 0) * t_ / max(1, m) for k in KEYS}
            v.update({k: cur.get(k, 0) * fs for k in ("total", "on", "blocked", "xg", "big", "inside")})
            v["corners"] = cur.get("corners", 0) * frac(lambda e: e[1] == "corners")
            v["fouls"] = cur.get("fouls", 0) * frac(lambda e: e[1] == "fouls")
            for k in ("yc", "rc"):
                v[k] = cur.get(k, 0)
            snap[key] = v
        snaps.append(snap)
    return snaps


def _window(hist, end, length):
    """hist[end] anına kadar son `length` dakikalık fark. Yeterli geçmiş yoksa None."""
    cur = hist[end]
    ref = next((x for x in reversed(hist[:end]) if x["m"] <= cur["m"] - length), None)
    if ref is None:
        return None
    span = max(1, cur["m"] - ref["m"])
    dH = {k: cur["h"].get(k, 0) - ref["h"].get(k, 0) for k in KEYS}
    dA = {k: cur["a"].get(k, 0) - ref["a"].get(k, 0) for k in KEYS}
    return dH, dA, span


def _share(dH, dA):
    ph, pa = pressure(dH), pressure(dA)
    return ph / (ph + pa) if ph + pa > 0 else 0.5


def live_analyze(s, hist, pre_lam=None, live_books=None):
    m, short = s["minute"], s["short"]
    H, A = s["stats"]["home"], s["stats"]["away"]
    hn, an = s["teams"]["home"]["name"], s["teams"]["away"]["name"]
    gh, ga = s["score"]
    el = max(m, 1)
    rem = 50 if short == "HT" else max(2, 95 - m)
    pre = pre_lam or (1.40, 1.15)

    ref = next((x for x in reversed(hist[:-1]) if x["m"] <= m - 10), None) if hist else None
    if ref is None and hist and len(hist) > 1 and m - hist[0]["m"] >= 3:
        ref = hist[0]
    if ref:
        span = max(1, m - ref["m"])
        dH = {k: H.get(k, 0) - ref["h"].get(k, 0) for k in KEYS}
        dA = {k: A.get(k, 0) - ref["a"].get(k, 0) for k in KEYS}
        window = f"son {span} dk"
    else:
        span, window = el, "maç geneli (geçmiş birikiyor)"
        dH, dA = {k: H.get(k, 0) for k in KEYS}, {k: A.get(k, 0) for k in KEYS}
    real = bool(s.get("has_xg"))
    dH["xg_d"], dA["xg_d"] = (dH["xg"], dA["xg"]) if real else (0, 0)  # gerçek xG artışı baskıya ayrıca eklenir
    ph, pa = pressure(dH) * 10 / span, pressure(dA) * 10 / span
    share = ph / (ph + pa) if ph + pa > 0 else 0.5
    inten = max(0.3, min(2.5, (ph + pa) / (2 * BASE10)))

    w = min(0.7, el / 120) if real else min(0.6, el / 150)  # gerçek xG'ye daha çok güvenilir
    rh = (1 - w) * pre[0] / 95 + w * H["xg"] / el
    ra = (1 - w) * pre[1] / 95 + w * A["xg"] / el
    diff = gh - ga
    if m >= 55 and diff:
        rh, ra = (rh * 0.9, ra * 1.15) if diff > 0 else (rh * 1.15, ra * 0.9)
    rh *= 0.70 ** H["rc"] * 1.25 ** A["rc"]
    ra *= 0.70 ** A["rc"] * 1.25 ** H["rc"]
    rh_s = rh * (0.6 + 0.8 * share) * (0.7 + 0.3 * inten)
    ra_s = ra * (0.6 + 0.8 * (1 - share)) * (0.7 + 0.3 * inten)
    win = min(15, rem)
    m_now = 45 if short == "HT" else m
    k15 = curve_avg(m_now, m_now + win)
    krest = curve_avg(m_now, m_now + rem)
    p15 = 1 - math.exp(-(rh_s + ra_s) * win * k15)
    mu = (rh + ra) * rem * krest
    prest = 1 - math.exp(-mu)
    p2 = 1 - _pcdf(1, mu)
    pnext = rh_s / (rh_s + ra_s) if rh_s + ra_s else 0.5
    c_rate = (1 - w) * 10 / 95 + w * (H["corners"] + A["corners"]) / el
    pc10 = 1 - math.exp(-c_rate * (0.6 + 0.4 * inten) * min(10, rem))
    exp_c = H["corners"] + A["corners"] + c_rate * rem
    cards = H["yc"] + A["yc"] + H["rc"] + A["rc"]
    fouls10 = (dH["fouls"] + dA["fouls"]) * 10 / span
    exp_k = cards + ((1 - w) * 4.3 / 95 + w * cards / el) * rem * (1.15 if fouls10 >= 5 else 1)

    r = {"minute": m, "short": short, "score": (gh, ga), "window": window, "share": share, "inten": inten,
         "p15": p15, "prest": prest, "p2": p2, "pnext": pnext, "pc10": pc10, "exp_c": exp_c, "exp_k": exp_k,
         "exp_final": (gh + rh * rem * krest, ga + ra * rem * krest), "alerts": [], "press": (ph, pa),
         "xg": (H["xg"], A["xg"]), "real_xg": real, "src": s.get("src", "ESPN"), "big": (H.get("big", 0), A.get("big", 0))}
    if short == "FT":
        return r
    al = r["alerts"]

    def alert(key, lvl, title, body):
        al.append({"key": key, "level": lvl, "title": title, "body": body, "minute": m})

    lead, ls = (hn, share) if share >= 0.5 else (an, 1 - share)
    dl = dH if share >= 0.5 else dA
    pn_lead = pnext if lead == hn else 1 - pnext
    # Gol baskısı: tek pozisyon baskı değildir. En az 8 dk'lık pencere, pencerede en az 4 şut/korner ve 1 isabet ya da net
    # pozisyon, ve aynı takımın üstünlüğü ~3 dk önceki ölçümde de sürüyor olmalı.
    sustained = False
    if ref and span >= 8 and short != "HT" and m < 88:
        cnt = dl["total"] + dl["corners"]
        qual = dl["on"] + dl.get("big", 0)
        prev_i = next((i for i in range(len(hist) - 2, -1, -1) if hist[i]["m"] <= m - 3), None)
        prev_ok = False
        if prev_i is not None:
            w_ = _window(hist, prev_i, 8)
            if w_:
                sp = _share(w_[0], w_[1])
                prev_ok = (sp if lead == hn else 1 - sp) >= 0.62
        sustained = ls >= 0.68 and cnt >= 4 and qual >= 1 and prev_ok and inten >= 1.0
    if sustained and p15 >= 0.30:
        alert(f"press-{lead}-{gh}{ga}", "high" if p15 >= 0.45 else "mid", f"Gol baskısı: {lead}",
              f"{window}: {dl['total']:.0f} şut ({dl['on']:.0f} isabet), {dl['corners']:.0f} korner; baskının %{ls * 100:.0f}'i {lead}'da "
              f"ve en az 3 dk'dır sürüyor. Sonraki {win} dk gol olasılığı %{p15 * 100:.0f}; golü {lead} atar %{pn_lead * 100:.0f}.")
    # Korner uyarıları yalnız korner üreten bir maç DURUMU varsa: rakip 10 kişi, geride kalan favori, son dakika yüklenmesi,
    # skoru koruyan takımın kapanması. Her biri takıma özel 10 dk ve maç sonu korner beklentisiyle verilir.
    if short != "HT" and m < 88:
        base = {"home": (1 - w) * 5.2 / 95 + w * H["corners"] / el, "away": (1 - w) * 4.3 / 95 + w * A["corners"] / el}
        fav = None
        if pre_lam:
            fav = "home" if pre_lam[0] - pre_lam[1] >= 0.35 else ("away" if pre_lam[1] - pre_lam[0] >= 0.35 else None)
        for side, nm, opp, sh_, d_ in (("home", hn, "away", share, dH), ("away", an, "home", 1 - share, dA)):
            behind = (diff < 0) if side == "home" else (diff > 0)
            level = diff == 0
            why, k = None, 1.0
            if s["stats"][opp]["rc"] > s["stats"][side]["rc"] and m >= 20:
                why, k = f"rakip {'ev sahibi' if opp == 'home' else 'deplasman'} 10 kişi; geriye yaslanacak, kanatlardan yüklenme artar", 1.45
            elif fav == side and (behind or level) and m >= 55 and sh_ >= 0.55:
                why, k = f"maç önü favorisi {'geride' if behind else 'berabere'} ve oyunu domine ediyor", 1.35
            elif behind and m >= 70 and sh_ >= 0.55:
                why, k = f"{abs(diff)} gol geride, son {rem} dk yüklenme dönemi", 1.4
            elif sh_ >= 0.70 and (d_["crosses"] >= 4 or d_["blocked"] >= 3) and not behind and level and m >= 60:
                why, k = "berabere skorda tek yönlü baskı; orta ve blok şutlar artıyor", 1.25
            if not why:
                continue
            rate = base[side] * k
            wn = min(15, rem)
            p10 = 1 - math.exp(-rate * wn)
            ex = (H if side == "home" else A)["corners"] + rate * rem
            if p10 >= 0.55:
                alert(f"corner-{side}-{why[:12]}-{gh}{ga}", "high" if p10 >= 0.72 else "mid", f"Korner fırsatı: {nm}",
                      f"Neden: {why}. {nm} {wn} dk içinde korner %{p10 * 100:.0f}; maç sonu {nm} ~{ex:.1f} korner "
                      f"(şu an {(H if side == 'home' else A)['corners']:.0f}). Bakılacak pazar: {nm} korner üst / sıradaki korner.")
    for side, nm, other in (("home", hn, an), ("away", an, hn)):
        rc = s["stats"][side]["rc"]
        if rc:
            po = (1 - pnext) if side == "home" else pnext
            alert(f"red-{nm}-{rc:.0f}", "high", f"Kırmızı kart: {nm} {rc:.0f} eksik",
                  f"Sonraki golü {other} atar %{po * 100:.0f}; kalan sürede gol %{prest * 100:.0f}.")
    if pre_lam and m >= 55:
        fav = "home" if pre_lam[0] - pre_lam[1] >= 0.4 else ("away" if pre_lam[1] - pre_lam[0] >= 0.4 else None)
        if fav:
            winning = diff > 0 if fav == "home" else diff < 0
            fs = share if fav == "home" else 1 - share
            if not winning and fs >= 0.55:
                nm = hn if fav == "home" else an
                pn = pnext if fav == "home" else 1 - pnext
                alert(f"fav-{gh}-{ga}", "mid", f"Favori {nm} kazanamıyor ama bastırıyor",
                      f"Skor {gh}-{ga}. Sonraki gol {nm}'dan %{pn * 100:.0f}, kalan sürede gol %{prest * 100:.0f}.")
    if 30 <= m <= 80 and short != "HT" and inten < 0.6 and prest < 0.55:
        alert(f"low-{gh + ga}", "low", "Düşük tempo → alt eğilimi",
              f"Baskı ortalamanın %{inten * 100:.0f}'i. Kalan sürede gol %{prest * 100:.0f} (toplam {gh + ga + 0.5} üst için).")
    for side, nm, d_, g_, xg_ in (("home", hn, dH, gh, H["xg"]), ("away", an, dA, ga, A["xg"])):
        if ref and d_.get("big", 0) >= 2 and short != "HT":
            alert(f"big-{nm}-{int(H.get('big', 0) + A.get('big', 0))}", "high", f"Net pozisyon serisi: {nm}",
                  f"{window} içinde {d_['big']:.0f} büyük pozisyon. Gol olasılığı (15 dk) %{p15 * 100:.0f}.")
        if real and m >= 30 and xg_ - g_ >= 1.0 and short != "HT":
            alert(f"xgap-{nm}-{g_}", "mid", f"{nm} xG'ye göre şanssız",
                  f"{xg_:.2f} xG üretti ama {g_} gol attı. Üretim sürerse gol gelme ihtimali yüksek; kalan sürede gol %{prest * 100:.0f}.")
    if gh + ga == 0 and 30 <= m <= 75 and H["xg"] + A["xg"] >= 1.2:
        alert("xg-nil", "mid", "Golsüz ama pozisyon çok", f"{'xG' if real else 'Tahmini xG'} {H['xg'] + A['xg']:.2f}, skor 0-0. Kalan sürede gol %{prest * 100:.0f}.")
    if m >= 78 and diff == 0 and inten >= 1.1 and short != "HT":
        alert(f"late-{gh}", "mid", "Son dakika golü potansiyeli", f"Beraberlik, tempo yüksek. Kalan {rem} dk'da gol %{prest * 100:.0f}.")
    # Kart uyarıları: kart olduktan sonra "kart arttı" demek bilgi değildir. Kart ÖNCESİ işaretlere bakılır.
    lc = s.get("last_card")
    fresh_card = lc is not None and m - lc < 4
    if ref and span >= 8 and short != "HT" and m >= 15 and m < 88:
        # 1) Bir takım sürekli faul yapıyor, kart çıkmıyor: hakemin toleransı sınırda
        for side, nm, d_ in (("home", hn, dH), ("away", an, dA)):
            f15 = d_["fouls"] * 15 / span
            if f15 >= 5 and d_["yc"] + d_["rc"] == 0 and not fresh_card:
                alert(f"tol-{side}-{int(m // 15)}", "mid", f"Hakemin sabrı tükeniyor: {nm}",
                      f"{window} {nm} {d_['fouls']:.0f} faul yaptı, kart görmedi. Faul seri devam ederse ilk kart {nm}'a yakın. "
                      f"Bakılacak pazar: {nm} kart / sıradaki kart. Maç sonu ~{exp_k:.1f} kart.")
    if short != "HT" and 15 <= m < 88:
        # 2) Oyuncu bazında faul birikimi → TAKIM kartı (canlıda oyuncu bahsi önerilmez)
        risky = {"home": [], "away": []}
        for pl, (side, mins) in (s.get("fouls_by") or {}).items():
            mins = [x for x in mins if x <= m]
            if pl in (s.get("booked") or set()) or not mins:
                continue
            if len(mins) >= 3 or sum(1 for x in mins if x >= m - 15) >= 2:
                risky[side].append(f"{pl} ({len(mins)} faul)")
        for side, nm in (("home", hn), ("away", an)):
            if risky[side]:
                alert(f"plf-{side}-{len(risky[side])}-{int(m // 20)}", "mid" if len(risky[side]) >= 2 else "low", f"Kart adayı oyuncular: {nm}",
                      f"Sarı görmeden faul biriktirenler: {', '.join(risky[side][:3])}. Hakem bir sonraki müdahalede kart çıkarabilir. "
                      f"Bakılacak pazar: {nm} kart görür / sıradaki kart {nm}.")
    if short != "HT" and 70 <= m < 88 and abs(diff) == 1:
        # 3) Geride olan yükleniyor, önde olan kontra/zaman geçirme faulü yapıyor
        tr_share = share if diff < 0 else 1 - share
        leader = hn if diff > 0 else an
        if tr_share >= 0.62:
            alert(f"late-cards-{gh}{ga}", "mid", f"Son dakika kart riski: {leader}",
                  f"Skor {gh}-{ga}. Geride olan takım risk alıyor, {leader} geriye yaslandı: kontra kesme ve zaman geçirme "
                  f"kartları bu dönemde artar. Kalan sürede ~{max(0.0, exp_k - cards):.1f} kart bekleniyor.")
    if cards >= 3 and m <= 60 and fouls10 >= 4.5 and ref and not fresh_card:
        # 4) Erken sertleşen maç
        alert(f"heated-{int(cards)}", "low", "Maç sertleşti",
              f"{m}. dakikada {cards:.0f} kart, faul temposu yüksek ({fouls10:.1f}/10 dk). Hakem kontrolü sıkılaştırır; maç sonu ~{exp_k:.1f} kart.")
    for bk in live_books or []:
        b = bk.get("live") or {}
        b["bm"] = bk.get("bm")
        if b.get("line") and abs(b["line"] - (gh + ga + 0.5)) < 0.01:
            for side, p, odd in (("Üst", prest, b.get("over")), ("Alt", 1 - prest, b.get("under"))):
                if odd and 0.06 <= p * odd - 1 <= 0.40:  # çok büyük fark genelde gecikmiş/eski orandır
                    alert(f"lo-{side}-{b['line']}-{odd}", "high", f"Canlı oranda değer: {side} {b['line']}",
                          f"{b['bm']} {odd:.2f}, olasılık %{p * 100:.0f} (adil {1 / p:.2f}) → değer %{(p * odd - 1) * 100:+.0f}. Oranı sitede doğrulayın.")
    return r



# ============================================================ takım istatistikleri
TSTAT = {"total": "şut", "on": "isabetli şut", "saves": "kaleci kurtarışı", "corners": "korner", "cards": "kart"}
_BOX = {"totalShots": "total", "shotsOnTarget": "on", "saves": "saves", "wonCorners": "corners", "yellowCards": "yc", "redCards": "rc",
        "foulsCommitted": "fouls", "possessionPct": "poss", "totalCrosses": "crosses", "totalLongBalls": "longb", "totalPasses": "passes",
        "interceptions": "inter", "totalTackles": "tack"}
STAT_NAME = {**TSTAT, "fouls": "faul"}
MAX_P = 1.02 / 1.40   # asgari oran 1.40'ın altına düşen (neredeyse kesin) seçimler önerilmez
MIN_P = 0.40


def box_stats(summary):
    """Bitmiş/canlı maç kutusu → {'home': {...}, 'away': {...}, ids}"""
    T, _ = teams(summary)
    out = {}
    for t in ((summary or {}).get("boxscore") or {}).get("teams") or []:
        side = t.get("homeAway") or ("home" if str((t.get("team") or {}).get("id")) == T.get("home", {}).get("id") else "away")
        d = {}
        for s in t.get("statistics") or []:
            k = _BOX.get(s.get("name"))
            if k:
                d[k] = _float(s.get("displayValue"), 0.0)
        if d:
            d["cards"] = d.get("yc", 0) + d.get("rc", 0)
            out[side] = d
    return out, T


def team_profile(past, tid):
    """Son maç özetlerinden takımın yaptığı/rakibine yaptırdığı ortalamalar."""
    f, a, goals, n = {}, {}, 0.0, 0
    for S in past:
        bx, T = box_stats(S)
        side = "home" if T.get("home", {}).get("id") == tid else ("away" if T.get("away", {}).get("id") == tid else None)
        if not side or side not in bx or ("away" if side == "home" else "home") not in bx:
            continue
        opp = "away" if side == "home" else "home"
        n += 1
        for k in TSTAT:
            f[k] = f.get(k, 0) + bx[side].get(k, 0)
            a[k] = a.get(k, 0) + bx[opp].get(k, 0)
        goals += _float(T[side].get("score"), 0)
    if n < 2:
        return None
    return {"n": n, "for": {k: v / n for k, v in f.items()}, "against": {k: v / n for k, v in a.items()}, "gf": goals / n}


MIN_LINE_TEAM = {"total": 7.5, "on": 2.5, "saves": 2.5, "corners": 3.5, "cards": 1.5, "fouls": 8.5}
MIN_LINE_MATCH = {"total": 18.5, "on": 5.5, "saves": 4.5, "corners": 7.5, "cards": 2.5, "fouls": 18.5}
PHI = {"total": 1.6, "on": 1.4, "saves": 1.3, "corners": 1.6, "cards": 1.4, "fouls": 1.5}


def nb_over(mean, line, phi):
    """Negatif binom: P(X > line), varyans = phi × ortalama."""
    mean = max(mean, 0.05)
    k = int(math.floor(line))
    if phi <= 1.01:
        return 1 - sum(math.exp(-mean) * mean**i / math.factorial(i) for i in range(k + 1))
    r = mean / (phi - 1)
    p = r / (r + mean)
    pm = p**r
    cdf = pm
    for i in range(1, k + 1):
        pm *= (i + r - 1) / i * (1 - p)
        cdf += pm
    return max(0.0, 1 - cdf)


def stat_markets(exp, hname, aname, phi=None):
    """Beklentilerden yalnız ÜST seçimleri; asgari oranı 1.40'ın altına düşen (çok kesin) ve piyango (<%40) çizgiler elenir."""
    phi = {**PHI, **(phi or {})}
    sel = []

    def lines(mean, ph_):
        sd = math.sqrt(ph_ * mean)
        return sorted({max(0.5, math.floor(mean - 1.5 * sd) + 0.5), max(0.5, math.floor(mean - sd) + 0.5), max(0.5, math.floor(mean) - 0.5),
                       math.floor(mean) + 0.5, math.floor(mean + sd) + 0.5})

    for side, nm in (("home", hname), ("away", aname)):
        for k in STAT_NAME:
            m = (exp.get(side) or {}).get(k)
            if m is None:
                continue
            for ln in lines(m, phi[k]):
                if ln < MIN_LINE_TEAM[k]:
                    continue
                po = nb_over(m, ln, phi[k])
                sel.append({"Bahis": f"{'Ev' if side == 'home' else 'Dep'} {nm} {STAT_NAME[k]} {ln:g} Üst", "p": po,
                            "kod": ("TS", side, k, "Ü", ln), "kat": k})
    for k in STAT_NAME:
        if (exp.get("home") or {}).get(k) is None or (exp.get("away") or {}).get(k) is None:
            continue
        m = exp["home"][k] + exp["away"][k]
        for ln in lines(m, phi[k]):
            if ln < MIN_LINE_MATCH[k]:
                continue
            po = nb_over(m, ln, phi[k] * 1.05)
            sel.append({"Bahis": f"Maç toplam {STAT_NAME[k]} {ln:g} Üst", "p": po, "kod": ("MS", k, "Ü", ln), "kat": k})
    return [x for x in sel if MIN_P <= x["p"] <= MAX_P]


TRIO = ((2.5, "gol"), (8.5, "korner"), (2.5, "kart"))
TRIO_RHO = {"gc": 0.05, "gk": 0.05, "ck": 0.03}   # varsayılan (lig verisi yoksa)


def trio_corr(scan, shrink=0.5):
    """Lig maçlarında toplam gol, korner ve kart arasındaki sıra korelasyonu (yarıya çekilir: takım etkisi marjinallerde zaten var)."""
    import numpy as np
    g, c, k = [], [], []
    for r in scan or []:
        bx = r.get("box") or {}
        if "home" in bx and "away" in bx and r.get("hg") is not None:
            g.append(r["hg"] + r["ag"])
            c.append(bx["home"].get("corners", 0) + bx["away"].get("corners", 0))
            k.append(bx["home"].get("cards", 0) + bx["away"].get("cards", 0))
    if len(g) < 60:
        return dict(TRIO_RHO)

    def sp(a, b):
        ra, rb = np.argsort(np.argsort(a)), np.argsort(np.argsort(b))
        return float(np.corrcoef(ra, rb)[0, 1]) * shrink
    return {"gc": sp(g, c), "gk": sp(g, k), "ck": sp(c, k)}


def trio(p_goal, exp, phi=None, rho=None, lines=(8.5, 2.5), n=40000):
    """3+ gol · 9+ korner · 3+ kart: tek tek, ikili ve üçlü birlikte gelme olasılığı (Gauss kopula, lig korelasyonu)."""
    import numpy as np
    from statistics import NormalDist
    phi = {**PHI, **(phi or {})}
    rho = rho or TRIO_RHO
    if not exp or p_goal is None:
        return None
    mc = exp["home"].get("corners", 0) + exp["away"].get("corners", 0)
    mk = exp["home"].get("cards", 0) + exp["away"].get("cards", 0)
    p = [p_goal, nb_over(mc, lines[0], phi["corners"] * 1.05), nb_over(mk, lines[1], phi["cards"] * 1.05)]
    C = np.array([[1, rho["gc"], rho["gk"]], [rho["gc"], 1, rho["ck"]], [rho["gk"], rho["ck"], 1]])
    try:
        L = np.linalg.cholesky(C)
    except np.linalg.LinAlgError:
        L = np.eye(3)
    z = np.random.default_rng(7).standard_normal((n, 3)) @ L.T
    th = [NormalDist().inv_cdf(1 - min(max(q, 1e-4), 1 - 1e-4)) for q in p]
    hit = z > np.array(th)
    out = {"p": p, "mc": mc, "mk": mk, "gc": float((hit[:, 0] & hit[:, 1]).mean()), "gk": float((hit[:, 0] & hit[:, 2]).mean()),
           "ck": float((hit[:, 1] & hit[:, 2]).mean()), "all": float(hit.all(axis=1).mean()), "rho": rho}
    out["indep"] = p[0] * p[1] * p[2]
    return out


def team_stat_markets(lam, ph, pa, hname, aname, card_k=1.0):
    """→ (beklentiler, seçimler). Seçim: {'Bahis','p','kod'}."""
    if not ph or not pa:
        return None, []
    exp = {"home": {}, "away": {}}
    for k in ("total", "on", "corners", "cards"):
        eh = 0.5 * (ph["for"][k] + pa["against"][k])
        ea = 0.5 * (pa["for"][k] + ph["against"][k])
        if k != "cards":
            kh = max(0.85, min(1.15, (lam[0] / max(0.4, ph["gf"])) ** 0.4)) * 1.04
            ka = max(0.85, min(1.15, (lam[1] / max(0.4, pa["gf"])) ** 0.4)) * 0.96
            eh, ea = eh * kh, ea * ka
        if k == "cards":
            eh, ea = eh * card_k, ea * card_k
        exp["home"][k], exp["away"][k] = eh, ea
    exp["home"]["saves"] = max(0.3, exp["away"]["on"] - 0.9 * lam[1])
    exp["away"]["saves"] = max(0.3, exp["home"]["on"] - 0.9 * lam[0])
    return exp, stat_markets(exp, hname, aname)



# ============================================================ futbol oyuncu bahisleri (şut · isabetli şut · gol)
# 90 dk başına mevki ön bilgisi (az veride oyuncuyu buna çeker): şut, isabetli şut, gol
POS_PRIOR = {"fwd": (2.3, 0.90, 0.36), "mid": (1.15, 0.40, 0.11), "def": (0.55, 0.17, 0.04)}
PRIOR_K = 4.0          # ön bilgi ağırlığı (90 dk'lık maç eşdeğeri)
FP_PHI = {"shots": 1.30, "sot": 1.12}
FP_NAME = {"shots": "şut", "sot": "isabetli şut", "goal": "gol atar"}
FP_LINES = {"shots": (0.5, 1.5, 2.5, 3.5, 4.5), "sot": (0.5, 1.5, 2.5)}


def _mix_over(mean_full, mins_mix, line, phi):
    """Dakika karışımı üzerinden P(X > line): mins_mix = [(olasılık, dakika), ...]"""
    return sum(w * nb_over(mean_full * m / 90.0, line, phi) for w, m in mins_mix if w > 0)


def player_shot_props(lu_side, past, tid, roster, team_lam, kS=1.0, kG=1.0, absent=(), team_name=""):
    """Bir takımın oyuncuları için şut / isabetli şut / gol 'üst' olasılıkları.
    Veri: son maç kutuları (ilk 11/oyuna giriş/çıkış ile dakika tahmini) + ESPN sezon toplamları; mevki ön bilgisine çekilir.
    kS: bu maçta takımın beklenen şutu / takımın ortalama şutu; kG: beklenen gol / ortalama gol (rakip ve senaryo etkisi).
    → [{'pid','Oyuncu','Takım','Mevki','Dk','Şut','İsabetli','Gol','rows':[{'stat','line','p','Bahis'}], 'n','ilk11'}]"""
    roster = roster or {}
    by_id = {v.get("id"): (k, v) for k, v in roster.items()}
    rec = {}
    games = 0
    for S in past or []:
        found = False
        for r in (S or {}).get("rosters") or []:
            if str((r.get("team") or {}).get("id")) != str(tid):
                continue
            found = True
            for p in r.get("roster") or []:
                a = p.get("athlete") or {}
                pid = str(a.get("id"))
                stt = {x.get("name"): x.get("value") or 0 for x in p.get("stats") or []}
                if p.get("starter"):
                    mins = 68 if p.get("subbedOut") else 90
                elif p.get("subbedIn"):
                    mins = 22
                else:
                    mins = 0
                d = rec.setdefault(pid, {"name": a.get("displayName"), "pos": (p.get("position") or {}).get("abbreviation"),
                                         "mins": 0, "sh": 0.0, "so": 0.0, "g": 0.0, "starts": 0, "full": 0, "apps": 0})
                if mins:
                    d["apps"] += 1
                    d["mins"] += mins
                    d["sh"] += stt.get("totalShots", 0)
                    d["so"] += stt.get("shotsOnTarget", 0)
                    d["g"] += stt.get("totalGoals", 0)
                if p.get("starter"):
                    d["starts"] += 1
                    d["full"] += 0 if p.get("subbedOut") else 1
        games += 1 if found else 0
    if games < 2 and not roster:
        return []
    known = bool(lu_side and len(lu_side.get("ids") or []) >= 11)
    absent = {str(x).lower() for x in absent or ()}
    out = []
    pids = set(rec)
    if known:
        pids = set(lu_side.get("ids") or [])
    for pid in pids:
        d = rec.get(pid) or {}
        nm_r, rv = by_id.get(pid, (None, {}))
        name = d.get("name") or nm_r
        if not name or name.lower() in absent or (rv.get("inj") and not known):
            continue
        cat = _poscat(d.get("pos") or rv.get("pos"))
        if cat == "gk":
            continue
        # sezon toplamları (dakika: ilk 11 ≈ 80, yedek ≈ 22)
        apps, subs = float(rv.get("apps") or 0), float(rv.get("subs") or 0)
        s_min = max(0.0, apps - subs) * 80 + subs * 22
        s_sh, s_so, s_g = rv.get("shots"), rv.get("sot"), float(rv.get("goals") or 0)
        M, SH, SO, G = d.get("mins", 0), d.get("sh", 0), d.get("so", 0), d.get("g", 0)
        if s_sh is not None and s_min > 0:  # son maçlar sezona dahil; yakın dönemi bir kez daha sayarak ağırlık ver
            M, SH, SO, G = M + s_min, SH + float(s_sh), SO + float(s_so or 0), G + s_g
        if M < 270:
            continue  # çok az süre: tahmin güvenilmez
        pr = POS_PRIOR[cat]
        n90 = M / 90.0
        sh90 = (SH + pr[0] * PRIOR_K) / (n90 + PRIOR_K)
        so90 = (SO + pr[1] * PRIOR_K) / (n90 + PRIOR_K)
        so90 = min(so90, sh90 * 0.6)
        g_obs = (G + pr[2] * PRIOR_K * 2) / (n90 + PRIOR_K * 2)
        g90 = 0.5 * g_obs + 0.5 * so90 * 0.31
        # bu maçtaki süre
        st_n = d.get("starts", 0)
        if known:
            full_r = (d.get("full", 0) + 1) / (st_n + 2) if st_n else 0.6
            mix = [(1.0, 90 * full_r + 70 * (1 - full_r))]
        else:
            if games and st_n < max(2, int(0.75 * games + 0.5)):
                continue  # düzenli ilk 11 değil: ilk 11 açıklanmadan önerilmez
            p_st = (st_n + 1.5) / (games + 2) if games else 0.7
            full_r = (d.get("full", 0) + 1) / (st_n + 2)
            mix = [(p_st, 90 * full_r + 70 * (1 - full_r)), (1 - p_st, 20)]
        e_min = sum(w * m for w, m in mix)
        mean = {"shots": sh90 * kS, "sot": so90 * kS, "goal": g90 * kG}
        rows = []
        for k in ("shots", "sot"):
            for ln in FP_LINES[k]:
                p = _mix_over(mean[k], mix, ln, FP_PHI[k])
                rows.append({"stat": k, "line": ln, "p": p, "Bahis": f"{name} {FP_NAME[k]} {ln:g} Üst"})
        pg = sum(w * (1 - math.exp(-mean["goal"] * m / 90.0)) for w, m in mix)
        rows.append({"stat": "goal", "line": 0.5, "p": pg, "Bahis": f"{name} gol atar"})
        out.append({"pid": pid, "Oyuncu": name, "Takım": team_name, "Mevki": {"fwd": "Forvet", "mid": "Orta saha", "def": "Defans"}[cat],
                    "Dk": e_min, "Şut": mean["shots"] * e_min / 90, "İsabetli": mean["sot"] * e_min / 90, "Gol": pg,
                    "rows": rows, "n": round(M / 90), "ilk11": known, "son": games})
    out.sort(key=lambda x: -x["Şut"])
    return out


def fprop_picks(players, side, lo=0.52, hi=MAX_P):
    """Önerilebilir 'üst' seçimleri: ne neredeyse kesin (düşük oran) ne de piyango. Oyuncu başına en iyi bir seçim."""
    out = []
    for pl in players or []:
        best = None
        for r in pl["rows"]:
            if not (lo <= r["p"] <= hi):
                continue
            # aynı olasılık bandında daha yüksek çizgi = daha iyi oran beklentisi; gol pazarı ancak forvette
            if r["stat"] == "goal" and (pl["Mevki"] != "Forvet" or r["p"] < 0.45):
                continue
            score = r["p"] * (1 + 0.15 * (r["stat"] == "sot")) * (1 + 0.04 * r["line"])
            if not best or score > best[0]:
                best = (score, r)
        if best:
            r = best[1]
            stars = 1 + (pl["n"] >= 10) + bool(pl["ilk11"])
            out.append({"Bahis": r["Bahis"], "p": r["p"], "kod": ("FP", pl["pid"], r["stat"], "Ü", r["line"]), "kat": "oyuncu",
                        "Oyuncu": pl["Oyuncu"], "side": side, "Yıldız": stars, "ilk11": pl["ilk11"]})
    return sorted(out, key=lambda x: (-x["Yıldız"], -x["p"]))


def player_box(summary):
    """Bitmiş maç: {pid: {'shots','sot','goal','played'}}"""
    out = {}
    for r in (summary or {}).get("rosters") or []:
        for p in r.get("roster") or []:
            stt = {x.get("name"): x.get("value") or 0 for x in p.get("stats") or []}
            out[str((p.get("athlete") or {}).get("id"))] = {"shots": stt.get("totalShots", 0), "sot": stt.get("shotsOnTarget", 0),
                                                           "goal": stt.get("totalGoals", 0),
                                                           "played": bool(p.get("starter") or p.get("subbedIn"))}
    return out


# ============================================================ analist yorumu
def commentary(a, steam=None):
    """Kural tabanlı, profesyonel analist dilinde kısa yorum: senaryo, güç dengesi, eksikler, piyasa, değer ve riskler."""
    import coupons
    H, A = a["home"]["name"], a["away"]["name"]
    p, lam = a["probs"], a["lam"]
    sc = coupons.scenario(lam, p)
    out = [f"**Senaryo:** {sc['text']}. En olası skorlar: " + ", ".join(f"{i}-{j}" for (i, j), _ in a["scores"][:3]) + "."]
    xg = a.get("xg")
    if xg and xg[0] and xg[1]:
        xh, xa = xg
        out.append(f"**Güç dengesi:** {H} evinde maç başı {(xh['xg_home'] or xh['xg']):.2f} xG üretip {(xh['xga_home'] or xh['xga']):.2f} veriyor; "
                   f"{A} deplasmanda {(xa['xg_away'] or xa['xg']):.2f} üretip {(xa['xga_away'] or xa['xga']):.2f} veriyor. "
                   + ("Ev sahibinin son 6 maçtaki xG'si sezon ortalamasının üstünde (form yükselişte). " if xh["l_xg"] > xh["xg"] * 1.1 else "")
                   + ("Deplasmanın son 6 maçtaki xG'si düşüşte. " if xa["l_xg"] < xa["xg"] * 0.9 else ""))
    ab = a.get("absn")
    if ab:
        keys = []
        for nm, lst in ((H, ab[0]), (A, ab[1])):
            miss = sorted([x for x in lst if not x.get("uyari") and x.get("share", 0) > 0.04], key=lambda x: -x["share"])[:2]
            if miss:
                keys.append(f"{nm}: " + ", ".join(f"{x['Oyuncu']} ({x['G+A']} G+A, {x['Durum'].lower()})" for x in miss))
        if keys:
            out.append("**Kritik eksikler:** " + "; ".join(keys) + ". Bu oyuncuların gol katkısı tahmine düşüş olarak yansıtıldı.")
    if steam:
        x = steam[0]
        nm = {"1": H, "2": A, "X": "beraberlik"}.get(x["Pazar"], x["Pazar"])
        out.append(f"**Piyasa:** {nm} tarafına para giriyor ({x['Önce']:.2f} → {x['Şimdi']:.2f}, {x['Süre']}). Keskin para genelde "
                   "bilgiye dayanır; bu yöne ters bahis yapacaksanız gerekçeniz güçlü olmalı.")
    notes = []
    if a.get("derby"):
        notes.append("derbi: form ve sıralama daha az belirleyici, kart sayısı yükselir")
    for f in a["factors"]:
        if f["Faktör"] in ("Fikstür yoğunluğu", "Rotasyon riski", "Sezon başı belirsizliği", "Eleme turu", "Hava durumu") and f["yon"] < 0:
            notes.append(f"{f['Faktör'].lower()} ({f['Taraf']})")
    r = a.get("ref")
    if r and r.get("n") and abs(r["k"] - 1) >= 0.08:
        notes.append(f"hakem {r['name']} kartta {'sert' if r['k'] > 1 else 'yumuşak'} (ort. {r['cards']:.1f})")
    if notes:
        out.append("**Dikkat:** " + "; ".join(notes) + ".")
    val = [x for x in a["recs"] if x["Değer"] >= coupons.MIN_EDGE and x["Olasılık"] >= 0.3]
    if val:
        b = val[0]
        fit = coupons.scenario_fit({"Spor": "⚽", "mid": a.get("eid"), "kod": b.get("kod"), "lam": lam}, sc)
        out.append(f"**Değer:** {b['Bahis']} @ {b['En iyi oran']:.2f} ({b['Site']}): olasılık %{b['Olasılık'] * 100:.0f}, "
                   f"beklenen değer %{b['Değer'] * 100:+.0f}" + (" — senaryoyla uyumlu." if fit == "✓" else
                                                               " — dikkat: senaryonun ters yönü; değer fiyattan geliyor, risk daha yüksek."))
    else:
        out.append("**Değer:** Oranlar modelle uyumlu; belirgin bir fiyat hatası yok. Profesyonel yaklaşım bu maçı pas geçmektir.")
    lvl = "yüksek" if a["confidence"] >= 0.7 else ("orta" if a["confidence"] >= 0.5 else "düşük")
    out.append(f"**Güven:** {lvl} (%{a['confidence'] * 100:.0f}). " + ("Veri sağlam." if lvl == "yüksek" else
               "Tahminler daha belirsiz; tutarı düşük tutun." if lvl == "orta" else "Veri zayıf; bu maçta bahisten kaçının."))
    return sc, out
