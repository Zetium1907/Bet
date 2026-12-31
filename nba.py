"""NBA: maç tahmini (galibiyet, handikap, toplam sayı), oyuncu sayı/ribaund/asist çizgileri ve canlı uyarılar."""
from __future__ import annotations

__version__ = "v39"

import math
import statistics as stx
from datetime import datetime, timedelta

import re
from datetime import datetime
from espn import local_dt, norm, TZ

SIG_MARGIN, SIG_TOTAL = 12.5, 18.0
LEAGUE_PPG = 114.0
STATS = ("PTS", "REB", "AST", "PRA", "3PM")
OUT = ("out", "suspension", "suspended")
DOUBT = ("doubtful", "questionable", "day-to-day", "game time decision")


def Phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


# ================================================================ maç bilgisi
def game_teams(summary, ev=None):
    comp = ((summary or {}).get("header") or {}).get("competitions", [{}])[0] if summary else ev["competitions"][0]
    out = {}
    for c in comp.get("competitors") or []:
        t = c.get("team") or {}
        sc = c.get("score")
        if isinstance(sc, dict):
            sc = sc.get("displayValue")
        rec = c.get("record") or c.get("records") or []
        rec = rec[0].get("summary") if rec and isinstance(rec, list) and isinstance(rec[0], dict) else None
        logo = t.get("logo") or ((t.get("logos") or [{}])[0].get("href"))
        out[c.get("homeAway")] = {"id": str(t.get("id")), "name": t.get("displayName"), "abbr": t.get("abbreviation"),
                                  "score": sc, "record": rec, "logo": logo}
    return out, comp


def injuries(summary):
    """{team_id: {athlete_id: (durum, açıklama)}}"""
    out = {}
    for t in (summary or {}).get("injuries") or []:
        tid = str((t.get("team") or {}).get("id"))
        for i in t.get("injuries") or []:
            a = i.get("athlete") or {}
            det = i.get("details") or {}
            desc = " ".join(x for x in (det.get("type"), det.get("detail"), det.get("side")) if x) or (i.get("shortComment") or "")
            out.setdefault(tid, {})[str(a.get("id"))] = (i.get("status") or (i.get("type") or {}).get("description") or "?", desc, a.get("displayName"))
    return out


# ================================================================ son haberler
def _aid(a):
    if a.get("id"):
        return str(a["id"])
    for l in a.get("links") or []:
        m = re.search(r"/id/(\d+)", l.get("href") or "")
        if m:
            return m.group(1)
    return None


def nkey(name):
    v = norm(name or "")
    return "n:" + (" ".join(v) if isinstance(v, (list, tuple, set)) else str(v))


def league_injuries(d):
    """Lig geneli rapor → {takım_id: {oyuncu_id ya da 'n:isim': (durum, açıklama, isim)}}"""
    out = {}
    for t in (d or {}).get("injuries") or []:
        tid = str(t.get("id") or (t.get("team") or {}).get("id") or "")
        for i in t.get("injuries") or []:
            a = i.get("athlete") or {}
            nm = a.get("displayName") or ""
            key = _aid(a) or nkey(nm)
            out.setdefault(tid, {})[key] = (i.get("status") or "?", i.get("shortComment") or i.get("longComment") or "", nm)
    return out


def merge_injuries(game, league):
    """Maç özeti + lig raporu; lig raporu daha yeni olduğu için öncelikli."""
    out = {k: dict(v) for k, v in (game or {}).items()}
    for tid, d in (league or {}).items():
        out.setdefault(tid, {}).update(d)
    return out


NEG = ("ruled out", "will miss", "won't play", "will not play", "out for", "out indefinitely", "sidelined", "suspended", "surgery",
       "to miss", "remains out", "will sit", "resting", "rest ", "load management", "doubtful", "questionable", "game-time decision",
       "day-to-day", "injury", "injured", "strain", "sprain", "illness")
POS = ("return", "returns", "cleared", "available", "upgraded", "will play", "back in the lineup", "set to play")


def team_news(articles, teams, rosters, hours=48):
    """İki takımla ilgili son haberler; oyuncu adı geçen olumsuz haberler işaretlenir.
    teams: {'home': {...id,name,abbr}}, rosters: {side: [(id, isim)]} → [{'Takım','Başlık','Saat','Oyuncu','Durum','pid'}]"""
    now = datetime.now(TZ)
    out = []
    ids = {str(t["id"]): side for side, t in teams.items()}
    for ar in (articles or {}).get("articles") or []:
        try:
            pub = local_dt(ar.get("published") or ar.get("lastModified"))
        except Exception:
            continue
        if (now - pub).total_seconds() > hours * 3600:
            continue
        cats = ar.get("categories") or []
        side = next((ids[str(c.get("teamId"))] for c in cats if str(c.get("teamId")) in ids), None)
        text = f"{ar.get('headline') or ''}. {ar.get('description') or ''}"
        tl = text.lower()
        if side is None:
            side = next((s for s, t in teams.items() if (t.get("name") or "").split()[-1].lower() in tl), None)
        if side is None:  # takım etiketi yoksa haberde geçen oyuncudan bul
            side = next((s for s, ros in rosters.items() for _, nm in ros if nm and nm.lower() in tl), None)
        if side is None:
            continue
        aids = {str(c.get("athleteId")) for c in cats if c.get("athleteId")}
        who, pid = None, None
        for pid_, nm in rosters.get(side, []):
            last = (nm or "").split()[-1].lower()
            if str(pid_) in aids or (nm and nm.lower() in tl) or (len(last) > 3 and f" {last} " in f" {tl} "):
                who, pid = nm, str(pid_)
                break
        neg = any(w in tl for w in NEG)
        pos = any(w in tl for w in POS)
        durum = "⚠️ olumsuz" if neg and not pos else ("✅ dönüyor" if pos and not neg else "ℹ️ bilgi")
        out.append({"Takım": teams[side].get("abbr") or teams[side].get("name"), "Başlık": ar.get("headline") or "",
                    "Saat": f"{pub:%d.%m %H:%M}", "Oyuncu": who or "", "Durum": durum, "pid": pid, "side": side})
    return out


def apply_news(profiles, news):
    """Olumsuz haberi olan ve raporda 'aktif' görünen oyuncuyu şüpheli say (oyuncu kuponlarına girmez)."""
    flagged = {(n["side"], n["pid"]) for n in news if n["pid"] and n["Durum"].startswith("⚠️")}
    for side, lst in profiles.items():
        for p in lst:
            if (side, p["id"]) in flagged and not is_out(p) and not is_doubt(p):
                p["status"] = "questionable (habere göre)"
    return profiles


# ================================================================ rakip zaafları (pozisyona göre savunma)
def poscat(p):
    """ESPN pozisyonu → G (guard), F (forvet/kanat), C (pivot)."""
    p = (p or "").upper()
    if "C" in p:
        return "C"
    if "F" in p:
        return "F"
    return "G"


DSTATS = ("PTS", "REB", "AST", "3PM")


def box_lines(summary):
    """Bir maçın oyuncu satırları → [(takım_id, pozisyon, MIN, PTS, REB, AST, 3PM)]"""
    out = []
    for team in ((summary or {}).get("boxscore") or {}).get("players") or []:
        tid = str((team.get("team") or {}).get("id"))
        for blk in team.get("statistics") or []:
            lbl = blk.get("labels") or blk.get("names") or []
            idx = {l: i for i, l in enumerate(lbl)}
            for a in blk.get("athletes") or []:
                ss = a.get("stats") or []
                if a.get("didNotPlay") or not ss:
                    continue

                def g(l, made=False):
                    i = idx.get(l)
                    if i is None or i >= len(ss):
                        return 0.0
                    v = str(ss[i]).split("-")[0] if made else str(ss[i])
                    return _f(v)
                mn = g("MIN")
                if mn <= 0:
                    continue
                pos = poscat(((a.get("athlete") or {}).get("position") or {}).get("abbreviation"))
                out.append((tid, pos, mn, g("PTS"), g("REB"), g("AST"), g("3PT", True)))
    return out


def defense_tables(games_by_team):
    """games_by_team: {takım_id: [maç özetleri]} → {takım_id: {'n': maç, pos: {stat: çarpan}, 'all': {stat: çarpan}}}
    Çarpan = o takıma karşı oynayan oyuncuların dakika başına üretimi / ligdeki aynı pozisyonun dakika başına üretimi.
    Az veride 1'e çekilir (gürültüyü kesmek için), ±%12 ile sınırlı."""
    base_m, base_s = {}, {}
    per = {}
    seen = set()
    for tid, games in games_by_team.items():
        acc = per.setdefault(tid, {"n": 0, "m": {}, "s": {}})
        for S in games:
            lines = box_lines(S)
            if not lines:
                continue
            acc["n"] += 1
            gid = str(((S.get("header") or {}).get("id")))
            for (t, pos, mn, *vals) in lines:
                if gid not in seen:
                    base_m[pos] = base_m.get(pos, 0) + mn
                    for k, v in zip(DSTATS, vals):
                        base_s[(pos, k)] = base_s.get((pos, k), 0) + v
                if t != tid:  # rakip oyuncular = bu takımın yedirdikleri
                    acc["m"][pos] = acc["m"].get(pos, 0) + mn
                    for k, v in zip(DSTATS, vals):
                        acc["s"][(pos, k)] = acc["s"].get((pos, k), 0) + v
            seen.add(gid)
    out = {}
    for tid, acc in per.items():
        if acc["n"] < 5:
            continue
        res = {"n": acc["n"]}
        tm = sum(acc["m"].values()) or 1
        allf = {}
        for k in DSTATS:
            exp_ = sum(acc["m"].get(p, 0) * base_s.get((p, k), 0) / max(base_m.get(p, 1), 1) for p in ("G", "F", "C"))
            allf[k] = sum(acc["s"].get((p, k), 0) for p in ("G", "F", "C")) / max(exp_, 1e-6)
        for p in ("G", "F", "C"):
            m = acc["m"].get(p, 0)
            res[p] = {}
            for k in DSTATS:
                rate = acc["s"].get((p, k), 0) / max(m, 1)
                br = base_s.get((p, k), 0) / max(base_m.get(p, 1), 1)
                raw = rate / br if br > 0 else 1.0
                if k == "PTS":  # genel sayı savunması zaten maçın beklenen skorunda var: yalnız pozisyon farkı alınır
                    raw = raw / max(allf["PTS"], 1e-6)
                K = 900 if k in ("PTS", "REB") else 1300
                f = 1 + (raw - 1) * m / (m + K)
                res[p][k] = max(0.88, min(1.12, f))
        res["all"] = {k: max(0.9, min(1.1, 1 + (v - 1) * tm / (tm + 2500))) for k, v in allf.items()}
        out[tid] = res
    return out


DNAME = {"G": "guardlara", "F": "forvetlere", "C": "pivotlara"}
SNAME = {"PTS": "sayı", "REB": "ribaund", "AST": "asist", "3PM": "üçlük"}


def weakness_notes(tab):
    """Bir takımın savunma zaafları/güçleri (kısa metinler)."""
    if not tab:
        return []
    out = []
    for p in ("G", "F", "C"):
        for k in ("PTS", "REB", "AST"):
            f = tab[p][k]
            if abs(f - 1) >= 0.04:
                out.append((abs(f - 1), f"{DNAME[p].capitalize()} %{abs(f - 1) * 100:.0f} {'fazla' if f > 1 else 'az'} {SNAME[k]} yediriyor"))
    f3 = tab["all"]["3PM"]
    if abs(f3 - 1) >= 0.04:
        out.append((abs(f3 - 1), f"Rakibe %{abs(f3 - 1) * 100:.0f} {'fazla' if f3 > 1 else 'az'} üçlük attırıyor"))
    return [t for _, t in sorted(out, reverse=True)[:5]]


def matchup_factor(pl, k, opp_tab, opp_profiles):
    """Oyuncunun bu maçtaki rakip zaafı çarpanı ve açıklamaları."""
    pos = poscat(pl.get("pos"))
    f, notes = 1.0, []
    if opp_tab:
        if k == "PRA":
            v = (opp_tab[pos]["PTS"] * pl["PTS"]["season"] + opp_tab[pos]["REB"] * pl["REB"]["season"] + opp_tab[pos]["AST"] * pl["AST"]["season"]) / \
                max(pl["PTS"]["season"] + pl["REB"]["season"] + pl["AST"]["season"], 1e-6)
        elif k == "3PM":
            v = 0.5 * opp_tab["all"]["3PM"] + 0.5 * opp_tab[pos]["3PM"]
        else:
            v = opp_tab[pos][k]
        f *= v
        if abs(v - 1) >= 0.03:
            notes.append(f"rakip {DNAME[pos]} {SNAME.get(k, k)} {'yediriyor' if v > 1 else 'yedirmiyor'} {(v - 1) * 100:+.0f}%")
    rot = rotation(opp_profiles or [])
    # rakibin eksik savunmacısı: aynı pozisyondaki ilk 5 oyuncusu yok
    gone = [p for p in rot if is_out(p) and p.get("MIN", 0) >= 24 and poscat(p.get("pos")) == pos and (p.get("days_off") or 99) < 12]
    if gone and k in ("PTS", "REB", "PRA"):
        b = 1.05 if pos == "C" else 1.03
        f *= b
        notes.append(f"rakipte {gone[0]['name']} yok {(b - 1) * 100:+.0f}%")
    # rakip yorgun: art arda ikinci maç
    offs = [p.get("days_off") for p in rot if p.get("days_off") is not None]
    if offs and min(offs) < 1.3 and k in ("PTS", "PRA", "3PM"):
        f *= 1.025
        notes.append("rakip B2B +3%")
    return max(0.85, min(1.15, f)), notes


# ================================================================ oyuncu profili
def profile(athlete, logs, inj=None, kickoff=None):
    rows = [r for r in logs if r["MIN"] > 0]
    for r in rows:
        r["PRA"] = r["PTS"] + r["REB"] + r["AST"]
    status = (inj or ("Aktif", "", None))[0]
    p = {"id": str(athlete.get("id")), "name": athlete.get("displayName"), "pos": (athlete.get("position") or {}).get("abbreviation"),
         "gp": len(rows), "status": status, "inj": (inj or ("", "", None))[1], "rows": rows}
    if not rows:
        return p
    def avg(rs, k):
        return sum(r[k] for r in rs) / len(rs) if rs else 0.0
    p["MIN"] = avg(rows, "MIN")
    p["MIN5"] = avg(rows[:5], "MIN")
    p["last"] = local_dt(rows[0]["date"])
    for k in STATS:
        p[k] = {"season": avg(rows, k), "L5": avg(rows[:5], k), "L10": avg(rows[:10], k),
                "sd": stx.pstdev([r[k] for r in rows[:15]]) if len(rows) >= 3 else max(1.0, avg(rows, k) ** 0.5),
                "home": avg([r for r in rows if r["home"]], k), "away": avg([r for r in rows if not r["home"]], k)}
    p["days_off"] = (kickoff - p["last"]).total_seconds() / 86400 if kickoff and p.get("last") else None
    return p


def is_out(p):
    return any(w in (p.get("status") or "").lower() for w in OUT)


def is_doubt(p):
    return any(w in (p.get("status") or "").lower() for w in DOUBT)


def rotation(profiles):
    return [p for p in profiles if p.get("gp", 0) >= 3 and p.get("MIN", 0) >= 12]


# ================================================================ maç modeli
NBA_MARKET_W = 0.80
MIN_SD = 4.5  # dakika belirsizliği (dk): rotasyon, faul, fark açılması


def analyze_game(ev, summary, standings, books, profiles, market_w=0.65):
    T, comp = game_teams(summary, ev)
    H, A = T.get("home", {}), T.get("away", {})
    kickoff = local_dt(comp.get("date") or ev.get("date"))
    factors = []

    def add(f, side, txt, yon=0):
        factors.append({"Faktör": f, "Taraf": side, "Etki": txt, "yon": yon})

    sh, sa = standings.get(H.get("id"), {}), standings.get(A.get("id"), {})
    lg = [v.get("avgPointsFor") for v in standings.values() if v.get("avgPointsFor")]
    lg_avg = sum(lg) / len(lg) if lg else LEAGUE_PPG
    hf, ha = _f(sh.get("avgPointsFor"), lg_avg), _f(sh.get("avgPointsAgainst"), lg_avg)
    af, aa = _f(sa.get("avgPointsFor"), lg_avg), _f(sa.get("avgPointsAgainst"), lg_avg)
    hp = (hf + aa) / 2 + 1.2
    ap = (af + ha) / 2 - 1.2
    add("Sezon sayı ortalamaları", "Maç", f"{H.get('abbr')} {hf:.1f} atıyor / {ha:.1f} yiyor · {A.get('abbr')} {af:.1f} / {aa:.1f} → {hp:.0f}-{ap:.0f} (ev avantajı dahil)")

    # sakat / eksik: sezon boyu oynamamışsa zaten ortalamalara yansımıştır
    for side, t in (("home", H), ("away", A)):
        lost = []
        for p in profiles.get(side, []):
            if is_out(p) and p.get("gp", 0) >= 5 and (p.get("days_off") or 99) < 12:
                lost.append(p)
        if lost:
            pts = sum(p["PTS"]["season"] for p in lost) * 0.4
            if side == "home":
                hp -= pts
            else:
                ap -= pts
            add("Yeni eksikler", "Ev" if side == "home" else "Dep",
                ", ".join(f"{p['name']} ({p['PTS']['season']:.1f} sy)" for p in lost) + f" → takım ~{pts:.1f} sayı kaybeder", -1)
        doubt = [p for p in profiles.get(side, []) if is_doubt(p) and p.get("MIN", 0) >= 20]
        if doubt:
            add("Şüpheli oyuncular", "Ev" if side == "home" else "Dep", ", ".join(f"{p['name']} ({p['status']})" for p in doubt) +
                " — oynayıp oynamayacağı maç saatine yakın netleşir", 0)
        # arka arkaya maç
        lasts = [p.get("last") for p in profiles.get(side, []) if p.get("last") and p.get("gp", 0) >= 5]
        if lasts and kickoff:
            d = (kickoff - max(lasts)).total_seconds() / 3600
            if d < 30:
                if side == "home":
                    hp -= 1.5
                else:
                    ap -= 1.5
                add("Arka arkaya maç (B2B)", "Ev" if side == "home" else "Dep", "Dün de oynadı → -1.5 sayı, yıldızlar dinlenebilir", -1)

    m_model, t_model = hp - ap, hp + ap
    bk = [b for b in books if b.get("spread") is not None or b.get("line")]
    spread = next((b["spread"] for b in bk if b.get("spread") is not None), None)
    total = next((b["line"] for b in bk if b.get("line")), None)
    m_mkt = -spread if spread is not None else None
    w = max(market_w, NBA_MARKET_W)  # NBA piyasası çok verimli: modelin payı sınırlı
    mismatch = (total and abs(total - t_model) > 20) or (m_mkt is not None and abs(m_mkt - m_model) > 12)
    if mismatch:
        w = max(w, 0.9)  # büyük ayrışmada piyasa çoğu zaman haklıdır
        add("Veri uyumsuzluğu", "Maç", "Model ile piyasa çok farklı; piyasaya %90 ağırlık verildi", -1)
    mu_m = w * m_mkt + (1 - w) * m_model if m_mkt is not None else m_model
    mu_t = w * total + (1 - w) * t_model if total else t_model
    if m_mkt is not None and abs(m_mkt - m_model) > 6:
        add("Model ↔ oranlar ayrışıyor", "Maç", f"Model farkı {m_model:+.1f}, piyasa {m_mkt:+.1f}: kadro haberi fiyatlanmış olabilir", -1)

    p_home = Phi(mu_m / SIG_MARGIN)
    pin = next((b for b in books if "pinnacle" in (b.get("bm") or "").lower()), None)
    sharp = {}
    if pin:
        mk = pin.get("mk") or {}
        if mk.get("1") and mk.get("2"):
            i1, i2 = 1 / mk["1"], 1 / mk["2"]
            sharp["ML"] = i1 / (i1 + i2)
        for k, v in mk.items():
            if k.startswith("Ü") and mk.get("A" + k[1:]):
                io, iu = 1 / v, 1 / mk["A" + k[1:]]
                sharp["TOT" + k[1:]] = io / (io + iu)
        if sharp:
            add("Keskin referans", "Maç", "Pinnacle'ın marjsız oranları değer hesabına %75 ağırlıkla katıldı", 1)
    recs = []

    def rec(name, p, odd, bm, kod=None):
        if not odd or not p:
            return
        edge = p * odd - 1
        stars = 5 if edge >= 0.07 else 4 if edge >= 0.04 else 3 if edge >= 0.02 else 2 if edge >= 0 else 1
        recs.append({"Bahis": name, "Olasılık": p, "Adil oran": 1 / p, "En iyi oran": odd, "Site": bm, "Değer": edge, "Yıldız": stars, "kod": kod})

    def best(key, books_=books):
        c = [(b["mk"].get(key), b["bm"]) for b in books_ if (b.get("mk") or {}).get(key) and "pinnacle" not in b["bm"].lower()]
        return max(c) if c else (None, None)

    pv = 0.75 * sharp["ML"] + 0.25 * p_home if "ML" in sharp else p_home
    rec(f"Ev {H.get('abbr')} kazanır", pv, *best("1"), kod=("ML", "home"))
    rec(f"Dep {A.get('abbr')} kazanır", 1 - pv, *best("2"), kod=("ML", "away"))
    if spread is not None:
        pc = Phi((mu_m + spread) / SIG_MARGIN)
        sh_ = max(((b.get("sp_home"), b["bm"]) for b in bk if b.get("sp_home") and b.get("spread") == spread), default=(1.91, "varsayılan"))
        sa_ = max(((b.get("sp_away"), b["bm"]) for b in bk if b.get("sp_away") and b.get("spread") == spread), default=(1.91, "varsayılan"))
        rec(f"Ev {H.get('abbr')} {spread:+g}", pc, *sh_, kod=("HND", "home", spread))
        rec(f"Dep {A.get('abbr')} {-spread:+g}", 1 - pc, *sa_, kod=("HND", "away", -spread))
    if total:
        po = 1 - Phi((total - mu_t) / SIG_TOTAL)
        lbl = f"{total:g}" if total != int(total) else f"{total:.1f}"
        if "TOT" + lbl in sharp:
            po = 0.75 * sharp["TOT" + lbl] + 0.25 * po
        rec(f"Toplam Üst {total:g}", po, *best("Ü" + lbl), kod=("TOT", "Ü", total))
        rec(f"Toplam Alt {total:g}", 1 - po, *best("A" + lbl), kod=("TOT", "A", total))
    if mismatch:
        for r in recs:
            r["Yıldız"] = min(r["Yıldız"], 2)
    recs.sort(key=lambda r: (-r["Yıldız"], -r["Değer"]))
    exp_h, exp_a = (mu_t + mu_m) / 2, (mu_t - mu_m) / 2
    return {"home": H, "away": A, "kickoff": kickoff, "spread": spread, "total": total, "mu_m": mu_m, "mu_t": mu_t,
            "m_model": m_model, "t_model": t_model, "p_home": p_home, "exp": (exp_h, exp_a), "recs": recs, "factors": factors,
            "implied": {"home": exp_h, "away": exp_a}, "team_avg": {"home": hf, "away": af}}


# ================================================================ oyuncu çizgileri
def fatigue(schedule, ko, eid=None):
    """Takım yorgunluğu: son 4 gecedeki maç sayısı (bu maç dahil) ve üst üste deplasman sayısı."""
    import espn as _e
    if not schedule or not ko:
        return {"g4": 1, "road": 0}
    g4, prev = 1, []
    for s in schedule:
        d = _e.local_dt(s.get("date"))
        if not d or str(s.get("id")) == str(eid) or d >= ko:
            continue
        prev.append((d, s))
        if (ko - d).total_seconds() <= 3.6 * 86400:
            g4 += 1
    road = 0
    me = next((s for s in schedule if str(s.get("id")) == str(eid)), None)
    if me and me.get("home") is False:
        road = 1
        for d, s in sorted(prev, key=lambda x: x[0], reverse=True):
            if s.get("home") is False:
                road += 1
            else:
                break
    return {"g4": g4, "road": road}


THRESH = {"PTS": (10, 15, 20, 25, 30, 35, 40), "REB": (4, 6, 8, 10, 12, 14), "AST": (3, 5, 7, 9, 11),
          "3PM": (1, 2, 3, 4, 5), "PRA": (20, 25, 30, 35, 40, 45, 50)}


def thresholds(projs, lo=0.55, hi=1.02 / 1.40):
    """Eşik bahisleri (15+, 20+ sayı gibi): P(X ≥ eşik) ve asgari oranı 1.40+ olanlar. Oyuncu/istatistik başına en yüksek eşik."""
    out = []
    for pr in projs:
        if pr["min"] < 24 or pr.get("doubt"):
            continue
        best = None
        for T in THRESH.get(pr["k"], ()):
            p = 1 - Phi((T - 0.5 - pr["mu"]) / pr["sd"])
            if lo <= p <= hi:
                best = (T, p)  # artan eşik: en yüksek uygun eşik kalır
        if best:
            T, p = best
            out.append({**{k: pr[k] for k in ("pid", "name", "team", "k", "mu", "sd", "side", "f")}, "T": T, "p": p,
                        "kod": ("PP", pr["pid"], pr["k"], "Üst", T - 0.5)})
    return sorted(out, key=lambda x: -x["p"])


def player_props(game, profiles, prop_lines=None, defense=None, ml=None, want_proj=False):
    """Her rotasyon oyuncusu için PTS/REB/AST/PRA/3PM projeksiyonu, çizgi, olasılık, son 10 maç isabeti ve derece."""
    out, projs = [], []
    spread = game.get("spread")
    for side in ("home", "away"):
        team = game[side]
        fat = (game.get("fat") or {}).get(side) or {}
        rot = rotation(profiles.get(side, []))
        missing = [pl for pl in rot if is_out(pl) and (pl.get("days_off") or 99) < 12]
        env = game["implied"][side] / max(80.0, game["team_avg"][side])
        env = max(0.9, min(1.1, env))
        tot = {k: sum(pl[k]["season"] for pl in rot if not is_out(pl)) or 1.0 for k in ("PTS", "REB", "AST", "3PM")}
        lost = {k: sum(pl[k]["season"] for pl in missing) for k in tot}
        for pl in rot:
            if is_out(pl):
                continue
            starter = pl["MIN"] >= 27
            blow = 0.95 if spread is not None and abs(spread) >= 11 and starter else 1.0
            b2b = 0.97 if (pl.get("days_off") or 9) < 1.3 else 1.0
            trend = max(0.85, min(1.15, pl["MIN5"] / pl["MIN"])) if pl["MIN"] else 1.0
            lines = (prop_lines or {}).get(" ".join(norm(pl["name"])), {})
            try:  # 🤖 XGBoost (testte kazandığı istatistiklerde): temel tahmin + ev/dinlenme/süre eğilimi onun içinde
                xp = ml(pl, side == "home", game.get("kickoff")) if ml else {}
            except Exception:
                xp = {}
            for k in STATS:
                st = pl[k]
                if st["season"] < (0.8 if k == "3PM" else 1.5):
                    continue
                # ortalamaya dönüş: sıcak/soğuk seriler kalıcı değildir, sezon ortalaması ağır basar
                base = 0.55 * st["season"] + 0.30 * st["L10"] + 0.15 * st["L5"]
                ha = st["home"] if side == "home" else st["away"]
                split = max(0.93, min(1.07, 1 + 0.3 * (ha / st["season"] - 1))) if ha and st["season"] else 1.0
                e = {"PTS": env, "AST": 1 + 0.7 * (env - 1), "REB": 1 + 0.3 * (env - 1), "3PM": env, "PRA": 1 + 0.75 * (env - 1)}[k]
                if k == "PRA":
                    lost_share = (lost["PTS"] + lost["REB"] + lost["AST"]) / (tot["PTS"] + tot["REB"] + tot["AST"])
                else:
                    lost_share = lost[k] / tot[k]
                boost = 1 + min(0.2, 0.6 * lost_share * min(1.2, pl["MIN"] / 30))
                opp = "away" if side == "home" else "home"
                if (defense or {}).get("_mx"):  # 🛡️ test edilmiş rol bazlı rakip zaafı modeli
                    import matchup
                    mf, mnotes = matchup.factor(defense["_mx"], pl, k, game[opp].get("abbr"), profiles.get(opp), is_out)
                else:
                    mf, mnotes = matchup_factor(pl, k, (defense or {}).get(opp), profiles.get(opp))
                if k in xp:
                    mu = xp[k][0] * e * boost * blow * mf
                    mnotes = mnotes + [f"🤖 {'XGBoost' if xp[k][1] == 'xgb' else 'XGBoost+formül'} {xp[k][0]:.1f}"]
                else:
                    mu = base * e * boost * blow * b2b * split * (0.5 + 0.5 * trend) * mf
                sd0 = max(st["sd"], math.sqrt(max(mu, 0.5)) * (1.0 if k in ("PTS", "PRA") else 0.9), 0.8)
                per_min = mu / max(pl["MIN"], 8)
                sd = math.sqrt(sd0 ** 2 + (per_min * MIN_SD) ** 2)  # oyun süresi belirsizliği de eklenir
                cal = (((defense or {}).get("_mx") or {}).get("calib") or {}).get(k) or {}
                if cal.get("use"):  # 📏 geçmiş maçlarla ölçülen olasılık kalibrasyonu
                    sd *= cal.get("c", 1.0)
                    mu *= cal.get("b", 1.0)
                li = lines.get(k)
                if li:
                    line, o_over, o_under, bm, real = li["line"], li.get("over"), li.get("under"), li.get("bm"), True
                else:
                    line, o_over, o_under, bm, real = math.floor(st["season"]) + 0.5, None, None, None, False
                fz = {"mf": round(mf, 3), "boost": round(boost, 3), "blow": blow < 1, "b2b": b2b < 1, "trend": round(trend, 3), "xgb": k in xp,
                      "doubt": bool(is_doubt(pl)), "home": side == "home", "min": round(pl["MIN"], 1),
                      "form": round(st["L5"] / st["season"], 3) if st["season"] else 1.0,
                      "spread": abs(spread) if spread is not None else None, "real": bool(real),
                      "g4": fat.get("g4", 1), "road": fat.get("road", 0)}
                projs.append({"pid": pl["id"], "name": pl["name"], "team": team.get("abbr"), "k": k, "mu": mu, "sd": sd, "side": side,
                              "min": pl["MIN"], "doubt": bool(is_doubt(pl)), "f": fz})
                p_over = 1 - Phi((line - mu) / sd)
                if real and o_over and o_under:  # piyasa çizgisi gerçekse model ile piyasanın marjsız olasılığı harmanlanır
                    mo = (1 / o_over) / (1 / o_over + 1 / o_under)
                    p_over = 0.5 * p_over + 0.5 * mo
                over = True  # oyuncu bahislerinde yalnız ÜST seçeneği (kullanıcı tercihi)
                if p_over < 0.5:
                    continue
                prob = p_over
                odd = (o_over if over else o_under) or 1.87
                edge = prob * odd - 1
                last10 = pl["rows"][:10]
                hit = sum(1 for r in last10 if (r[k] > line) == over)
                if real:
                    stars = 5 if edge >= 0.12 else 4 if edge >= 0.07 else 3 if edge >= 0.03 else 2 if edge >= 0 else 1
                else:  # gerçek çizgi yoksa değer hesaplanamaz: yalnız güçlü sinyale en fazla 3 yıldız
                    stars = 3 if prob >= 0.70 else 2 if prob >= 0.62 else 1
                    edge = None
                if len(last10) >= 6 and hit / len(last10) < 0.6:
                    stars = max(1, stars - 1)
                if pl["gp"] < 8 or is_doubt(pl):
                    stars = min(stars, 3)
                notes = []
                if boost > 1.02:
                    notes.append(f"eksik takım arkadaşı +{(boost - 1) * 100:.0f}%")
                if abs(e - 1) > 0.02:
                    notes.append(f"maç temposu {(e - 1) * 100:+.0f}%")
                if blow < 1:
                    notes.append("fark açılabilir, dakika riski")
                if b2b < 1:
                    notes.append("B2B")
                if abs(trend - 1) > 0.05:
                    notes.append(f"son 5 maç dakikası {(trend - 1) * 100:+.0f}%")
                notes += mnotes
                if is_doubt(pl):
                    notes.append(f"durumu: {pl['status']}")
                if fat.get("g4", 1) >= 3:
                    notes.append(f"{fat['g4']} maç 4 gecede (yorgunluk)")
                if fat.get("road", 0) >= 4:
                    notes.append(f"{fat['road']}. üst üste deplasman")
                out.append({"pid": pl["id"], "Takım": team.get("abbr"), "Oyuncu": pl["name"], "İstatistik": k,
                            "Tahmin": mu, "Çizgi": line, "Seçim": ("Üst" if over else "Alt"), "Olasılık": prob,
                            "Son 10": f"{hit}/{len(last10)}", "Oran": odd, "Site": bm or ("varsayılan" if not real else "?"),
                            "Değer": edge, "Yıldız": stars, "Gerçek çizgi": real, "Sezon": st["season"], "L5": st["L5"],
                            "L10": st["L10"], "Not": ", ".join(notes), "sd": sd, "MIN": pl["MIN"], "side": side,
                            "f": {**fz, "z": round((mu - line) / sd, 3)}})  # 🧠 öğrenme için seçim anının özellikleri
    out.sort(key=lambda r: (-r["Yıldız"], -(r["Değer"] if r["Değer"] is not None else r["Olasılık"] - 1)))
    return (out, projs) if want_proj else out


def custom_prob(row, line):
    """Kullanıcının girdiği çizgi için üst olasılığı."""
    return 1 - Phi((line - row["Tahmin"]) / row["sd"])


# ================================================================ canlı
def _clock_min(txt):
    try:
        if ":" in str(txt):
            m, s = str(txt).split(":")
            return int(m) + float(s) / 60
        return float(txt) / 60 if float(txt) > 60 else float(txt) / 60
    except (TypeError, ValueError):
        return 0.0


def live_state(summary):
    T, comp = game_teams(summary)
    st = comp.get("status") or {}
    period = st.get("period") or 1
    left = _clock_min(st.get("displayClock"))
    if period <= 4:
        elapsed = (period - 1) * 12 + (12 - left)
    else:
        elapsed = 48 + (period - 5) * 5 + (5 - left)
    name = (st.get("type") or {}).get("name") or ""
    state = (st.get("type") or {}).get("state")
    players = {}
    for team in ((summary or {}).get("boxscore") or {}).get("players") or []:
        tid = str((team.get("team") or {}).get("id"))
        for blk in team.get("statistics") or []:
            lbl = blk.get("labels") or blk.get("names") or []
            idx = {l: i for i, l in enumerate(lbl)}
            for a in blk.get("athletes") or []:
                ss = a.get("stats") or []
                def g(l, made=False):
                    i = idx.get(l)
                    if i is None or i >= len(ss):
                        return 0.0
                    v = str(ss[i]).split("-")[0] if made else str(ss[i])
                    return _f(v)
                pid = str((a.get("athlete") or {}).get("id"))
                players[pid] = {"name": (a.get("athlete") or {}).get("displayName"), "tid": tid, "MIN": g("MIN"),
                                "PTS": g("PTS"), "REB": g("REB"), "AST": g("AST"), "PF": g("PF"), "3PM": g("3PT", True),
                                "starter": a.get("starter"), "dnp": a.get("didNotPlay")}
                players[pid]["PRA"] = players[pid]["PTS"] + players[pid]["REB"] + players[pid]["AST"]
    sc = (_f(T.get("home", {}).get("score")), _f(T.get("away", {}).get("score")))
    return {"period": period, "clock": st.get("displayClock"), "elapsed": max(0.0, elapsed), "state": state,
            "half": "HALF" in name, "final": state == "post", "score": sc, "teams": T, "players": players}


def update_history(hist, s):
    snap = {"e": round(s["elapsed"], 2), "sc": list(s["score"])}
    if not hist or hist[-1] != snap:
        hist.append(snap)
    return hist


def live_analyze(s, hist, game=None, tracked=None):
    """game: maç önü analiz özeti (total, spread, mu_m, mu_t); tracked: player_props satırları."""
    e = s["elapsed"]
    rem = max(0.0, 48 - e) if s["period"] <= 4 else max(0.0, 48 + (s["period"] - 4) * 5 - e)
    hs, as_ = s["score"]
    hn, an = s["teams"]["home"].get("abbr") or "Ev", s["teams"]["away"].get("abbr") or "Dep"
    pre_t = (game or {}).get("mu_t") or 228.0
    pre_m = (game or {}).get("mu_m") or 0.0
    line = (game or {}).get("total")
    w = min(0.75, e / 48 * 1.2)
    rate = (1 - w) * pre_t / 48 + w * ((hs + as_) / e if e >= 2 else pre_t / 48)
    proj_t = hs + as_ + rate * rem
    sd_t = SIG_TOTAL * math.sqrt(max(rem, 0.5) / 48) + 2
    p_over = 1 - Phi((line - proj_t) / sd_t) if line else None
    mrate = pre_m / 48
    proj_m = (hs - as_) + mrate * rem
    p_home = Phi(proj_m / (SIG_MARGIN * math.sqrt(max(rem, 0.5) / 48) + 1))
    r = {"elapsed": e, "rem": rem, "proj_t": proj_t, "p_over": p_over, "line": line, "proj_m": proj_m, "p_home": p_home,
         "pace48": (hs + as_) / e * 48 if e >= 2 else None, "alerts": [], "players": []}
    if s["final"]:
        return r
    al = r["alerts"]

    def alert(key, lvl, title, body):
        al.append({"key": key, "level": lvl, "title": title, "body": body, "minute": f"Ç{s['period']} {s['clock']}"})

    if line and e >= 10 and rem > 2:
        if proj_t - line >= 8:
            alert(f"over-{int(e // 6)}", "mid", f"Tempo üst yönünde ({proj_t:.0f} sayıya gidiyor)",
                  f"48 dakikalık tempo {r['pace48']:.0f}. Üst {line:g} olasılığı %{p_over * 100:.0f}.")
        elif line - proj_t >= 8:
            alert(f"under-{int(e // 6)}", "mid", f"Tempo alt yönünde ({proj_t:.0f} sayıya gidiyor)",
                  f"48 dakikalık tempo {r['pace48']:.0f}. Alt {line:g} olasılığı %{(1 - p_over) * 100:.0f}.")
    # seri (run) tespiti: son ~3 oyun dakikası
    ref = next((h for h in reversed(hist[:-1]) if h["e"] <= e - 2.5), None) if hist else None
    if ref:
        dh, da = hs - ref["sc"][0], as_ - ref["sc"][1]
        if dh - da >= 9 and da <= 3:
            alert(f"run-h-{int(e)}", "mid", f"{hn} seri yakaladı: {dh:.0f}-{da:.0f}", f"Son {e - ref['e']:.0f} dakikada. Mola/ritim değişimi olabilir.")
        elif da - dh >= 9 and dh <= 3:
            alert(f"run-a-{int(e)}", "mid", f"{an} seri yakaladı: {da:.0f}-{dh:.0f}", f"Son {e - ref['e']:.0f} dakikada. Mola/ritim değişimi olabilir.")
    margin = hs - as_
    blow = abs(margin) >= 18 and e >= 30
    if blow:
        alert(f"blow-{int(abs(margin) // 5)}", "high", f"Fark {abs(margin):.0f}: maç koptu",
              f"Yedekler girer, tempo düşebilir → toplam alt eğilimi. {hn if margin > 0 else an} kazanma olasılığı %{(p_home if margin > 0 else 1 - p_home) * 100:.0f}.")
    # oyuncular
    for row in tracked or []:
        pl = s["players"].get(row["pid"])
        if not pl or pl.get("dnp"):
            continue
        k, ln = row["İstatistik"], row["Çizgi"]
        cur, played = pl.get(k, 0.0), pl["MIN"]
        exp_min = row["MIN"]
        foul = ""
        if pl["PF"] >= 5:
            exp_min *= 0.75
            foul = "5 faul"
        elif pl["PF"] >= 4 and e < 36:
            exp_min *= 0.85
            foul = "4 faul"
        elif pl["PF"] >= 3 and e < 24:
            exp_min *= 0.92
            foul = "ilk yarıda 3 faul"
        if blow and row["MIN"] >= 27:
            exp_min = min(exp_min, played + rem * 0.35)
        rem_min = max(0.0, min(exp_min - played, rem))
        pre_rate = row["Tahmin"] / max(row["MIN"], 1)
        wl = min(0.6, played / 36) if played >= 6 else 0
        prate = (1 - wl) * pre_rate + wl * (cur / played if played else 0)
        proj = cur + prate * rem_min
        sd = math.sqrt(max(prate * rem_min, 0.3)) * 1.3
        p_over = 1.0 if cur > ln else 1 - Phi((ln - proj) / sd)
        r["players"].append({"Oyuncu": row["Oyuncu"], "İst.": k, "Çizgi": ln, "Şu an": cur, "Dakika": played,
                             "Tahmini bitiş": proj, "Üst %": p_over, "Faul": pl["PF"]})
        nm = row["Oyuncu"]
        if cur > ln:
            alert(f"hit-{row['pid']}-{k}", "low", f"{nm} {k} {ln:g} çizgisini geçti", f"Şu an {cur:.0f}.")
        elif p_over >= 0.75 and row["Seçim"] == "Üst":
            alert(f"ov-{row['pid']}-{k}", "mid", f"{nm} {k} üst yolunda", f"{cur:.0f} ({played:.0f} dk). Tahmini bitiş {proj:.1f}, {ln:g} üstü %{p_over * 100:.0f}.")
        elif p_over <= 0.25 and e >= 18:
            alert(f"un-{row['pid']}-{k}", "mid", f"{nm} {k} alt yolunda", f"{cur:.0f} ({played:.0f} dk). Tahmini bitiş {proj:.1f}, {ln:g} altı %{(1 - p_over) * 100:.0f}.")
        if foul:
            alert(f"foul-{row['pid']}-{foul}", "high", f"{nm} faul sorunu ({foul})", f"Dakikası azalabilir → {k} {ln:g} üstü %{p_over * 100:.0f}.")
    return r
