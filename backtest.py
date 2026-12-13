"""🔬 Model testi (backtest) ve kalibrasyon.

Veri: football-data.co.uk (ücretsiz CSV). Her maç için sonuç, ilk yarı skoru ve Pinnacle açılış/kapanış oranları.
Yöntem: Model geçmişte her hafta yalnız o güne kadar oynanmış maçlarla yeniden kurulur (geleceği görmez), sonra o haftanın
maçlarını tahmin eder. Ölçülen:
  • log-loss / Brier (düşük = iyi) — model, piyasa (Pinnacle kapanış) ve karışımlar
  • kalibrasyon: "%60 dediğimiz maçların gerçekten %60'ı oldu mu?"
  • değer bahsi simülasyonu: açılış oranından oynansaydı ROI ve kapanışa göre CLV
  • belirsizlik payı: λ belirsizliği eklemek tahmini iyileştiriyor mu (simülasyonun kalibrasyonu)
Sonuç: her lig için en iyi "oranlara güven" ağırlığı ve modelin o ligde değer bulup bulmadığı.
"""
from __future__ import annotations

__version__ = "v18"

import io
import json
import math
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests

from espn import CACHE

FD = {"eng.1": "E0", "esp.1": "SP1", "ita.1": "I1", "ger.1": "D1", "fra.1": "F1", "ned.1": "N1", "tur.1": "T1"}
URL = "https://www.football-data.co.uk/mmz4281/{s}/{c}.csv"
WEIGHTS = (0.0, 0.25, 0.5, 0.6, 0.75, 0.9, 1.0)
SIGMAS = (0.0, 0.08, 0.15, 0.22, 0.3)
OUT = CACHE / "backtest.json"
STATUS = {}


def seasons(n=4, today=None):
    t = today or datetime.now()
    y = t.year - (0 if t.month >= 7 else 1)
    return [f"{(y - k) % 100:02d}{(y - k + 1) % 100:02d}" for k in range(n - 1, -1, -1)]


# ---------------------------------------------------------------- veri
def _num(df, *cols):
    for c in cols:
        if c in df.columns:
            v = pd.to_numeric(df[c], errors="coerce")
            if v.notna().mean() > 0.5:
                return v
    return pd.Series(np.nan, index=df.index)


def load(lg, ss=None, fetch=None):
    """Bir ligin sezonlarını tek tabloda döndürür. fetch(url)->metin (test için değiştirilebilir)."""
    code = FD[lg]
    frames = []
    for s in ss or seasons():
        p = CACHE / f"fd_{code}_{s}.csv"
        txt = None
        fresh = s == (ss or seasons())[-1]
        if p.exists() and (not fresh or time.time() - p.stat().st_mtime < 12 * 3600):
            txt = p.read_text(encoding="utf-8", errors="ignore")
        else:
            try:
                txt = fetch(URL.format(s=s, c=code)) if fetch else _get(URL.format(s=s, c=code))
                p.write_text(txt, encoding="utf-8")
            except Exception as e:
                STATUS[f"{code} {s}"] = type(e).__name__
                if p.exists():
                    txt = p.read_text(encoding="utf-8", errors="ignore")
        if not txt or "HomeTeam" not in txt[:2000]:
            continue
        df = pd.read_csv(io.StringIO(txt), on_bad_lines="skip", encoding_errors="ignore")
        if df.empty:
            continue
        d = pd.DataFrame({
            "date": pd.to_datetime(df["Date"], dayfirst=True, errors="coerce"),
            "h": df["HomeTeam"].astype(str).str.strip(), "a": df["AwayTeam"].astype(str).str.strip(),
            "hg": _num(df, "FTHG"), "ag": _num(df, "FTAG"), "hh": _num(df, "HTHG"), "ha": _num(df, "HTAG"),
            "oH": _num(df, "PSH", "AvgH", "B365H"), "oD": _num(df, "PSD", "AvgD", "B365D"), "oA": _num(df, "PSA", "AvgA", "B365A"),
            "cH": _num(df, "PSCH", "AvgCH", "B365CH"), "cD": _num(df, "PSCD", "AvgCD", "B365CD"), "cA": _num(df, "PSCA", "AvgCA", "B365CA"),
            "mH": _num(df, "MaxH", "PSH"), "mD": _num(df, "MaxD", "PSD"), "mA": _num(df, "MaxA", "PSA"),
            "oO": _num(df, "P>2.5", "Avg>2.5", "B365>2.5"), "oU": _num(df, "P<2.5", "Avg<2.5", "B365<2.5"),
            "cO": _num(df, "PC>2.5", "AvgC>2.5", "B365C>2.5"), "cU": _num(df, "PC<2.5", "AvgC<2.5", "B365C<2.5"),
            "season": s})
        frames.append(d.dropna(subset=["date", "hg", "ag"]))
    if not frames:
        return None
    return pd.concat(frames, ignore_index=True).sort_values("date").reset_index(drop=True)


def _get(url):
    r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.content.decode("utf-8", errors="ignore")


# ---------------------------------------------------------------- model (numpy, uygulamadaki DC modelinin aynısı)
def fit(df, upto, half_life=120.0, prior=3.0, iters=40):
    """upto tarihinden önceki maçlarla zaman ağırlıklı Poisson güç modeli."""
    d = df[df["date"] < upto]
    d = d[d["date"] >= upto - timedelta(days=500)]
    if len(d) < 60:
        return None
    teams = sorted(set(d["h"]) | set(d["a"]))
    ix = {t: i for i, t in enumerate(teams)}
    hi, ai = d["h"].map(ix).to_numpy(), d["a"].map(ix).to_numpy()
    hg, ag = d["hg"].to_numpy(float), d["ag"].to_numpy(float)
    age = (upto - d["date"]).dt.days.to_numpy(float)
    w = 0.5 ** (age / half_life)
    n = len(teams)
    att, de = np.zeros(n), np.zeros(n)
    sw = w.sum()
    mu = math.log(max(0.3, (w * ag).sum() / sw))
    home = math.log(max(0.3, (w * hg).sum() / sw)) - mu
    for _ in range(iters):
        base = math.exp(mu)
        g = np.bincount(hi, w * hg, n) + np.bincount(ai, w * ag, n)
        e = np.bincount(hi, w * np.exp(mu + home + de[ai]), n) + np.bincount(ai, w * np.exp(mu + de[hi]), n)
        att = np.log((g + prior * base) / (e + prior * base))
        g = np.bincount(hi, w * ag, n) + np.bincount(ai, w * hg, n)
        e = np.bincount(hi, w * np.exp(mu + att[ai]), n) + np.bincount(ai, w * np.exp(mu + home + att[hi]), n)
        de = np.log((g + prior * base) / (e + prior * base))
        att -= att.mean()
        de -= de.mean()
        mu = math.log(max(0.2, (w * ag).sum() / (w * np.exp(att[ai] + de[hi])).sum()))
        home = math.log(max(0.2, (w * hg).sum() / (w * np.exp(mu + att[hi] + de[ai])).sum())) - mu
    draws = float((w * (hg == ag)).sum() / sw)
    return {"ix": ix, "att": att, "de": de, "mu": mu, "home": home, "draw": draws}


_K = np.arange(11)
_LF = np.array([math.lgamma(k + 1) for k in _K])


def _pois(lam):
    lam = np.asarray(lam, float)[..., None]
    return np.exp(_K * np.log(np.maximum(lam, 1e-9)) - lam - _LF)


def probs(lh, la, rho=-0.06, sigma=0.0):
    """1, X, 2, Üst 2.5 olasılıkları. sigma>0: λ'lar log-normal belirsiz (Gauss-Hermite ile tam ortalama;
    uygulamadaki 100.000 simülasyonun aynısı)."""
    if sigma > 0:
        x, wq = np.polynomial.hermite_e.hermegauss(7)
        wq = wq / wq.sum()
        f = np.exp(sigma * x - sigma ** 2 / 2)
        out = np.zeros(4)
        for i, fi in enumerate(f):
            for j, fj in enumerate(f):
                out += wq[i] * wq[j] * probs(lh * fi, la * fj, rho)
        return out
    m = _pois(lh)[:, None] * _pois(la)[None, :]
    m[0, 0] *= 1 - lh * la * rho
    m[0, 1] *= 1 + lh * rho
    m[1, 0] *= 1 + la * rho
    m[1, 1] *= 1 - rho
    m /= m.sum()
    i, j = np.indices(m.shape)
    return np.array([m[i > j].sum(), m[i == j].sum(), m[i < j].sum(), m[(i + j) > 2.5].sum()])


def novig(*odds):
    o = np.array(odds, float)
    if np.any(~np.isfinite(o)) or np.any(o <= 1):
        return None
    inv = 1 / o
    return inv / inv.sum()


# ---------------------------------------------------------------- backtest
def run_league(lg, df):
    """Haftalık yeniden kurulumla tüm maçları tahmin eder. → maç bazında tablo."""
    rows = []
    start = df["date"].min() + timedelta(days=150)
    days = sorted({d for d in df["date"] if d >= start})
    if not days:
        return pd.DataFrame()
    cur, model = None, None
    for d0 in days:
        wk = d0 - timedelta(days=d0.weekday())
        if wk != cur:
            cur, model = wk, fit(df, wk)
        if not model:
            continue
        for _, r in df[df["date"] == d0].iterrows():
            if r["h"] not in model["ix"] or r["a"] not in model["ix"]:
                continue
            i, j = model["ix"][r["h"]], model["ix"][r["a"]]
            lh = math.exp(model["mu"] + model["home"] + model["att"][i] + model["de"][j])
            la = math.exp(model["mu"] + model["att"][j] + model["de"][i])
            rows.append({"date": d0, "h": r["h"], "a": r["a"], "hg": r["hg"], "ag": r["ag"], "lh": lh, "la": la,
                         "o": novig(r["oH"], r["oD"], r["oA"]), "c": novig(r["cH"], r["cD"], r["cA"]),
                         "oou": novig(r["oO"], r["oU"]), "cou": novig(r["cO"], r["cU"]),
                         "odds": (r["oH"], r["oD"], r["oA"]), "close": (r["cH"], r["cD"], r["cA"]),
                         "oddsou": (r["oO"], r["oU"]), "closeou": (r["cO"], r["cU"])})
    return pd.DataFrame(rows)


def _ll(p, k):
    return -math.log(max(1e-6, p[k]))


def evaluate(lg, res):
    """Ölçümler + en iyi ağırlık/sigma + değer bahsi simülasyonu."""
    res = res[res["o"].notna() & res["c"].notna()].reset_index(drop=True)
    n = len(res)
    if n < 80:
        return None
    y = np.where(res["hg"] > res["ag"], 0, np.where(res["hg"] == res["ag"], 1, 2))
    over = (res["hg"] + res["ag"] > 2.5).to_numpy()
    rho = -0.06
    # belirsizlik payı (sigma): yalnız model log-loss'u ile seçilir
    msig = {}
    for s in SIGMAS:
        P = np.array([probs(a, b, rho, s) for a, b in zip(res["lh"], res["la"])])
        msig[s] = P
    ll_sig = {s: float(np.mean([_ll(P[k][:3], y[k]) for k in range(n)])) for s, P in msig.items()}
    sig = min(ll_sig, key=ll_sig.get)
    P = msig[sig]
    O = np.stack(res["o"].to_numpy())
    C = np.stack(res["c"].to_numpy())
    blend = {}
    for w in WEIGHTS:
        B = w * O + (1 - w) * P[:, :3]
        blend[w] = float(np.mean([_ll(B[k], y[k]) for k in range(n)]))
    wbest = min(blend, key=blend.get)
    ll_close = float(np.mean([_ll(C[k], y[k]) for k in range(n)]))
    brier = lambda X: float(np.mean(((X - np.eye(3)[y]) ** 2).sum(1)))
    # Alt/Üst 2.5
    ou = res["oou"].notna() & res["cou"].notna()
    ou_rep = None
    if ou.sum() >= 80:
        idx = np.where(ou.to_numpy())[0]
        po = P[idx, 3]
        mo = np.array([res["oou"][k][0] for k in idx])
        yo = over[idx]
        lo = lambda p: float(np.mean(-(yo * np.log(np.clip(p, 1e-6, 1)) + (1 - yo) * np.log(np.clip(1 - p, 1e-6, 1)))))
        bw = {w: lo(w * mo + (1 - w) * po) for w in WEIGHTS}
        wb = min(bw, key=bw.get)
        ou_rep = {"n": int(len(idx)), "model": lo(po), "market": lo(mo), "best_w": wb, "best": bw[wb]}
    # kalibrasyon (model, ev sahibi kazanır)
    cal = []
    ph = P[:, 0]
    for lo_, hi_ in ((0, .2), (.2, .35), (.35, .5), (.5, .65), (.65, 1.01)):
        m = (ph >= lo_) & (ph < hi_)
        if m.sum() >= 15:
            cal.append({"Aralık": f"%{lo_ * 100:.0f}-{min(hi_, 1) * 100:.0f}", "Maç": int(m.sum()),
                        "Model dedi": float(ph[m].mean()), "Gerçekleşen": float((y[m] == 0).mean())})
    # değer bahsi simülasyonu: açılış oranından, değer %5-30 olan seçimler (uygulamanın varsayılanı 0.6 ve en iyi ağırlık)
    def sim(w1, w2):
        bets = []
        Bb = w1 * O + (1 - w1) * P[:, :3]
        for k in range(n):
            for s in range(3):
                o_, c_ = res["odds"][k][s], res["close"][k][s]
                if np.isfinite(o_) and o_ > 1 and 0.05 <= Bb[k, s] * o_ - 1 <= 0.30:
                    bets.append(((o_ - 1) if y[k] == s else -1.0, (o_ / c_ - 1) if (np.isfinite(c_) and c_ > 1) else np.nan))
        for k in (np.where(ou.to_numpy())[0] if ou_rep else []):
            bo = w2 * res["oou"][k][0] + (1 - w2) * P[k, 3]
            for s, pp in ((0, bo), (1, 1 - bo)):
                o_, c_ = res["oddsou"][k][s], res["closeou"][k][s]
                if np.isfinite(o_) and o_ > 1 and 0.05 <= pp * o_ - 1 <= 0.30:
                    win = over[k] if s == 0 else not over[k]
                    bets.append(((o_ - 1) if win else -1.0, (o_ / c_ - 1) if (np.isfinite(c_) and c_ > 1) else np.nan))
        nb = len(bets)
        pn = [x[0] for x in bets]
        cl = [x[1] for x in bets if np.isfinite(x[1])]
        return {"bets": nb, "roi": float(np.mean(pn)) if nb else None, "roi_se": float(np.std(pn) / math.sqrt(nb)) if nb > 1 else None,
                "clv": float(np.mean(cl)) if cl else None}
    app_sim = sim(0.6, 0.6)
    best_sim = sim(wbest, ou_rep["best_w"] if ou_rep else wbest)
    pick = best_sim if best_sim["bets"] >= 30 else app_sim
    nb, roi, se, clv = pick["bets"], pick["roi"], pick["roi_se"], pick["clv"]
    verdict = ("güçlü" if (clv or -1) > 0.01 and (roi or -1) > (se or 0) and nb >= 100 else
               "zayıf" if (clv or -1) > 0 else "değer yok")
    return {"lg": lg, "n": n, "sigma": sig, "ll_sigma": ll_sig, "ll_model": blend[0.0], "ll_market_open": blend[1.0],
            "ll_close": ll_close, "best_w": wbest, "ll_best": blend[wbest], "blend": blend,
            "brier_model": brier(P[:, :3]), "brier_close": brier(C), "ou": ou_rep, "cal": cal,
            "bets": nb, "roi": roi, "roi_se": se, "clv": clv, "verdict": verdict, "app_sim": app_sim, "best_sim": best_sim,
            "from": str(res["date"].min().date()), "to": str(res["date"].max().date())}


def run_all(lgs=None, fetch=None, progress=None):
    out = {"t": time.time(), "leagues": {}}
    lgs = [lg for lg in (lgs or FD) if lg in FD]
    for i, lg in enumerate(lgs):
        if progress:
            progress(i / len(lgs), lg)
        try:
            df = load(lg, fetch=fetch)
            if df is None or len(df) < 200:
                out["leagues"][lg] = {"lg": lg, "error": "veri alınamadı"}
                continue
            ev = evaluate(lg, run_league(lg, df))
            out["leagues"][lg] = ev or {"lg": lg, "error": "yetersiz maç"}
        except Exception as e:
            out["leagues"][lg] = {"lg": lg, "error": f"{type(e).__name__}: {e}"[:160]}
    try:
        OUT.write_text(json.dumps(out, default=float))
    except Exception:
        pass
    return out


def saved():
    try:
        return json.loads(OUT.read_text())
    except Exception:
        return None


def tuned(lg):
    """Uygulamanın kullanacağı ayarlar: (oranlara güven ağırlığı, belirsizlik sigma, karar) ya da None."""
    s = saved()
    r = ((s or {}).get("leagues") or {}).get(lg)
    if not r or r.get("error"):
        return None
    return {"w": float(r["best_w"]), "sigma": float(r["sigma"]), "verdict": r["verdict"], "clv": r.get("clv"), "roi": r.get("roi")}
