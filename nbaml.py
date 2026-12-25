"""🤖 NBA oyuncu tahminleri için XGBoost.

Veri: ligdeki tüm takımların kadrolarındaki oyuncuların bu sezonki maç kayıtları (ESPN, önbellekli).
Her maç satırı için yalnız O MAÇTAN ÖNCEKİ maçlardan özellik çıkarılır (geleceği görmez):
sezon/son 3/5/10 ortalamaları, oyun süresi eğilimi, dakika başı üretim, ev/deplasman, dinlenme, art arda maç.
Test: tarihe göre son %30 maç test; mevcut formül (sezon %55 + son 10 %30 + son 5 %15) ile yarıştırılır.
İstatistik bazında XGBoost / karışım / mevcut formülden en isabetlisi seçilir (RMSE en az %1 daha iyi olmalı).
"""
from __future__ import annotations

__version__ = "v35"

import json
import math
import time
from datetime import datetime

import numpy as np

import espn
from espn import CACHE, local_dt, pmap

STATS = ("PTS", "REB", "AST", "3PM", "PRA")
META = CACHE / "nba_xgb_meta.json"
FEATS = ["n", "s_avg", "s_l3", "s_l5", "s_l10", "s_sd10", "min_avg", "min_l3", "min_l5", "min_last", "rate_avg", "rate_l10",
         "pts_l10", "reb_l10", "ast_l10", "home", "rest", "b2b", "gidx"]


def _mpath(k):
    return CACHE / f"nba_xgb_{k}.json"


def _rows_asc(rows):
    out = []
    for r in rows or []:
        if (r.get("MIN") or 0) <= 0 or not r.get("date"):
            continue
        r = dict(r)
        r["PRA"] = r["PTS"] + r["REB"] + r["AST"]
        try:
            r["_d"] = local_dt(r["date"])
        except Exception:
            continue
        out.append(r)
    return sorted(out, key=lambda r: r["_d"])


def feats(prior, k, home, when):
    """prior: bu maçtan önceki satırlar (eskiden yeniye)."""
    n = len(prior)
    if n < 3:
        return None
    v = np.array([r[k] for r in prior], float)
    m = np.array([r["MIN"] for r in prior], float)
    rest = (when - prior[-1]["_d"]).total_seconds() / 86400
    last10 = slice(-10, None)
    return [n, v.mean(), v[-3:].mean(), v[-5:].mean(), v[last10].mean(), v[last10].std(), m.mean(), m[-3:].mean(), m[-5:].mean(),
            m[-1], v.sum() / max(m.sum(), 1), v[last10].sum() / max(m[last10].sum(), 1),
            np.mean([r["PTS"] for r in prior[-10:]]), np.mean([r["REB"] for r in prior[-10:]]), np.mean([r["AST"] for r in prior[-10:]]),
            1.0 if home else 0.0, min(rest, 7.0), 1.0 if rest < 1.3 else 0.0, float(n)]


def current_formula(f):
    s, l5, l10, mavg, ml5 = f[1], f[3], f[4], f[6], f[8]
    base = 0.55 * s + 0.30 * l10 + 0.15 * l5
    return base * max(0.85, min(1.15, (ml5 / mavg) ** 0.5 if mavg else 1.0))


LEAGUE = CACHE / "nba_league.json"


def collect_league(progress=None, max_age=6 * 3600):
    """Ligdeki tüm takım kadrolarının oyuncu kayıtları + mevkileri (diskte 6 saat saklanır; XGBoost ve rakip zaafı testi ortak kullanır)."""
    try:
        d = json.loads(LEAGUE.read_text())
        if time.time() - d["t"] < max_age:
            return {"players": {k: _rows_asc(v) for k, v in d["players"].items()}, "pos": d["pos"]}
    except Exception:
        pass
    tids = list(espn.nba_standings().keys())
    if progress:
        progress(0.05, "kadrolar")
    rosters = pmap(espn.nba_roster, tids, workers=8)
    pos = {str(a.get("id")): (a.get("position") or {}).get("abbreviation") for ros in rosters for a in (ros or []) if a.get("id")}
    ids = sorted(pos)
    if progress:
        progress(0.15, f"{len(ids)} oyuncunun maç kayıtları")
    logs = pmap(espn.nba_gamelog, ids, workers=8)
    raw = {i: lg for i, lg in zip(ids, logs) if lg}
    try:
        LEAGUE.write_text(json.dumps({"t": time.time(), "players": raw, "pos": pos}))
    except Exception:
        pass
    return {"players": {k: _rows_asc(v) for k, v in raw.items()}, "pos": pos}


def collect(progress=None):
    """Ligdeki tüm takım kadrolarının oyuncu kayıtları → {oyuncu_id: satırlar (eskiden yeniye)}"""
    return collect_league(progress)["players"]


def dataset(players, k):
    X, y, d, cur = [], [], [], []
    for pid, rows in players.items():
        for i in range(3, len(rows)):
            f = feats(rows[:i], k, rows[i]["home"], rows[i]["_d"])
            if f is None or rows[i]["MIN"] < 8:
                continue
            X.append(f)
            y.append(rows[i][k])
            d.append(rows[i]["_d"].timestamp())
            cur.append(current_formula(f))
    return np.array(X, float), np.array(y, float), np.array(d), np.array(cur, float)


def _train(X, y, Xv=None, yv=None, rounds=None, k="PTS"):
    import xgboost as xgb
    obj = "count:poisson" if k in ("REB", "AST", "3PM") else "reg:squarederror"
    p = {"objective": obj, "max_depth": 4, "eta": 0.05, "subsample": 0.8, "colsample_bytree": 0.8, "min_child_weight": 20,
         "lambda": 5.0, "nthread": 2, "verbosity": 0}
    dt = xgb.DMatrix(X, label=y)
    if rounds:
        return xgb.train(p, dt, num_boost_round=rounds), rounds
    dv = xgb.DMatrix(Xv, label=yv)
    b = xgb.train(p, dt, num_boost_round=800, evals=[(dv, "v")], early_stopping_rounds=40, verbose_eval=False)
    return b, max(30, b.best_iteration + 1)


def _pred(b, X):
    import xgboost as xgb
    return b.predict(xgb.DMatrix(np.asarray(X, float)))


def run(progress=None, players=None):
    """Toplama + test + son modeli kaydetme. → özet"""
    try:
        import xgboost  # noqa
    except Exception:
        return {"error": "xgboost kurulu değil (requirements.txt'ye xgboost-cpu ekleyin)"}
    players = players if players is not None else collect(progress)
    out = {"t": time.time(), "players": len(players), "stats": {}}
    for j, k in enumerate(STATS):
        if progress:
            progress(0.6 + 0.08 * j, f"{k} modeli")
        X, y, d, cur = dataset(players, k)
        if len(y) < 1500:
            out["stats"][k] = {"error": "yetersiz veri", "n": int(len(y))}
            continue
        o = np.argsort(d)
        X, y, cur = X[o], y[o], cur[o]
        cut = int(len(y) * 0.7)
        cv = int(cut * 0.85)
        b, nr = _train(X[:cv], y[:cv], X[cv:cut], y[cv:cut], k=k)
        b, _ = _train(X[:cut], y[:cut], rounds=nr, k=k)
        px = _pred(b, X[cut:])
        yt, ct = y[cut:], cur[cut:]
        rm = lambda p: float(np.sqrt(np.mean((p - yt) ** 2)))
        r = {"n_train": int(cut), "n_test": int(len(yt)), "cur": rm(ct), "xgb": rm(px), "ens": rm(0.5 * px + 0.5 * ct),
             "mae_cur": float(np.mean(np.abs(ct - yt))), "mae_xgb": float(np.mean(np.abs(px - yt)))}
        best = min(("cur", "xgb", "ens"), key=lambda m: r[m])
        r["mode"] = best if r[best] <= r["cur"] * 0.99 else "cur"
        b, _ = _train(X, y, rounds=nr, k=k)  # son model: tüm veriyle
        b.save_model(str(_mpath(k)))
        out["stats"][k] = r
    try:
        META.write_text(json.dumps(out))
    except Exception:
        pass
    return out


def saved():
    try:
        return json.loads(META.read_text())
    except Exception:
        return None


_B = {}


def predict(p, home, when):
    """Bir oyuncunun yaklaşan maçı için XGBoost tahmini (yalnız testte kazanan istatistiklerde). → {k: (mu, mod)}"""
    s = saved()
    if not s:
        return {}
    rows = _rows_asc(p.get("rows"))
    out = {}
    for k, r in (s.get("stats") or {}).items():
        if r.get("mode") in (None, "cur") or not _mpath(k).exists():
            continue
        f = feats(rows, k, home, when)
        if f is None:
            continue
        if k not in _B:
            import xgboost as xgb
            b = xgb.Booster()
            b.load_model(str(_mpath(k)))
            _B[k] = b
        mu = float(_pred(_B[k], [f])[0])
        if r["mode"] == "ens":
            mu = 0.5 * mu + 0.5 * float(current_formula(f))
        out[k] = (float(max(0.0, mu)), r["mode"])
    return out
