"""Günün önerileri: seçim havuzu, 3 kombine kupon ve 10 maçlık sistem kuponları.

Özel pazarlar (iki yarıda 1.5 üst, iki takım da iki yarıda gol vb.) gol beklentisinin
yarılara bölünmesiyle (ilk yarı %45, ikinci yarı %55) hesaplanır. Bu pazarların oranı
ESPN'de yok: "tahmini oran" adil oranın %90'ıdır (tipik site marjı) ve sitede kontrol edilmelidir.
"""
from __future__ import annotations

__version__ = "v38"

import math
import re

import numpy as np
from itertools import combinations

H1 = 0.45  # golün ilk yarıya düşen payı
MARGIN = 0.90


def _p_ge(k, mu):
    return 1 - sum(math.exp(-mu) * mu**i / math.factorial(i) for i in range(k))


def special_markets(lam, mat=None, share=None):
    """Yarı bazlı ve birleşik pazarlar: {ad: olasılık}. share = golün ilk yarıya düşen payı (yoksa %45)."""
    lh, la = lam
    s1 = share or H1
    h1, a1, h2, a2 = lh * s1, la * s1, lh * (1 - s1), la * (1 - s1)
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
    if match.get("lam"):
        register_match(match["id"], match["lam"], match.get("share"))
    return {"Maç": match["label"], "mid": match["id"], "lg": match.get("lg"), "Saat": match["time"], "Spor": sport, "ko": match.get("ko"),
            "lam": match.get("lam"), "share": match.get("share"), "bt": match.get("bt"), "k11": match.get("k11")}


def candidates(match, recs, extra, conf, sport="⚽", tstat=None, allow_asian=False):
    """Bir maçın tüm seçimleri: gerçek oranlı olanlar + özel/istatistik pazarları (tahmini oran)."""
    out = []
    for r in recs:
        if not r.get("Olasılık") or ("Asya" in r["Bahis"] and not allow_asian):
            continue  # iade/yarım sonuç ihtimali olan çizgiler kupona uygun değil (deftere eklenebilir)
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


def fprop_candidates(match, sels, conf=0.6):
    """⚽ oyuncu bahisleri (şut / isabetli şut / gol): oran kaynakta yok → asgari oranla karşılaştırılır."""
    out = []
    for t in sels or []:
        out.append({**_base(match, "⚽"), "Bahis": t["Bahis"], "kod": t["kod"], "p": t["p"], "Oran": round(max(1.02, MARGIN / t["p"]), 2),
                    "Gerçek": False, "Site": "tahmini", "Değer": None, "Yıldız": t.get("Yıldız"), "Güven": conf, "Tür": "fprop",
                    "kat": "oyuncu", "k11": t.get("ilk11")})
    return out


def prop_candidates(match, props):
    out = []
    for r in props:
        if not r.get("Gerçek çizgi"):
            continue  # uydurma çizgiyle kupon yok
        out.append({**_base(match, "🏀"), "Bahis": f"{r['Oyuncu']} ({r['Takım']}) {r['İstatistik']} {r['Seçim']} {r['Çizgi']:g}",
                    "kod": ("PP", r["pid"], r["İstatistik"], r["Seçim"], r["Çizgi"]), "p": r["Olasılık"], "Oran": r["Oran"],
                    "Gerçek": r["Gerçek çizgi"], "Site": r["Site"], "Değer": r["Değer"], "Yıldız": r["Yıldız"], "Güven": 0.65,
                    "Tür": "prop", "pid": r["pid"], "hit": r["Son 10"], "f": r.get("f"), "Tahmin": r["Tahmin"], "sd": r["sd"],
                    "Oyuncu": r["Oyuncu"], "İst": r["İstatistik"]})
    return out


MIN_EDGE = 0.05  # profesyonel eşik: değer en az %5


def _real(c, min_edge=MIN_EDGE):
    return c["Gerçek"] and c.get("Tür") in ("ana", "prop") and c.get("Değer") is not None and c["Değer"] >= min_edge and c["p"] >= 0.30


def must_play(pool, fit=None, n=3):
    """💎 Israrla önerilen: en sıkı süzgeç. Gerçek oran, değer %6–25 (daha büyüğü çoğu zaman hatalı/eski orandır),
    olasılık ≥ %45, analiz güveni yüksek, futbolda maç senaryosuyla uyumlu. Her maçtan en fazla bir seçim."""
    best = {}
    for x in pool:
        if x.get("Tür") != "ana" or not _real(x, 0.06) or x["Değer"] > 0.25 or x["p"] < 0.45 or x.get("bt") == "değer yok":
            continue
        g = x.get("Güven") or 0
        if (x["Spor"] == "⚽" and g < 0.70) or (x["Spor"] == "🏀" and (g < 0.60 or x["Değer"] < 0.07)):
            continue
        if fit and x["Spor"] == "⚽" and fit(x) != "✓":
            continue
        sc = x["Değer"] * g * math.sqrt(x["p"])
        if x["mid"] not in best or sc > best[x["mid"]][0]:
            best[x["mid"]] = (sc, x)
    return [x for _, x in sorted(best.values(), key=lambda t: -t[0])[:n]]


def top_picks(pool, n=10):
    """Tekli değer bahisleri: gerçek oran, değer ≥ %5, her maçtan en değerli tek seçim."""
    best = {}
    for c in pool:
        if _real(c) and (c["mid"] not in best or c["Değer"] > best[c["mid"]]["Değer"]):
            best[c["mid"]] = c
    return sorted(best.values(), key=lambda c: -c["Değer"])[:n]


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


def _r(reg, pool, sel=None):
    """Tutarlılık kaydı: önce seçilenleri ekle, sonra havuzu süz."""
    if reg is None:
        return pool
    if sel:
        reg.add(sel)
    return reg.filter(pool)


def kombine(pool, reg=None):
    """Profesyonel kombineler: yalnız gerçek oran, en fazla 2-3 maç, beklenen değeri pozitif."""
    out = []
    pool = _r(reg, pool)
    v2 = _greedy(pool, lambda c: c["Değer"], 2, None, lambda c: _real(c))
    if len(v2) == 2:
        out.append(("2'li değer kombinesi", "Günün en değerli iki seçimi (farklı maçlar, ikisi de değer ≥ %5).", _combo(v2)))
        pool = _r(reg, pool, v2)
    g2 = _greedy(pool, lambda c: c["p"], 2, None, lambda c: _real(c, 0.0) and c["p"] >= 0.62)
    if len(g2) == 2:
        out.append(("Güvenli 2'li", "Olasılığı en yüksek, beklenen değeri eksi olmayan iki seçim.", _combo(g2)))
        pool = _r(reg, pool, g2)
    v3 = _greedy(pool, lambda c: c["Değer"], 3, None, lambda c: _real(c, 0.07))
    if len(v3) == 3:
        out.append(("3'lü değer kombinesi", "Üç seçim de değer ≥ %7. Daha riskli, daha yüksek oran.", _combo(v3)))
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
STAT_GROUPS = [("Korner kuponu", ("corners",)), ("Kart & faul kuponu", ("cards", "fouls")), ("Şut & isabetli şut kuponu", ("total", "on")),
               ("Kaleci kurtarışı kuponu", ("saves",))]
STAT_MAX_P = 1.02 / 1.40  # asgari oranı 1.40'ın altına düşen seçimler kupona girmez


def stat_coupons(pool, n=4, reg=None):
    out = []
    for title, kats in STAT_GROUPS:
        pool = _r(reg, pool)
        cand = [c for c in pool if c.get("Tür") == "ist" and c.get("kat") in kats and 0.55 <= c["p"] <= STAT_MAX_P
                and c["kod"][-2] in ("Ü", "Üst")]  # değersiz kesin çizgiler yok
        sel = _greedy(cand, lambda c: c["p"] * (0.8 + 0.2 * c["Güven"]) + 0.03 * c["Oran"], n)
        if len(sel) >= 2:
            out.append((title, _combo(sel)))
            _r(reg, pool, sel)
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


def prop_coupons(pool, reg=None):
    """Oyuncu kuponları YALNIZ sitenin gerçek çizgisiyle ve değer ≥ %5 olan seçimlerle, en fazla 2 seçim, farklı maçlardan.
    Uydurma çizgili (sezon ortalaması) seçimler kupona girmez: geçmişte en çok kaybettiren tür buydu."""
    props = [c for c in _r(reg, pool) if c.get("Tür") == "prop" and c["Gerçek"] and (c["Değer"] or 0) >= 0.05 and c["p"] >= 0.5]
    out = []
    best = sorted(props, key=lambda c: -(c["Değer"] or 0))
    singles = []
    for c in best:
        if c["mid"] not in {x["mid"] for x in singles}:
            singles.append(c)
    if len(singles) >= 2:
        out.append(("Değer oyuncu ikilisi", "Sitenin çizgisine göre değeri en yüksek iki seçim, farklı maçlardan.", _combo(singles[:2])))
    return out


# =================================================================== TUTARLILIK
# Her maç için gol dağılımı yarı yarı modellenir (ilk yarı / ikinci yarı, ev / dep). İki seçimin birlikte tutma
# olasılığı P(A∩B), bağımsız olsalardı beklenecek P(A)·P(B)'den belirgin düşükse seçimler birbirine TERS'tir
# (ör. "3.5 Alt" ile "iki yarı da 1.5 Üst"). Bir maç için bir kez yön seçildiyse, sonraki kuponlar o yöne ters
# seçim alamaz. İstatistik pazarları (şut/korner) ve NBA için yön kuralları kullanılır.
MATCH = {}  # mid -> {"lam": (lh, la), "share": ilk yarı payı}
_GRID = {}


_MASK = {}   # (mid, kod) -> bool dizisi
_CONF = {}   # (mid, kodA, kodB) -> çelişki sonucu


def register_match(mid, lam, share=None):
    if not lam:
        return
    new = {"lam": tuple(round(x, 4) for x in lam), "share": round(share or H1, 4)}
    if MATCH.get(mid) == new:
        return
    MATCH[mid] = new
    _GRID.pop(mid, None)
    for d in (_MASK, _CONF):
        for k in [k for k in d if k[0] == mid]:
            d.pop(k, None)


def _grid(mid, sel=None):
    if mid not in MATCH and sel and sel.get("lam"):
        register_match(mid, sel["lam"], sel.get("share"))
    if mid in _GRID:
        return _GRID[mid]
    m = MATCH.get(mid)
    if not m:
        return None
    lh, la = m["lam"]
    s = m["share"]
    pois = lambda k, l: math.exp(-l) * l**k / math.factorial(k)
    N = 6
    ph1 = [pois(k, lh * s) for k in range(N)]
    pa1 = [pois(k, la * s) for k in range(N)]
    ph2 = [pois(k, lh * (1 - s)) for k in range(N)]
    pa2 = [pois(k, la * (1 - s)) for k in range(N)]
    g = [(ph1[a] * pa1[b] * ph2[c] * pa2[d], a, b, c, d) for a in range(N) for b in range(N) for c in range(N) for d in range(N)]
    g = [x for x in g if x[0] > 1e-7]
    arr = np.array(g)
    arr[:, 0] /= arr[:, 0].sum()
    _GRID[mid] = arr  # sütunlar: olasılık, İY ev, İY dep, 2Y ev, 2Y dep
    return arr


def _mask(mid, kod, f):
    key = (mid, kod)
    m = _MASK.get(key)
    if m is None:
        g = _GRID[mid]
        m = np.fromiter((bool(f(int(a), int(b), int(c), int(d))) for a, b, c, d in g[:, 1:]), dtype=bool, count=len(g))
        _MASK[key] = m
    return m


_SPC = {
    "İY 0.5 Üst": lambda a, b, c, d: a + b >= 1, "İY 1.5 Üst": lambda a, b, c, d: a + b >= 2, "2Y 1.5 Üst": lambda a, b, c, d: c + d >= 2,
    "İki yarıda da gol olur": lambda a, b, c, d: a + b >= 1 and c + d >= 1,
    "İki yarı da 1.5 Üst": lambda a, b, c, d: a + b >= 2 and c + d >= 2,
    "İY KG Var": lambda a, b, c, d: a >= 1 and b >= 1, "2Y KG Var": lambda a, b, c, d: c >= 1 and d >= 1,
    "İki takım da iki yarıda gol atar": lambda a, b, c, d: min(a, b, c, d) >= 1,
    "Ev iki yarıda da gol atar": lambda a, b, c, d: a >= 1 and c >= 1, "Dep iki yarıda da gol atar": lambda a, b, c, d: b >= 1 and d >= 1,
    "2. yarı daha gollü": lambda a, b, c, d: c + d > a + b,
    "KG Var & 2.5 Üst": lambda a, b, c, d: a + c >= 1 and b + d >= 1 and a + b + c + d >= 3,
    "1 & 1.5 Üst": lambda a, b, c, d: a + c > b + d and a + b + c + d >= 2, "2 & 1.5 Üst": lambda a, b, c, d: b + d > a + c and a + b + c + d >= 2,
}


def goal_event(kod):
    """Gol pazarı → (ilk yarı ev, ilk yarı dep, ikinci yarı ev, ikinci yarı dep) üzerinde koşul. Gol pazarı değilse None."""
    if not kod:
        return None
    t = kod[0]
    simple = {"1": lambda a, b, c, d: a + c > b + d, "X": lambda a, b, c, d: a + c == b + d, "2": lambda a, b, c, d: a + c < b + d,
              "1X": lambda a, b, c, d: a + c >= b + d, "X2": lambda a, b, c, d: a + c <= b + d, "12": lambda a, b, c, d: a + c != b + d,
              "KG Var": lambda a, b, c, d: a + c >= 1 and b + d >= 1, "KG Yok": lambda a, b, c, d: a + c == 0 or b + d == 0}
    if t in simple:
        return simple[t]
    if t in ("Ü", "A"):
        x = float(kod[1])
        return (lambda a, b, c, d: a + b + c + d > x) if t == "Ü" else (lambda a, b, c, d: a + b + c + d < x)
    if t == "SPC":
        return _SPC.get(kod[1]) or simple.get(kod[1])
    return None


def _goal_dir(mid, f, kod=None):
    """Seçim tutarsa beklenen toplam gol nasıl değişir: +1 daha gollü, −1 daha az gollü, 0 nötr."""
    g = _grid(mid)
    if g is None or not f:
        return 0
    m = _mask(mid, kod, f) if kod else np.fromiter((bool(f(*map(int, x))) for x in g[:, 1:]), dtype=bool, count=len(g))
    p = g[:, 0]
    pa = p[m].sum()
    if pa <= 0:
        return 0
    tot = g[:, 1:].sum(axis=1)
    e_all = (p * tot).sum()
    e_a = (p[m] * tot[m]).sum() / pa
    return 1 if e_a - e_all > 0.25 else (-1 if e_a - e_all < -0.25 else 0)


def _stat_dir(kod):
    if kod and kod[0] == "TS":
        _, side, k, ou, ln = kod
    elif kod and kod[0] == "MS":
        _, k, ou, ln = kod
    else:
        return None
    if k == "cards":
        return 0
    return 1 if ou == "Ü" else -1


def _nba_dir(kod):
    if not kod:
        return None
    if kod[0] == "TOT":
        return 1 if kod[1] == "Ü" else -1
    if kod[0] == "PP" and kod[2] in ("PTS", "PRA", "3PM"):
        return 1 if kod[3] == "Üst" else -1
    return None


def conflict(a, b):
    """İki seçim aynı maçta birbirine ters mi? (gerekçe metni ya da None) — sonuç önbelleğe alınır."""
    if a["mid"] != b["mid"]:
        return None
    ka, kb = tuple(a.get("kod") or ()), tuple(b.get("kod") or ())
    if ka == kb:
        return None
    key = (a["mid"], ka, kb)
    if key in _CONF:
        return _CONF[key]
    r = _conflict(a, b, ka, kb)
    _CONF[key] = r
    return r


def _conflict(a, b, ka, kb):
    if a["Spor"] == "🏀":
        if ka and kb and ka[0] == "PP" and kb[0] == "PP" and ka[1] == kb[1] and ka[3] != kb[3]:
            return "aynı oyuncu için üst ve alt"
        da, db = _nba_dir(ka), _nba_dir(kb)
        if da and db and da != db and "TOT" in (ka[0], kb[0]):
            return "maç toplamı ile oyuncu sayısı ters yönde"
        return None
    fa, fb = goal_event(ka), goal_event(kb)
    g = _grid(a["mid"], a)
    if g is None:
        g = _grid(b["mid"], b)
    if fa and fb and g is not None:
        ma, mb = _mask(a["mid"], ka, fa), _mask(a["mid"], kb, fb)
        p = g[:, 0]
        pa, pb, pab = p[ma].sum(), p[mb].sum(), p[ma & mb].sum()
        if pa > 0 and pb > 0 and pab / (pa * pb) < 0.85:
            return f"birlikte tutma ihtimali düşük (%{pab * 100:.0f})"
        return None
    da = _goal_dir(a["mid"], fa, ka) if fa else _stat_dir(ka)
    db = _goal_dir(b["mid"], fb, kb) if fb else _stat_dir(kb)
    if da and db and da != db:
        return "biri gollü/baskılı, diğeri az gollü/sakin maç bekliyor"
    return None


class Consistency:
    """Kuponlar arası maç yönü kaydı: bir maç için seçilen yöne ters seçim sonraki kuponlara giremez."""

    def __init__(self):
        self.chosen = {}

    def ok(self, c):
        return all(conflict(c, x) is None for x in self.chosen.get(c["mid"], []))

    def add(self, sels):
        for c in sels:
            lst = self.chosen.setdefault(c["mid"], [])
            if all(tuple(x.get("kod") or ()) != tuple(c.get("kod") or ()) for x in lst):
                lst.append(c)

    def filter(self, pool):
        return [c for c in pool if self.ok(c)]


def scenario(lam, probs):
    """Maçın model senaryosu: gol seviyesi, taraf ve karşılıklı gol."""
    tot = sum(lam)
    lvl = "düşük gollü" if tot < 2.3 else ("orta gollü" if tot <= 2.9 else "yüksek gollü")
    d = probs["1"] - probs["2"]
    side = "ev sahibi net favori" if d > 0.25 else "ev sahibi hafif favori" if d > 0.08 else \
        "deplasman net favori" if d < -0.25 else "deplasman hafif favori" if d < -0.08 else "dengeli"
    return {"tot": tot, "level": lvl, "side": side, "btts": probs["KG Var"],
            "text": f"{lvl} (beklenen {tot:.1f} gol), {side}, karşılıklı gol %{probs['KG Var'] * 100:.0f}"}


def scenario_fit(sel, scen):
    """Seçim maç senaryosuyla uyumlu mu? → '✓' / '⚠️ ters' / ''"""
    if sel.get("Spor") != "⚽" or not scen:
        return ""
    kod = tuple(sel.get("kod") or ())
    f = goal_event(kod)
    if f and sel.get("lam"):
        _grid(sel["mid"], sel)
    d = _goal_dir(sel["mid"], f, kod) if f else _stat_dir(kod)
    want = 1 if scen["tot"] > 2.9 else (-1 if scen["tot"] < 2.3 else 0)
    if d and want and d != want:
        return "⚠️ ters"
    t = kod[0] if kod else ""
    if "net favori" in scen["side"]:
        fav_home = scen["side"].startswith("ev")
        if (fav_home and t in ("2", "X2")) or (not fav_home and t in ("1", "1X")):
            return "⚠️ ters"
    return "✓"
