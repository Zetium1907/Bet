"""🧠 Hatalardan öğrenme.

1) GÜNLÜK OTOPSİ: Önceki günün her seçimi sonuçla karşılaştırılır ve yattıysa nedeni sınıflanır:
   🎲 şans (kıl payı / oyunu domine edip kaybetmek / normal sapma)   ⏱️ süre (fark açıldı, az dakika)
   📉 model (tahmin gerçeğin çok üstündeydi)   💹 piyasa (oran maç önü aleyhimize döndü)   🟥 olay (kırmızı kart)
   Ayrıca: o günün sonucu, modelin beklentisine göre şans eseri olabilir mi? (tam olasılık hesabı)

2) ÖĞRENME (makine öğrenimi): Her gün tüm seçimler (öneriler + NBA'de %50+ tüm oyuncu tahminleri) seçim anındaki
   özellikleriyle birlikte veri setine eklenir (gizli gist). Üzerine bir 'düzeltme modeli' kurulur:
       düzeltilmiş olasılık = σ( logit(model olasılığı) · a + bahis türü + lig + özellikler·β )
   - Bahis türü/lig etkileri ve 'aşırı güven' eğimi (a) güçlü düzenlileştirmeyle (ridge) öğrenilir: az veride 0'a yakın kalır,
     tek kötü gün kuralları değiştirmez.
   - Tarih sırasına göre doğrulanır: ilk %70 günle öğrenir, son %30 günde ham olasılıktan İYİYSE kullanılır.
   - Veri yeterince büyüyünce (1500+) XGBoost da aday olur; yalnız lojistik modelden iyiyse seçilir.
   Kullanım: Öneri havuzundaki her seçimin olasılığı düzeltilir, değer yeniden hesaplanır → aynı hatalı tip seçim kupona girmez.
"""
from __future__ import annotations

__version__ = "v39"

import math
from datetime import date

import numpy as np

NUM = ("z", "mf", "boost", "blow", "b2b", "trend", "xgb", "doubt", "home", "form", "spread", "real", "k11", "val", "stars",
       "g4", "road", "wind", "rain")
MAX_SHIFT = 0.12   # bir seçimin olasılığı en fazla ±12 puan düzeltilir
MIN_ROWS = 150


# ------------------------------------------------------------------ yardımcılar
def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _sig(x):
    return 1 / (1 + math.exp(-x))


def family(sel):
    k = tuple(sel.get("kod") or ())
    t = k[0] if k else ""
    if sel.get("Spor") == "🏀":
        if sel.get("Tür") == "esik":
            return f"🏀 Eşik {k[2]}"
        if t == "PP":
            return f"🏀 Oyuncu {k[2]}"
        return "🏀 Maç sonucu/handikap" if t in ("ML", "SP", "1", "2") else "🏀 Toplam sayı" if t in ("TOT", "Ü", "A") else f"🏀 {t}"
    if t in ("1", "X", "2"):
        return "⚽ Maç sonucu"
    if t in ("1X", "X2", "12"):
        return "⚽ Çifte şans"
    if t in ("Ü", "A"):
        return f"⚽ Gol {'üst' if t == 'Ü' else 'alt'}"
    if t.startswith("KG") or t == "SPC":
        return "⚽ KG / özel"
    if t == "TS" or t == "MS":
        stat = k[2] if t == "TS" else k[1]
        return f"⚽ İstatistik {stat}"
    if t == "FP":
        return "⚽ Oyuncu"
    if t == "TRIO":
        return "⚽ 3-9-3"
    return f"{sel.get('Spor', '')} {t}".strip()


def features(sel):
    f = dict(sel.get("f") or {})
    out = {k: float(f.get(k) or 0) if not isinstance(f.get(k), bool) else float(f[k]) for k in NUM if k in f}
    if sel.get("Spor") == "⚽":
        out["k11"] = 1.0 if sel.get("k11") else 0.0
        out["real"] = 1.0 if sel.get("Gerçek") else 0.0
    if sel.get("Değer") is not None and sel.get("Gerçek"):
        out["val"] = max(-0.2, min(0.3, float(sel["Değer"])))
    out["stars"] = float(sel.get("Yıldız") or 0)
    if "mf" in out:
        out["mf"] -= 1
    if "boost" in out:
        out["boost"] -= 1
    if "trend" in out and out["trend"]:
        out["trend"] -= 1
    if "form" in out and out["form"]:
        out["form"] -= 1
    if "spread" in out:
        out["spread"] = min(out["spread"], 20) / 10
    if "g4" in out:
        out["g4"] = max(0.0, out["g4"] - 1)          # 4 gecedeki ek maç sayısı
    if "road" in out:
        out["road"] = min(out["road"], 6) / 3
    if "wind" in out:
        out["wind"] = max(0.0, out["wind"] - 15) / 15  # 15 km/s üstü rüzgâr
    if "rain" in out:
        out["rain"] = min(out["rain"], 8) / 4
    return out


def row(sel, y, day):
    """Veri seti satırı (kompakt)."""
    return {"d": day, "fam": family(sel), "lg": sel.get("lg") or ("nba" if sel.get("Spor") == "🏀" else ""), "p": round(float(sel["p"]), 4),
            "x": {k: round(v, 3) for k, v in features(sel).items()}, "y": 1 if y else 0}


# ------------------------------------------------------------------ günlük otopsi
def poisson_binomial_le(ps, k):
    """P(tutan ≤ k) — her seçimin kendi olasılığıyla."""
    dist = np.zeros(len(ps) + 1)
    dist[0] = 1.0
    for p in ps:
        dist[1:] = dist[1:] * (1 - p) + dist[:-1] * p
        dist[0] *= (1 - p)
    return float(dist[:k + 1].sum())


def postmortem(sel, res, outcome, clv=None):
    """Tek seçimin nedeni: {'kind','icon','text'}"""
    if outcome is True:
        return {"kind": "ok", "icon": "✅", "text": "tuttu"}
    if outcome == "iade":
        return {"kind": "iade", "icon": "↩️", "text": "iade"}
    if outcome is None or not res:
        return {"kind": "bekliyor", "icon": "⏳", "text": "sonuç yok"}
    k = tuple(sel.get("kod") or ())
    t = k[0] if k else ""
    why = None
    if sel.get("Spor") == "🏀" and t == "PP":
        _, pid, stat, ou, line = k
        pl = (res.get("players") or {}).get(str(pid))
        if not pl or not pl.get("MIN"):
            return {"kind": "iade", "icon": "↩️", "text": "oynamadı"}
        act, mn = pl.get(stat, 0), pl.get("MIN", 0)
        exp_min = (sel.get("f") or {}).get("min")
        margin = abs((res.get("hs") or 0) - (res.get("as") or 0))
        T, sd = sel.get("Tahmin"), sel.get("sd") or 1
        if exp_min and mn < 0.75 * exp_min:
            if margin >= 18:
                why = ("süre", "⏱️", f"Fark açıldı ({margin:.0f} sayı): {mn:.0f} dk oynadı (ortalama {exp_min:.0f}) → {act:g} {stat}")
            else:
                why = ("süre", "⏱️", f"Az süre aldı: {mn:.0f} dk (ortalama {exp_min:.0f}; faul/sakatlık/rotasyon) → {act:g} {stat}")
        elif line - act <= max(1.0, 0.08 * line):
            why = ("şans", "🎲", f"Kıl payı: {act:g} (çizgi {line:g})")
        elif T is not None and (act - T) / sd <= -1.5:
            why = ("model", "📉", f"Model çok iyimserdi: tahmin {T:.1f}, gerçek {act:g} ({mn:.0f} dk)")
        else:
            why = ("şans", "🎲", f"Kötü gece (normal sapma): {act:g}, tahmin {T:.1f}" if T is not None else f"{act:g} (çizgi {line:g})")
    elif sel.get("Spor") == "⚽":
        gh, ga = res.get("gh", 0), res.get("ga", 0)
        bx = res.get("box") or {}
        sh, sa = (bx.get("home") or {}).get("on"), (bx.get("away") or {}).get("on")
        sh = int(sh) if sh is not None else None
        sa = int(sa) if sa is not None else None
        rch, rca = (bx.get("home") or {}).get("rc", 0) or 0, (bx.get("away") or {}).get("rc", 0) or 0
        tot = gh + ga
        if t in ("1", "X", "2", "1X", "X2", "12"):
            side = "home" if t in ("1", "1X") else "away" if t in ("2", "X2") else None
            if side and ((rch if side == "home" else rca) or 0) >= 1:
                why = ("olay", "🟥", f"Kırmızı kart ({'ev sahibi' if side == 'home' else 'deplasman'}) · skor {gh}-{ga}")
            elif side and sh is not None and sa is not None and ((sh > sa + 2) if side == "home" else (sa > sh + 2)):
                why = ("şans", "🎲", f"Oyunu domine etti ama kazanamadı: isabetli şut {sh}-{sa}, skor {gh}-{ga}")
            elif sh is not None:
                why = ("model", "📉", f"Rakip daha iyiydi: isabetli şut {sh}-{sa}, skor {gh}-{ga}")
            else:
                why = ("model", "📉", f"Skor {gh}-{ga}")
        elif t in ("Ü", "A"):
            line = float(k[1])
            son = int((sh or 0) + (sa or 0))
            if abs(tot - line) <= 0.5:
                why = ("şans", "🎲", f"Kıl payı: {tot} gol (çizgi {line:g})")
            elif t == "Ü" and son >= 10:
                why = ("şans", "🎲", f"{son} isabetli şuta rağmen {tot} gol (bitiricilik/kaleci)")
            elif t == "Ü":
                why = ("model", "📉", f"Az pozisyonlu maç: {son} isabetli şut, {tot} gol — model fazla gol bekledi")
            else:
                why = ("model", "📉", f"Beklenenden açık maç: {tot} gol, {son} isabetli şut")
        elif t in ("TS", "MS", "TRIO", "FP"):
            why = ("şans", "🎲", "İstatistik çizgisinin altında kaldı")
            if t == "TS":
                _, side, stat, ou, line = k
                v = (bx.get(side) or {}).get(stat)
                if v is not None:
                    why = ("şans", "🎲", f"Kıl payı: {v:g} (çizgi {line:g})") if line - v <= 1 else ("model", "📉", f"{v:g}, çizgi {line:g}")
            elif t == "MS":
                _, stat, ou, line = k
                v = sum((bx.get(s) or {}).get(stat) or 0 for s in ("home", "away"))
                why = ("şans", "🎲", f"Kıl payı: {v:g} (çizgi {line:g})") if line - v <= 1 else ("model", "📉", f"{v:g}, çizgi {line:g}")
    if why is None:
        why = ("model", "📉", "Yattı")
    out = {"kind": why[0], "icon": why[1], "text": why[2]}
    if clv is not None and clv < -0.03:
        out["text"] += f" · 💹 oran maç önü aleyhimize döndü (CLV {clv * 100:+.0f}%)"
        if out["kind"] == "şans":
            out["kind"] = "piyasa"
            out["icon"] = "💹"
    elif clv is not None and clv > 0.02:
        out["text"] += f" · piyasa da bizim tarafa döndü (CLV {clv * 100:+.0f}%): doğru bahis, kötü sonuç"
        if out["kind"] == "model":
            out["kind"], out["icon"] = "şans", "🎲"
    return out


def day_review(sels, R, settle, clv_fn):
    """→ {'n','hit','exp','p_bad','items':[...], 'kinds':{kind: n}}"""
    items, ps, hit = [], [], 0
    seen = set()
    for s in sels:
        key = (s.get("mid"), tuple(s.get("kod") or ()))
        if key in seen:
            continue
        seen.add(key)
        res = R.get(s["mid"])
        o = settle(s, res)
        if o not in (True, False):
            continue
        ps.append(float(s["p"]))
        hit += 1 if o is True else 0
        pm = postmortem(s, res, o, clv_fn(s, res))
        items.append({"sel": s, "o": o, **pm})
    n = len(ps)
    if not n:
        return None
    kinds = {}
    for it in items:
        if it["o"] is False:
            kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    return {"n": n, "hit": hit, "exp": sum(ps), "p_bad": poisson_binomial_le(ps, hit), "items": items, "kinds": kinds}


# ------------------------------------------------------------------ düzeltme modeli (lojistik, ridge)
def _design(rows, cats):
    fams, lgs = cats["fam"], cats["lg"]
    X, off, y = [], [], []
    for r in rows:
        lp = _logit(r["p"])
        v = [lp]  # aşırı güven eğimi (katsayı a-1 olarak öğrenilir, ofset ayrıca eklenir)
        v += [1.0 if r["fam"] == f else 0.0 for f in fams]
        v += [1.0 if r["lg"] == g else 0.0 for g in lgs]
        mu = cats.get("mu") or {}
        v += [float(r["x"].get(k, 0.0)) - mu.get(k, 0.0) for k in NUM]
        X.append(v)
        off.append(lp)
        y.append(r["y"])
    return np.array(X), np.array(off), np.array(y, float)


def _fit_logit(X, off, y, lam):
    """Ofsetli, ridge'li lojistik regresyon (Newton). Ceza: kategoriler ve özellikler için lam, eğim için 4·lam."""
    n, d = X.shape
    w = np.zeros(d)
    pen = np.full(d, lam)
    pen[0] = lam * 4
    for _ in range(30):
        eta = off + X @ w
        p = 1 / (1 + np.exp(-np.clip(eta, -30, 30)))
        g = X.T @ (p - y) + pen * w
        H = (X * (p * (1 - p))[:, None]).T @ X + np.diag(pen)
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-6:
            break
    eta = off + X @ w
    p = 1 / (1 + np.exp(-np.clip(eta, -30, 30)))
    H = (X * (p * (1 - p))[:, None]).T @ X + np.diag(pen)
    se = np.sqrt(np.clip(np.diag(np.linalg.inv(H)), 1e-12, None))
    return w, se


def _ll(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _apply_w(X, off, w):
    eta = off + X @ w
    p0 = 1 / (1 + np.exp(-off))
    p1 = 1 / (1 + np.exp(-np.clip(eta, -30, 30)))
    return np.clip(p1, p0 - MAX_SHIFT, p0 + MAX_SHIFT)


def fit(rows):
    """Düzeltme modelini kur, tarih sırasıyla doğrula. → model sözlüğü (use=False ise uygulanmaz ama dersler gösterilir)."""
    rows = [r for r in rows if 0.02 < r["p"] < 0.98]
    out = {"n": len(rows), "use": False, "lessons": [], "kind": "lojistik"}
    if len(rows) < MIN_ROWS:
        out["why"] = f"veri az ({len(rows)}/{MIN_ROWS} sonuçlanmış seçim)"
        return out
    fc, lc = {}, {}
    for r in rows:
        fc[r["fam"]] = fc.get(r["fam"], 0) + 1
        lc[r["lg"]] = lc.get(r["lg"], 0) + 1
    # lig etkisi yalnız futbolda (NBA tek lig: bahis türü etkisiyle çakışır); sayısal özellikler ortalamaya göre merkezlenir
    cats = {"fam": sorted(f for f, c in fc.items() if c >= 15), "lg": sorted(g for g, c in lc.items() if c >= 15 and g != "nba"),
            "mu": {k: float(np.mean([r["x"].get(k, 0.0) for r in rows])) for k in NUM}}
    days = sorted({r["d"] for r in rows})
    cut = days[int(len(days) * 0.7)] if len(days) >= 4 else None
    best = None
    if cut:
        tr = [r for r in rows if r["d"] < cut]
        te = [r for r in rows if r["d"] >= cut]
        if len(tr) >= 100 and len(te) >= 40:
            Xt, ot, yt = _design(tr, cats)
            Xe, oe, ye = _design(te, cats)
            base = _ll(1 / (1 + np.exp(-oe)), ye)
            for lam in (2.0, 5.0, 15.0, 40.0):
                w, _ = _fit_logit(Xt, ot, yt, lam)
                ll = _ll(_apply_w(Xe, oe, w), ye)
                if best is None or ll < best[0]:
                    best = (ll, lam)
            out.update({"ll_raw": base, "ll_new": best[0], "n_test": len(te), "lam": best[1],
                        "use": best[0] < base * 0.995})
            # XGBoost adayı (çok veri olunca)
            if len(tr) >= 1500:
                try:
                    import xgboost as xgb
                    m = xgb.XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.8, min_child_weight=20,
                                          reg_lambda=5.0, base_score=0.5)
                    m.fit(Xt, yt, base_margin=ot)
                    px = np.clip(m.predict_proba(Xe, base_margin=oe)[:, 1], 1 / (1 + np.exp(-oe)) - MAX_SHIFT, 1 / (1 + np.exp(-oe)) + MAX_SHIFT)
                    llx = _ll(px, ye)
                    out["ll_xgb"] = llx
                    if llx < best[0] * 0.995 and llx < base * 0.995:
                        out["kind"] = "xgboost"
                        out["use"] = True
                except Exception:
                    pass
    lam = (best or (0, 15.0))[1]
    X, o, y = _design(rows, cats)
    w, se = _fit_logit(X, o, y, lam)
    out.update({"w": w.tolist(), "se": se.tolist(), "cats": cats})
    if out["kind"] == "xgboost":
        try:
            import xgboost as xgb
            m = xgb.XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.8, min_child_weight=20,
                                  reg_lambda=5.0, base_score=0.5)
            m.fit(X, y, base_margin=o)
            out["xgb_raw"] = m.get_booster().save_raw("json").decode()
        except Exception:
            out["kind"] = "lojistik"
    out["lessons"] = lessons(rows, cats, w, se)
    return out


NUM_TR = {"z": "tahmin–çizgi farkı büyük seçimler", "mf": "rakip zaafı düzeltmesi", "boost": "eksik takım arkadaşı artışı",
          "blow": "fark açılma riski olan maçlar", "b2b": "arka arkaya maç (B2B)", "trend": "dakikası artan oyuncular",
          "xgb": "XGBoost tahmini", "doubt": "sakatlık şüpheli oyuncular", "home": "ev sahibi takım seçimleri",
          "form": "formda (son 5 maç yüksek) oyuncular", "spread": "favori–dış farkı büyük maçlar", "real": "gerçek çizgili seçimler",
          "k11": "ilk 11 açıklanmış maçlar", "val": "yüksek değer görünen seçimler", "stars": "yüksek yıldızlı seçimler",
          "g4": "yoğun fikstür (4 gecede 3+ maç)", "road": "uzun deplasman serisi", "wind": "rüzgârlı maçlar", "rain": "yağmurlu maçlar"}


def lessons(rows, cats, w, se):
    """Anlamlı etkileri sade cümleye çevir: [(önem, metin)]"""
    out = []
    a = w[0]
    if abs(a) / se[0] >= 2 and abs(a) >= 0.08:
        out.append((abs(a) / se[0], f"Model genel olarak {'fazla kendinden emin: yüksek olasılıklar abartılı' if a < 0 else 'fazla temkinli'} "
                                    f"(eğim {1 + a:.2f}); olasılıklar ortalamaya {'çekiliyor' if a < 0 else 'açılıyor'}."))
    i = 1
    for f in cats["fam"]:
        b, s = w[i], se[i]
        sub = [r for r in rows if r["fam"] == f]
        if abs(b) / s >= 1.5 and abs(b) >= 0.1:
            hit = sum(r["y"] for r in sub) / len(sub)
            ep = sum(r["p"] for r in sub) / len(sub)
            out.append((abs(b) / s, f"{f}: model %{ep * 100:.0f} dedi, %{hit * 100:.0f} tuttu ({len(sub)} seçim) → "
                                    f"olasılıklar {'düşürülüyor' if b < 0 else 'yükseltiliyor'}."))
        i += 1
    for g in cats["lg"]:
        b, s = w[i], se[i]
        sub = [r for r in rows if r["lg"] == g]
        if abs(b) / s >= 1.5 and abs(b) >= 0.1:
            hit = sum(r["y"] for r in sub) / len(sub)
            ep = sum(r["p"] for r in sub) / len(sub)
            out.append((abs(b) / s, f"{g} liginde model %{ep * 100:.0f} dedi, %{hit * 100:.0f} tuttu ({len(sub)}) → "
                                    f"{'temkinli olunuyor' if b < 0 else 'güven artırılıyor'}."))
        i += 1
    for k in NUM:
        b, s = w[i], se[i]
        i += 1
        has = [r for r in rows if r["x"].get(k)]
        if len(has) < 20 or abs(b) / s < 1.8 or abs(b) < 0.05:
            continue
        out.append((abs(b) / s, f"{NUM_TR.get(k, k).capitalize()}: beklenenden {'kötü' if b < 0 else 'iyi'} sonuç veriyor → "
                                f"bu seçimlerin olasılığı {'düşürülüyor' if b < 0 else 'artırılıyor'}."))
    return [t for _, t in sorted(out, reverse=True)[:8]]


def adjust_p(model, sel):
    """Tek seçimin düzeltilmiş olasılığı (model kullanılmıyorsa aynısı)."""
    p = float(sel["p"])
    if not model or not model.get("use") or "w" not in model:
        return p
    r = {"fam": family(sel), "lg": sel.get("lg") or ("nba" if sel.get("Spor") == "🏀" else ""), "p": p, "x": features(sel), "y": 0}
    X, o, _ = _design([r], model["cats"])
    if model.get("kind") == "xgboost" and model.get("xgb_raw"):
        try:
            import xgboost as xgb
            bst = xgb.Booster()
            bst.load_model(bytearray(model["xgb_raw"].encode()))
            dm = xgb.DMatrix(X, base_margin=o)
            q = float(bst.predict(dm)[0])
            return float(min(max(q, p - MAX_SHIFT), p + MAX_SHIFT))
        except Exception:
            pass
    return float(_apply_w(X, o, np.array(model["w"]))[0])


def apply(pool, model):
    """Öneri havuzu: olasılıkları düzelt, değeri yeniden hesapla, ham olasılığı sakla."""
    if not model or not model.get("use"):
        return pool
    out = []
    for c in pool:
        if c.get("p") is None or c.get("Tür") in ("plog",):
            out.append(c)
            continue
        q = adjust_p(model, c)
        c2 = {**c, "p_raw": c["p"], "p": q}
        if c.get("Gerçek") and c.get("Oran"):
            c2["Değer"] = q * c["Oran"] - 1
        out.append(c2)
    return out
