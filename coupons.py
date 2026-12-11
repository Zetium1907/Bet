"""Günün önerileri: seçim havuzu, 3 kombine kupon ve 10 maçlık sistem kuponları.

Özel pazarlar (iki yarıda 1.5 üst, iki takım da iki yarıda gol vb.) gol beklentisinin
yarılara bölünmesiyle (ilk yarı %45, ikinci yarı %55) hesaplanır. Bu pazarların oranı
ESPN'de yok: "tahmini oran" adil oranın %90'ıdır (tipik site marjı) ve sitede kontrol edilmelidir.
"""
from __future__ import annotations

import math
import re
from itertools import combinations

H1 = 0.45  # golün ilk yarıya düşen payı
MARGIN = 0.90


def _p_ge(k, mu):
    return 1 - sum(math.exp(-mu) * mu**i / math.factorial(i) for i in range(k))


def special_markets(lam, mat=None):
    """Yarı bazlı ve birleşik pazarlar: {ad: olasılık}"""
    lh, la = lam
    h1, a1, h2, a2 = lh * H1, la * H1, lh * (1 - H1), la * (1 - H1)
    t1, t2 = h1 + a1, h2 + a2
    p = {
        "İY 0.5 Üst": _p_ge(1, t1),
        "İY 1.5 Üst": _p_ge(2, t1),
        "2Y 1.5 Üst": _p_ge(2, t2),
        "İki yarıda da gol olur": _p_ge(1, t1) * _p_ge(1, t2),
        "İki yarı da 1.5 Üst": _p_ge(2, t1) * _p_ge(2, t2),
        "İY KG Var": _p_ge(1, h1) * _p_ge(1, a1),
        "2Y KG Var": _p_ge(1, h2) * _p_ge(1, a2),
        "İki takım da iki yarıda gol atar": _p_ge(1, h1) * _p_ge(1, a1) * _p_ge(1, h2) * _p_ge(1, a2),
        "Ev iki yarıda da gol atar": _p_ge(1, h1) * _p_ge(1, h2),
        "Dep iki yarıda da gol atar": _p_ge(1, a1) * _p_ge(1, a2),
    }
    # 2. yarı daha gollü (bağımsız Poisson farkı)
    p["2. yarı daha gollü"] = sum(math.exp(-t2) * t2**j / math.factorial(j) * (1 - _p_ge(j, t1)) for j in range(1, 12))
    if mat:
        p["KG Var & 2.5 Üst"] = sum(mat[i][j] for i in range(len(mat)) for j in range(len(mat)) if i and j and i + j >= 3)
        p["1 & 1.5 Üst"] = sum(mat[i][j] for i in range(len(mat)) for j in range(len(mat)) if i > j and i + j >= 2)
        p["2 & 1.5 Üst"] = sum(mat[i][j] for i in range(len(mat)) for j in range(len(mat)) if j > i and i + j >= 2)
    return p


# ------------------------------------------------------------------ havuz
def soccer_kod(key):
    m = re.fullmatch(r"([ÜA])(\d+(?:\.\d+)?)", key)
    if m:
        return (m[1], float(m[2]))
    return (key,)


def _base(match, sport):
    return {"Maç": match["label"], "mid": match["id"], "lg": match.get("lg"), "Saat": match["time"], "Spor": sport}


def candidates(match, recs, extra, conf, sport="⚽", tstat=None):
    """Bir maçın tüm seçimleri: gerçek oranlı olanlar + özel/istatistik pazarları (tahmini oran)."""
    out = []
    for r in recs:
        if "Asya" in r["Bahis"] or not r.get("Olasılık"):
            continue  # iade ihtimali olan çizgiler kupona uygun değil
        kod = r.get("kod") or soccer_kod(r["Bahis"])
        out.append({**_base(match, sport), "Bahis": r["Bahis"], "kod": kod, "p": r["Olasılık"], "Oran": r["En iyi oran"],
                    "Gerçek": True, "Site": r.get("Site"), "Değer": r["Olasılık"] * r["En iyi oran"] - 1,
                    "Yıldız": r.get("Yıldız", 1), "Güven": conf, "Tür": "ana"})
    for name, p in (extra or {}).items():
        if 0.03 < p < 0.97:
            out.append({**_base(match, sport), "Bahis": name, "kod": ("SPC", name), "p": p, "Oran": round(max(1.02, MARGIN / p), 2),
                        "Gerçek": False, "Site": "tahmini", "Değer": None, "Yıldız": None, "Güven": conf, "Tür": "özel"})
    for t in tstat or []:
        out.append({**_base(match, sport), "Bahis": t["Bahis"], "kod": t["kod"], "p": t["p"], "Oran": round(max(1.02, MARGIN / t["p"]), 2),
                    "Gerçek": False, "Site": "tahmini", "Değer": None, "Yıldız": None, "Güven": conf, "Tür": "ist", "kat": t["kat"]})
    return out


def prop_candidates(match, props):
    out = []
    for r in props:
        out.append({**_base(match, "🏀"), "Bahis": f"{r['Oyuncu']} ({r['Takım']}) {r['İstatistik']} {r['Seçim']} {r['Çizgi']:g}",
                    "kod": ("PP", r["pid"], r["İstatistik"], r["Seçim"], r["Çizgi"]), "p": r["Olasılık"], "Oran": r["Oran"],
                    "Gerçek": r["Gerçek çizgi"], "Site": r["Site"], "Değer": r["Değer"], "Yıldız": r["Yıldız"], "Güven": 0.65,
                    "Tür": "prop", "pid": r["pid"], "hit": r["Son 10"]})
    return out


def top_picks(pool, n=10):
    real = [c for c in pool if c["Gerçek"] and c.get("Tür") == "ana" and c["Yıldız"] and c["Yıldız"] >= 2 and c["p"] >= 0.3]
    real.sort(key=lambda c: (-c["Yıldız"], -c["Değer"]))
    seen, out = set(), []
    for c in real:
        if c["mid"] in seen:
            continue
        seen.add(c["mid"])
        out.append(c)
        if len(out) >= n:
            break
    return out


# ------------------------------------------------------------------ kombine
def _combo(sel):
    p = math.prod(c["p"] for c in sel)
    o = math.prod(c["Oran"] for c in sel)
    return {"secimler": sel, "p": p, "oran": o, "ev": p * o - 1, "gercek": all(c["Gerçek"] for c in sel)}


def _greedy(pool, key, n, used=None, cond=lambda c: True):
    used = set(used or ())
    best = {}
    for c in pool:
        if c["mid"] in used or not cond(c):
            continue
        if c["mid"] not in best or key(c) > key(best[c["mid"]]):
            best[c["mid"]] = c
    return sorted(best.values(), key=key, reverse=True)[:n]


def kombine(pool):
    """3 kupon: Güvenli, Dengeli, Değer avcısı. Her maçtan tek seçim, kuponlar arası maç tekrarı en aza iner."""
    real = [c for c in pool if c["Gerçek"] and c.get("Tür") == "ana"]
    out = []
    used = set()
    # 1) Güvenli: yüksek olasılık, makul oran
    g = _greedy(real, lambda c: c["p"] + 0.5 * max(-0.05, c["Değer"]), 4, used,
                lambda c: c["p"] >= 0.68 and c["Oran"] >= 1.2 and c["Değer"] >= -0.04)
    if len(g) >= 2:
        g = g[:4] if math.prod(c["Oran"] for c in g[:3]) < 2.0 else g[:3]
        out.append(("Güvenli", "Yüksek olasılıklı seçimler; düşük oran, en sık tutması beklenen kupon.", _combo(g)))
        used |= {c["mid"] for c in g}
    # 2) Dengeli: olasılık ve değer birlikte
    d = _greedy(real, lambda c: c["p"] * (1 + c["Değer"]), 4, used, lambda c: 0.5 <= c["p"] < 0.8 and c["Değer"] >= 0)
    if len(d) < 3:
        d = _greedy(real, lambda c: c["p"] * (1 + c["Değer"]), 4, None, lambda c: 0.5 <= c["p"] < 0.8 and c["Değer"] >= -0.02)
    if len(d) >= 2:
        out.append(("Dengeli", "Olasılık ile değer dengeli; orta oran.", _combo(d[:4])))
        used |= {c["mid"] for c in d}
    # 3) Değer avcısı: en yüksek beklenen değer
    v = _greedy(real, lambda c: c["Değer"], 3, used, lambda c: c["Değer"] > 0.02 and c["p"] >= 0.3)
    if len(v) < 2:
        v = _greedy(real, lambda c: c["Değer"], 3, None, lambda c: c["Değer"] > 0.02 and c["p"] >= 0.3)
    if len(v) >= 2:
        out.append(("Değer avcısı", "Oranın, hesaplanan olasılıktan en yüksek olduğu seçimler; tutma şansı düşük, uzun vadede kazançlı.", _combo(v)))
    return out


# ------------------------------------------------------------------ sistem
def _esym(xs, k):
    """k. elemanter simetrik polinom (tüm k'lı kombinasyonların çarpım toplamı)."""
    e = [1.0] + [0.0] * k
    for x in xs:
        for j in range(k, 0, -1):
            e[j] += e[j - 1] * x
    return e[k]


def _at_least(ps, k):
    dp = [1.0] + [0.0] * len(ps)
    for p in ps:
        for j in range(len(ps), 0, -1):
            dp[j] = dp[j] * (1 - p) + dp[j - 1] * p
        dp[0] *= 1 - p
    return sum(dp[k:])


def system_options(sel):
    n = len(sel)
    ps = [c["p"] for c in sel]
    po = [c["p"] * c["Oran"] for c in sel]
    geo = math.exp(sum(math.log(c["Oran"]) for c in sel) / n)
    rows = []
    for k in range(max(2, n // 3), n):
        cnt = math.comb(n, k)
        rows.append({"Sistem": f"{k}/{n}", "k": k, "Kombinasyon": cnt, "Tutma ihtimali": _at_least(ps, k),
                     "Beklenen değer": _esym(po, k) / cnt - 1, "k tutunca (x birim)": geo ** k,
                     "En düşük kazanç (x birim)": math.prod(sorted(c["Oran"] for c in sel)[:k]),
                     "En yüksek kazanç (x birim)": math.prod(sorted((c["Oran"] for c in sel), reverse=True)[:k])})
    return rows


PREF = ("İki yarı da 1.5 Üst", "İki takım da iki yarıda gol atar")
HALF = PREF + ("İY 1.5 Üst", "2Y 1.5 Üst", "İY KG Var", "2Y KG Var", "KG Var & 2.5 Üst", "Ev iki yarıda da gol atar",
               "Dep iki yarıda da gol atar", "1 & 1.5 Üst", "2 & 1.5 Üst")


def system_coupon(pool, mode, n=10):
    """karma: gerçek oranlı + özel, 1.80–4.50 · ozel: yarı pazarları · surpriz: iki yarıda 1.5 üst / iki takım iki yarıda gol."""
    if mode == "surpriz":
        cond = lambda c: c["Bahis"] in PREF and c["p"] >= 0.08 and c["Spor"] == "⚽"
        key = lambda c: c["p"] * (0.7 + 0.3 * c["Güven"])
    elif mode == "ozel":
        cond = lambda c: c["Bahis"] in HALF and 0.2 <= c["p"] <= 0.55 and c["Oran"] >= 1.9 and c["Spor"] == "⚽"
        key = lambda c: c["p"] * (1.15 if c["Bahis"] in PREF else 1) * (0.7 + 0.3 * c["Güven"])
    else:
        cond = lambda c: c.get("Tür") in ("ana", "özel") and 1.8 <= c["Oran"] <= 4.5 and c["p"] >= 0.25 and (not c["Gerçek"] or c["Değer"] >= -0.03)
        key = lambda c: (c["p"] * c["Oran"] if c["Gerçek"] else c["p"] * c["Oran"] - 0.03) + 0.1 * c["Güven"]
    sel = _greedy(pool, key, n, None, cond)
    if len(sel) < 5:
        return None
    sel.sort(key=lambda c: c["Saat"])
    opts = system_options(sel)
    # öneri: en az k tutunca tek kuponun kazancı toplam maliyeti karşılasın, tutma ihtimali makul olsun
    ok = [o for o in opts if o["k tutunca (x birim)"] >= o["Kombinasyon"] and o["Tutma ihtimali"] >= 0.08]
    rec = min(ok, key=lambda o: o["k"]) if ok else max(opts, key=lambda o: o["Tutma ihtimali"] * o["k tutunca (x birim)"] / o["Kombinasyon"])
    return {"secimler": sel, "secenekler": opts, "oneri": rec, "gercek": all(c["Gerçek"] for c in sel)}



# ------------------------------------------------------------- istatistik kuponları
STAT_GROUPS = [("Korner kuponu", ("corners",)), ("Kart kuponu", ("cards",)), ("Şut & isabetli şut kuponu", ("total", "on")),
               ("Kaleci kurtarışı kuponu", ("saves",))]


def stat_coupons(pool, n=4):
    out = []
    for title, kats in STAT_GROUPS:
        cand = [c for c in pool if c.get("Tür") == "ist" and c.get("kat") in kats and 0.68 <= c["p"] <= 0.93 and c["Oran"] >= 1.15]
        sel = _greedy(cand, lambda c: c["p"] * (0.8 + 0.2 * c["Güven"]) + 0.03 * c["Oran"], n)
        if len(sel) >= 2:
            out.append((title, _combo(sel)))
    return out


# ------------------------------------------------------------- NBA oyuncu kuponları
def _pick_props(cand, key, n, per_game=2, used_players=()):
    chosen, games, players = [], {}, set(used_players)
    for c in sorted(cand, key=key, reverse=True):
        if c["pid"] in players or games.get(c["mid"], 0) >= per_game:
            continue
        chosen.append(c)
        players.add(c["pid"])
        games[c["mid"]] = games.get(c["mid"], 0) + 1
        if len(chosen) >= n:
            break
    return chosen


def _hit(c):
    try:
        a, b = c["hit"].split("/")
        return int(a) / max(1, int(b))
    except (ValueError, AttributeError):
        return 0.5


def prop_coupons(pool):
    props = [c for c in pool if c.get("Tür") == "prop"]
    out, used = [], set()
    g = _pick_props([c for c in props if c["p"] >= 0.66 and _hit(c) >= 0.7], lambda c: c["p"] + 0.2 * _hit(c), 3)
    if len(g) >= 2:
        out.append(("Güvenli oyuncu kuponu", "Olasılığı ve son 10 maç isabeti yüksek çizgiler.", _combo(g)))
        used |= {c["pid"] for c in g}
    d = _pick_props([c for c in props if 0.58 <= c["p"] and _hit(c) >= 0.6], lambda c: c["p"] * c["Oran"], 4, used_players=used)
    if len(d) >= 2:
        out.append(("Dengeli oyuncu kuponu", "Orta olasılık, daha yüksek oran.", _combo(d)))
        used |= {c["pid"] for c in d}
    v = _pick_props([c for c in props if c["Gerçek"] and (c["Değer"] or 0) > 0.03], lambda c: c["Değer"], 3, used_players=used)
    if len(v) >= 2:
        out.append(("Değer oyuncu kuponu", "Sitenin çizgisine göre değer bulunan seçimler.", _combo(v)))
    else:
        v = _pick_props([c for c in props if c["p"] >= 0.6 and c["Yıldız"] >= 2], lambda c: c["Yıldız"] + c["p"], 5, used_players=used)
        if len(v) >= 3:
            out.append(("Yüksek oranlı oyuncu kuponu", "5 seçimlik, daha yüksek toplam oran.", _combo(v)))
    return out
