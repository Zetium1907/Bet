"""Sofascore canlı istatistikleri: gerçek xG, büyük pozisyon, ceza sahası şutu ve dokunuşu.

Sofascore resmi bir açık servis sunmaz; sitenin kendi kullandığı JSON adresleri kullanılır. Sunucu IP'lerini
zaman zaman engeller. Engellerse uygulama ESPN verisiyle (tahmini xG) devam eder ve durumu gösterir.
"""
from __future__ import annotations

__version__ = "v11"

import time

import requests

import extra
from espn import local_dt

BASE = "https://api.sofascore.com/api/v1"
HDR = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
       "Accept": "application/json, text/plain, */*", "Referer": "https://www.sofascore.com/", "Origin": "https://www.sofascore.com",
       "Accept-Language": "en-US,en;q=0.9"}
_C = {}
STATUS = {"durum": "denenmedi"}

KEYMAP = {  # Sofascore anahtarı / adı → bizim anahtar
    "expectedGoals": "xg", "Expected goals": "xg",
    "bigChanceCreated": "big", "Big chances": "big",
    "totalShotsInsideBox": "inside", "Shots inside box": "inside",
    "touchesInOppBox": "touch", "Touches in penalty area": "touch",
    "totalShotsOnGoal": "total", "Total shots": "total",
    "shotsOnGoal": "on", "Shots on target": "on",
    "cornerKicks": "corners", "Corner kicks": "corners",
    "blockedScoringAttempt": "blocked", "Blocked shots": "blocked",
    "fouls": "fouls", "Fouls": "fouls",
    "yellowCards": "yc", "Yellow cards": "yc", "redCards": "rc", "Red cards": "rc",
    "ballPossession": "poss", "Ball possession": "poss",
    "goalkeeperSaves": "saves", "Goalkeeper saves": "saves",
    "accurateCross": "crosses",
}


def _get(path, ttl=30):
    c = _C.get(path)
    if c and time.time() - c[0] < ttl:
        return c[1]
    try:
        r = requests.get(BASE + path, headers=HDR, timeout=10)
        r.raise_for_status()
        d = r.json()
        _C[path] = (time.time(), d)
        STATUS["durum"] = "tamam"
        return d
    except Exception as e:
        STATUS["durum"] = f"alınamadı ({type(e).__name__})"
        return c[1] if c else None


def live_events():
    d = _get("/sport/football/events/live", ttl=30) or {}
    return d.get("events") or []


def find_event(home, away, kickoff_iso=None):
    evs = live_events()
    if not evs:
        return None
    homes = {e["homeTeam"]["name"]: e for e in evs if e.get("homeTeam")}
    nm = extra.best_match(home, list(homes))
    if not nm:
        return None
    e = homes[nm]
    if extra.best_match(away, [e["awayTeam"]["name"]]) is None:
        return None
    ko = local_dt(kickoff_iso) if kickoff_iso else None
    if ko and e.get("startTimestamp") and abs(ko.timestamp() - e["startTimestamp"]) > 3 * 3600:
        return None
    return e


def _num(v):
    try:
        return float(str(v).replace("%", "").split("/")[0].split(" ")[0])
    except (TypeError, ValueError):
        return None


def stats(event_id):
    """→ {'home': {...}, 'away': {...}} (yalnız 'ALL' dönemi)."""
    d = _get(f"/event/{event_id}/statistics", ttl=25) or {}
    out = {"home": {}, "away": {}}
    for per in d.get("statistics") or []:
        if per.get("period") != "ALL":
            continue
        for g in per.get("groups") or []:
            for it in g.get("statisticsItems") or []:
                k = KEYMAP.get(it.get("key")) or KEYMAP.get(it.get("name"))
                if not k:
                    continue
                hv = it.get("homeValue") if it.get("homeValue") is not None else _num(it.get("home"))
                av = it.get("awayValue") if it.get("awayValue") is not None else _num(it.get("away"))
                if hv is not None and k not in out["home"]:
                    out["home"][k] = float(hv)
                if av is not None and k not in out["away"]:
                    out["away"][k] = float(av)
    return out if out["home"] else None


def enrich(state, kickoff_iso=None):
    """ESPN canlı durumunu Sofascore verisiyle zenginleştirir. Başarılıysa state['src'] = 'Sofascore'."""
    T = state["teams"]
    e = find_event(T["home"]["name"], T["away"]["name"], kickoff_iso)
    if not e:
        return state
    st = stats(e["id"])
    if not st:
        return state
    for side in ("home", "away"):
        for k, v in st[side].items():
            state["stats"][side][k] = v
    state["has_xg"] = "xg" in st["home"]
    state["src"] = "Sofascore"
    return state
