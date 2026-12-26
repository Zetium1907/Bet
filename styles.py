"""⚽ Takım oyun tarzı + rakibe göre ayarlı istatistik modeli (şut, isabetli şut, korner, kaleci kurtarışı, kart, faul).

Model (her istatistik için ayrı):  beklenen = lig ortalaması(ev/dep) × takımın ÜRETME gücü × rakibin YEDİRME gücü × hakem (kart/faul)
- Tüm sezon maçları kullanılır (ESPN), yakın maçlar daha ağır (yarı ömür ~150 gün), az veri lig ortalamasına çekilir.
- Böylece "son 4 maçta kolay rakiplerle oynadı" yanılgısı düzelir: 10 korneri zayıf rakibe karşı mı, güçlüye karşı mı attı ayrılır.
- Hakem: aynı modelin içinde kart ve faul çarpanı (takımların sertliği ayrıldıktan sonra kalan hakem etkisi).
- Oyun tarzı: topa sahip olma, orta, uzun top, pres (müdahale+top kapma), faul → etiketler ve 'tarz çatışması' yorumu.
  Topa sahip olma farkının şut/korner üzerindeki EK etkisi test edilir; yalnız tahmini iyileştirirse kullanılır.

TEST (⚙️ Diğer → 🔬 Model testi): Sezon tarih sırasıyla oynatılır, her hafta yalnız o haftadan önceki maçlarla model kurulur ve
haftanın maçları tahmin edilir. Eski yöntemle (iki takımın son maç ortalamaları) yarıştırılır; dağılım genişliği (phi) de buradan ölçülür.
"""
from __future__ import annotations

__version__ = "v36"

import json
import math
import time
from datetime import datetime

import numpy as np

import espn
from espn import CACHE

STATS = ("total", "on", "corners", "saves", "cards", "fouls")
SNAME = {"total": "şut", "on": "isabetli şut", "corners": "korner", "saves": "kaleci kurtarışı", "cards": "kart", "fouls": "faul"}
STYLE = ("poss", "crosses", "longb", "passes", "inter", "tack", "fouls", "total", "on", "corners")
REF_STATS = ("cards", "fouls")
EVAL = CACHE / "style_eval.json"
PHI_DEFAULT = {"total": 1.6, "on": 1.4, "saves": 1.3, "corners": 1.6, "cards": 1.4, "fouls": 1.5}


def _ts(iso):
    d = espn.local_dt(iso)
    return d.timestamp() / 86400.0 if d else None


def observations(scan):
    """Lig taraması → takım-maç gözlemleri (her maç iki satır)."""
    obs = []
    for r in scan or []:
        bx = r.get("box")
        t = _ts(r.get("date"))
        if not bx or "home" not in bx or "away" not in bx or t is None:
            continue
        for side, opp, tm, op, home in (("home", "away", r["h"], r["a"], 1), ("away", "home", r["a"], r["h"], 0)):
            y = {k: bx[side].get(k) for k in STATS}
            obs.append({"t": t, "tm": tm, "op": op, "home": home, "y": y, "ref": r.get("ref"),
                        "st": {k: bx[side].get(k) for k in STYLE}, "ost": {k: bx[opp].get(k) for k in STYLE},
                        "g": r["hg"] if home else r["ag"], "mid": f"{r.get('date')}{r['h']}"})
    obs.sort(key=lambda o: o["t"])
    return obs


def fit(obs, now_t=None, hl=150.0, K=4.0, refK=6.0, iters=12):
    """Üretme (A) / yedirme (D) / hakem (R) çarpanları, istatistik başına."""
    now_t = now_t if now_t is not None else (obs[-1]["t"] if obs else 0)
    model = {"stats": {}, "n": {}, "t": now_t}
    for o in obs:
        model["n"][o["tm"]] = model["n"].get(o["tm"], 0) + 1
    for s in STATS:
        rows = [o for o in obs if o["y"].get(s) is not None and o["t"] <= now_t]
        if len(rows) < 40:
            continue
        w = np.array([0.5 ** ((now_t - o["t"]) / hl) for o in rows])
        y = np.array([float(o["y"][s]) for o in rows])
        hm = np.array([o["home"] for o in rows])
        m = {1: float((w * y)[hm == 1].sum() / max(w[hm == 1].sum(), 1e-9)), 0: float((w * y)[hm == 0].sum() / max(w[hm == 0].sum(), 1e-9))}
        mv = np.where(hm == 1, m[1], m[0])
        tms = sorted({o["tm"] for o in rows} | {o["op"] for o in rows})
        ix = {t: i for i, t in enumerate(tms)}
        ti = np.array([ix[o["tm"]] for o in rows])
        oi = np.array([ix[o["op"]] for o in rows])
        use_ref = s in REF_STATS
        refs = sorted({o["ref"] for o in rows if o.get("ref")}) if use_ref else []
        rx = {r: i for i, r in enumerate(refs)}
        ri = np.array([rx.get(o.get("ref"), -1) for o in rows]) if use_ref else np.full(len(rows), -1)
        A, D, R = np.ones(len(tms)), np.ones(len(tms)), np.ones(max(1, len(refs)))
        mbar = float((m[0] + m[1]) / 2)
        for _ in range(iters):
            rr = np.where(ri >= 0, R[np.maximum(ri, 0)], 1.0)
            base = w * mv * D[oi] * rr
            A = (np.bincount(ti, w * y, len(tms)) + K * mbar) / (np.bincount(ti, base, len(tms)) + K * mbar)
            base = w * mv * A[ti] * rr
            D = (np.bincount(oi, w * y, len(tms)) + K * mbar) / (np.bincount(oi, base, len(tms)) + K * mbar)
            if use_ref and refs:
                base = w * mv * A[ti] * D[oi]
                msk = ri >= 0
                R = (np.bincount(ri[msk], (w * y)[msk], len(refs)) + refK * 2 * mbar) / \
                    (np.bincount(ri[msk], base[msk], len(refs)) + refK * 2 * mbar)
                R = R / np.exp(np.mean(np.log(R)))
            gA, gD = np.exp(np.mean(np.log(A))), np.exp(np.mean(np.log(D)))
            A, D = A / gA, D / gD
        rn = np.bincount(ri[ri >= 0], minlength=len(refs)) if use_ref and refs else []
        model["stats"][s] = {"m": m, "A": {t: float(A[i]) for t, i in ix.items()}, "D": {t: float(D[i]) for t, i in ix.items()},
                             "R": {r: float(R[i]) for r, i in rx.items()}, "Rn": {r: int(rn[i]) // 2 for r, i in rx.items()} if refs else {}}
    return model


def _ref_key(model, name):
    if not name:
        return None
    refs = (model["stats"].get("cards") or {}).get("R") or {}
    if name in refs:
        return name
    try:
        from extra import best_match
        return best_match(name, list(refs))
    except Exception:
        return None


def expect(model, hid, aid, ref=None, poss=None, eval_=None):
    """→ {'home': {stat: beklenen}, 'away': {...}} ve hakem çarpanları."""
    out = {"home": {}, "away": {}}
    rk = _ref_key(model, ref)
    rinfo = {}
    for s, M in model["stats"].items():
        r = M["R"].get(rk, 1.0) if (s in REF_STATS and rk) else 1.0
        if s in REF_STATS and rk:
            rinfo[s] = r
        eh = M["m"][1] * M["A"].get(hid, 1.0) * M["D"].get(aid, 1.0) * r
        ea = M["m"][0] * M["A"].get(aid, 1.0) * M["D"].get(hid, 1.0) * r
        b = ((eval_ or {}).get(s) or {}).get("poss_b") if (eval_ or {}).get(s, {}).get("poss_use") else None
        if b and poss:  # topa sahip olma farkının ek etkisi (testte işe yaradıysa)
            x = (poss[0] - poss[1]) / 10.0
            eh, ea = eh * math.exp(b * x), ea * math.exp(-b * x)
        out["home"][s], out["away"][s] = eh, ea
    return out, {"key": rk, "n": ((model["stats"].get("cards") or {}).get("Rn") or {}).get(rk, 0), **rinfo}


# ------------------------------------------------------------------ oyun tarzı
def style_profile(obs, tid, hl=150.0):
    rows = [o for o in obs if o["tm"] == tid]
    if len(rows) < 3:
        return None
    now_t = obs[-1]["t"]
    acc, oacc, ws = {}, {}, {}
    for o in rows:
        w = 0.5 ** ((now_t - o["t"]) / hl)
        for k in STYLE:
            v = o["st"].get(k)
            if v is not None:
                acc[k] = acc.get(k, 0) + w * v
                ws[k] = ws.get(k, 0) + w
            v2 = o["ost"].get(k)
            if v2 is not None:
                oacc[k] = oacc.get(k, 0) + w * v2
                ws["o" + k] = ws.get("o" + k, 0) + w
    p = {k: acc[k] / ws[k] for k in acc if ws.get(k)}
    p.update({"opp_" + k: oacc[k] / ws["o" + k] for k in oacc if ws.get("o" + k)})
    if p.get("passes") and p.get("longb") is not None:
        p["long_share"] = p["longb"] / max(p["passes"], 1)
    p["press"] = (p.get("inter") or 0) + (p.get("tack") or 0)
    p["n"] = len(rows)
    return p


def league_norms(obs):
    tids = sorted({o["tm"] for o in obs})
    profs = [style_profile(obs, t) for t in tids]
    profs = [p for p in profs if p]
    out = {}
    for k in ("poss", "crosses", "long_share", "press", "fouls", "total", "opp_total", "corners", "opp_corners"):
        v = [p[k] for p in profs if p.get(k) is not None]
        if len(v) >= 6:
            out[k] = (float(np.mean(v)), float(np.std(v)) or 1.0)
    return out


def tags(p, norms):
    """Tarz etiketleri (lig ortalamasına göre)."""
    if not p:
        return []
    z = {k: (p[k] - norms[k][0]) / norms[k][1] for k in norms if p.get(k) is not None}
    t = []
    if p.get("poss") is not None:
        if p["poss"] >= 55:
            t.append(("🎯", f"Topa sahip olan (%{p['poss']:.0f})"))
        elif p["poss"] <= 45:
            t.append(("⚡", f"Topu rakibe bırakan / kontra (%{p['poss']:.0f})"))
    if z.get("long_share", 0) >= 1:
        t.append(("📏", "Direkt / uzun top"))
    if z.get("crosses", 0) >= 1:
        t.append(("↗️", f"Kanattan orta ağırlıklı ({p['crosses']:.0f} orta)"))
    if z.get("press", 0) >= 1:
        t.append(("🔥", "Yoğun pres / top kapma"))
    if z.get("fouls", 0) >= 1:
        t.append(("🟨", f"Sert, çok faul yapan ({p['fouls']:.0f})"))
    elif z.get("fouls", 0) <= -1:
        t.append(("🕊️", f"Az faul yapan ({p['fouls']:.0f})"))
    if z.get("opp_total", 0) <= -1:
        t.append(("🧱", f"Az şut yedirir ({p['opp_total']:.1f})"))
    elif z.get("opp_total", 0) >= 1:
        t.append(("🕳️", f"Çok şut yedirir ({p['opp_total']:.1f})"))
    if z.get("corners", 0) >= 1:
        t.append(("🚩", f"Çok korner kazanan ({p['corners']:.1f})"))
    return t


def clash(ph, pa, hname, aname):
    """Tarz çatışması yorumları (kısa)."""
    out = []
    if not ph or not pa:
        return out
    if ph.get("poss") and pa.get("poss"):
        d = ph["poss"] - pa["poss"]
        if abs(d) >= 8:
            dom, oth = (hname, aname) if d > 0 else (aname, hname)
            out.append(f"{dom} topa hükmedecek, {oth} geride bekleyip kontra arayacak: {dom} için şut ve korner, "
                       f"{oth} kalecisi için kurtarış beklentisi artar.")
    if (ph.get("fouls") or 0) + (pa.get("fouls") or 0) >= 27:
        out.append("İki takım da çok faul yapıyor: kart ve faul üstleri öne çıkar.")
    if (ph.get("crosses") or 0) >= 20 and (pa.get("opp_corners") or 0) >= 5.5:
        out.append(f"{hname} bol orta yapıyor, {aname} korner yediren bir takım: ev sahibi korner üstü.")
    if (pa.get("crosses") or 0) >= 20 and (ph.get("opp_corners") or 0) >= 5.5:
        out.append(f"{aname} bol orta yapıyor, {hname} korner yediren bir takım: deplasman korner üstü.")
    return out


# ------------------------------------------------------------------ test
def _old_pred(obs_before, tid, oid, s, home):
    """Eski yöntem: iki takımın son 4 maç ortalaması (yaptığı / rakibine yaptırdığı)."""
    f = [o["y"][s] for o in obs_before if o["tm"] == tid and o["y"].get(s) is not None][-4:]
    a = [o["y"][s] for o in obs_before if o["op"] == oid and o["y"].get(s) is not None][-4:]
    if len(f) < 2 or len(a) < 2:
        return None
    return 0.5 * (sum(f) / len(f) + sum(a) / len(a))


def evaluate_league(scan):
    obs = observations(scan)
    if len(obs) < 160:
        return None
    ts = sorted({math.floor(o["t"] / 7) for o in obs})
    test_weeks = ts[int(len(ts) * 0.5):]
    out = {s: {"y": [], "new": [], "old": [], "x": []} for s in STATS}
    for wk in test_weeks:
        start = wk * 7.0
        before = [o for o in obs if o["t"] < start]
        if len(before) < 120:
            continue
        mdl = fit(before, now_t=start)
        sp = {}
        for o in (o for o in obs if math.floor(o["t"] / 7) == wk):
            for s in STATS:
                M = mdl["stats"].get(s)
                if not M or o["y"].get(s) is None:
                    continue
                r = M["R"].get(o.get("ref"), 1.0) if s in REF_STATS else 1.0
                pn = M["m"][o["home"]] * M["A"].get(o["tm"], 1.0) * M["D"].get(o["op"], 1.0) * r
                po = _old_pred(before, o["tm"], o["op"], s, o["home"])
                if po is None:
                    continue
                for tt in (o["tm"], o["op"]):
                    if tt not in sp:
                        sp[tt] = style_profile(before, tt) if any(b["tm"] == tt for b in before) else None
                pt, pp = sp.get(o["tm"]), sp.get(o["op"])
                x = ((pt or {}).get("poss", 50) - (pp or {}).get("poss", 50)) / 10.0
                out[s]["y"].append(o["y"][s])
                out[s]["new"].append(pn)
                out[s]["old"].append(po)
                out[s]["x"].append(x)
    return out


def run_eval(leagues, scan_fn, progress=None):
    """Tüm ligler: yeni model ↔ eski yöntem; phi ve topa sahip olma ek etkisi."""
    agg = {s: {"y": [], "new": [], "old": [], "x": []} for s in STATS}
    used = []
    for i, lg in enumerate(leagues):
        if progress:
            progress((i + 0.5) / len(leagues), f"{lg} istatistik testi")
        try:
            r = evaluate_league(scan_fn(lg))
        except Exception:
            r = None
        if not r:
            continue
        used.append(lg)
        for s in STATS:
            for k in agg[s]:
                agg[s][k] += r[s][k]
    res = {}
    for s in STATS:
        y, pn, po, x = (np.array(agg[s][k], float) for k in ("y", "new", "old", "x"))
        if len(y) < 100:
            continue
        rn, ro = float(np.sqrt(np.mean((y - pn) ** 2))), float(np.sqrt(np.mean((y - po) ** 2)))
        n = len(y)
        cut = int(n * 0.6)
        best_b, best_e = 0.0, None
        for b in np.arange(-0.10, 0.101, 0.01):  # topa sahip olma farkı ek etkisi: ilk %60'ta seç, son %40'ta dene
            e = float(np.mean((y[:cut] - pn[:cut] * np.exp(b * x[:cut])) ** 2))
            if best_e is None or e < best_e:
                best_b, best_e = float(b), e
        e0 = float(np.mean((y[cut:] - pn[cut:]) ** 2))
        e1 = float(np.mean((y[cut:] - pn[cut:] * np.exp(best_b * x[cut:])) ** 2))
        use_b = e1 < e0 * 0.998 and abs(best_b) > 0.004
        mu = pn * (np.exp(best_b * x) if use_b else 1)
        phi = float(np.clip(np.sum((y - mu) ** 2) / np.sum(mu), 1.0, 3.0))
        from soccer import nb_over  # kalibrasyon: modelin 'üst' olasılığı gerçekte tutuyor mu (tahminin çevresinde 3 çizgi)
        sd = np.sqrt(phi * np.maximum(mu, 0.1))
        lines = [np.maximum(0.5, np.floor(mu + j * sd) + 0.5) for j in (-1.0, -0.4, 0.3)]
        pov = np.concatenate([[nb_over(m_, l_, phi) for m_, l_ in zip(mu, ln)] for ln in lines])
        hit = np.concatenate([(y > ln).astype(float) for ln in lines])
        bins = []
        for lo, hi in ((0.40, 0.50), (0.50, 0.60), (0.60, 0.70), (0.70, 0.80), (0.80, 0.90)):
            mk = (pov >= lo) & (pov < hi)
            if mk.sum() >= 30:
                bins.append({"lo": lo, "n": int(mk.sum()), "p": float(pov[mk].mean()), "hit": float(hit[mk].mean())})
        res[s] = {"rmse_new": rn, "rmse_old": ro, "gain": (1 - rn / ro) * 100, "use": rn < ro, "phi": phi, "n": n,
                  "poss_b": best_b, "poss_use": bool(use_b), "bins": bins}
    out = {"t": time.time(), "leagues": used, "stats": res}
    try:
        EVAL.write_text(json.dumps(out))
    except Exception:
        pass
    return out


def saved_eval():
    try:
        return json.loads(EVAL.read_text())
    except Exception:
        return None
