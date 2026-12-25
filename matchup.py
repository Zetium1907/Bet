"""🛡️ NBA rakip zaafı modeli (rol bazlı, test edilmiş).

Fikir: Bir takımın savunması her oyuncu tipine aynı şekilde zayıf değildir. Oyun kuruculara çok asist,
uzunlara çok ribaund yedirebilir. ESPN'in G/F/C etiketi kaba olduğu için oyuncular istatistiklerine göre
4 role ayrılır:
  PG = oyun kurucu (36 dk'da 6+ asist)   WG = şutör / kanat guard   FW = forvet   BG = uzun (pivot / 36 dk'da 10+ ribaund)

Rakip zaafı = o takıma karşı oynayan aynı roldeki oyuncuların dakika başı üretimi / ligdeki aynı rolün ortalaması.
Yakın maçlar daha ağırdır (yarı ömür), az dakika verisi ortalamaya çekilir.
Ayrıca: rakipte aynı roldeki düzenli oyuncu (24+ dk) eksikse ve rakip art arda ikinci maçındaysa.

TEST: Ligdeki tüm oyuncuların bu sezonki maçları tarih sırasıyla oynatılır. Her maç için yalnız O MAÇTAN ÖNCEKİ veriyle
rakip zaafı hesaplanır ve oyuncunun temel tahmini (formül) bununla çarpılır. Etki gücü (α), yarı ömür, ortalamaya
çekme, eksik savunmacı (β) ve yorgunluk (γ) etkisi sezonun ilk %70'inde seçilir; son %30'da 'zaafsız' tahminle yarıştırılır.
Bir istatistikte iyileştirmiyorsa o istatistikte rakip zaafı kullanılmaz (α = 0).
"""
from __future__ import annotations

__version__ = "v35"

import json
import math
import time

import numpy as np

from espn import CACHE

ROLES = ("PG", "WG", "FW", "BG")
RNAME = {"PG": "oyun kuruculara", "WG": "şutör/kanat guardlara", "FW": "forvetlere", "BG": "uzunlara"}
RSHORT = {"PG": "Oyun kurucu", "WG": "Şutör/kanat", "FW": "Forvet", "BG": "Uzun"}
DST = ("PTS", "REB", "AST", "3PM")
SN = {"PTS": "sayı", "REB": "ribaund", "AST": "asist", "3PM": "üçlük", "PRA": "sayı+rib+ast"}
MODEL = CACHE / "nba_matchup.json"
HL_GRID = (21.0, 45.0, 400.0)       # gün
K_GRID = (300.0, 800.0, 2000.0)     # dakika (ortalamaya çekme gücü)
A_GRID = tuple(np.round(np.arange(0, 2.01, 0.25), 2))
B_GRID = (0.0, 0.02, 0.04, 0.06, 0.08)
G_GRID = (0.0, 0.015, 0.03, 0.045)


def _poscat(p):
    p = (p or "").upper()
    if "C" in p:
        return "C"
    if "F" in p:
        return "F"
    return "G"


def role_of(pos, rows):
    """Oyuncunun rolü: ESPN mevkisi + 36 dakikalık üretimi."""
    m = sum(r.get("MIN", 0) for r in rows or [])
    pc = _poscat(pos)
    if m < 120:
        return {"G": "WG", "F": "FW", "C": "BG"}[pc]
    a36 = sum(r.get("AST", 0) for r in rows) * 36 / m
    r36 = sum(r.get("REB", 0) for r in rows) * 36 / m
    t36 = sum(r.get("3PM", 0) for r in rows) * 36 / m
    if pc == "C" or (r36 >= 10.0 and a36 < 6.0):
        return "BG"
    if a36 >= 6.0:
        return "PG"
    if pc == "G" or t36 >= 2.3:
        return "WG"
    return "FW"


# ------------------------------------------------------------------ veri hazırlığı
def _prep(league):
    """→ satırlar (tarih sırası), roller, takım maç takvimi, eksik düzenli oyuncu sayıları."""
    import nbaml
    players, pos = league["players"], league.get("pos") or {}
    roles = {pid: role_of(pos.get(pid), rows) for pid, rows in players.items()}
    rows = []
    for pid, rs in players.items():
        prior = []
        for r in rs:
            if not r.get("team") or not r.get("opp"):
                prior.append(r)
                continue
            base = {}
            for k in DST + ("PRA",):
                f = nbaml.feats(prior, k, r["home"], r["_d"]) if len(prior) >= 3 else None
                base[k] = nbaml.current_formula(f) if f is not None else None
            sh = {k: (sum(x[k] for x in prior[-15:]) / len(prior[-15:])) if prior else 0.0 for k in ("PTS", "REB", "AST")}
            sd15 = {k: float(np.std([x[k] for x in prior[-15:]])) if len(prior) >= 3 else None for k in DST + ("PRA",)}
            mavg = sum(x["MIN"] for x in prior) / len(prior) if prior else 0.0
            rows.append({"pid": pid, "role": roles[pid], "team": r["team"], "opp": r["opp"], "eid": r.get("eid") or "",
                         "t": r["_d"].timestamp() / 86400.0, "MIN": r["MIN"], "y": {k: r[k] for k in DST + ("PRA",)},
                         "base": base, "sh": sh, "sd15": sd15, "mavg": mavg})
            prior.append(r)
    rows.sort(key=lambda x: x["t"])
    # takım maç takvimi ve düzenli oyuncu eksikliği
    games = {}
    for x in rows:
        games.setdefault(x["team"], {}).setdefault(x["eid"], {"t": x["t"], "pl": {}})["pl"][x["pid"]] = x["MIN"]
    miss, prev_t = {}, {}
    for tm, gs in games.items():
        hist = []  # (t, {pid: min})
        for eid, g in sorted(gs.items(), key=lambda kv: kv[1]["t"]):
            last10 = hist[-10:]
            cnt = {}
            for _, pl in last10:
                for p_, mn in pl.items():
                    c = cnt.setdefault(p_, [0, 0.0])
                    c[0] += 1
                    c[1] += mn
            regs = [p_ for p_, (n, mt) in cnt.items() if n >= 6 and mt / n >= 24]
            m_ = {r_: 0 for r_ in ROLES}
            for p_ in regs:
                if p_ not in g["pl"]:
                    m_[roles.get(p_, "FW")] += 1
            miss[(tm, eid)] = m_
            prev_t[(tm, eid)] = hist[-1][0] if hist else None
            hist.append((g["t"], g["pl"]))
    # rakip takımın aynı maçtaki eksikleri / dinlenmesi
    for x in rows:
        key = (x["opp"], x["eid"])
        x["omiss"] = (miss.get(key) or {}).get(x["role"], 0)
        pt = prev_t.get(key)
        x["ob2b"] = 1.0 if pt is not None and x["t"] - pt < 1.3 else 0.0
    return rows, roles


def _factors(rows, hl, K):
    """Her satır için o maçtan önceki veriyle rol bazlı rakip zaafı çarpanı (stat başına)."""
    lam = math.log(2) / hl
    A, AM, L, LM = {}, {}, {}, {}
    Aall, AMall, Lall, LMall = {}, {}, {}, {}
    out = {k: np.ones(len(rows)) for k in DST}
    t_prev = None
    i = 0
    n = len(rows)
    while i < n:
        t0 = math.floor(rows[i]["t"])
        j = i
        while j < n and math.floor(rows[j]["t"]) == t0:
            j += 1
        if t_prev is not None:  # zaman ağırlığı: eski maçlar sönümlenir
            dec = math.exp(-lam * (t0 - t_prev))
            for dct in (A, AM, L, LM, Aall, AMall, Lall, LMall):
                for kk in dct:
                    dct[kk] *= dec
        t_prev = t0
        for q in range(i, j):  # önce tahmin (yalnız geçmiş veri) …
            x = rows[q]
            o, r = x["opp"], x["role"]
            m = AM.get((o, r), 0.0)
            for k in DST:
                br = L.get((r, k), 0.0) / max(LM.get(r, 0.0), 1e-9)
                if br <= 0 or m <= 0:
                    continue
                raw = (A.get((o, r, k), 0.0) / m) / br
                if k == "PTS":  # genel sayı savunması maçın beklenen skorunda var: yalnız rol farkı
                    ball = Lall.get(k, 0.0) / max(LMall.get("m", 0.0), 1e-9)
                    oall = (Aall.get((o, k), 0.0) / max(AMall.get(o, 0.0), 1e-9)) / max(ball, 1e-9)
                    raw = raw / max(oall, 1e-6) if oall > 0 else raw
                out[k][q] = 1 + (raw - 1) * m / (m + K)
        for q in range(i, j):  # … sonra bu günün maçlarını ekle
            x = rows[q]
            o, r, mn = x["opp"], x["role"], x["MIN"]
            AM[(o, r)] = AM.get((o, r), 0.0) + mn
            LM[r] = LM.get(r, 0.0) + mn
            AMall[o] = AMall.get(o, 0.0) + mn
            LMall["m"] = LMall.get("m", 0.0) + mn
            for k in DST:
                v = x["y"][k]
                A[(o, r, k)] = A.get((o, r, k), 0.0) + v
                L[(r, k)] = L.get((r, k), 0.0) + v
                Aall[(o, k)] = Aall.get((o, k), 0.0) + v
                Lall[k] = Lall.get(k, 0.0) + v
        i = j
    for k in DST:
        out[k] = np.clip(out[k], 0.80, 1.20)
    return out


def _tables(rows, roles, hl, K, now_t):
    """Bugün için takım × rol tabloları (tüm veri, zaman ağırlıklı)."""
    lam = math.log(2) / hl
    A, AM, L, LM, Aall, AMall, Lall, LMall, N = {}, {}, {}, {}, {}, {}, {}, {}, {}
    for x in rows:
        w = math.exp(-lam * (now_t - x["t"]))
        o, r, mn = x["opp"], x["role"], x["MIN"] * w
        AM[(o, r)] = AM.get((o, r), 0.0) + mn
        LM[r] = LM.get(r, 0.0) + mn
        AMall[o] = AMall.get(o, 0.0) + mn
        LMall["m"] = LMall.get("m", 0.0) + mn
        N.setdefault(o, set()).add(x["eid"])
        for k in DST:
            v = x["y"][k] * w
            A[(o, r, k)] = A.get((o, r, k), 0.0) + v
            L[(r, k)] = L.get((r, k), 0.0) + v
            Aall[(o, k)] = Aall.get((o, k), 0.0) + v
            Lall[k] = Lall.get(k, 0.0) + v
    out = {}
    for o in AMall:
        tab = {"n": len(N.get(o, ()))}
        for r in ROLES:
            m = AM.get((o, r), 0.0)
            tab[r] = {}
            for k in DST:
                br = L.get((r, k), 0.0) / max(LM.get(r, 0.0), 1e-9)
                raw = (A.get((o, r, k), 0.0) / m) / br if m > 0 and br > 0 else 1.0
                if k == "PTS":
                    ball = Lall.get(k, 0.0) / max(LMall.get("m", 0.0), 1e-9)
                    oall = (Aall.get((o, k), 0.0) / max(AMall.get(o, 0.0), 1e-9)) / max(ball, 1e-9)
                    raw = raw / max(oall, 1e-6) if oall > 0 else raw
                tab[r][k] = float(np.clip(1 + (raw - 1) * m / (m + K), 0.80, 1.20))
        out[o] = tab
    return out


# ------------------------------------------------------------------ test + ayar
def run(league, progress=None):
    rows, roles = _prep(league)
    if len(rows) < 3000:
        return {"error": f"yetersiz veri ({len(rows)} maç satırı)"}
    ok = [i for i, x in enumerate(rows) if x["MIN"] >= 8]
    cut_t = rows[ok[int(len(ok) * 0.7)]]["t"]
    tr = np.array([rows[i]["t"] < cut_t for i in ok])
    om = np.array([rows[i]["omiss"] for i in ok], float)
    ob = np.array([rows[i]["ob2b"] for i in ok], float)
    fac = {}
    for a, hl in enumerate(HL_GRID):
        for b, K in enumerate(K_GRID):
            if progress:
                progress(0.1 + 0.8 * (a * len(K_GRID) + b) / (len(HL_GRID) * len(K_GRID)), f"rakip zaafı testi {a * len(K_GRID) + b + 1}/9")
            f = _factors(rows, hl, K)
            fac[(hl, K)] = {k: f[k][ok] for k in DST}
    res = {}
    for k in DST + ("PRA",):
        base = np.array([rows[i]["base"][k] if rows[i]["base"][k] is not None else np.nan for i in ok], float)
        y = np.array([rows[i]["y"][k] for i in ok], float)
        valid = ~np.isnan(base)
        if k == "PRA":
            sh = np.array([[rows[i]["sh"]["PTS"], rows[i]["sh"]["REB"], rows[i]["sh"]["AST"]] for i in ok], float)
            den = np.maximum(sh.sum(axis=1), 1e-6)
        best = None
        for (hl, K), fk in fac.items():
            if k == "PRA":
                f = (sh[:, 0] * fk["PTS"] + sh[:, 1] * fk["REB"] + sh[:, 2] * fk["AST"]) / den
            else:
                f = fk[k]
            f = np.clip(np.where(np.isfinite(f) & (f > 0), f, 1.0), 0.8, 1.2)
            lf = np.log(f)
            for al in A_GRID:
                fa = np.exp(al * lf)
                for be in B_GRID:
                    for ga in G_GRID:
                        p = base * fa * (1 + be * om) * (1 + ga * ob)
                        m_ = valid & tr
                        e = float(np.sqrt(np.mean((p[m_] - y[m_]) ** 2)))
                        if best is None or e < best[0]:
                            best = (e, hl, K, float(al), be, ga)
        _, hl, K, al, be, ga = best
        fk = fac[(hl, K)]
        f = ((sh[:, 0] * fk["PTS"] + sh[:, 1] * fk["REB"] + sh[:, 2] * fk["AST"]) / den) if k == "PRA" else fk[k]
        f = np.clip(np.where(np.isfinite(f) & (f > 0), f, 1.0), 0.8, 1.2)
        te = valid & ~tr
        p0 = base[te]
        p1 = base[te] * np.exp(al * np.log(f[te])) * (1 + be * om[te]) * (1 + ga * ob[te])
        r0 = float(np.sqrt(np.mean((p0 - y[te]) ** 2)))
        r1 = float(np.sqrt(np.mean((p1 - y[te]) ** 2)))
        use = r1 < r0 * 0.999
        res[k] = {"alpha": al if use else 0.0, "hl": hl, "K": K, "beta": be if use else 0.0, "gamma": ga if use else 0.0,
                  "rmse0": r0, "rmse1": r1, "gain": (1 - r1 / r0) * 100, "use": bool(use), "n_test": int(te.sum()),
                  "fit": {"alpha": al, "beta": be, "gamma": ga}}
    calib = _calibrate(rows, ok, tr, fac, res, om, ob)
    now_t = time.time() / 86400.0
    tables = {}
    for k in DST:
        p = res[k]
        tk = _tables(rows, roles, p["hl"], p["K"], now_t)
        for o, tab in tk.items():
            t_ = tables.setdefault(o, {"n": tab["n"], **{r: {} for r in ROLES}})
            for r in ROLES:
                t_[r][k] = tab[r][k]
    out = {"t": time.time(), "n_rows": len(ok), "params": res, "tables": tables, "roles": roles, "calib": calib}
    try:
        MODEL.write_text(json.dumps(out))
    except Exception:
        pass
    return out


def saved():
    try:
        return json.loads(MODEL.read_text())
    except Exception:
        return None


# ------------------------------------------------------------------ olasılık kalibrasyonu
STEP = {"PTS": 2.0, "REB": 1.0, "AST": 1.0, "3PM": 1.0, "PRA": 3.0}
C_GRID = tuple(np.round(np.arange(0.80, 1.51, 0.05), 2))
BIAS_GRID = tuple(np.round(np.arange(0.95, 1.051, 0.01), 2))
BINS = (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 1.01)


def _phi(x):
    from math import erf
    return 0.5 * (1 + np.vectorize(erf)(x / math.sqrt(2)))


def _bins(p, hit):
    out = []
    for lo, hi in zip(BINS[:-1], BINS[1:]):
        m = (p >= lo) & (p < hi)
        if m.sum() >= 30:
            out.append({"lo": lo, "hi": min(hi, 1.0), "n": int(m.sum()), "p": float(p[m].mean()), "hit": float(hit[m].mean())})
    return out


def _calibrate(rows, ok, tr, fac, res, om, ob):
    """Modelin 'üst' olasılıkları gerçekte ne kadar tutuyor? Yayılım (sd) çarpanı ve küçük sapma düzeltmesi seçilir.
    Uygulamadaki gibi: tahmin = formül × rakip zaafı, sd = son 15 maç sapması + oyun süresi belirsizliği.
    Çizgiler tahminin çevresinde (sitelerin çizgisine benzer) birkaç .5 değeri."""
    out = {}
    for k in DST + ("PRA",):
        P = res[k]
        fk = fac[(P["hl"], P["K"])]
        if k == "PRA":
            sh = np.array([[rows[i]["sh"]["PTS"], rows[i]["sh"]["REB"], rows[i]["sh"]["AST"]] for i in ok], float)
            f = (sh[:, 0] * fk["PTS"] + sh[:, 1] * fk["REB"] + sh[:, 2] * fk["AST"]) / np.maximum(sh.sum(axis=1), 1e-6)
        else:
            f = fk[k]
        f = np.clip(np.where(np.isfinite(f) & (f > 0), f, 1.0), 0.8, 1.2)
        base = np.array([rows[i]["base"][k] if rows[i]["base"][k] is not None else np.nan for i in ok], float)
        sd15 = np.array([rows[i]["sd15"][k] if rows[i]["sd15"][k] is not None else np.nan for i in ok], float)
        mavg = np.array([rows[i]["mavg"] for i in ok], float)
        y = np.array([rows[i]["y"][k] for i in ok], float)
        mu = base * f ** P["alpha"] * (1 + P["beta"] * om) * (1 + P["gamma"] * ob)
        valid = np.isfinite(mu) & np.isfinite(sd15) & (mu >= (0.8 if k == "3PM" else 1.5))
        sd0 = np.maximum.reduce([np.nan_to_num(sd15), np.sqrt(np.maximum(mu, 0.5)) * (1.0 if k in ("PTS", "PRA") else 0.9),
                                 np.full_like(mu, 0.8)])
        sd = np.sqrt(sd0 ** 2 + (mu / np.maximum(mavg, 8) * 4.5) ** 2)
        L, MU, SD, Y, TR = [], [], [], [], []
        for j in (-1, 0, 1):
            ln = np.floor(np.nan_to_num(mu)) + 0.5 + j * STEP[k]
            L.append(ln); MU.append(mu); SD.append(sd); Y.append((y > ln).astype(float)); TR.append(tr)
        L, MU, SD, Y, TR = (np.concatenate(v) for v in (L, MU, SD, Y, TR))
        V = np.concatenate([valid] * 3) & (L > 0)
        L, MU, SD, Y, TR = L[V], MU[V], SD[V], Y[V], TR[V]

        def prob(c, b):
            return np.clip(1 - _phi((L - MU * b) / (SD * c)), 1e-4, 1 - 1e-4)

        def ll(p, m):
            return float(-np.mean(Y[m] * np.log(p[m]) + (1 - Y[m]) * np.log(1 - p[m])))
        p0 = prob(1.0, 1.0)
        best = min(((ll(prob(c, b), TR), c, b) for c in C_GRID for b in BIAS_GRID), key=lambda x: x[0])
        _, c, b = best
        p1 = prob(c, b)
        te = ~TR
        l0, l1 = ll(p0, te), ll(p1, te)
        use = l1 < l0 * 0.999
        out[k] = {"c": float(c) if use else 1.0, "b": float(b) if use else 1.0, "use": bool(use), "ll0": l0, "ll1": l1,
                  "n": int(te.sum()), "before": _bins(p0[te], Y[te]), "after": _bins((p1 if use else p0)[te], Y[te])}
    return out


# ------------------------------------------------------------------ maç günü kullanımı
def factor(model, pl, k, opp_abbr, opp_profiles=None, is_out=None):
    """Oyuncunun bu maçtaki rakip zaafı çarpanı + açıklamalar. model yoksa (1, [])."""
    if not model:
        return 1.0, []
    tab = (model.get("tables") or {}).get(opp_abbr)
    role = (model.get("roles") or {}).get(str(pl.get("id"))) or role_of(pl.get("pos"), pl.get("rows"))
    P = model.get("params") or {}
    f, notes = 1.0, []
    if tab:
        if k == "PRA":
            w = {kk: max((pl.get(kk) or {}).get("season", 0), 0) for kk in ("PTS", "REB", "AST")}
            v = sum(w[kk] * tab[role][kk] for kk in w) / (sum(w.values()) or 1)
            v = v ** P.get("PRA", {}).get("alpha", 0)
        else:
            v = tab[role][k] ** P.get(k, {}).get("alpha", 0)
        f *= v
        if abs(v - 1) >= 0.025:
            notes.append(f"rakip {RNAME[role]} {SN[k]} {'yediriyor' if v > 1 else 'yedirmiyor'} {(v - 1) * 100:+.0f}%")
    pk = P.get(k, {})
    if opp_profiles and is_out and pk.get("beta"):
        gone = [p for p in opp_profiles if is_out(p) and (p.get("MIN") or 0) >= 24 and (p.get("days_off") or 99) < 12
                and ((model.get("roles") or {}).get(str(p.get("id"))) or role_of(p.get("pos"), p.get("rows"))) == role]
        if gone:
            b = 1 + pk["beta"] * len(gone)
            f *= b
            notes.append(f"rakipte {gone[0]['name']} yok {(b - 1) * 100:+.0f}%")
    if opp_profiles and pk.get("gamma"):
        offs = [p.get("days_off") for p in opp_profiles if p.get("days_off") is not None and (p.get("MIN") or 0) >= 12]
        if offs and min(offs) < 1.3:
            f *= 1 + pk["gamma"]
            notes.append(f"rakip B2B {pk['gamma'] * 100:+.0f}%")
    return max(0.82, min(1.18, f)), notes


def weakness(model, abbr, top=5):
    """Takımın rol bazlı zaafları (yalnız testte işe yarayan istatistikler): [(etki, metin)]"""
    tab = (model or {}).get("tables", {}).get(abbr)
    if not tab:
        return []
    P = model.get("params") or {}
    out = []
    for r in ROLES:
        for k in DST:
            if not P.get(k, {}).get("alpha"):
                continue
            v = tab[r][k] ** P[k]["alpha"]
            if abs(v - 1) >= 0.03:
                out.append((abs(v - 1), v, f"{RNAME[r].capitalize()} %{abs(v - 1) * 100:.0f} {'fazla' if v > 1 else 'az'} {SN[k]}"))
    return sorted(out, reverse=True)[:top]
