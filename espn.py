"""Veri katmanı.

- ESPN'in herkese açık JSON servisleri (anahtar yok, ücretsiz, güncel sezon):
  futbol + NBA fikstür, canlı istatistik, kadrolar, puan durumu, oranlar (DraftKings / bet365),
  NBA sakatlık listesi ve oyuncu maç kayıtları.
- İsteğe bağlı: The Odds API (ücretsiz 500 kredi/ay) → çok sitenin oranları + NBA oyuncu çizgileri.
- Open-Meteo: maç saatindeki hava durumu (ücretsiz).
"""
from __future__ import annotations

__version__ = "v39"

import hashlib
import json
import os
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Europe/Istanbul")
SITE = "https://site.api.espn.com/apis/site/v2/sports"
SITE_V2 = "https://site.api.espn.com/apis/v2/sports"
WEB = "https://site.web.api.espn.com/apis/common/v3/sports"
ODDS_API = "https://api.the-odds-api.com/v4"
CACHE = Path(os.environ.get("BAHIS_CACHE", "/tmp/bahis_cache"))
CACHE.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1"}

SOCCER = {
    "eng.1": "Premier Lig",
    "esp.1": "La Liga",
    "ita.1": "Serie A",
    "tur.1": "Süper Lig",
    "uefa.champions": "Şampiyonlar Ligi",
    "uefa.europa": "Avrupa Ligi",
    "uefa.europa.conf": "Konferans Ligi",
    "ger.1": "Bundesliga",
    "fra.1": "Ligue 1",
    "ned.1": "Eredivisie",
}
CUPS = {"uefa.champions", "uefa.europa", "uefa.europa.conf"}
ODDS_SPORT = {
    "eng.1": "soccer_epl",
    "esp.1": "soccer_spain_la_liga",
    "ita.1": "soccer_italy_serie_a",
    "tur.1": "soccer_turkey_super_league",
    "uefa.champions": "soccer_uefa_champs_league",
    "uefa.europa": "soccer_uefa_europa_league",
    "uefa.europa.conf": "soccer_uefa_europa_conference_league",
    "ger.1": "soccer_germany_bundesliga",
    "fra.1": "soccer_france_ligue_one",
    "ned.1": "soccer_netherlands_eredivisie",
}


class DataError(Exception):
    pass


# --------------------------------------------------------------- HTTP + önbellek
def _cpath(url, params):
    raw = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()) if k != "apiKey")
    return CACHE / (hashlib.sha1(raw.encode()).hexdigest() + ".json")


def _read(p):
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def get(url, params=None, ttl=300, force=False):
    p = _cpath(url, params)
    c = _read(p)
    if c and not force and time.time() - c["t"] < ttl:
        return c["d"]
    try:
        r = requests.get(url, params=params, headers=UA, timeout=15)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        d = r.json()
    except Exception as e:
        if c:
            return c["d"]  # bağlantı koparsa eski veri
        raise DataError(f"Veri alınamadı ({url.split('/sports/')[-1][:60]}): {e}") from e
    try:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"t": time.time(), "d": d}))
        tmp.replace(p)
    except Exception:
        pass
    if "the-odds-api" in url:
        _odds_quota(r.headers)
    return d


def pmap(fn, items, workers=8):
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))


def local_dt(iso):
    if not iso:
        return None
    iso = iso.replace("Z", "+00:00")
    if re.search(r"T\d\d:\d\d\+", iso):
        iso = iso.replace("+", ":00+", 1)
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(TZ)


# ---------------------------------------------------------------- fikstür
def _events_for_local_day(path, day: date, ttl):
    """ESPN tarihleri ABD saatine göre; TR günündeki maçlar için iki günü birleştir."""
    out, seen = [], set()
    for d in (day - timedelta(days=1), day):
        data = get(f"{SITE}/{path}/scoreboard", {"dates": d.strftime("%Y%m%d"), "limit": 200}, ttl=ttl) or {}
        lgl = next((l.get("href") for lg in data.get("leagues") or [] for l in lg.get("logos") or [] if l.get("href")), None)
        for ev in data.get("events") or []:
            ev["_lglogo"] = lgl
            ldt = local_dt(ev.get("date"))
            if ldt and ldt.date() == day and ev["id"] not in seen:
                seen.add(ev["id"])
                out.append(ev)
    return out


def soccer_events(leagues, day: date):
    def one(lg):
        try:
            evs = _events_for_local_day(f"soccer/{lg}", day, ttl=300)
        except DataError:
            return []
        for e in evs:
            e["_lg"] = lg
        return evs
    return sorted([e for evs in pmap(one, leagues) for e in evs], key=lambda e: e["date"])


def soccer_live(leagues):
    def one(lg):
        try:
            d = get(f"{SITE}/soccer/{lg}/scoreboard", ttl=30) or {}
        except DataError:
            return []
        evs = [e for e in d.get("events") or [] if (e.get("status") or {}).get("type", {}).get("state") == "in"]
        for e in evs:
            e["_lg"] = lg
        return evs
    return [e for evs in pmap(one, leagues) for e in evs]


def soccer_summary(lg, eid, ttl=120, force=False):
    return get(f"{SITE}/soccer/{lg}/summary", {"event": eid}, ttl=ttl, force=force)


def soccer_standings(lg):
    try:
        d = get(f"{SITE_V2}/soccer/{lg}/standings", ttl=3 * 3600) or {}
    except DataError:
        return []
    groups = []
    for ch in d.get("children") or []:
        rows = []
        for e in (ch.get("standings") or {}).get("entries") or []:
            st = {s.get("name"): s.get("value") for s in e.get("stats") or []}
            rows.append({"id": str((e.get("team") or {}).get("id")), "name": (e.get("team") or {}).get("displayName"),
                         "note": ((e.get("note") or {}).get("description") or ""), **st})
        if rows:
            groups.append(rows)
    return groups


def nba_events(day: date):
    return _events_for_local_day("basketball/nba", day, ttl=300)


def nba_live():
    d = get(f"{SITE}/basketball/nba/scoreboard", ttl=20) or {}
    return [e for e in d.get("events") or [] if (e.get("status") or {}).get("type", {}).get("state") == "in"]


def nba_summary(eid, ttl=120, force=False):
    return get(f"{SITE}/basketball/nba/summary", {"event": eid}, ttl=ttl, force=force)


def nba_injuries_all():
    """ESPN lig geneli sakatlık raporu (maç özetinden daha sık güncellenir)."""
    return get(f"{SITE}/basketball/nba/injuries", ttl=600)


def nba_news():
    return get(f"{SITE}/basketball/nba/news", {"limit": 100}, ttl=600)


def nba_standings():
    try:
        d = get(f"{SITE_V2}/basketball/nba/standings", ttl=6 * 3600) or {}
    except DataError:
        return {}
    out = {}
    for ch in d.get("children") or []:
        for e in (ch.get("standings") or {}).get("entries") or []:
            st = {s.get("name"): s.get("value") for s in e.get("stats") or []}
            out[str((e.get("team") or {}).get("id"))] = st
    return out


def nba_team_schedule(tid):
    """Takımın bu sezonki maçları → [{'id','date','done'}] (eskiden yeniye)."""
    try:
        d = get(f"{SITE}/basketball/nba/teams/{tid}/schedule", ttl=6 * 3600) or {}
    except DataError:
        return []
    out = []
    for ev in d.get("events") or []:
        comp = (ev.get("competitions") or [{}])[0]
        stt = ((comp.get("status") or ev.get("status") or {}).get("type") or {})
        home = next((c.get("homeAway") == "home" for c in comp.get("competitors") or [] if str((c.get("team") or {}).get("id") or c.get("id")) == str(tid)), None)
        out.append({"id": str(ev.get("id")), "date": ev.get("date"), "done": bool(stt.get("completed")) or stt.get("state") == "post",
                    "home": home})
    return sorted(out, key=lambda x: x["date"] or "")


def nba_roster(tid):
    d = get(f"{SITE}/basketball/nba/teams/{tid}/roster", ttl=6 * 3600) or {}
    return d.get("athletes") or []


def nba_gamelog(aid):
    """Oyuncunun bu sezonki maç kayıtları → [{date, opp, home, MIN, PTS, REB, AST, 3PM, PF}] (yeniden eskiye)."""
    try:
        d = get(f"{WEB}/basketball/nba/athletes/{aid}/gamelog", ttl=3 * 3600) or {}
    except DataError:
        return []
    labels = d.get("labels") or []
    meta = d.get("events") or {}
    idx = {l: i for i, l in enumerate(labels)}
    rows = []
    for stype in d.get("seasonTypes") or []:
        nm = (stype.get("displayName") or "").lower()
        if "preseason" in nm:
            continue
        for cat in stype.get("categories") or []:
            if cat.get("type") not in (None, "event"):
                continue
            for ev in cat.get("events") or []:
                s = ev.get("stats") or []
                m = meta.get(str(ev.get("eventId"))) or {}

                def num(lbl, made=False):
                    i = idx.get(lbl)
                    if i is None or i >= len(s):
                        return 0.0
                    v = str(s[i])
                    if made:
                        v = v.split("-")[0]
                    try:
                        return float(v)
                    except ValueError:
                        return 0.0
                rows.append({
                    "date": m.get("gameDate"), "home": m.get("atVs") == "vs",
                    "opp": (m.get("opponent") or {}).get("abbreviation"),
                    "MIN": num("MIN"), "PTS": num("PTS"), "REB": num("REB"), "AST": num("AST"),
                    "3PM": num("3PT", made=True), "PF": num("PF"),
                    "eid": str(ev.get("eventId") or m.get("id") or ""), "team": (m.get("team") or {}).get("abbreviation"),
                })
    rows.sort(key=lambda r: r["date"] or "", reverse=True)
    return rows


# ------------------------------------------------------------------ oranlar
def american_to_dec(x):
    if x is None:
        return None
    s = str(x).strip().upper()
    if s in ("", "OFF", "N/A"):
        return None
    if s == "EVEN":
        return 2.0
    try:
        v = float(s.replace("+", ""))
    except ValueError:
        return None
    if v == 0:
        return None
    return round(1 + (v / 100 if v > 0 else 100 / -v), 3)


def _num(x):
    try:
        return float(str(x).lstrip("ou+"))
    except (TypeError, ValueError):
        return None


def frac_to_dec(x):
    try:
        a, b = str(x).split("/")
        return round(1 + float(a) / float(b), 3)
    except (ValueError, ZeroDivisionError):
        return None


def _lbl(ln):
    return f"{ln:g}" if ln != int(ln) else f"{ln:.1f}"


def parse_espn_odds(item):
    """ESPN oran nesnesi → {'bm', 'mk': {pazar: oran}, 'line', 'spread', 'sp_home', 'sp_away', 'open', 'live'}.
    İki biçim desteklenir: DraftKings tipi (Amerikan oran) ve bet365 tipi (kesirli oran, maç önü + canlı)."""
    if not item:
        return None
    bm = (item.get("provider") or {}).get("name") or "?"
    to = (item.get("bettingOdds") or {}).get("teamOdds")
    if to:  # bet365
        v = lambda k: frac_to_dec((to.get(k) or {}).get("value"))
        ln = _num((to.get("preMatchOverUnderHandicap") or {}).get("value"))
        mk = {"1": v("preMatchFullTimeResultHome"), "X": v("preMatchFullTimeResultDraw"), "2": v("preMatchFullTimeResultAway"),
              "1X": v("preMatchDoubleChanceHomeOrDraw"), "X2": v("preMatchDoubleChanceDrawOrAway"), "12": v("preMatchDoubleChanceHomeOrAway")}
        if ln is not None:
            mk["Ü" + _lbl(ln)], mk["A" + _lbl(ln)] = v("preMatchGoalLineOver"), v("preMatchGoalLineUnder")
        lln = _num((to.get("liveOverUnderHandicap") or {}).get("value"))
        live = {"1": v("liveFullTimeResultHome"), "X": v("liveFullTimeResultDraw"), "2": v("liveFullTimeResultAway"),
                "line": lln, "over": v("liveGoalLineOver"), "under": v("liveGoalLineUnder")}
        mk = {k: x for k, x in mk.items() if x}
        if not mk and not any(live.values()):
            return None
        return {"bm": bm, "mk": mk, "line": ln, "spread": None, "sp_home": None, "sp_away": None, "open": {}, "live": live}

    ml = item.get("moneyline") or {}
    tot = item.get("total") or {}
    ps = item.get("pointSpread") or {}
    ho, ao, do = item.get("homeTeamOdds") or {}, item.get("awayTeamOdds") or {}, item.get("drawOdds") or {}

    def close(block, side, key="odds"):
        b = block.get(side) or {}
        return (b.get("close") or b.get("current") or {}).get(key)

    def opened(block, side, key="odds"):
        return ((block.get(side) or {}).get("open") or {}).get(key)

    ln = _num(item.get("overUnder")) or _num(close(tot, "over", "line"))
    mk = {"1": american_to_dec(close(ml, "home") or ho.get("moneyLine")),
          "X": american_to_dec(close(ml, "draw") or do.get("moneyLine")),
          "2": american_to_dec(close(ml, "away") or ao.get("moneyLine"))}
    if ln is not None:
        mk["Ü" + _lbl(ln)] = american_to_dec(close(tot, "over") or item.get("overOdds"))
        mk["A" + _lbl(ln)] = american_to_dec(close(tot, "under") or item.get("underOdds"))
    mk = {k: x for k, x in mk.items() if x}
    spread = _num(item.get("spread")) if item.get("spread") is not None else _num(close(ps, "home", "line"))
    o = {"bm": bm, "mk": mk, "line": ln, "spread": spread,
         "sp_home": american_to_dec(close(ps, "home") or ho.get("spreadOdds")),
         "sp_away": american_to_dec(close(ps, "away") or ao.get("spreadOdds")),
         "open": {"1": american_to_dec(opened(ml, "home")), "X": american_to_dec(opened(ml, "draw")),
                  "2": american_to_dec(opened(ml, "away")), "over": american_to_dec(opened(tot, "over")),
                  "line": _num(opened(tot, "over", "line"))},
         "live": {}, "details": item.get("details")}
    if not mk and spread is None:
        return None
    return o


def espn_odds_list(summary, event=None):
    items = []
    for src in ((summary or {}).get("odds") or [], (summary or {}).get("pickcenter") or [],
                ((event or {}).get("competitions") or [{}])[0].get("odds") or []):
        for it in src:
            o = parse_espn_odds(it) if isinstance(it, dict) else None
            if o and o["bm"] not in {x["bm"] for x in items}:
                items.append(o)
    return items


# --------------------------------------------------- The Odds API (isteğe bağlı)
def _odds_quota(h):
    rem = h.get("x-requests-remaining")
    if rem is not None:
        (CACHE / "_oddsapi.json").write_text(json.dumps({"remaining": rem, "used": h.get("x-requests-used"),
                                                         "at": datetime.now(TZ).strftime("%d.%m %H:%M")}))


def odds_quota():
    return _read(CACHE / "_oddsapi.json") or {}


def norm(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(fc|cf|ac|sc|as|ss|afc|sk|fk|club|de|calcio|cd|ud|rcd|1907|1903|jk|as)\b", " ", s)
    return re.sub(r"[^a-z0-9 ]", " ", s).split()


def same_team(a, b):
    ta, tb = set(norm(a)), set(norm(b))
    if not ta or not tb:
        return False
    inter = ta & tb
    return bool(inter) and (len(inter) / min(len(ta), len(tb)) >= 0.5 or any(len(w) >= 5 for w in inter))


def oddsapi_soccer(key, lg):
    if not key or lg not in ODDS_SPORT:
        return []
    try:
        return get(f"{ODDS_API}/sports/{ODDS_SPORT[lg]}/odds",
                   {"apiKey": key, "regions": "eu", "markets": "h2h,totals", "oddsFormat": "decimal"}, ttl=3 * 3600) or []
    except DataError:
        return []


def oddsapi_match(events, home, away, kickoff):
    for e in events or []:
        if same_team(e.get("home_team"), home) and same_team(e.get("away_team"), away):
            ct = local_dt(e.get("commence_time"))
            if not ct or not kickoff or abs((ct - kickoff).total_seconds()) < 6 * 3600:
                return e
    return None


def oddsapi_soccer_books(ev):
    """The Odds API maçı → ESPN biçiminde site başı oran listesi."""
    out = []
    for bm in (ev or {}).get("bookmakers") or []:
        mk = {}
        for m in bm.get("markets") or []:
            for oc in m.get("outcomes") or []:
                if m["key"] == "h2h":
                    k = "X" if oc["name"].lower() == "draw" else ("1" if same_team(oc["name"], ev["home_team"]) else "2")
                    mk[k] = oc.get("price")
                elif m["key"] == "totals" and oc.get("point") is not None:
                    mk[("Ü" if oc["name"].lower() == "over" else "A") + _lbl(float(oc["point"]))] = oc.get("price")
        if mk:
            out.append({"bm": bm.get("title", "?"), "mk": mk, "line": None, "spread": None, "open": {}, "live": {}})
    return out


def oddsapi_nba_props(key, home, away, kickoff):
    """Oyuncu çizgileri: {oyuncu_adi_norm: {'PTS': {'line','over','under','bm'}, ...}} (≈3 kredi/maç)."""
    if not key:
        return {}
    try:
        evs = get(f"{ODDS_API}/sports/basketball_nba/events", {"apiKey": key}, ttl=3 * 3600) or []
    except DataError:
        return {}
    ev = oddsapi_match(evs, home, away, kickoff)
    if not ev:
        return {}
    try:
        d = get(f"{ODDS_API}/sports/basketball_nba/events/{ev['id']}/odds",
                {"apiKey": key, "regions": "us", "oddsFormat": "decimal",
                 "markets": "player_points,player_rebounds,player_assists"}, ttl=2 * 3600) or {}
    except DataError:
        return {}
    mk = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST"}
    out = {}
    for bm in d.get("bookmakers") or []:
        for m in bm.get("markets") or []:
            stat = mk.get(m.get("key"))
            for oc in m.get("outcomes") or []:
                who = " ".join(norm(oc.get("description")))
                if not stat or not who or oc.get("point") is None:
                    continue
                cur = out.setdefault(who, {}).setdefault(stat, {"line": oc["point"], "over": None, "under": None, "bm": bm.get("title")})
                if oc["point"] != cur["line"]:
                    continue
                side = "over" if oc["name"].lower() == "over" else "under"
                if cur[side] is None or oc["price"] > cur[side]:
                    cur[side] = oc["price"]
                    cur["bm"] = bm.get("title")
    return out


# ------------------------------------------------------------------ hava
def weather(city, kickoff):
    if not city or not kickoff or kickoff - datetime.now(TZ) > timedelta(days=14):
        return None
    try:
        g = get("https://geocoding-api.open-meteo.com/v1/search", {"name": city, "count": 1}, ttl=30 * 86400) or {}
        if not g.get("results"):
            return None
        loc = g["results"][0]
        day = kickoff.strftime("%Y-%m-%d")
        f = get("https://api.open-meteo.com/v1/forecast",
                {"latitude": loc["latitude"], "longitude": loc["longitude"], "timezone": "UTC",
                 "hourly": "temperature_2m,precipitation,wind_speed_10m,snowfall", "start_date": day, "end_date": day},
                ttl=3 * 3600) or {}
        h = f["hourly"]
        target = kickoff.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00")
        i = h["time"].index(target) if target in h["time"] else min(range(len(h["time"])), key=lambda j: abs(j - kickoff.astimezone(timezone.utc).hour))
        return {"sicaklik": h["temperature_2m"][i], "yagis": h["precipitation"][i], "ruzgar": h["wind_speed_10m"][i],
                "kar": (h.get("snowfall") or [0] * len(h["time"]))[i]}
    except Exception:
        return None


# ------------------------------------------------- geçmiş maç (takım istatistiği)
LEAGUE_NAME_SLUG = [
    ("champions league", "uefa.champions"), ("europa league", "uefa.europa"), ("conference league", "uefa.europa.conf"),
    ("premier league", "eng.1"), ("laliga", "esp.1"), ("la liga", "esp.1"), ("serie a", "ita.1"),
    ("super lig", "tur.1"), ("süper lig", "tur.1"), ("fa cup", "eng.fa"), ("carabao", "eng.league_cup"),
    ("efl cup", "eng.league_cup"), ("copa del rey", "esp.copa_del_rey"), ("coppa italia", "ita.coppa_italia"),
    ("turkish cup", "tur.cup"), ("türkiye kupası", "tur.cup"), ("2. bundesliga", "ger.2"), ("bundesliga", "ger.1"),
    ("dfb pokal", "ger.dfb_pokal"), ("ligue 1", "fra.1"), ("coupe de france", "fra.coupe_de_france"),
    ("eredivisie", "ned.1"), ("knvb", "ned.cup"),
]


def soccer_past_summary(eid, hint_lg, league_name=None):
    """Bitmiş bir maçın özeti; farklı turnuva olabilir, sırayla dener. Uzun süre önbellekte kalır."""
    tries = []
    ln = (league_name or "").lower()
    for k, slug in LEAGUE_NAME_SLUG:
        if k in ln:
            tries.append(slug)
            break
    tries += [hint_lg, "all"]
    for slug in dict.fromkeys(tries):
        try:
            d = get(f"{SITE}/soccer/{slug}/summary", {"event": eid}, ttl=14 * 86400)
        except DataError:
            continue
        if d and (d.get("boxscore") or {}).get("teams"):
            return d
    return None



# --------------------------------------------------------- oran hareketi (🔥)
def _best_main(books):
    best = {}
    for b in books or []:
        for k, v in (b.get("mk") or {}).items():
            if v and (k in ("1", "X", "2") or re.fullmatch(r"[ÜA]\d+\.5", k)):
                best[k] = max(best.get(k, 0), float(v))
    return best


def record_odds(eid, books):
    """Her analizde en iyi oranları zaman damgasıyla saklar (sunucu açık kaldıkça birikir)."""
    best = _best_main(books)
    if not best:
        return
    p = CACHE / f"oh_{eid}.json"
    hist = _read(p) or []
    now = time.time()
    if hist and (now - hist[-1]["t"] < 600 or hist[-1]["o"] == best):
        return
    hist.append({"t": now, "o": best})
    try:
        p.write_text(json.dumps(hist[-80:]))
    except Exception:
        pass


def steam(eid, books, hours=6, min_drop=0.06):
    """Oranı düşen pazarlar: önce kendi geçmişimiz (son `hours` saat), yoksa sitenin açılış oranı."""
    out = []
    now_best = _best_main(books)
    hist = _read(CACHE / f"oh_{eid}.json") or []
    t = time.time()
    old = next((h for h in hist if t - h["t"] <= hours * 3600 and t - h["t"] >= 1800), None)
    if old:
        hrs = (t - old["t"]) / 3600
        for k, v in now_best.items():
            o = old["o"].get(k)
            if o and v and o / v - 1 >= min_drop:
                out.append({"Pazar": k, "Önce": o, "Şimdi": v, "Düşüş": o / v - 1, "Süre": f"son {hrs:.0f} saat"})
    if not out:
        for b in books or []:
            op, mk = b.get("open") or {}, b.get("mk") or {}
            ln = b.get("line")
            pairs = [("1", "1"), ("X", "X"), ("2", "2")]
            if ln is not None and op.get("line") == ln:
                lbl = f"{ln:g}" if ln != int(ln) else f"{ln:.1f}"
                pairs.append(("over", "Ü" + lbl))
            for ok, mkk in pairs:
                o, v = op.get(ok), mk.get(mkk)
                if o and v and o / v - 1 >= 0.08:
                    out.append({"Pazar": mkk, "Önce": o, "Şimdi": v, "Düşüş": o / v - 1, "Süre": f"açılıştan beri ({b['bm']})"})
    out.sort(key=lambda r: -r["Düşüş"])
    return out


def margin(book):
    mk = book.get("mk") or {}
    if all(mk.get(k) for k in ("1", "X", "2")):
        return sum(1 / mk[k] for k in ("1", "X", "2")) - 1
    if mk.get("1") and mk.get("2") and not mk.get("X"):
        return 1 / mk["1"] + 1 / mk["2"] - 1
    return None



def oddsapi_nba_books(key, home, away, kickoff, sport="basketball_nba"):
    """Basketbol maç oranları (galibiyet, handikap, toplam) çok siteden; Pinnacle dahil (~3 kredi, 3 saat önbellek)."""
    if not key:
        return []
    try:
        evs = get(f"{ODDS_API}/sports/{sport}/odds",
                  {"apiKey": key, "regions": "eu", "markets": "h2h,spreads,totals", "oddsFormat": "decimal"}, ttl=3 * 3600) or []
    except DataError:
        return []
    ev = oddsapi_match(evs, home, away, kickoff)
    out = []
    for bm in (ev or {}).get("bookmakers") or []:
        o = {"bm": bm.get("title", "?"), "mk": {}, "line": None, "spread": None, "sp_home": None, "sp_away": None, "open": {}, "live": {}}
        for m in bm.get("markets") or []:
            for oc in m.get("outcomes") or []:
                home_side = same_team(oc.get("name"), ev["home_team"])
                if m["key"] == "h2h":
                    o["mk"]["1" if home_side else "2"] = oc.get("price")
                elif m["key"] == "totals" and oc.get("point") is not None:
                    o["line"] = float(oc["point"])
                    o["mk"][("Ü" if oc["name"].lower() == "over" else "A") + _lbl(float(oc["point"]))] = oc.get("price")
                elif m["key"] == "spreads" and oc.get("point") is not None:
                    if home_side:
                        o["spread"], o["sp_home"] = float(oc["point"]), oc.get("price")
                    else:
                        o["sp_away"] = oc.get("price")
        if o["mk"]:
            out.append(o)
    return out
