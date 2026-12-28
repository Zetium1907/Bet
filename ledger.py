"""Bahis defteri: oynadığınız bahisler, otomatik sonuçlandırma, kâr/zarar.

Kalıcı saklama: GITHUB_TOKEN (yalnız "gist" yetkili) verilirse kayıtlar sizin GitHub hesabınızda gizli bir
gist'te tutulur; sunucu uyusa da silinmez, her cihazdan aynı defter görünür. Token yoksa kayıtlar sunucuda
geçici tutulur (uyuyunca silinir); CSV olarak indirip geri yükleyebilirsiniz.
"""
from __future__ import annotations

__version__ = "v38"

import csv
import io
import json
import time
import uuid
from datetime import datetime

import requests

import espn
import results
from espn import CACHE, TZ

GIST_DESC = "bahis-defteri (Bahis Analiz uygulaması)"
GIST_FILE = "bahis_defteri.json"
LOCAL = CACHE / "bahis_defteri.json"


class Ledger:
    def __init__(self, token=None):
        self.token = (token or "").strip()
        self.gist_id = None
        self.error = None
        self.mode = "gist" if self.token else "yerel"

    # ------------------------------------------------------------ depolama
    def _h(self):
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28"}

    def _find_gist(self):
        if self.gist_id:
            return self.gist_id
        page = 1
        while page <= 5:
            r = requests.get("https://api.github.com/gists", headers=self._h(), params={"per_page": 100, "page": page}, timeout=15)
            r.raise_for_status()
            items = r.json()
            for g in items:
                if g.get("description") == GIST_DESC and GIST_FILE in (g.get("files") or {}):
                    self.gist_id = g["id"]
                    return self.gist_id
            if len(items) < 100:
                break
            page += 1
        r = requests.post("https://api.github.com/gists", headers=self._h(), timeout=15,
                          json={"description": GIST_DESC, "public": False, "files": {GIST_FILE: {"content": "[]"}}})
        r.raise_for_status()
        self.gist_id = r.json()["id"]
        return self.gist_id

    def load(self):
        if self.mode == "gist":
            try:
                gid = self._find_gist()
                r = requests.get(f"https://api.github.com/gists/{gid}", headers=self._h(), timeout=15)
                r.raise_for_status()
                f = (r.json().get("files") or {}).get(GIST_FILE) or {}
                content = f.get("content")
                if f.get("truncated") and f.get("raw_url"):
                    content = requests.get(f["raw_url"], headers=self._h(), timeout=15).text
                self.error = None
                return json.loads(content or "[]")
            except Exception as e:
                self.error = f"GitHub'a bağlanılamadı ({type(e).__name__}); geçici kayıt kullanılıyor."
        try:
            return json.loads(LOCAL.read_text())
        except Exception:
            return []

    def load_file(self, name, default=None):
        """Aynı gizli gist'te başka bir dosya (kupon arşivi, karne)."""
        if self.mode != "gist":
            return default
        try:
            gid = self._find_gist()
            r = requests.get(f"https://api.github.com/gists/{gid}", headers=self._h(), timeout=15)
            r.raise_for_status()
            f = (r.json().get("files") or {}).get(name)
            if not f:
                return default
            content = f.get("content")
            if f.get("truncated") and f.get("raw_url"):
                content = requests.get(f["raw_url"], headers=self._h(), timeout=20).text
            return json.loads(content)
        except Exception:
            return default

    def save_file(self, name, obj):
        if self.mode != "gist":
            return False
        try:
            gid = self._find_gist()
            r = requests.patch(f"https://api.github.com/gists/{gid}", headers=self._h(), timeout=20,
                               json={"files": {name: {"content": json.dumps(obj, ensure_ascii=False, default=str)}}})
            r.raise_for_status()
            return True
        except Exception:
            return False

    def save(self, bets):
        data = json.dumps(bets, ensure_ascii=False, default=str)
        try:
            LOCAL.write_text(data)
        except Exception:
            pass
        if self.mode == "gist":
            try:
                gid = self._find_gist()
                r = requests.patch(f"https://api.github.com/gists/{gid}", headers=self._h(), timeout=15,
                                   json={"files": {GIST_FILE: {"content": data}}})
                r.raise_for_status()
                self.error = None
                return True
            except Exception as e:
                self.error = f"GitHub'a kaydedilemedi ({type(e).__name__})."
                return False
        return True


# ---------------------------------------------------------------- kayıt
def _leg(c):
    keep = ("Maç", "mid", "lg", "Saat", "Spor", "Bahis", "kod", "p", "Oran", "Site", "Gerçek", "kickoff", "ko", "f", "Tahmin", "sd",
            "k11", "Yıldız", "Değer")
    d = {k: c.get(k) for k in keep}
    d["Öneri"] = c.get("Oran")  # uygulamanın gösterdiği oran (oran kaybını ölçmek için)
    return d


def new_bet(legs, odds, stake, note=""):
    legs = [_leg(c) for c in legs]
    if len(legs) == 1:
        legs[0]["Oran"] = round(float(odds), 2)  # CLV sizin oynadığınız orana göre
    return {"id": uuid.uuid4().hex[:10], "t": datetime.now(TZ).isoformat(timespec="minutes"),
            "tür": "Tekli" if len(legs) == 1 else f"Kombine ({len(legs)})", "legs": legs,
            "oran": round(float(odds), 2), "tutar": round(float(stake), 2), "p": _prod(c.get("p") for c in legs),
            "durum": None, "elle": False, "clv": None, "not": note}


def _prod(xs):
    v = 1.0
    for x in xs:
        if not x:
            return None
        v *= float(x)
    return v


def settle_all(bets):
    """Bekleyen bahisleri sonuçlandır. Elle işaretlenenlere dokunmaz. Değişiklik varsa True."""
    pending = [b for b in bets if b.get("durum") is None and not b.get("elle")]
    if not pending:
        return False
    R = results.fetch_results([c for b in pending for c in b["legs"]])
    changed = False
    for b in pending:
        st = [results.settle(c, R.get(c["mid"])) for c in b["legs"]]
        if any(s is False for s in st):
            b["durum"] = False
        elif any(s is None for s in st):
            continue
        elif all(s == "iade" for s in st):
            b["durum"] = "iade"
        elif len(st) == 1 and st[0] in ("yarım kazanç", "yarım kayıp"):
            b["durum"] = st[0]
        else:
            b["durum"] = True
            # iade = oran 1, yarım kazanç/kayıp = Asya çizgisi kuralı; oynanan oran ayaklara orantılı dağıtılır
            if any(s is not True for s in st):
                scale = b["oran"] / (_prod(c["Oran"] for c in b["legs"]) or b["oran"])
                eff = _prod(results.leg_factor(s, c["Oran"]) for c, s in zip(b["legs"], st)) or 0
                b["oran_etkin"] = round(eff * scale, 3)
        if len(b["legs"]) == 1:
            cl = results.clv(b["legs"][0], R.get(b["legs"][0]["mid"]))
        else:  # kombine: oynanan oran / kapanış oranlarının çarpımı (tüm ayaklarda kapanış varsa)
            cs = [results.close_odds(c, R.get(c["mid"])) for c in b["legs"]]
            cl = b["oran"] / _prod(cs) - 1 if all(cs) else None
        if cl is not None or len(b["legs"]) == 1:
            b["clv"] = cl
        leg0 = b["legs"][0]
        if len(b["legs"]) == 1 and leg0.get("Öneri"):
            co = results.close_odds(leg0, R.get(leg0["mid"]))
            b["clv_oneri"] = leg0["Öneri"] / co - 1 if co and leg0.get("Gerçek") else None
        changed = True
    return changed


def ret(b):
    if b.get("durum") is True:
        return b["tutar"] * b.get("oran_etkin", b["oran"])
    if b.get("durum") == "yarım kazanç":
        return b["tutar"] / 2 * b["oran"] + b["tutar"] / 2
    if b.get("durum") == "yarım kayıp":
        return b["tutar"] / 2
    if b.get("durum") == "iade":
        return b["tutar"]
    if b.get("durum") is False:
        return 0.0
    return None


MIN_EDGE = 0.02


def min_odds(p):
    """Bahsin değerli olması için gereken en düşük oran (en az %2 avantaj)."""
    return (1 + MIN_EDGE) / p if p else None


def diagnose(bets):
    """Defterdeki bahislerin teşhisi: oran kaybı, değersiz oran, kupon türü, tutar dağılımı, örneklem."""
    rows, notes = [], []
    for b in bets:
        p = b.get("p")
        mo = min_odds(p)
        sug = _prod(c.get("Öneri") for c in b["legs"]) if all(c.get("Öneri") for c in b["legs"]) else None
        rows.append({"b": b, "ev": (p * b["oran"] - 1) if p else None, "min": mo,
                     "kayip": (b["oran"] / sug - 1) if sug else None, "kombine": len(b["legs"]) > 1})
    n = len(rows)
    if not n:
        return rows, notes
    stake = sum(r["b"]["tutar"] for r in rows) or 1
    neg = [r for r in rows if r["ev"] is not None and r["ev"] < 0]
    if neg:
        st_neg = sum(r["b"]["tutar"] for r in neg)
        notes.append(("❌", f"{len(neg)}/{n} bahis, model olasılığına göre değeri olmayan oranla oynanmış (tutarın %{st_neg / stake * 100:.0f}'i). "
                            "Bu bahislerde uzun vadede kaybetmek beklenir. Kural: sitenizdeki oran 'Asgari oran'ın altındaysa oynamayın."))
    ls = [r["kayip"] for r in rows if r["kayip"] is not None]
    if ls:
        avg = sum(ls) / len(ls)
        if avg < -0.03:
            notes.append(("❌", f"Oynadığınız oranlar uygulamanın gösterdiği oranlardan ortalama %{-avg * 100:.0f} düşük. Uygulamadaki değer "
                                "yabancı sitelerin (DraftKings/bet365/Pinnacle) oranlarıyla hesaplanıyor; daha düşük oranda değer kaybolur."))
        else:
            notes.append(("✅", f"Oynadığınız oranlar gösterilen oranlara yakın (ortalama {avg * 100:+.1f}%)."))
    cb = [r for r in rows if r["kombine"]]
    if cb and len(cb) / n >= 0.4:
        notes.append(("⚠️", f"Bahislerin %{len(cb) / n * 100:.0f}'i kombine. Her ayak site marjını katlar; kârlı oyunun ağırlığı tekli bahislerde olmalı."))
    big = max(rows, key=lambda r: r["b"]["tutar"])["b"]
    if big["tutar"] / stake >= 0.15 and n >= 3:
        notes.append(("⚠️", f"Tek bahse toplam tutarın %{big['tutar'] / stake * 100:.0f}'i yatırılmış ({big['tutar']:.0f} TL). Profesyonel kural: "
                            "her bahis kasanın %1-3'ü; tek sonuç kasayı sarsmamalı."))
    done = [r for r in rows if r["b"].get("durum") is not None]
    if len(done) < 100:
        notes.append(("ℹ️", f"{len(done)} sonuçlanmış bahis var. 100'ün altında kazanç/kayıp büyük ölçüde şanstır; asıl ölçü değer ve CLV'dir."))
    return rows, notes


def summary(bets):
    done = [b for b in bets if b.get("durum") is not None]
    stake = sum(b["tutar"] for b in done)
    back = sum(ret(b) for b in done)
    won = sum(1 for b in done if b["durum"] in (True, "yarım kazanç"))
    lost = sum(1 for b in done if b["durum"] in (False, "yarım kayıp"))
    clvs = [b["clv"] for b in done if b.get("clv") is not None]
    mclv = [b["clv_oneri"] for b in done if b.get("clv_oneri") is not None]
    exp = sum(b["tutar"] * (b["p"] * b["oran"] - 1) for b in done if b.get("p"))
    return {"n": len(bets), "done": len(done), "open": len(bets) - len(done), "won": won, "lost": lost,
            "stake": stake, "back": back, "net": back - stake, "roi": (back / stake - 1) if stake else None,
            "clv": sum(clvs) / len(clvs) if clvs else None, "exp": exp, "mclv": sum(mclv) / len(mclv) if mclv else None,
            "open_stake": sum(b["tutar"] for b in bets if b.get("durum") is None)}


def to_csv(bets):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "tarih", "tür", "seçimler", "oran", "tutar", "durum", "dönen", "net", "json"])
    for b in bets:
        r = ret(b)
        w.writerow([b["id"], b["t"], b["tür"], " | ".join(f"{c['Maç']}: {c['Bahis']}" for c in b["legs"]), b["oran"], b["tutar"],
                    {True: "kazandı", False: "kaybetti", "iade": "iade", None: "bekliyor", "yarım kazanç": "yarım kazanç",
                     "yarım kayıp": "yarım kayıp"}[b.get("durum")],
                    "" if r is None else round(r, 2), "" if r is None else round(r - b["tutar"], 2), json.dumps(b, ensure_ascii=False)])
    return buf.getvalue().encode("utf-8-sig")


def from_csv(data):
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    out = []
    for r in rows:
        try:
            out.append(json.loads(r["json"]))
        except Exception:
            pass
    return out
