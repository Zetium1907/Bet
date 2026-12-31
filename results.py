"""Önceki günün kuponlarını sonuçlandırma (✅ / ❌ / ⏳ / ↩︎ iade) ve kupon fotoğrafını saklama."""
from __future__ import annotations

__version__ = "v39"

import json
import math

import espn
import nba
import soccer
from coupons import _esym

SNAP = espn.CACHE


# ------------------------------------------------------------------ kayıt
def save_snapshot(day, bundle):
    p = SNAP / f"kupon_{day.isoformat()}.json"
    if p.exists():
        return False  # günün İLK önerisi saklanır
    try:
        p.write_text(json.dumps(bundle, ensure_ascii=False, default=str))
        return True
    except Exception:
        return False


def load_snapshot(day):
    p = SNAP / f"kupon_{day.isoformat()}.json"
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


# ------------------------------------------------------------------ sonuçlar
def soccer_result(S):
    T, comp = soccer.teams(S)
    done = ((comp.get("status") or {}).get("type") or {}).get("state") == "post"
    gh, ga = int(soccer._float(T.get("home", {}).get("score"), 0)), int(soccer._float(T.get("away", {}).get("score"), 0))
    h1 = h2 = None
    ls = {c.get("homeAway"): c.get("linescores") or [] for c in comp.get("competitors") or []}
    try:
        a = [int(float(x.get("displayValue", x.get("value")))) for x in ls["home"][:2]]
        b = [int(float(x.get("displayValue", x.get("value")))) for x in ls["away"][:2]]
        if len(a) == 2 and len(b) == 2:
            h1, h2 = (a[0], b[0]), (a[1], b[1])
            gh, ga = a[0] + a[1], b[0] + b[1]  # 90 dakika (uzatma hariç)
    except (KeyError, ValueError, TypeError):
        pass
    box, _ = soccer.box_stats(S)
    try:
        pls = soccer.player_box(S)
    except Exception:
        pls = {}
    return {"done": done, "gh": gh, "ga": ga, "h1": h1, "h2": h2, "box": box, "players": pls}


def nba_result(S):
    s = nba.live_state(S)
    return {"done": s["final"], "hs": s["score"][0], "as": s["score"][1], "players": s["players"]}


def _ou(val, ou, line):
    if val == line:
        return None  # iade
    return val > line if ou in ("Ü", "Üst") else val < line


SPC = {
    "İY 0.5 Üst": lambda h1, h2: sum(h1) >= 1,
    "İY 1.5 Üst": lambda h1, h2: sum(h1) >= 2,
    "2Y 1.5 Üst": lambda h1, h2: sum(h2) >= 2,
    "İki yarıda da gol olur": lambda h1, h2: sum(h1) >= 1 and sum(h2) >= 1,
    "İki yarı da 1.5 Üst": lambda h1, h2: sum(h1) >= 2 and sum(h2) >= 2,
    "İY KG Var": lambda h1, h2: min(h1) >= 1,
    "2Y KG Var": lambda h1, h2: min(h2) >= 1,
    "İki takım da iki yarıda gol atar": lambda h1, h2: min(h1) >= 1 and min(h2) >= 1,
    "Ev iki yarıda da gol atar": lambda h1, h2: h1[0] >= 1 and h2[0] >= 1,
    "Dep iki yarıda da gol atar": lambda h1, h2: h1[1] >= 1 and h2[1] >= 1,
    "2. yarı daha gollü": lambda h1, h2: sum(h2) > sum(h1),
}


def settle(sel, res):
    """True = tuttu, False = yattı, 'iade', None = sonuç yok/bekliyor."""
    if not res or not res.get("done"):
        return None
    k = tuple(sel["kod"]) if sel.get("kod") else ()
    if not k:
        return None
    t = k[0]
    if sel["Spor"] == "⚽":
        gh, ga = res["gh"], res["ga"]
        tot = gh + ga
        simple = {"1": gh > ga, "X": gh == ga, "2": gh < ga, "1X": gh >= ga, "X2": gh <= ga, "12": gh != ga,
                  "KG Var": gh > 0 and ga > 0, "KG Yok": gh == 0 or ga == 0,
                  "KG Var & 2.5 Üst": gh > 0 and ga > 0 and tot >= 3, "1 & 1.5 Üst": gh > ga and tot >= 2, "2 & 1.5 Üst": ga > gh and tot >= 2}
        if t in simple:
            return simple[t]
        if t in ("Ü", "A"):
            line = float(k[1])
            if round(line * 4) % 2 == 1:  # çeyrek çizgi (2.25, 2.75): yarı yarıya iki bahis
                a_, b_ = _ou(tot, t, line - 0.25), _ou(tot, t, line + 0.25)
                res = sorted([a_, b_], key=lambda x: {True: 2, None: 1, False: 0}[x])
                if res == [True, True]:
                    return True
                if res == [False, False]:
                    return False
                if res == [None, True]:
                    return "yarım kazanç"
                if res == [False, None]:
                    return "yarım kayıp"
                return "iade"
            r = _ou(tot, t, line)
            return "iade" if r is None else r
        if t == "SPC":
            name = k[1]
            if name in simple:
                return simple[name]
            if res.get("h1") is None or name not in SPC:
                return None
            return SPC[name](res["h1"], res["h2"])
        if t == "TS":
            _, side, stat, ou, line = k
            v = (res["box"].get(side) or {}).get(stat)
            if v is None:
                return None
            r = _ou(v, ou, line)
            return "iade" if r is None else r
        if t == "TRIO":  # 3+ gol · 9+ korner · 3+ kart
            _, lg_, lc, lk = k
            bx = res.get("box") or {}
            if "home" not in bx or "away" not in bx:
                return None
            c_ = bx["home"].get("corners", 0) + bx["away"].get("corners", 0)
            kk = bx["home"].get("cards", 0) + bx["away"].get("cards", 0)
            return (res["gh"] + res["ga"] > lg_) and c_ > lc and kk > lk
        if t == "FP":  # futbol oyuncu: oynamadıysa iade
            _, pid, stat, ou, line = k
            pl = (res.get("players") or {}).get(str(pid))
            if res.get("players") is None:
                return None
            if not pl or not pl.get("played"):
                return "iade"
            r = _ou(pl.get(stat, 0), ou, line)
            return "iade" if r is None else r
        if t == "MS":
            _, stat, ou, line = k
            if not res["box"].get("home") or not res["box"].get("away"):
                return None
            r = _ou(res["box"]["home"].get(stat, 0) + res["box"]["away"].get(stat, 0), ou, line)
            return "iade" if r is None else r
        return None
    # NBA
    hs, as_ = res["hs"], res["as"]
    if t == "ML":
        return hs > as_ if k[1] == "home" else as_ > hs
    if t == "HND":
        m = (hs - as_) if k[1] == "home" else (as_ - hs)
        r = m + k[2]
        return "iade" if r == 0 else r > 0
    if t == "TOT":
        r = _ou(hs + as_, k[1], k[2])
        return "iade" if r is None else r
    if t == "PP":
        _, pid, stat, ou, line = k
        pl = res["players"].get(str(pid))
        if not pl or pl.get("dnp") or pl.get("MIN", 0) == 0:
            return "iade"
        r = _ou(pl.get(stat, 0), ou, line)
        return "iade" if r is None else r
    return None


def fetch_results(selections):
    """Seçimlerdeki maçların sonuçları: {mid: sonuç}"""
    jobs = {}
    for c in selections:
        jobs[c["mid"]] = (c["Spor"], c.get("lg"))

    def one(item):
        mid, (sp, lg) = item
        try:
            if sp == "⚽":
                S = espn.soccer_summary(lg, mid, ttl=600) if lg else None
                res = soccer_result(S) if S else None
            else:
                S = espn.nba_summary(mid, ttl=600)
                res = nba_result(S) if S else None
            if res is not None:
                res["close"] = espn._best_main(espn.espn_odds_list(S))
            return mid, res
        except Exception:
            return mid, None
    return dict(espn.pmap(one, list(jobs.items()), workers=8))


ICON = {True: "✅", False: "❌", "iade": "↩️", None: "⏳", "yarım kazanç": "✅½", "yarım kayıp": "❌½"}


def leg_factor(res, odd):
    """Bir ayağın kupona katkısı (oran çarpanı)."""
    return {True: odd, "iade": 1.0, "yarım kazanç": (odd + 1) / 2, "yarım kayıp": 0.5}.get(res, 0.0)


def grade_combo(combo, results):
    rows, st, odds = [], [], 1.0
    for c in combo["secimler"]:
        r = settle(c, results.get(c["mid"]))
        st.append(r)
        rows.append({**c, "Sonuç": ICON[r]})
        if r is True:
            odds *= c["Oran"]
    if any(x is False for x in st):
        status = False
    elif any(x is None for x in st):
        status = None
    elif all(x == "iade" for x in st):
        status = "iade"
    else:
        status = True
    return rows, status, odds


def grade_system(sc, results, unit):
    sel = sc["secimler"]
    k = sc["oneri"]["k"]
    n = len(sel)
    res = [settle(c, results.get(c["mid"])) for c in sel]
    rows = [{**c, "Sonuç": ICON[r]} for c, r in zip(sel, res)]
    if any(r is None for r in res):
        return rows, None, 0, 0, math.comb(n, k) * unit
    odds = [c["Oran"] if r is True else (1.0 if r == "iade" else 0.0) for c, r in zip(sel, res)]
    hits = sum(1 for r in res if r is True or r == "iade")
    payout = _esym(odds, k) * unit
    cost = math.comb(n, k) * unit
    return rows, hits >= k, hits, payout, cost


def close_key(sel):
    k = tuple(sel.get("kod") or ())
    if not k:
        return None
    lbl = lambda x: f"{x:g}" if x != int(x) else f"{x:.1f}"
    if sel["Spor"] == "⚽":
        if k[0] in ("1", "X", "2"):
            return k[0]
        if k[0] in ("Ü", "A"):
            return k[0] + lbl(k[1])
        return None
    if k[0] == "ML":
        return "1" if k[1] == "home" else "2"
    if k[0] == "TOT":
        return k[1] + lbl(k[2])
    return None


def close_odds(sel, res):
    ck = close_key(sel)
    return (res.get("close") or {}).get(ck) if (ck and res) else None


def clv(sel, res):
    if not sel.get("Gerçek") or not res:
        return None
    ck = close_key(sel)
    co = (res.get("close") or {}).get(ck) if ck else None
    return sel["Oran"] / co - 1 if co else None


PBINS = (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80)
CATS = ["💎 Israrlı", "⚽ Tekli", "⚽ Kombine", "⚽ İstatistik", "⚽ Oyuncu", "⚽ 3-9-3", "⚽ Sistem", "🏀 Tekli", "🏀 Kombine", "🏀 Oyuncu", "🏀 Eşik", "🏀 Olasılık testi"]


def scorecard(b, R, unit=1.0):
    """Bir günün önerilerinin türe göre karnesi: {tür: [seçim, tutan, beklenen tutan (Σp), birim kâr, sonuçlanan kupon, tutan kupon]}"""
    out = {c: [0, 0, 0.0, 0.0, 0, 0] for c in CATS}

    def single(cat, x):
        s = settle(x, R.get(x["mid"]))
        if s is None or s == "iade":
            return
        o = out[cat]
        o[0] += 1
        o[1] += 1 if s is True else 0
        o[2] += x["p"]
        if x.get("Gerçek", True):  # tahmini oranlı seçimde kâr hesabı yanıltıcı olur
            o[3] += (x["Oran"] - 1) if s is True else -1

    for x in b.get("israr") or []:
        single("💎 Israrlı", x)
    for x in b.get("top") or []:
        single("⚽ Tekli" if x["Spor"] == "⚽" else "🏀 Tekli", x)
    for x in b.get("fprops") or []:
        single("⚽ Oyuncu", x)
    for x in b.get("trio") or []:
        single("⚽ 3-9-3", x)
    for x in b.get("esik") or []:
        single("🏀 Eşik", x)
    pb = {}
    for x in b.get("plog") or []:  # 📏 tüm oyuncu tahminleri: söylenen olasılık gerçekte tutuyor mu?
        s = settle(x, R.get(x["mid"]))
        if s not in (True, False):
            continue
        o = out["🏀 Olasılık testi"]
        o[0] += 1
        o[1] += 1 if s else 0
        o[2] += x["p"]
        lo = max(lo_ for lo_ in PBINS if x["p"] >= lo_)
        c = pb.setdefault(f"{lo:.2f}", [0, 0, 0.0])
        c[0] += 1
        c[1] += 1 if s else 0
        c[2] += x["p"]

    def combo(cat, k):
        rows, status, odds = grade_combo(k, R)
        if status is None or status == "iade":
            return
        o = out[cat]
        o[4] += 1
        o[5] += 1 if status is True else 0
        o[3] += (odds - 1) if status is True else -1
        for c in k["secimler"]:
            s = settle(c, R.get(c["mid"]))
            if s in (True, False):
                o[0] += 1
                o[1] += 1 if s is True else 0
                o[2] += c["p"]
    for _, _, k in b.get("kombine") or []:
        combo("⚽ Kombine", k)
    for _, _, k in b.get("kombine_nba") or []:
        combo("🏀 Kombine", k)
    for _, _, k in b.get("props") or []:
        combo("🏀 Oyuncu", k)
    for _, k in b.get("stat") or []:
        combo("⚽ İstatistik", k)
    for _, sc in b.get("system") or []:
        if not sc:
            continue
        _, status, hits, payout, cost = grade_system(sc, R, 1.0)
        if status is None:
            continue
        o = out["⚽ Sistem"]
        o[4] += 1
        o[5] += 1 if status else 0
        o[3] += (payout - cost) / max(cost, 1e-9) if cost else 0
        for c in sc["secimler"]:
            s = settle(c, R.get(c["mid"]))
            if s in (True, False):
                o[0] += 1
                o[1] += 1 if s is True else 0
                o[2] += c["p"]
    sc = {k: v for k, v in out.items() if v[0] or v[4]}
    if pb:
        sc["_pbins"] = pb
    return sc


def roi(b, R, unit):
    stake = ret = 0.0
    clvs = []
    for c in b["top"]:  # tekli bahisler
        s = settle(c, R.get(c["mid"]))
        if s is None:
            continue
        stake += unit
        ret += unit * c["Oran"] if s is True else (unit if s == "iade" else 0)
    combos = [k for _, _, k in b["kombine"] + b["props"]] + [k for _, k in b["stat"]]
    for k in combos:
        _, status, odds = grade_combo(k, R)
        if status is None:
            continue
        stake += unit
        ret += unit * odds if status is True else (unit if status == "iade" else 0)
    for _, sc in b["system"]:
        if not sc:
            continue
        _, status, hits, payout, cost = grade_system(sc, R, unit)
        if status is None:
            continue
        stake += cost
        ret += payout if status else 0
    seen = set()
    for c in b["top"] + [s for k in combos for s in k["secimler"]]:
        key = (c["mid"], str(c.get("kod")))
        if key in seen:
            continue
        seen.add(key)
        v = clv(c, R.get(c["mid"]))
        if v is not None and abs(v) < 0.5:
            clvs.append(v)
    return {"stake": stake, "ret": ret, "clv": sum(clvs) / len(clvs) if clvs else None}
