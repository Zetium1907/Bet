"""Ek veri: xG (Understat), hakem istatistikleri (ESPN sezon maçlarından), sakat/cezalı oyuncular
(Transfermarkt + ESPN kadro + son maçta kırmızı kart). Her kaynak ayrı ayrı başarısız olabilir; uygulama
o bilgiyi "alınamadı" diye gösterip devam eder.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta

import threading

import requests

import espn
from espn import CACHE, SITE, TZ, DataError, get, norm, pmap

UNDERSTAT = {"eng.1": "EPL", "esp.1": "La_liga", "ita.1": "Serie_A", "ger.1": "Bundesliga", "fra.1": "Ligue_1"}
TM = {"eng.1": ("premier-league", "GB1"), "esp.1": ("laliga", "ES1"), "ita.1": ("serie-a", "IT1"), "ger.1": ("bundesliga", "L1"),
      "fra.1": ("ligue-1", "FR1"), "tur.1": ("super-lig", "TR1")}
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


def once(fn):
    """Aynı lig için eşzamanlı istekleri tek indirmeye indirger."""
    def w(lg, *a, **k):
        with _lock(f"{fn.__name__}:{lg}"):
            return fn(lg, *a, **k)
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
        d = r.json()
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
def referee_table(lg):
    """Bu sezon ligdeki tüm maçlardan hakem başına kart/faul ortalaması (12 saat önbellek)."""
    p = CACHE / f"ref_{lg}_{_season_start()}.json"
    c = espn._read(p)
    if c and time.time() - c["t"] < 12 * 3600:
        return c["d"]
    start = date(_season_start(), 7, 1)
    today = datetime.now(TZ).date()
    try:
        sb = get(f"{SITE}/soccer/{lg}/scoreboard", {"dates": f"{start:%Y%m%d}-{today:%Y%m%d}", "limit": 1000}, ttl=6 * 3600) or {}
    except DataError:
        _STATUS["Hakem verisi"] = "alınamadı"
        return c["d"] if c else None
    evs = [e["id"] for e in sb.get("events") or [] if ((e.get("status") or {}).get("type") or {}).get("state") == "post"]

    def one(eid):
        try:
            return get(f"{SITE}/soccer/{lg}/summary", {"event": eid}, ttl=30 * 86400)
        except DataError:
            return None
    import soccer
    tab, tot_c, tot_n, tot_f = {}, 0.0, 0, 0.0
    for S in pmap(one, evs, workers=12):
        ref = _referee(S)
        bx, _ = soccer.box_stats(S) if S else ({}, None)
        if not ref or "home" not in bx or "away" not in bx:
            continue
        cards = bx["home"].get("cards", 0) + bx["away"].get("cards", 0)
        fouls = 0.0
        for t in ((S.get("boxscore") or {}).get("teams") or []):
            for s in t.get("statistics") or []:
                if s.get("name") == "foulsCommitted":
                    fouls += soccer._float(s.get("displayValue"), 0)
        r = tab.setdefault(ref, {"n": 0, "cards": 0.0, "fouls": 0.0, "home_c": 0.0})
        r["n"] += 1
        r["cards"] += cards
        r["fouls"] += fouls
        r["home_c"] += bx["home"].get("cards", 0)
        tot_c += cards
        tot_f += fouls
        tot_n += 1
    d = {"refs": tab, "lg_cards": tot_c / tot_n if tot_n else 4.2, "lg_fouls": tot_f / tot_n if tot_n else 23.0, "n": tot_n}
    try:
        p.write_text(json.dumps({"t": time.time(), "d": d}))
    except Exception:
        pass
    _STATUS["Hakem verisi"] = f"{tot_n} maç tarandı"
    return d


def referee_info(lg, summary):
    ref = _referee(summary)
    if not ref:
        return None
    tab = referee_table(lg)
    if not tab:
        return {"name": ref, "n": 0}
    names = list(tab["refs"])
    key = ref if ref in tab["refs"] else best_match(ref, names)
    r = tab["refs"].get(key) if key else None
    if not r:
        return {"name": ref, "n": 0, "lg_cards": tab["lg_cards"]}
    n = r["n"]
    avg = r["cards"] / n
    w = n / (n + 4)
    k = max(0.75, min(1.35, (w * avg + (1 - w) * tab["lg_cards"]) / tab["lg_cards"]))
    return {"name": ref, "n": n, "cards": avg, "fouls": r["fouls"] / n, "home_share": r["home_c"] / max(1, r["cards"]),
            "lg_cards": tab["lg_cards"], "k": k}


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
                                     "subs": st.get("subIns", 0), "yc": st.get("yellowCards", 0), "rc": st.get("redCards", 0),
                                     "inj": (inj[0].get("status") or inj[0].get("type") or "sakat") if inj else None}
    return out


def red_cards_last(summary_last, tid):
    """Son maçta kırmızı kart görenler (bir sonraki maçta cezalı olması muhtemel)."""
    out = []
    for e in (summary_last or {}).get("keyEvents") or []:
        if "red" in ((e.get("type") or {}).get("type") or "") and str((e.get("team") or {}).get("id")) == tid:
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
