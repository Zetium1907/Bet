"""Ek veri: xG (Understat), hakem istatistikleri (ESPN sezon maçlarından), sakat/cezalı oyuncular
(Transfermarkt + ESPN kadro + son maçta kırmızı kart). Her kaynak ayrı ayrı başarısız olabilir; uygulama
o bilgiyi "alınamadı" diye gösterip devam eder.
"""
from __future__ import annotations

__version__ = "v39"

import html
import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone

import threading

import requests

import espn
from espn import CACHE, SITE, TZ, DataError, get, norm, pmap

UNDERSTAT = {"eng.1": "EPL", "esp.1": "La_liga", "ita.1": "Serie_A", "ger.1": "Bundesliga", "fra.1": "Ligue_1"}
TM = {"eng.1": ("premier-league", "GB1"), "esp.1": ("laliga", "ES1"), "ita.1": ("serie-a", "IT1"), "ger.1": ("bundesliga", "L1"),
      "fra.1": ("ligue-1", "FR1"), "tur.1": ("super-lig", "TR1"), "ned.1": ("eredivisie", "NL1")}
TM_CUPS = {"uefa.champions": ("uefa-champions-league", "CL"), "uefa.europa": ("europa-league", "EL"),
           "uefa.europa.conf": ("uefa-conference-league", "UCOL")}
ALIAS = {"internazionale": "inter", "rasenballsport": "rb", "stade rennais": "rennes", "koln": "cologne", "fc koln": "cologne",
         "monchengladbach": "gladbach", "m gladbach": "gladbach", "wolverhampton wanderers": "wolverhampton",
         "paris saint germain": "psg", "paris sg": "psg", "olympique lyonnais": "lyon", "olympique marseille": "marseille",
         "olympique de marseille": "marseille", "athletic bilbao": "athletic club", "manchester utd": "manchester united",
         "nottm forest": "nottingham forest", "spurs": "tottenham", "sheffield utd": "sheffield united"}
_STATUS = {}  # kaynak durumu (arayüzde gösterilir)
_LOCKS = {}
_GL = threading.Lock()


def _lock(name):
    with _GL:
        return _LOCKS.setdefault(name, threading.Lock())


_MEM = {}


def once(fn, ttl=1800):
    """Aynı lig için eşzamanlı istekleri tek indirmeye indirger ve sonucu 30 dk bellekte tutar
    (her analizde diskten büyük dosya okuyup ayrıştırmamak için)."""
    def w(lg, *a, **k):
        key = (fn.__name__, lg)
        hit = _MEM.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        with _lock(f"{fn.__name__}:{lg}"):
            hit = _MEM.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            r = fn(lg, *a, **k)
            if r is not None:
                _MEM[key] = (time.time(), r)
            return r
    w.__name__ = fn.__name__
    return w


def status():
    return dict(_STATUS)


def _key(name):
    s = " ".join(norm(name))
    for a, b in ALIAS.items():
        s = re.sub(rf"\b{a}\b", b, s)
    return set(s.split())


def best_match(name, options):
    """En iyi eşleşen ad (token benzerliği); belirsizse None."""
    k = _key(name)
    scored = []
    for o in options:
        ko = _key(o)
        if not k or not ko:
            continue
        inter = k & ko
        sc = len(inter) / len(k | ko) + (0.25 if any(len(w) >= 5 for w in inter) else 0)
        scored.append((sc, o))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 0.34 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return scored[0][1]


def _season_start(today=None):
    t = today or datetime.now(TZ).date()
    return t.year if t.month >= 7 else t.year - 1


# ======================================================== ClubElo (ücretsiz, tüm Avrupa)
ELO_COUNTRY = {"eng.1": "ENG", "esp.1": "ESP", "ita.1": "ITA", "tur.1": "TUR", "ger.1": "GER", "fra.1": "FRA", "ned.1": "NED"}
ELO_ALIAS = {"Man City": "Manchester City", "Man United": "Manchester United", "Paris SG": "Paris Saint-Germain",
             "Atletico": "Atletico Madrid", "Bilbao": "Athletic Club", "Sociedad": "Real Sociedad", "Betis": "Real Betis",
             "Celta": "Celta Vigo", "Forest": "Nottingham Forest", "Wolves": "Wolverhampton", "Bayern": "Bayern Munich",
             "Leverkusen": "Bayer Leverkusen", "Dortmund": "Borussia Dortmund", "Gladbach": "Borussia Monchengladbach",
             "Frankfurt": "Eintracht Frankfurt", "Koeln": "FC Cologne", "Basaksehir": "Istanbul Basaksehir", "Inter": "Internazionale",
             "Milan": "AC Milan", "Verona": "Hellas Verona", "PSV": "PSV Eindhoven", "AZ": "AZ Alkmaar", "Twente": "FC Twente",
             "Utrecht": "FC Utrecht", "Brest": "Stade Brestois", "Rennes": "Stade Rennais", "Sheffield United": "Sheffield United",
             "Newcastle": "Newcastle United", "West Ham": "West Ham United", "Tottenham": "Tottenham Hotspur", "Brighton": "Brighton & Hove Albion",
             "Leeds": "Leeds United", "Sporting": "Sporting CP", "Salzburg": "Red Bull Salzburg", "Leipzig": "RB Leipzig",
             "Mainz": "Mainz 05", "Stuttgart": "VfB Stuttgart", "Freiburg": "SC Freiburg", "Hoffenheim": "TSG Hoffenheim",
             "Lens": "RC Lens", "Lille": "LOSC Lille", "Marseille": "Olympique Marseille", "Lyon": "Olympique Lyonnais",
             "Monaco": "AS Monaco", "Nice": "OGC Nice", "Roma": "AS Roma", "Sevilla": "Sevilla FC", "Valencia": "Valencia CF",
             "Villarreal": "Villarreal CF", "Galatasaray": "Galatasaray", "Fenerbahce": "Fenerbahce", "Besiktas": "Besiktas",
             "Trabzonspor": "Trabzonspor"}


@once
def elo_table():
    """api.clubelo.com: günün Elo puanları (CSV: Rank,Club,Country,Level,Elo,From,To). 12 saat önbellek."""
    p = CACHE / "clubelo.json"
    c = espn._read(p)
    if c and time.time() - c["t"] < 12 * 3600:
        return c["d"]
    try:
        day = datetime.now(TZ).date().isoformat()
        r = requests.get(f"http://api.clubelo.com/{day}", timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        rows = []
        for line in r.text.strip().splitlines()[1:]:
            f = line.split(",")
            if len(f) >= 5:
                try:
                    rows.append({"club": f[1], "c": f[2], "lvl": f[3], "elo": float(f[4])})
                except ValueError:
                    pass
        if len(rows) < 100:
            raise DataError("ClubElo boş")
        _STATUS["Elo (ClubElo)"] = f"{len(rows)} takım"
        try:
            p.write_text(json.dumps({"t": time.time(), "d": rows}))
        except Exception:
            pass
        return rows
    except Exception as e:
        _STATUS["Elo (ClubElo)"] = f"alınamadı ({type(e).__name__})"
        return c["d"] if c else None


def elo_pair(lg, home, away):
    """İki takımın Elo puanı (ya da None). Lig maçında yalnız o ülkenin takımları içinde aranır."""
    rows = elo_table()
    if not rows:
        return None
    cc = ELO_COUNTRY.get(lg)
    pool = [r for r in rows if not cc or r["c"] == cc]
    elo_of = {r["club"]: r["elo"] for r in pool}
    full = {ELO_ALIAS.get(c, c): c for c in elo_of}
    out = []
    for t in (home, away):
        m = best_match(t, list(full))
        c = full[m] if m else best_match(t, list(elo_of))
        if not c:
            return None
        out.append((c, elo_of[c]))
    if out[0][0] == out[1][0]:
        return None
    return {"home": out[0], "away": out[1]}


# ======================================================== xG (Understat)
@once
def understat(lg):
    slug = UNDERSTAT.get(lg)
    if not slug:
        return None
    season = _season_start()
    p = CACHE / f"us_{slug}_{season}.json"
    c = espn._read(p)
    if c and time.time() - c["t"] < 6 * 3600:
        return c["d"]
    try:
        r = requests.get(f"https://understat.com/getLeagueData/{slug}/{season}", timeout=15,
                         headers={**espn.UA, "X-Requested-With": "XMLHttpRequest", "Referer": f"https://understat.com/league/{slug}/{season}"})
        r.raise_for_status()
        try:
            d = r.json()
        except ValueError:  # Understat yapısını değiştirdiyse: sayfadaki gömülü veri
            pg = requests.get(f"https://understat.com/league/{slug}/{season}", timeout=15, headers=espn.UA).text
            m_ = re.search(r"datesData\s*=\s*JSON\.parse\('(.*?)'\)", pg)
            if not m_:
                raise
            import codecs
            d = {"dates": json.loads(codecs.decode(m_.group(1), "unicode_escape"))}
        dates = [m for m in d.get("dates") or [] if m.get("isResult")]
        p.write_text(json.dumps({"t": time.time(), "d": dates}))
        _STATUS["xG (Understat)"] = "tamam"
        return dates
    except Exception as e:
        _STATUS["xG (Understat)"] = f"alınamadı ({type(e).__name__})"
        return c["d"] if c else None


def xg_profile(lg, team_name, last=6):
    """→ {'name','gp','xg','xga','xg_home','xga_home','xg_away','xga_away','l_xg','l_xga','lg_avg'}"""
    ms = understat(lg)
    if not ms:
        return None
    names = {m["h"]["title"] for m in ms} | {m["a"]["title"] for m in ms}
    nm = best_match(team_name, names)
    if not nm:
        return None
    rows = []
    for m in sorted(ms, key=lambda m: m.get("datetime") or ""):
        home = m["h"]["title"] == nm
        if not home and m["a"]["title"] != nm:
            continue
        xh, xa = float(m["xG"]["h"]), float(m["xG"]["a"])
        rows.append({"home": home, "xg": xh if home else xa, "xga": xa if home else xh})
    if len(rows) < 3:
        return None
    lg_avg = sum(float(m["xG"]["h"]) + float(m["xG"]["a"]) for m in ms) / (2 * len(ms))
    avg = lambda rs, k: sum(r[k] for r in rs) / len(rs) if rs else None
    H = [r for r in rows if r["home"]]
    A = [r for r in rows if not r["home"]]
    return {"name": nm, "gp": len(rows), "xg": avg(rows, "xg"), "xga": avg(rows, "xga"), "xg_home": avg(H, "xg"), "xga_home": avg(H, "xga"),
            "xg_away": avg(A, "xg"), "xga_away": avg(A, "xga"), "l_xg": avg(rows[-last:], "xg"), "l_xga": avg(rows[-last:], "xga"), "lg_avg": lg_avg}


# ======================================================== hakem
def _referee(S):
    for o in ((S or {}).get("gameInfo") or {}).get("officials") or []:
        pos = ((o.get("position") or {}).get("name") or "").lower()
        if pos == "referee" or (pos.startswith("referee") and "assistant" not in pos):
            return o.get("displayName") or o.get("fullName")
    return None


@once
def league_scan(lg):
    """Bu sezon ligdeki tüm bitmiş maçlar: skor, ilk yarı skoru, kutu istatistikleri, hakem (12 saat önbellek)."""
    p = CACHE / f"scan_{lg}_{_season_start()}.json"
    c = espn._read(p)
    if c and time.time() - c["t"] < 12 * 3600:
        return c["d"]
    start = date(_season_start(), 7, 1)
    today = datetime.now(TZ).date()
    # ESPN uzun tarih aralığında hata verebiliyor: sezon 2 haftalık parçalarla çekilir (eski parçalar uzun süre önbellekte)
    evs, fails, d0 = {}, 0, start
    while d0 <= today:
        d1 = min(d0 + timedelta(days=13), today)
        try:
            sb = get(f"{SITE}/soccer/{lg}/scoreboard", {"dates": f"{d0:%Y%m%d}-{d1:%Y%m%d}", "limit": 300},
                     ttl=(30 * 86400 if (today - d1).days > 3 else 3 * 3600)) or {}
            for e in sb.get("events") or []:
                if ((e.get("status") or {}).get("type") or {}).get("state") == "post":
                    evs[e["id"]] = e
        except DataError:
            fails += 1
        d0 = d1 + timedelta(days=1)
    evs = list(evs.values())
    if not evs:
        _STATUS["Sezon verisi"] = "alınamadı"
        return c["d"] if c else None

    def one(e):
        try:
            return e, get(f"{SITE}/soccer/{lg}/summary", {"event": e["id"]}, ttl=30 * 86400)
        except DataError:
            return e, None
    import results
    import soccer
    rows = []
    for e, S in pmap(one, evs, workers=12):
        comp = (e.get("competitions") or [{}])[0]
        tm = {x.get("homeAway"): x for x in comp.get("competitors") or []}
        if "home" not in tm or "away" not in tm:
            continue
        row = {"date": e.get("date"), "h": str((tm["home"].get("team") or {}).get("id")), "a": str((tm["away"].get("team") or {}).get("id")),
               "hn": (tm["home"].get("team") or {}).get("displayName"), "an": (tm["away"].get("team") or {}).get("displayName"),
               "hg": soccer._float((tm["home"].get("score") or {}).get("value") if isinstance(tm["home"].get("score"), dict) else tm["home"].get("score")),
               "ag": soccer._float((tm["away"].get("score") or {}).get("value") if isinstance(tm["away"].get("score"), dict) else tm["away"].get("score")),
               "h1": None, "box": None, "ref": None, "fouls": None}
        if S:
            r = results.soccer_result(S)
            row["hg"], row["ag"] = r["gh"], r["ga"]
            row["h1"] = r["h1"]
            if "home" in r["box"] and "away" in r["box"]:
                row["box"] = r["box"]
            row["ref"] = _referee(S)
            f = 0.0
            for t in ((S.get("boxscore") or {}).get("teams") or []):
                for st_ in t.get("statistics") or []:
                    if st_.get("name") == "foulsCommitted":
                        f += soccer._float(st_.get("displayValue"), 0)
            row["fouls"] = f
        if row["hg"] is not None and row["ag"] is not None:
            rows.append(row)
    try:
        p.write_text(json.dumps({"t": time.time(), "d": rows}))
    except Exception:
        pass
    _STATUS["Sezon verisi"] = f"{len(rows)} maç"
    return rows


def _w(iso, half_life=120):
    d = espn.local_dt(iso)
    if not d:
        return 1.0
    days = max(0.0, (datetime.now(TZ) - d).total_seconds() / 86400)
    return 0.5 ** (days / half_life)


@once
def referee_table(lg):
    rows = league_scan(lg) or []
    tab, tot_c, tot_n, tot_f = {}, 0.0, 0, 0.0
    for r in rows:
        if not r.get("ref") or not r.get("box"):
            continue
        cards = r["box"]["home"].get("cards", 0) + r["box"]["away"].get("cards", 0)
        t = tab.setdefault(r["ref"], {"n": 0, "cards": 0.0, "fouls": 0.0, "home_c": 0.0})
        t["n"] += 1
        t["cards"] += cards
        t["fouls"] += r.get("fouls") or 0
        t["home_c"] += r["box"]["home"].get("cards", 0)
        tot_c += cards
        tot_f += r.get("fouls") or 0
        tot_n += 1
    if not tot_n:
        return None
    return {"refs": tab, "lg_cards": tot_c / tot_n, "lg_fouls": tot_f / tot_n, "n": tot_n}


# ======================================================== rakip gücüne göre düzeltilmiş model
def dc_fit(lg, half_life=120, prior=3.0):
    """Zaman ağırlıklı Poisson güç modeli (Dixon-Coles / Maher tipi).
    λ_ev = exp(mu + ev_avantajı + hücum_ev + savunma_dep), λ_dep = exp(mu + hücum_dep + savunma_ev).
    Az maç oynayan takım lig ortalamasına çekilir (prior)."""
    rows = league_scan(lg) or []
    rows = [r for r in rows if r.get("hg") is not None]
    if len(rows) < 30:
        return None
    W = [_w(r["date"], half_life) for r in rows]
    teams = sorted({r["h"] for r in rows} | {r["a"] for r in rows})
    att = {t: 0.0 for t in teams}
    de = {t: 0.0 for t in teams}
    sw = sum(W)
    mu = math.log(max(0.3, sum(w * r["ag"] for w, r in zip(W, rows)) / sw))
    home = math.log(max(0.3, sum(w * r["hg"] for w, r in zip(W, rows)) / sw)) - mu
    for _ in range(60):
        for t in teams:
            g = e = 0.0
            for w, r in zip(W, rows):
                if r["h"] == t:
                    g += w * r["hg"]
                    e += w * math.exp(mu + home + de[r["a"]])
                elif r["a"] == t:
                    g += w * r["ag"]
                    e += w * math.exp(mu + de[r["h"]])
            base = math.exp(mu)
            att[t] = math.log((g + prior * base) / (e + prior * base)) if e else 0.0
        for t in teams:
            g = e = 0.0
            for w, r in zip(W, rows):
                if r["h"] == t:
                    g += w * r["ag"]
                    e += w * math.exp(mu + att[r["a"]])
                elif r["a"] == t:
                    g += w * r["hg"]
                    e += w * math.exp(mu + home + att[r["h"]])
            base = math.exp(mu)
            de[t] = math.log((g + prior * base) / (e + prior * base)) if e else 0.0
        ma, md = sum(att.values()) / len(att), sum(de.values()) / len(de)
        for t in teams:
            att[t] -= ma
            de[t] -= md
        mu = math.log(max(0.2, sum(w * r["ag"] for w, r in zip(W, rows)) / sum(w * math.exp(att[r["a"]] + de[r["h"]]) for w, r in zip(W, rows))))
        home = math.log(max(0.2, sum(w * r["hg"] for w, r in zip(W, rows)) /
                            sum(w * math.exp(mu + att[r["h"]] + de[r["a"]]) for w, r in zip(W, rows)))) - mu
    n = {t: sum(1 for r in rows if t in (r["h"], r["a"])) for t in teams}
    return {"att": att, "def": de, "mu": mu, "home": home, "n": n, "games": len(rows)}


def dc_lambda(lg, hid, aid, neutral=False):
    m = dc_fit_cached(lg)
    if not m or hid not in m["att"] or aid not in m["att"]:
        return None
    h = 0.0 if neutral else m["home"]
    lh = math.exp(m["mu"] + h + m["att"][hid] + m["def"][aid])
    la = math.exp(m["mu"] + m["att"][aid] + m["def"][hid])
    return {"lh": lh, "la": la, "home_adv": math.exp(m["home"]), "nh": m["n"][hid], "na": m["n"][aid], "games": m["games"],
            "att_h": math.exp(m["att"][hid]), "def_h": math.exp(m["def"][hid]), "att_a": math.exp(m["att"][aid]), "def_a": math.exp(m["def"][aid])}


_DC = {}


def dc_fit_cached(lg):
    c = _DC.get(lg)
    if c and time.time() - c[0] < 3 * 3600:
        return c[1]
    with _lock(f"dc:{lg}"):
        c = _DC.get(lg)
        if c and time.time() - c[0] < 3 * 3600:
            return c[1]
        m = dc_fit(lg)
        _DC[lg] = (time.time(), m)
        return m


# ======================================================== sezon boyu takım istatistikleri / yarı payı
def season_profile(lg, tid, half_life=90):
    """Zaman ağırlıklı sezon ortalamaları: şut, isabetli şut, kurtarış, korner, kart (yaptığı/yaptırdığı) + gol."""
    rows = [r for r in (league_scan(lg) or []) if r.get("box") and tid in (r["h"], r["a"])]
    if len(rows) < 4:
        return None
    f, a, sw, g = {}, {}, 0.0, 0.0
    for r in rows:
        w = _w(r["date"], half_life)
        side, opp = ("home", "away") if r["h"] == tid else ("away", "home")
        for k in ("total", "on", "saves", "corners", "cards"):
            f[k] = f.get(k, 0) + w * r["box"][side].get(k, 0)
            a[k] = a.get(k, 0) + w * r["box"][opp].get(k, 0)
        g += w * (r["hg"] if side == "home" else r["ag"])
        sw += w
    return {"n": len(rows), "for": {k: v / sw for k, v in f.items()}, "against": {k: v / sw for k, v in a.items()}, "gf": g / sw}


def h1_share(lg, hid, aid):
    """Maçta golün ilk yarıya düşen payı (iki takımın sezon verisi + lig ortalamasına çekme)."""
    rows = [r for r in (league_scan(lg) or []) if r.get("h1")]
    if len(rows) < 30:
        return None
    tot = sum(r["hg"] + r["ag"] for r in rows) or 1
    lg_share = sum(sum(r["h1"]) for r in rows) / tot

    def team(t):
        rs = [r for r in rows if t in (r["h"], r["a"])]
        g = sum(r["hg"] + r["ag"] for r in rs)
        h = sum(sum(r["h1"]) for r in rs)
        return (h + 12 * lg_share) / (g + 12) if rs else lg_share
    return max(0.35, min(0.55, (team(hid) + team(aid)) / 2)), lg_share


def cached_scan(lg):
    """Lig taraması yalnız sunucuda varsa (internetten çekmeden)."""
    c = espn._read(CACHE / f"scan_{lg}_{_season_start()}.json")
    return c["d"] if c else None


def _ref_lookup(lg, ref):
    """Önce bu lig, sonra sunucuda taranmış diğer ligler (hakemler Avrupa kupalarında da görev alır)."""
    tab = referee_table(lg)
    if tab:
        key = ref if ref in tab["refs"] else best_match(ref, list(tab["refs"]))
        if key and tab["refs"].get(key, {}).get("n"):
            return key, tab["refs"][key], tab, lg
    for other in espn.SOCCER:
        if other == lg or other in espn.CUPS:
            continue
        rows = cached_scan(other)
        if not rows:
            continue
        t2 = referee_table(other)
        if not t2:
            continue
        key = ref if ref in t2["refs"] else best_match(ref, list(t2["refs"]))
        if key and t2["refs"].get(key, {}).get("n", 0) >= 3:
            return key, t2["refs"][key], t2, other
    return None, None, tab, None


def referee_info(lg, summary, name=None, teams=None):
    """Hakem: ESPN → (yoksa) Transfermarkt ataması → (yoksa) kullanıcının seçtiği isim.
    Kart eğilimi: lig verisi (ya da diğer liglerdeki maçları); hiç yoksa Transfermarkt sezon istatistiği."""
    ref, origin, tmr = name, "elle seçildi" if name else None, None
    if not ref:
        ref = _referee(summary)
        origin = "ESPN" if ref else None
    if not ref and teams:
        tmr = tm_referee(lg, teams[0], teams[1])
        if tmr:
            ref, origin = tmr["name"], "Transfermarkt"
    if not ref:
        return None
    key, r, tab, src = _ref_lookup(lg, ref)
    if not r:
        st_ = tm_referee_stats(tmr or (tm_referee(lg, *teams) if teams else None) or {})
        lgc = (tab or {}).get("lg_cards") or 4.2
        if st_:
            n, avg = st_["n"], st_["cards"]
            w = n / (n + 4)
            k = max(0.75, min(1.35, (w * avg + (1 - w) * lgc) / lgc))
            return {"name": ref, "n": n, "cards": avg, "fouls": None, "home_share": None, "lg_cards": lgc, "k": k,
                    "src": "tm", "manual": bool(name), "origin": origin}
        return {"name": ref, "n": 0, "lg_cards": lgc, "manual": bool(name), "origin": origin}
    n = r["n"]
    avg = r["cards"] / n
    w = n / (n + 4)
    k = max(0.75, min(1.35, (w * avg + (1 - w) * tab["lg_cards"]) / tab["lg_cards"]))
    return {"name": key, "n": n, "cards": avg, "fouls": r["fouls"] / n, "home_share": r["home_c"] / max(1, r["cards"]),
            "lg_cards": tab["lg_cards"], "k": k, "src": src if src != lg else None, "manual": bool(name), "origin": origin}


def referee_list(lg):
    """Hakem seçimi için: bu ligin (yoksa taranmış diğer liglerin) hakemleri, maç sayısına göre."""
    out = {}
    for l_ in [lg] + [x for x in espn.SOCCER if x != lg and x not in espn.CUPS and cached_scan(x)]:
        tab = referee_table(l_) if (l_ == lg or cached_scan(l_)) else None
        for nm, r in ((tab or {}).get("refs") or {}).items():
            if r["n"] >= 2 and nm not in out:
                out[nm] = {"n": r["n"], "cards": r["cards"] / r["n"], "lg": l_}
    return dict(sorted(out.items(), key=lambda kv: (kv[1]["lg"] != lg, -kv[1]["n"])))


# ======================================================== hava durumu (Open-Meteo, anahtarsız)
WX_CODES = {0: "☀️", 1: "🌤️", 2: "⛅", 3: "☁️", 45: "🌫️", 48: "🌫️", 51: "🌦️", 53: "🌦️", 55: "🌧️", 61: "🌧️", 63: "🌧️", 65: "🌧️",
            71: "🌨️", 73: "🌨️", 75: "❄️", 80: "🌦️", 81: "🌧️", 82: "⛈️", 95: "⛈️", 96: "⛈️", 99: "⛈️"}


def weather(summary, ko):
    """Maç saatinde stadyumun hava durumu: sıcaklık, yağış (mm/saat), rüzgâr (km/s). Maçtan en fazla 6 gün önce."""
    try:
        v = ((summary or {}).get("gameInfo") or {}).get("venue") or {}
        ad = v.get("address") or {}
        city, country = ad.get("city"), ad.get("country")
        if not city or not ko:
            return None
        now = datetime.now(TZ)
        if (ko - now).days > 6 or (now - ko).days > 1:
            return None
        key = norm(f"{city} {country}")
        p = CACHE / "geo.json"
        geo = espn._read(p) or {"t": 0, "d": {}}
        if key not in geo["d"]:
            r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                             params={"name": city, "count": 5, "language": "en", "format": "json"}, timeout=10).json()
            res = r.get("results") or []
            pick = next((x for x in res if country and country.lower() in (x.get("country") or "").lower()), res[0] if res else None)
            geo["d"][key] = [pick["latitude"], pick["longitude"]] if pick else None
            geo["t"] = time.time()
            p.write_text(json.dumps(geo))
        ll = geo["d"].get(key)
        if not ll:
            return None
        kou = ko.astimezone(timezone.utc)
        d = get("https://api.open-meteo.com/v1/forecast",
                {"latitude": ll[0], "longitude": ll[1], "hourly": "temperature_2m,precipitation,wind_speed_10m,weather_code",
                 "start_date": f"{kou:%Y-%m-%d}", "end_date": f"{kou:%Y-%m-%d}", "timezone": "UTC"}, ttl=3 * 3600) or {}
        h = d.get("hourly") or {}
        times = h.get("time") or []
        tgt = f"{kou:%Y-%m-%dT%H}:00"
        i = times.index(tgt) if tgt in times else min(range(len(times)), key=lambda j: abs(int(times[j][11:13]) - kou.hour)) if times else None
        if i is None:
            return None
        w = {"temp": h["temperature_2m"][i], "rain": h["precipitation"][i], "wind": h["wind_speed_10m"][i], "code": h["weather_code"][i],
             "city": city}
        w["icon"] = WX_CODES.get(w["code"], "🌡️")
        w["bad"] = (w["rain"] or 0) >= 2 or (w["wind"] or 0) >= 35 or (w["temp"] is not None and w["temp"] <= 0)
        return w
    except Exception:
        return None


# ======================================================== hakem ataması (Transfermarkt)
_TM_REF_RE = re.compile(r'href="([^"]*/profil/schiedsrichter/(\d+))"[^>]*>\s*([^<]+?)\s*<')
_TM_MATCH_RE = re.compile(r'spielbericht/index/spielbericht/(\d+)')
_TM_CLUB_TAG = re.compile(r'<a\b([^>]*?/(?:spielplan|startseite)/verein/\d+[^>]*)>([^<]*)<')


class _ClubRe:
    """Kulüp bağlantıları: title özniteliği (sırası fark etmez), yoksa bağlantı metni."""
    @staticmethod
    def findall(s):
        out = []
        for m in _TM_CLUB_TAG.finditer(s):
            t = re.search(r'title="([^"]+)"', m.group(1))
            name = html.unescape((t.group(1) if t else m.group(2)) or "").strip()
            if name:
                out.append(name)
        return out


_TM_CLUB_RE = _ClubRe()


def _tm_pages(lg):
    """Ligin maç listesi sayfaları (güncel hafta ± 1, kupalarda tüm fikstür)."""
    if lg in TM:
        slug, code = TM[lg]
        base = f"https://www.transfermarkt.com/{slug}/spieltag/wettbewerb/{code}"
        first = _tm_get(base)
        pages = [first]
        m = re.search(r'<option[^>]*selected="selected"[^>]*value="(\d+)"', first) or re.search(r'value="(\d+)"[^>]*selected', first)
        if m:
            n = int(m.group(1))
            for k in (n + 1, n - 1):
                if k >= 1:
                    try:
                        pages.append(_tm_get(f"{base}/saison_id/{_season_start()}/spieltag/{k}"))
                    except Exception:
                        pass
        return pages
    if lg in TM_CUPS:
        slug, code = TM_CUPS[lg]
        return [_tm_get(f"https://www.transfermarkt.com/{slug}/gesamtspielplan/wettbewerb/{code}/saison_id/{_season_start()}")]
    return []


def _tm_matches(pages):
    """Sayfalardaki maçlar: [(maç_id, ev, dep)] — TM düzeninde ev sahibi skor bağlantısından önce, deplasman sonra gelir."""
    out, seen = [], set()
    for html_ in pages:
        links = list(_TM_MATCH_RE.finditer(html_))
        for i, m in enumerate(links):
            mid = m.group(1)
            if mid in seen:
                continue
            prev_end = links[i - 1].end() if i else 0
            nxt = links[i + 1].start() if i + 1 < len(links) else len(html_)
            before = _TM_CLUB_RE.findall(html_[max(prev_end, m.start() - 6000):m.start()])
            after = _TM_CLUB_RE.findall(html_[m.end():min(nxt, m.end() + 6000)])
            if before and after:
                seen.add(mid)
                out.append((mid, before[-1], after[0]))
    return out


@once
def tm_match_list(lg):
    """Ligin Transfermarkt maç listesi (30 dk bellekte)."""
    try:
        return _tm_matches(_tm_pages(lg))
    except Exception as e_:
        _STATUS["Hakem (Transfermarkt)"] = f"liste alınamadı ({type(e_).__name__})"
        return None


def tm_referee(lg, home, away):
    """Maçın hakemi Transfermarkt'tan (atandıysa). → {'name','id'} ya da None. 3 saat önbellek."""
    if lg not in TM and lg not in TM_CUPS:
        return None
    key = norm(f"{home}-{away}")
    p = CACHE / f"tmref_{lg}.json"
    c = espn._read(p) or {"t": 0, "d": {}}
    hit = c["d"].get(key)
    if hit and time.time() - hit.get("t", 0) < 3 * 3600:
        return hit.get("ref")
    try:
        ms = tm_match_list(lg) or []
        mid = None
        for i_, h_, a_ in ms:
            if best_match(home, [h_]) and best_match(away, [a_]):
                mid = i_
                break
        if not mid:
            _STATUS["Hakem (Transfermarkt)"] = "maç bulunamadı"
            return None
        rep = _tm_get(f"https://www.transfermarkt.com/spielbericht/index/spielbericht/{mid}")
        m = _TM_REF_RE.search(rep)
        ref = {"name": html.unescape(m.group(3)).strip(), "id": m.group(2), "url": m.group(1), "mid": mid} if m else None
        _STATUS["Hakem (Transfermarkt)"] = "bulundu" if ref else "henüz atanmadı"
    except Exception as e_:
        _STATUS["Hakem (Transfermarkt)"] = f"alınamadı ({type(e_).__name__})"
        return None
    c["d"][key] = {"t": time.time(), "ref": ref}
    c["t"] = time.time()
    try:
        p.write_text(json.dumps(c))
    except Exception:
        pass
    return ref


def tm_referee_stats(ref):
    """Hakemin bu sezonki tüm maçları (Transfermarkt profil sayfası 'toplam' satırı): maç, sarı, ikinci sarı, kırmızı."""
    if not ref or not ref.get("url"):
        return None
    p = CACHE / f"tmrefst_{ref['id']}.json"
    c = espn._read(p)
    if c and time.time() - c["t"] < 24 * 3600:
        return c["d"]
    try:
        url = ref["url"] if ref["url"].startswith("http") else f"https://www.transfermarkt.com{ref['url']}"
        h = _tm_get(url)
        foot = re.search(r"<tfoot>(.*?)</tfoot>", h, re.S)
        nums = [int(x) for x in re.findall(r">\s*(\d+)\s*<", foot.group(1))] if foot else []
        if len(nums) < 4 or nums[0] == 0:
            return None
        d = {"n": nums[0], "yc": nums[1], "y2": nums[2], "rc": nums[3]}
        d["cards"] = (d["yc"] + d["y2"] + d["rc"]) / d["n"]
        p.write_text(json.dumps({"t": time.time(), "d": d}))
        return d
    except Exception:
        return None


# ======================================================== sakat / cezalı
TM_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
         "Accept-Language": "en-US,en;q=0.9", "Accept": "text/html,application/xhtml+xml"}


def _rows(table):
    body = table.find("tbody") if table else None
    return body.find_all("tr", recursive=False) if body else []


def _txt(el):
    return el.get_text(" ", strip=True) if el else ""


def parse_tm_injuries(html_text):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")
    table = soup.select_one("#yw1 table.items") or soup.select_one("table.items")
    out = []
    for tr in _rows(table):
        a = tr.select_one(".inline-table .hauptlink a")
        if not a:
            continue
        club = tr.select_one(".tiny_wappen")
        rs = tr.select_one("td.links")
        since = rs.find_next_sibling("td") if rs else None
        until = since.find_next_sibling("td") if since else None
        out.append({"player": _txt(a), "club": (club.get("alt") or club.get("title")) if club else None, "reason": _txt(rs),
                    "since": _txt(since), "until": _txt(until), "type": "Sakat"})
    return out


def parse_tm_suspensions(html_text):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")
    tables = [t for t in (b.select_one("table.items") for b in soup.select("div.box")) if t]
    out = []
    for i, table in enumerate(tables[:2]):
        for tr in _rows(table):
            info = tr.select_one("td table.inline-table")
            if not info:
                continue
            a = info.select_one("td:nth-of-type(2) a") or info.select_one("a")
            tds = tr.find_all("td", recursive=False)
            club = tds[1].select_one("img") if len(tds) > 1 else None
            cl = (club.get("title") or club.get("alt") or "").strip() if club else None
            if i == 0:
                out.append({"player": _txt(a), "club": cl, "reason": _txt(tds[3]) if len(tds) > 3 else "",
                            "since": _txt(tds[4]) if len(tds) > 4 else "", "until": _txt(tds[5]) if len(tds) > 5 else "",
                            "missed": _txt(tds[6]) if len(tds) > 6 else "", "type": "Cezalı"})
            else:
                out.append({"player": _txt(a), "club": cl, "reason": f"{_txt(tds[3])} sarı kart" if len(tds) > 3 else "",
                            "since": "", "until": "", "type": "Kart sınırında"})
    return out


def _tm_get(url):
    r = requests.get(url, timeout=15, headers=TM_UA)
    r.raise_for_status()
    return r.text


@once
def tm_injuries(lg):
    """Transfermarkt: sakatlar + cezalılar + kart sınırındakiler (6 saat önbellek)."""
    if lg not in TM:
        return None
    slug, code = TM[lg]
    p = CACHE / f"tm_{code}.json"
    c = espn._read(p)
    if c and time.time() - c["t"] < 6 * 3600:
        return c["d"]
    out, ok = [], []
    try:
        out += parse_tm_injuries(_tm_get(f"https://www.transfermarkt.com/{slug}/verletztespieler/wettbewerb/{code}/plus/1"))
        ok.append("sakatlık")
    except Exception as e:
        _STATUS["Transfermarkt sakatlık"] = f"alınamadı ({type(e).__name__})"
    try:
        out += parse_tm_suspensions(_tm_get(f"https://www.transfermarkt.com/{slug}/sperrenausfaelle/wettbewerb/{code}/plus/1"))
        ok.append("ceza")
    except Exception as e:
        _STATUS["Transfermarkt ceza"] = f"alınamadı ({type(e).__name__})"
    if not out:
        return c["d"] if c else None
    _STATUS["Transfermarkt"] = " + ".join(ok) + " tamam"
    try:
        p.write_text(json.dumps({"t": time.time(), "d": out}))
    except Exception:
        pass
    return out


def roster(lg, tid):
    """ESPN kadrosu: {'name': {'id','pos','ga','goals','apps','yc','rc','inj'}}"""
    try:
        d = get(f"{SITE}/soccer/{lg}/teams/{tid}/roster", ttl=6 * 3600) or {}
    except DataError:
        return {}
    out = {}
    for a in d.get("athletes") or []:
        st = {}
        for cat in (((a.get("statistics") or {}).get("splits") or {}).get("categories") or []):
            for s in cat.get("stats") or []:
                st[s.get("name")] = s.get("value") or 0
        inj = a.get("injuries") or []
        out[a.get("displayName")] = {"id": str(a.get("id")), "pos": (a.get("position") or {}).get("abbreviation"),
                                     "goals": st.get("totalGoals", 0), "ast": st.get("goalAssists", 0), "apps": st.get("appearances", 0),
                                     "shots": st.get("totalShots"), "sot": st.get("shotsOnTarget"),
                                     "subs": st.get("subIns", 0), "yc": st.get("yellowCards", 0), "rc": st.get("redCards", 0),
                                     "inj": (inj[0].get("status") or inj[0].get("type") or "sakat") if inj else None}
    return out


def red_cards_last(summary_last, tid):
    """Son maçta kırmızı kart görenler (bir sonraki maçta cezalı olması muhtemel)."""
    out = []
    for e in (summary_last or {}).get("keyEvents") or []:
        import soccer
        if soccer.is_red(e) and str((e.get("team") or {}).get("id")) == tid:
            for pp in e.get("participants") or []:
                n = (pp.get("athlete") or {}).get("displayName")
                if n:
                    out.append(n)
    return out


def absences(lg, team, ros, tm_list, last_summary):
    """→ [{'Oyuncu','Durum','Neden','Dönüş','Mevki','G+A','Maç','etki'}]"""
    out, seen = [], set()
    tg = sum(p["goals"] for p in ros.values()) or 1
    ta = sum(p["ast"] for p in ros.values()) or 1

    def info(name):
        k = name if name in ros else best_match(name, list(ros))
        return ros.get(k) if k else None

    def add(name, durum, neden="", donus=""):
        if not name or name in seen:
            return
        seen.add(name)
        p = info(name) or {}
        share = 0.6 * p.get("goals", 0) / tg + 0.4 * p.get("ast", 0) / ta
        out.append({"Oyuncu": name, "Durum": durum, "Neden": neden, "Dönüş": donus, "Mevki": p.get("pos") or "?",
                    "G+A": f"{p.get('goals', 0):.0f}+{p.get('ast', 0):.0f}" if p else "—", "Maç": f"{p.get('apps', 0):.0f}" if p else "—",
                    "share": share, "def": p.get("pos") in ("G", "D") and p.get("apps", 0) - p.get("subs", 0) >= 8, "starter": p.get("apps", 0) >= 8})
    if tm_list:
        clubs = {x["club"] for x in tm_list if x.get("club")}
        cl = best_match(team["name"], clubs)
        for x in tm_list:
            if cl and x.get("club") == cl:
                if x.get("type") == "Kart sınırında":
                    continue
                add(x["player"], x.get("type") or "Sakat", x.get("reason", ""), x.get("until", "") or x.get("missed", ""))
        for x in tm_list:
            if cl and x.get("club") == cl and x.get("type") == "Kart sınırında" and x["player"] not in seen:
                seen.add(x["player"])
                out.append({"Oyuncu": x["player"], "Durum": "Kart sınırında", "Neden": x.get("reason", ""), "Dönüş": "", "Mevki": "?",
                            "G+A": "—", "Maç": "—", "share": 0, "def": False, "starter": False, "uyari": True})
    for n, p in ros.items():
        if p.get("inj"):
            add(n, "Sakat", str(p["inj"]))
    for n in red_cards_last(last_summary, team["id"]):
        add(n, "Cezalı (kırmızı kart)", "son maçta kırmızı kart")
    for n, p in ros.items():
        if p.get("yc", 0) in (4, 9, 14) and n not in seen:
            out.append({"Oyuncu": n, "Durum": "Kart sınırında", "Neden": f"{p['yc']:.0f} sarı kart", "Dönüş": "", "Mevki": p.get("pos") or "?",
                        "G+A": f"{p.get('goals', 0):.0f}+{p.get('ast', 0):.0f}", "Maç": f"{p.get('apps', 0):.0f}", "share": 0, "def": False,
                        "starter": False, "uyari": True})
    return out


def absence_factor(abs_list):
    """Eksiklerin hücum ve rakip gol etkisi."""
    miss = [a for a in abs_list if not a.get("uyari")]
    share = sum(a["share"] for a in miss)
    att = 1 - min(0.20, 0.55 * share + 0.01 * sum(1 for a in miss if a["starter"]))
    opp = 1 + min(0.10, 0.03 * sum(1 for a in miss if a["def"]))
    return att, opp



# ======================================================== lig beraberlik eğilimi (Dixon-Coles rho)
@once
def league_rho(lg):
    """Ligin gerçek beraberlik oranına göre düşük skor düzeltmesi. Az veri varsa standart -0.06'ya çekilir."""
    rows = [r for r in (league_scan(lg) or []) if r.get("hg") is not None]
    if len(rows) < 40:
        return None
    import soccer
    lh = sum(r["hg"] for r in rows) / len(rows)
    la = sum(r["ag"] for r in rows) / len(rows)
    obs = sum(1 for r in rows if r["hg"] == r["ag"]) / len(rows)

    def draw(rho):
        m = soccer.score_matrix(lh, la, 8, rho)
        return sum(m[i][i] for i in range(len(m)))
    best = min((abs(draw(r / 100) - obs), r / 100) for r in range(-20, 11, 1))[1]
    w = len(rows) / (len(rows) + 150)
    return {"rho": w * best + (1 - w) * -0.06, "draw": obs, "n": len(rows)}


# ======================================================== derbi / rekabet maçları
_D = [("galatasaray", "fenerbahce"), ("galatasaray", "besiktas"), ("fenerbahce", "besiktas"), ("fenerbahce", "trabzonspor"),
      ("galatasaray", "trabzonspor"), ("real madrid", "atletico"), ("real madrid", "barcelona"), ("barcelona", "espanyol"),
      ("sevilla", "betis"), ("athletic", "real sociedad"), ("inter|internazionale", "milan"), ("roma", "lazio"), ("juventus", "torino"),
      ("juventus", "inter|internazionale"), ("genoa", "sampdoria"), ("napoli", "roma"), ("manchester united", "manchester city"),
      ("liverpool", "everton"), ("arsenal", "tottenham"), ("liverpool", "manchester united"), ("chelsea", "tottenham"),
      ("newcastle", "sunderland"), ("dortmund", "schalke"), ("bayern", "dortmund"), ("hamburg", "st pauli"),
      ("koln|cologne", "gladbach|monchengladbach"), ("psg|paris saint germain", "marseille"), ("lyon", "saint etienne"),
      ("nice", "monaco"), ("ajax", "feyenoord"), ("ajax", "psv"), ("feyenoord", "psv")]


def _side(spec, k):
    return any(set(alt.split()) <= k for alt in spec.split("|"))


def is_derby(home, away):
    kh, ka = _key(home), _key(away)
    return any((_side(a, kh) and _side(b, ka)) or (_side(a, ka) and _side(b, kh)) for a, b in _D)
