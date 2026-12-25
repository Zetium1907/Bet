"""EuroLeague: fikstür, takım gücü modeli, oyuncu tahminleri ve rakip zaafları.

Veri: EuroLeague'in herkese açık resmi API'si (api-live.euroleague.net, anahtarsız).
  • /v2/competitions/E/seasons/E2026/games            → fikstür, skorlar, armalar
  • /v2/competitions/E/seasons/E2026/games/{kod}/stats → maçın oyuncu istatistikleri
Oran: The Odds API anahtarı varsa (basketball_euroleague) gerçek oranlar; yoksa adil oran ve asgari oran verilir.
"""
from __future__ import annotations

__version__ = "v33"

import math
from datetime import datetime, timedelta, timezone

import espn
from espn import TZ, DataError, get, pmap

API = "https://api-live.euroleague.net/v2/competitions/E"
SD_MARGIN = 12.0   # EuroLeague'de maç farkının tipik sapması
SD_TOTAL = 14.5
HFA0 = 3.0         # ev avantajı başlangıç tahmini (sayı)
STATS = ("PTS", "REB", "AST", "3PM", "PRA")
SNAME = {"PTS": "Sayı", "REB": "Ribaund", "AST": "Asist", "3PM": "Üçlük", "PRA": "Sayı+Rib+Asist"}


def season_code(now=None):
    t = now or datetime.now(TZ)
    return f"E{t.year if t.month >= 7 else t.year - 1}"


def _dt(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(TZ)


def Phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


# ---------------------------------------------------------------- veri
def games(season=None):
    """Sezonun tüm maçları (10 dk önbellek)."""
    sc = season or season_code()
    try:
        d = get(f"{API}/seasons/{sc}/games", {"limit": 500, "offset": 0}, ttl=600) or {}
    except DataError:
        return []
    out = []
    for g in d.get("data") or []:
        L, R = g.get("local") or {}, g.get("road") or {}
        when = _dt(g.get("utcDate")) or _dt(g.get("date"))
        if not when:
            continue

        def side(x):
            c = x.get("club") or {}
            return {"code": c.get("code"), "name": c.get("name") or c.get("editorialName") or c.get("code"),
                    "short": c.get("abbreviatedName") or c.get("tvCode") or c.get("code"),
                    "crest": (c.get("images") or {}).get("crest"), "score": x.get("score")}
        out.append({"gc": g.get("gameCode"), "date": when, "played": bool(g.get("played")), "status": g.get("gameStatus") or "",
                    "round": g.get("round"), "home": side(L), "away": side(R), "season": sc})
    return sorted(out, key=lambda x: x["date"])


def game_stats(gc, season=None, played=True):
    sc = season or season_code()
    try:
        return get(f"{API}/seasons/{sc}/games/{gc}/stats", ttl=30 * 86400 if played else 60) or {}
    except DataError:
        return {}


def lines(st):
    """Maç istatistiği → [(kulüp, isim, kod, pozisyon, dk, PTS, REB, AST, 3PM, ilk5)]"""
    out = []
    for side in ("local", "road"):
        for p in ((st or {}).get(side) or {}).get("players") or []:
            pl, s = p.get("player") or {}, p.get("stats") or {}
            sec = s.get("timePlayed") or 0
            try:
                mn = float(sec) / 60 if float(sec) > 100 else float(sec)
            except (TypeError, ValueError):
                mn = 0.0
            if mn <= 0:
                continue
            per = pl.get("person") or {}
            club = (pl.get("club") or {}).get("code")
            pos = (pl.get("positionName") or str(pl.get("position") or "")).upper()
            pos = "C" if pos.startswith("C") or pos == "3" else "F" if pos.startswith("F") or pos == "2" else "G"
            out.append((club, per.get("name") or per.get("abbreviatedName") or "?", per.get("code"), pos, mn,
                        float(s.get("points") or 0), float(s.get("totalRebounds") or 0), float(s.get("assistances") or 0),
                        float(s.get("fieldGoalsMade3") or 0), bool(s.get("startFive"))))
    return out


def played_stats(gs, limit=None):
    """Oynanmış maçların istatistikleri (paralel; bitmiş maçlar 30 gün önbellekte)."""
    done = [g for g in gs if g["played"]]
    if limit:
        done = done[-limit:]
    res = pmap(lambda g: (g, game_stats(g["gc"], g["season"])), done, workers=8)
    return [(g, s) for g, s in res if s]


# ---------------------------------------------------------------- takım modeli
def fit(gs, upto=None, half_life=75.0, prior=4.0):
    """Zaman ağırlıklı takım gücü: ev sayısı = μ + ev avantajı + hücum(ev) − savunma(dep). Az maçta 0'a çekilir."""
    upto = upto or datetime.now(TZ)
    done = [g for g in gs if g["played"] and g["date"] < upto and g["home"]["score"] is not None]
    if len(done) < 20:
        return None
    teams = sorted({g["home"]["code"] for g in done} | {g["away"]["code"] for g in done})
    off = {t: 0.0 for t in teams}
    de = {t: 0.0 for t in teams}
    w = [0.5 ** (max(0, (upto - g["date"]).days) / half_life) for g in done]
    sw = sum(w)
    mu = sum(wi * (g["home"]["score"] + g["away"]["score"]) / 2 for wi, g in zip(w, done)) / sw
    hfa = HFA0
    for _ in range(30):
        num_o = {t: 0.0 for t in teams}
        num_d = {t: 0.0 for t in teams}
        den = {t: prior for t in teams}
        for wi, g in zip(w, done):
            h, a = g["home"]["code"], g["away"]["code"]
            hs, as_ = g["home"]["score"], g["away"]["score"]
            num_o[h] += wi * (hs - mu - hfa / 2 + de[a])
            num_o[a] += wi * (as_ - mu + hfa / 2 + de[h])
            den[h] += wi
            den[a] += wi
        off = {t: num_o[t] / den[t] for t in teams}
        for wi, g in zip(w, done):
            h, a = g["home"]["code"], g["away"]["code"]
            hs, as_ = g["home"]["score"], g["away"]["score"]
            num_d[a] += wi * (mu + hfa / 2 + off[h] - hs)
            num_d[h] += wi * (mu - hfa / 2 + off[a] - as_)
        de = {t: num_d[t] / den[t] for t in teams}
        mo = sum(off.values()) / len(off)
        md = sum(de.values()) / len(de)
        off = {t: v - mo for t, v in off.items()}
        de = {t: v - md for t, v in de.items()}
        hfa = sum(wi * ((g["home"]["score"] - g["away"]["score"]) - (off[g["home"]["code"]] - de[g["away"]["code"]])
                        + (off[g["away"]["code"]] - de[g["home"]["code"]])) for wi, g in zip(w, done)) / sw
        hfa = max(0.0, min(7.0, hfa))
    res_m, res_t = [], []
    for g in done:
        eh = mu + hfa / 2 + off[g["home"]["code"]] - de[g["away"]["code"]]
        ea = mu - hfa / 2 + off[g["away"]["code"]] - de[g["home"]["code"]]
        res_m.append((g["home"]["score"] - g["away"]["score"]) - (eh - ea))
        res_t.append((g["home"]["score"] + g["away"]["score"]) - (eh + ea))
    sdm = max(10.0, math.sqrt(sum(x * x for x in res_m) / len(res_m)))
    sdt = max(12.0, math.sqrt(sum(x * x for x in res_t) / len(res_t)))
    return {"off": off, "de": de, "mu": mu, "hfa": hfa, "sdm": sdm, "sdt": sdt, "n": len(done)}


def team_form(gs, code, upto, n=5):
    done = [g for g in gs if g["played"] and g["date"] < upto and code in (g["home"]["code"], g["away"]["code"])]
    last = done[-n:]
    rec = []
    for g in last:
        me, op = (g["home"], g["away"]) if g["home"]["code"] == code else (g["away"], g["home"])
        rec.append((me["score"] or 0) - (op["score"] or 0))
    rest = (upto - done[-1]["date"]).total_seconds() / 86400 if done else None
    return rec, rest


# ---------------------------------------------------------------- maç analizi
def analyze(g, gs, books=None, market_w=0.8):
    """→ beklenen skor, olasılıklar, adil çizgiler, öneriler, faktörler."""
    m = fit(gs, g["date"])
    H, A = g["home"], g["away"]
    factors = []

    def add(f, side, txt, yon=0):
        factors.append({"Faktör": f, "Taraf": side, "Etki": txt, "yon": yon})
    if not m:
        return None
    eh = m["mu"] + m["hfa"] / 2 + m["off"].get(H["code"], 0) - m["de"].get(A["code"], 0)
    ea = m["mu"] - m["hfa"] / 2 + m["off"].get(A["code"], 0) - m["de"].get(H["code"], 0)
    add("Takım gücü", "Maç", f"{H['short']} hücum {m['off'].get(H['code'], 0):+.1f} / savunma {m['de'].get(H['code'], 0):+.1f} · "
        f"{A['short']} hücum {m['off'].get(A['code'], 0):+.1f} / savunma {m['de'].get(A['code'], 0):+.1f} (sezon, {m['n']} maç)")
    add("Ev avantajı", "Ev", f"+{m['hfa']:.1f} sayı (bu sezonun verisinden)", 1)
    # form ve dinlenme
    for side, T in (("Ev", H), ("Dep", A)):
        rec, rest = team_form(gs, T["code"], g["date"])
        if rec:
            add("Form (son 5)", side, f"{T['short']}: " + " ".join(f"{x:+d}" for x in rec) + f" (ort. {sum(rec) / len(rec):+.1f})",
                1 if sum(rec) > 15 else -1 if sum(rec) < -15 else 0)
        if rest is not None and rest < 2.2:
            k = 0.985
            if side == "Ev":
                eh *= k
                ea /= k
            else:
                ea *= k
                eh /= k
            add("Yorgunluk", side, f"{T['short']} son maçından {rest:.1f} gün sonra oynuyor (çift maç haftası) → −1.5%", -1)
    margin, total = eh - ea, eh + ea
    sdm, sdt = m["sdm"], m["sdt"]
    # piyasa (varsa): marjsız olasılık ve çizgilerle harmanla
    mk = {}
    best = {}
    for b in books or []:
        for k, v in (b.get("mk") or {}).items():
            if v and v > 1 and v > best.get(k, (0, ""))[0]:
                best[k] = (v, b["bm"])
        if b.get("spread") is not None:
            mk.setdefault("spread", []).append(-b["spread"])
        if b.get("line") is not None:
            mk.setdefault("total", []).append(b["line"])
    if "1" in best and "2" in best:
        p1 = (1 / best["1"][0]) / (1 / best["1"][0] + 1 / best["2"][0])
        mm = sdm * math.sqrt(2) * _erfinv(2 * p1 - 1)
        margin = market_w * mm + (1 - market_w) * margin
        add("Piyasa", "Maç", f"Oranların ima ettiği fark {mm:+.1f}, ağırlık %{market_w * 100:.0f}")
    if mk.get("total"):
        tl = sum(mk["total"]) / len(mk["total"])
        total = market_w * tl + (1 - market_w) * total
    eh, ea = (total + margin) / 2, (total - margin) / 2
    p_home = Phi(margin / sdm)
    probs = {"1": p_home, "2": 1 - p_home}
    fair_sp = round(margin * 2) / 2
    fair_tot = round(total * 2) / 2
    recs = []

    def rec(name, p, kod, odd=None, site=None):
        r = {"Bahis": name, "Olasılık": p, "Adil oran": 1 / p if p > 0 else None, "kod": kod, "Oran": odd, "Site": site,
             "Değer": (p * odd - 1) if odd else None}
        recs.append(r)
    rec(f"MS 1 · {H['short']} kazanır", probs["1"], ("ML", "home"), *(best.get("1") or (None, None)))
    rec(f"MS 2 · {A['short']} kazanır", probs["2"], ("ML", "away"), *(best.get("2") or (None, None)))
    for d in (-6, -3, 0, 3, 6):  # çevre çizgiler: sitenizdeki çizgiyi bulup asgari orana bakın
        ln = math.floor(margin + d) + 0.5  # ev sahibinin bu farktan fazla kazanması
        ph = Phi((margin - ln) / sdm)
        rec(f"Hnd {H['short']} {-ln:+.1f}", ph, ("HND", "home", -ln))
    for d in (-8, -4, 0, 4, 8):
        ln = math.floor(fair_tot + d) + 0.5
        po = 1 - Phi((ln - total) / sdt)
        o_u = best.get(f"Ü{ln:g}")
        o_a = best.get(f"A{ln:g}")
        rec(f"Toplam {ln:g} Üst", po, ("TOT", "over", ln), *(o_u or (None, None)))
        rec(f"Toplam {ln:g} Alt", 1 - po, ("TOT", "under", ln), *(o_a or (None, None)))
    return {"g": g, "exp": (eh, ea), "margin": margin, "total": total, "p_home": p_home, "fair_sp": fair_sp, "fair_tot": fair_tot,
            "sdm": sdm, "sdt": sdt, "recs": recs, "factors": factors, "model": m, "real": bool(best)}


def _erfinv(y):
    y = max(-0.999999, min(0.999999, y))
    a = 0.147
    ln = math.log(1 - y * y)
    t = 2 / (math.pi * a) + ln / 2
    return math.copysign(math.sqrt(math.sqrt(t * t - ln / a) - t), y)


# ---------------------------------------------------------------- oyuncular ve rakip zaafları
def player_table(pairs, code):
    """Takımın oyuncu kayıtları → {oyuncu_kodu: {name,pos,rows:[(tarih,dk,PTS,REB,AST,3PM)]}}"""
    out = {}
    for g, st in pairs:
        if code not in (g["home"]["code"], g["away"]["code"]):
            continue
        for (club, name, pid, pos, mn, pts, reb, ast, tpm, s5) in lines(st):
            if club != code:
                continue
            d = out.setdefault(pid or name, {"name": name, "pos": pos, "rows": []})
            d["rows"].append((g["date"], mn, pts, reb, ast, tpm))
    for d in out.values():
        d["rows"].sort(key=lambda r: r[0])
    return out


def defense(pairs, code, base):
    """Takımın pozisyona göre yedirdikleri / lig ortalaması (az veride 1'e çekilir, ±%12)."""
    m, s = {}, {}
    n = 0
    for g, st in pairs:
        if code not in (g["home"]["code"], g["away"]["code"]):
            continue
        n += 1
        for (club, name, pid, pos, mn, pts, reb, ast, tpm, s5) in lines(st):
            if club == code:
                continue
            m[pos] = m.get(pos, 0) + mn
            for k, v in zip(("PTS", "REB", "AST", "3PM"), (pts, reb, ast, tpm)):
                s[(pos, k)] = s.get((pos, k), 0) + v
    if n < 4:
        return None
    out = {"n": n}
    for p in ("G", "F", "C"):
        out[p] = {}
        for k in ("PTS", "REB", "AST", "3PM"):
            br = base["s"].get((p, k), 0) / max(base["m"].get(p, 1), 1)
            raw = (s.get((p, k), 0) / max(m.get(p, 1), 1)) / br if br > 0 else 1.0
            K = 600 if k in ("PTS", "REB") else 900
            out[p][k] = max(0.88, min(1.12, 1 + (raw - 1) * m.get(p, 0) / (m.get(p, 0) + K)))
    return out


def baseline(pairs):
    m, s = {}, {}
    for g, st in pairs:
        for (club, name, pid, pos, mn, pts, reb, ast, tpm, s5) in lines(st):
            m[pos] = m.get(pos, 0) + mn
            for k, v in zip(("PTS", "REB", "AST", "3PM"), (pts, reb, ast, tpm)):
                s[(pos, k)] = s.get((pos, k), 0) + v
    return {"m": m, "s": s}


def projections(players, team_exp, team_avg, opp_def, upto):
    """Rotasyon oyuncuları için tahmin: sezon %55 + son 10 maç %30 + son 5 maç %15, tempo ve rakip zaafıyla."""
    out = []
    pace = team_exp / team_avg if team_avg else 1.0
    for pid, d in players.items():
        rows = [r for r in d["rows"] if r[0] < upto]
        if len(rows) < 3:
            continue
        mins = [r[1] for r in rows]
        mn5 = sum(mins[-5:]) / len(mins[-5:])
        if mn5 < 12:
            continue
        idx = {"PTS": 2, "REB": 3, "AST": 4, "3PM": 5}
        st = {}
        for k, i in idx.items():
            vals = [r[i] for r in rows]
            s = sum(vals) / len(vals)
            l10 = sum(vals[-10:]) / len(vals[-10:])
            l5 = sum(vals[-5:]) / len(vals[-5:])
            mu = (0.55 * s + 0.30 * l10 + 0.15 * l5) * (mn5 / (sum(mins) / len(mins))) ** 0.5
            f = (opp_def or {}).get(d["pos"], {}).get(k, 1.0) if opp_def else 1.0
            mu *= (pace if k == "PTS" else 1.0) * f
            sd = math.sqrt(sum((v - s) ** 2 for v in vals) / max(1, len(vals) - 1)) if len(vals) > 1 else max(1.0, s ** 0.5)
            sd = math.sqrt(max(sd, math.sqrt(max(mu, .5)) * .9) ** 2 + ((mu / max(mn5, 8)) * 4.0) ** 2)
            st[k] = {"mu": mu, "sd": sd, "season": s, "L5": l5, "opp": f, "last": vals[-10:][::-1]}
        pra = {kk: st["PTS"][kk] + st["REB"][kk] + st["AST"][kk] for kk in ("mu", "season", "L5")}
        pra["sd"] = math.sqrt(st["PTS"]["sd"] ** 2 + st["REB"]["sd"] ** 2 + st["AST"]["sd"] ** 2)
        pra["opp"] = 1.0
        pra["last"] = [a + b + c for a, b, c in zip(st["PTS"]["last"], st["REB"]["last"], st["AST"]["last"])]
        st["PRA"] = pra
        out.append({"id": pid, "name": d["name"], "pos": d["pos"], "min": mn5, "gp": len(rows), "st": st})
    return sorted(out, key=lambda p: -p["st"]["PTS"]["mu"])


def prop_check(pl, k, line, o_over=None, o_under=None):
    """Sitenin çizgisine göre üst/alt olasılığı ve değer."""
    s = pl["st"][k]
    p_over = 1 - Phi((line - s["mu"]) / s["sd"])
    return {"p_over": p_over, "p_under": 1 - p_over,
            "v_over": p_over * o_over - 1 if o_over else None, "v_under": (1 - p_over) * o_under - 1 if o_under else None}
