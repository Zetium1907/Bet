"""Bahis Analiz Paneli — Futbol (7 lig) + NBA (oyuncu sayı/ribaund/asist).
Veri: ESPN (ücretsiz, anahtarsız). İsteğe bağlı: The Odds API anahtarı (ücretsiz 500 kredi/ay).
Çalıştırma: streamlit run app.py
"""
from __future__ import annotations

import html
import traceback
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

import espn
import nba
import soccer
import coupons
from espn import SOCCER, TZ, DataError

st.set_page_config(page_title="Bahis Analiz", page_icon="⚽", layout="wide")
st.markdown("""<style>
.block-container{padding-top:3.2rem;max-width:1200px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:8px;margin:.4rem 0 .8rem}
.kpi{border:1px solid rgba(128,128,128,.28);border-radius:10px;padding:8px 10px}
.kpi b{display:block;font-size:1.3rem;line-height:1.2}.kpi span{font-size:.78rem;opacity:.7}
.score{font-size:1.8rem;font-weight:700;text-align:center;margin:.2rem 0}.sub{opacity:.65;font-size:.88rem}
</style>""", unsafe_allow_html=True)


def secret(k, d=""):
    try:
        return st.secrets.get(k, d)
    except Exception:
        return d


pw = secret("APP_PASSWORD")
if pw and not st.session_state.get("ok"):
    st.title("Bahis Analiz")
    x = st.text_input("Şifre", type="password")
    if x == pw:
        st.session_state.ok = True
        st.rerun()
    elif x:
        st.error("Şifre yanlış.")
    st.stop()

ss = st.session_state
for k in ("hist", "feed", "seen"):
    ss.setdefault(k, {})

with st.sidebar:
    st.header("Ayarlar")
    odds_key = secret("ODDS_API_KEY") or ss.get("mk", "")
    if not secret("ODDS_API_KEY"):
        ss.mk = st.text_input("The Odds API anahtarı (isteğe bağlı)", value=ss.get("mk", ""), type="password",
                              help="Boşsa yalnız ESPN oranları (DraftKings, bet365) kullanılır. Anahtar: daha çok site + NBA oyuncu çizgileri.")
        odds_key = ss.mk
    q = espn.odds_quota()
    if odds_key and q:
        st.caption(f"Odds API kalan kredi: {q.get('remaining')} ({q.get('at')})")
    market_w = st.slider("Oranlara güven", 0.0, 1.0, 0.6, 0.05, help="Bahis piyasası genelde en iyi tahmindir. 0 = sadece model.")
    interval = st.select_slider("Canlı yenileme (sn)", [20, 30, 45, 60, 90, 120], value=45)
    leagues = st.multiselect("Futbol ligleri", list(SOCCER), default=list(SOCCER), format_func=SOCCER.get)

sport = st.radio("Spor", ["⚽ Futbol", "🏀 NBA"], horizontal=True)
tab_day, tab_pre, tab_live, tab_help = st.tabs(["⭐ Günün önerileri", "📋 Maç önü", "🔴 Canlı", "ℹ️ Nasıl çalışır"])


# ------------------------------------------------------------------ yardımcılar
def kpis(items):
    st.markdown("<div class='kpis'>" + "".join(
        f"<div class='kpi'><span>{html.escape(str(a))}</span><b>{html.escape(str(b))}</b></div>" for a, b in items) + "</div>",
        unsafe_allow_html=True)


def stars(n):
    return "★" * n + "☆" * (5 - n)


def pct(x):
    return f"%{x * 100:.0f}"


def guard(fn):
    """Bir bölüm hata verirse tüm uygulama çökmesin."""
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except DataError as e:
            st.warning(str(e))
        except Exception as e:  # noqa
            st.error(f"Beklenmeyen hata: {e}")
            with st.expander("Teknik ayrıntı (bana gönderin)"):
                st.code(traceback.format_exc()[-1500:])
    return w


def show_alerts(key, alerts, minute_now):
    feed = ss.feed.setdefault(key, [])
    seen = ss.seen.setdefault(key, {})
    for a in alerts:
        if a["key"] not in seen:
            seen[a["key"]] = True
            a["at"] = datetime.now(TZ).strftime("%H:%M")
            feed.insert(0, a)
            st.toast(a["title"], icon="🚨" if a["level"] == "high" else "⚠️")
    st.markdown("#### Uyarılar")
    if not feed:
        st.write("Henüz uyarı yok; izleniyor.")
    for a in feed[:12]:
        box = {"high": st.error, "mid": st.warning}.get(a["level"], st.info)
        box(f"**{a['minute']}{'′' if isinstance(a['minute'], int) else ''} · {a['title']}**\n\n{a['body']}")


def rec_table(recs, value_col=True):
    rows = []
    for r in recs:
        rows.append({"Derece": stars(r["Yıldız"]), "Bahis": r["Bahis"], "Olasılık": pct(r["Olasılık"]),
                     "Adil oran": f"{r['Adil oran']:.2f}" if r.get("Adil oran") else "—", "En iyi oran": f"{r['En iyi oran']:.2f}",
                     "Site": r["Site"], "Değer": f"{r['Değer'] * 100:+.1f}%"})
    return pd.DataFrame(rows)


# ================================================================ FUTBOL
@st.cache_data(ttl=300, show_spinner=False)
def c_soccer_events(lgs, day):
    return espn.soccer_events(list(lgs), day)


@st.cache_data(ttl=180, show_spinner=False)
def c_soccer_analysis(ev, mw, key, nonce):
    return soccer_analysis_raw(ev, mw, key)


def soccer_analysis_raw(ev, mw, key):
    lg, eid = ev["_lg"], ev["id"]
    S = espn.soccer_summary(lg, eid, ttl=120)
    if not S:
        raise DataError("Maç ayrıntısı bulunamadı.")
    stand = espn.soccer_standings(lg)
    books = espn.espn_odds_list(S, ev)
    if key:
        T, _ = soccer.teams(S, ev)
        m = espn.oddsapi_match(espn.oddsapi_soccer(key, lg), T["home"]["name"], T["away"]["name"], espn.local_dt(ev["date"]))
        books += espn.oddsapi_soccer_books(m)
    gi = (S.get("gameInfo") or {}).get("venue") or {}
    wx = espn.weather((gi.get("address") or {}).get("city"), espn.local_dt(ev["date"]))
    prev = None
    lu = soccer.lineups(S)
    if all(len((lu.get(s) or {}).get("ids") or []) >= 11 for s in ("home", "away")):
        prev = {}
        T, _ = soccer.teams(S, ev)
        for side in ("home", "away"):
            l5 = soccer.last_five(S, T[side]["id"])
            if l5 and l5[0].get("id"):
                try:
                    P = espn.soccer_summary(lg, l5[0]["id"], ttl=7 * 86400)
                    for r in (P or {}).get("rosters") or []:
                        if str((r.get("team") or {}).get("id")) == T[side]["id"]:
                            prev[side] = {str((p.get("athlete") or {}).get("id")) for p in r.get("roster") or [] if p.get("starter")}
                except DataError:
                    pass
    return soccer.analyze(ev, S, stand, books, wx, mw, prev)


def soccer_label(e):
    st_ = (e.get("status") or {}).get("type") or {}
    c = e["competitions"][0]
    tm = {x.get("homeAway"): (x.get("team") or {}).get("displayName") for x in c.get("competitors") or []}
    tag = {"pre": "", "in": " · CANLI", "post": " · bitti"}.get(st_.get("state"), "")
    return f"{espn.local_dt(e['date']):%H:%M} · {SOCCER.get(e['_lg'])} · {tm.get('home')} – {tm.get('away')}{tag}"


@guard
def soccer_pre():
    today = datetime.now(TZ).date()
    day = st.date_input("Tarih", today, min_value=today - timedelta(days=1), max_value=today + timedelta(days=10), format="DD.MM.YYYY")
    with st.spinner("Fikstür yükleniyor…"):
        evs = c_soccer_events(tuple(leagues), day)
    if not evs:
        st.info("Bu tarihte seçili liglerde maç yok.")
        return
    ids = [e["id"] for e in evs]
    eid = st.selectbox("Maç", ids, format_func=lambda i: soccer_label(next(e for e in evs if e["id"] == i)))
    ev = next(e for e in evs if e["id"] == eid)
    c = st.columns(2)
    if c[0].button("Yenile (oran / kadro)", width="stretch"):
        ss[f"n{eid}"] = ss.get(f"n{eid}", 0) + 1
    auto = c[1].toggle("Kadro gelince otomatik güncelle", value=True)
    with st.spinner("Analiz ediliyor…"):
        a = c_soccer_analysis(ev, market_w, odds_key, ss.get(f"n{eid}", 0))
    mins = (a["kickoff"] - datetime.now(TZ)).total_seconds() / 60 if a["kickoff"] else 999

    @st.fragment(run_every=300 if (auto and 0 < mins < 100 and not a["confirmed"]) else None)
    def watch():
        if auto and 0 < mins < 100 and not a["confirmed"]:
            S = espn.soccer_summary(ev["_lg"], eid, ttl=240)
            if all(len((soccer.lineups(S).get(s) or {}).get("ids") or []) >= 11 for s in ("home", "away")):
                ss[f"n{eid}"] = ss.get(f"n{eid}", 0) + 1
                st.toast("Kadrolar açıklandı, analiz güncellendi.", icon="✅")
                st.rerun(scope="app")
            st.caption(f"Kadro bekleniyor… son kontrol {datetime.now(TZ):%H:%M}")
    watch()
    show_soccer(a)


def show_soccer(a):
    H, A = a["home"], a["away"]
    st.subheader(f"{H['name']} – {A['name']}")
    st.markdown(f"<div class='sub'>{a['kickoff']:%d.%m %H:%M} · {html.escape(a['note'] or '')} · {html.escape(a['venue'] or '')} · "
                f"Hakem: {html.escape(a['referee'] or 'açıklanmadı')} · Oran kaynakları: {html.escape(', '.join(a['books']) or 'yok')}</div>",
                unsafe_allow_html=True)
    if a["confirmed"]:
        st.success("İlk 11'ler açıklandı — analiz kadrolara göre güncel.")
    else:
        st.info("Ön analiz. Kadrolar genelde maçtan ~60 dk önce açıklanır; otomatik güncellenir.")
    p = a["probs"]
    kpis([("Gol beklentisi", f"{a['lam'][0]:.2f} – {a['lam'][1]:.2f}"), (f"1 · {H['name']}", pct(p["1"])), ("X", pct(p["X"])),
          (f"2 · {A['name']}", pct(p["2"])), ("2.5 Üst", pct(p["Ü2.5"])), ("KG Var", pct(p["KG Var"])), ("Güven", pct(a["confidence"]))])
    st.markdown("#### Önerilen bahisler")
    if a["recs"]:
        df = rec_table(a["recs"])
        good = df[[r["Yıldız"] >= 2 for r in a["recs"]]]
        st.dataframe(good if len(good) else df.head(0), hide_index=True, width="stretch")
        if not len(good):
            st.write("Oranlarda belirgin değer yok. Bu maçı pas geçmek de bir karardır.")
        with st.expander("Tüm pazarlar"):
            st.dataframe(df, hide_index=True, width="stretch")
        st.caption("Değer = olasılık × oran − 1. ★★★★★ yalnız değer ≥%8 ve güven ≥%60 iken verilir. Tek maçta garanti değildir.")
    else:
        st.write("Bu maç için henüz oran yok. Olasılıklar yalnız modelden geliyor.")
    c = st.columns(2)
    with c[0]:
        st.markdown("#### En olası sonuçlar")
        for k, v in sorted(((k, v) for k, v in p.items() if 0.55 <= v < 0.97), key=lambda x: -x[1])[:6]:
            st.write(f"**{k}** — {pct(v)}" + (f" · oran {a['odds'][k]['best']:.2f}" if k in a["odds"] else ""))
        st.write("**Skor:** " + " · ".join(f"{i}-{j} ({pct(v)})" for (i, j), v in a["scores"]))
    with c[1]:
        st.markdown("#### Oran hareketi (açılış → şimdi)")
        if a["moves"]:
            st.dataframe(pd.DataFrame(a["moves"]), hide_index=True, width="stretch")
        else:
            st.write("Belirgin hareket yok ya da açılış oranı yayınlanmamış.")
        lm, lk = a["lam_model"], a["lam_market"]
        st.caption(f"Model: {lm[0]:.2f}–{lm[1]:.2f} · Oranlar: " + (f"{lk[0]:.2f}–{lk[1]:.2f}" if lk else "yok"))
    st.markdown("#### Neden? — hesaba katılan faktörler")
    st.dataframe(pd.DataFrame([{"": "▲" if f["yon"] > 0 else "▼" if f["yon"] < 0 else "•",
                                **{k: v for k, v in f.items() if k != "yon"}} for f in a["factors"]]), hide_index=True, width="stretch")
    if a["confirmed"]:
        st.markdown("#### İlk 11'ler")
        lc = st.columns(2)
        for i, side in enumerate(("home", "away")):
            l = a["lineups"].get(side) or {}
            lc[i].write(f"**{(H if side == 'home' else A)['name']}** ({l.get('formation') or '?'})")
            lc[i].write(", ".join(n for n in l.get("names") or [] if n))
    st.caption("Not: ESPN futbolda sakatlık listesi yayınlamıyor; eksikler ilk 11 açıklanınca rotasyon olarak yansır.")


@guard
def soccer_live_tab():
    lst = espn.soccer_live(leagues)
    if not lst:
        st.info("Şu an seçili liglerde canlı maç yok.")
        return
    eid = st.selectbox("Canlı maç", [e["id"] for e in lst], format_func=lambda i: soccer_label(next(e for e in lst if e["id"] == i)))
    ev = next(e for e in lst if e["id"] == eid)
    track = st.toggle("Takibi başlat", value=True, help=f"Her {interval} sn'de güncellenir.")
    try:
        pre = c_soccer_analysis(ev, market_w, odds_key, 0)
    except Exception:
        pre = None

    @st.fragment(run_every=interval if track else None)
    def panel():
        S = espn.soccer_summary(ev["_lg"], eid, ttl=max(10, interval - 5))
        s = soccer.live_state(S)
        h = ss.hist.setdefault(f"s{eid}", [])
        soccer.update_history(h, s)
        r = soccer.live_analyze(s, h, pre["lam"] if pre else None, espn.espn_odds_list(S))
        hn, an = s["teams"]["home"]["name"], s["teams"]["away"]["name"]
        st.markdown(f"<div class='score'>{html.escape(hn)} {r['score'][0]} – {r['score'][1]} {html.escape(an)}</div>"
                    f"<div class='sub' style='text-align:center'>{html.escape(s['clock'] or '')} · {r['short']} · güncellendi {datetime.now(TZ):%H:%M:%S}</div>",
                    unsafe_allow_html=True)
        kpis([("15 dk içinde gol", pct(r["p15"])), ("Kalan sürede gol", pct(r["prest"])), ("2+ gol daha", pct(r["p2"])),
              (f"Sonraki gol · {hn}", pct(r["pnext"])), ("10 dk'da korner", pct(r["pc10"])), ("Korner (maç sonu)", f"{r['exp_c']:.1f}"),
              ("Kart (maç sonu)", f"{r['exp_k']:.1f}"), ("Beklenen skor", f"{r['exp_final'][0]:.1f} – {r['exp_final'][1]:.1f}")])
        st.markdown(f"**Baskı ({r['window']})** — {html.escape(hn)} {pct(r['share'])} · {html.escape(an)} {pct(1 - r['share'])} · tempo {pct(r['inten'])} (ortalama %100)")
        st.progress(min(1.0, max(0.0, r["share"])))
        show_alerts(f"s{eid}", r["alerts"], r["minute"])
        H, A = s["stats"]["home"], s["stats"]["away"]
        names = [("İsabetli şut", "on"), ("Toplam şut", "total"), ("Bloklanan şut", "blocked"), ("Korner", "corners"), ("Orta", "crosses"),
                 ("Topla oynama %", "poss"), ("Faul", "fouls"), ("Sarı kart", "yc"), ("Kırmızı kart", "rc"), ("Tahmini xG", "xg")]
        with st.expander("İstatistikler", expanded=False):
            st.dataframe(pd.DataFrame([{"İstatistik": n, hn: f"{H[k]:.2f}" if k == "xg" else f"{H[k]:.0f}",
                                        an: f"{A[k]:.2f}" if k == "xg" else f"{A[k]:.0f}"} for n, k in names]), hide_index=True, width="stretch")
    panel()


# ================================================================ NBA
@st.cache_data(ttl=300, show_spinner=False)
def c_nba_events(day):
    return espn.nba_events(day)


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def c_team_profiles(tid, inj_items, kickoff):
    inj = dict(inj_items)
    ros = espn.nba_roster(tid)
    logs = espn.pmap(lambda a: espn.nba_gamelog(a.get("id")), ros, workers=10)
    return [nba.profile(a, lg, inj.get(str(a.get("id"))), kickoff) for a, lg in zip(ros, logs)]


@st.cache_data(ttl=240, show_spinner=False)
def c_nba_analysis(ev, mw, key, nonce):
    S = espn.nba_summary(ev["id"], ttl=120)
    if not S:
        raise DataError("Maç ayrıntısı bulunamadı.")
    T, comp = nba.game_teams(S, ev)
    inj = nba.injuries(S)
    ko = espn.local_dt(comp.get("date") or ev["date"])
    profiles = {side: c_team_profiles(T[side]["id"], tuple(sorted(inj.get(T[side]["id"], {}).items())), ko) for side in ("home", "away")}
    books = espn.espn_odds_list(S, ev)
    g = nba.analyze_game(ev, S, espn.nba_standings(), books, profiles, mw)
    lines = espn.oddsapi_nba_props(key, T["home"]["name"], T["away"]["name"], ko) if key else {}
    props = nba.player_props(g, profiles, lines)
    return {"g": g, "props": props, "profiles": profiles, "inj": inj, "real_lines": bool(lines)}


def nba_label(e):
    c = e["competitions"][0]
    tm = {x.get("homeAway"): (x.get("team") or {}).get("abbreviation") for x in c.get("competitors") or []}
    state = ((e.get("status") or {}).get("type") or {}).get("state")
    return f"{espn.local_dt(e['date']):%d.%m %H:%M} · {tm.get('away')} @ {tm.get('home')}" + {"in": " · CANLI", "post": " · bitti"}.get(state, "")


@guard
def nba_pre():
    today = datetime.now(TZ).date()
    day = st.date_input("Tarih (TR saati)", today, min_value=today - timedelta(days=1), max_value=today + timedelta(days=7),
                        format="DD.MM.YYYY", key="nd")
    with st.spinner("Maçlar yükleniyor…"):
        evs = c_nba_events(day)
    if not evs:
        st.info("Bu tarihte (TR saatiyle) NBA maçı yok. NBA maçları genelde gece 02:00–06:00 arası oynanır; bir sonraki günü deneyin.")
        return
    eid = st.selectbox("Maç", [e["id"] for e in evs], format_func=lambda i: nba_label(next(e for e in evs if e["id"] == i)))
    ev = next(e for e in evs if e["id"] == eid)
    if st.button("Yenile (oran / sakatlık)"):
        ss[f"n{eid}"] = ss.get(f"n{eid}", 0) + 1
    with st.spinner("Oyuncu kayıtları çekiliyor (ilk seferde ~10 sn)…"):
        d = c_nba_analysis(ev, market_w, odds_key, ss.get(f"n{eid}", 0))
    show_nba(d)


def show_nba(d):
    g = d["g"]
    H, A = g["home"], g["away"]
    st.subheader(f"{A['name']} @ {H['name']}")
    st.markdown(f"<div class='sub'>{g['kickoff']:%d.%m %H:%M} (TR) · {html.escape(A.get('record') or '')} vs {html.escape(H.get('record') or '')}</div>",
                unsafe_allow_html=True)
    kpis([("Beklenen skor", f"{g['exp'][0]:.0f} – {g['exp'][1]:.0f}"), (f"{H['abbr']} kazanır", pct(g["p_home"])),
          (f"{A['abbr']} kazanır", pct(1 - g["p_home"])), ("Handikap", f"{H['abbr']} {g['spread']:+g}" if g["spread"] is not None else "—"),
          ("Toplam çizgi", f"{g['total']:g}" if g["total"] else "—"), ("Beklenen toplam", f"{g['mu_t']:.0f}")])
    st.markdown("#### Maç bahisleri")
    if g["recs"]:
        st.dataframe(rec_table(g["recs"]), hide_index=True, width="stretch")
    else:
        st.write("Oran henüz yayınlanmadı.")
    with st.expander("Neden? — faktörler", expanded=False):
        st.dataframe(pd.DataFrame([{k: v for k, v in f.items() if k != "yon"} for f in g["factors"]]), hide_index=True, width="stretch")

    st.markdown("#### Oyuncu seçimleri (sayı · ribaund · asist)")
    if not d["real_lines"]:
        st.caption("Gerçek çizgi yok: çizgi = sezon ortalamasının altındaki ilk .5 (sitelerin çizgisi farklı olabilir). "
                   "Sitedeki çizgiyi aşağıdaki hesaplayıcıya girin. Odds API anahtarı eklerseniz gerçek çizgiler ve oranlar gelir.")
    props = d["props"]
    c = st.columns(2)
    stat = c[0].multiselect("İstatistik", ["PTS", "REB", "AST", "PRA", "3PM"], default=["PTS", "REB", "AST"],
                            format_func={"PTS": "Sayı", "REB": "Ribaund", "AST": "Asist", "PRA": "Sayı+Rib+Ast", "3PM": "Üçlük"}.get)
    min_star = c[1].select_slider("En az derece", [1, 2, 3, 4, 5], value=2)
    rows = [r for r in props if r["İstatistik"] in stat and r["Yıldız"] >= min_star]
    if rows:
        st.dataframe(pd.DataFrame([{
            "Derece": stars(r["Yıldız"]), "Oyuncu": r["Oyuncu"], "Takım": r["Takım"], "İst.": r["İstatistik"],
            "Seçim": f"{r['Seçim']} {r['Çizgi']:g}", "Tahmin": f"{r['Tahmin']:.1f}", "Olasılık": pct(r["Olasılık"]),
            "Son 10": r["Son 10"], "Oran": f"{r['Oran']:.2f}" + ("" if r["Gerçek çizgi"] else "*"),
            "Değer": f"{r['Değer'] * 100:+.0f}%" if r["Değer"] is not None else "—",
            "Sezon/L5": f"{r['Sezon']:.1f} / {r['L5']:.1f}", "Not": r["Not"]} for r in rows]), hide_index=True, width="stretch")
        st.caption("* varsayılan oran. Olasılık, son 10/5 maç ve sezon ortalamasının ağırlıklı karışımı; maç temposu, eksik takım "
                   "arkadaşları, fark açılma riski, arka arkaya maç ve iç/dış saha farkıyla düzeltilir.")
    else:
        st.write("Bu filtreye uyan seçim yok.")

    st.markdown("#### Kendi çizgini hesapla")
    names = sorted({(r["Oyuncu"], r["İstatistik"]) for r in props})
    if names:
        c = st.columns([2, 1])
        pick = c[0].selectbox("Oyuncu / istatistik", names, format_func=lambda x: f"{x[0]} · {x[1]}")
        row = next(r for r in props if (r["Oyuncu"], r["İstatistik"]) == pick)
        ln = c[1].number_input("Sitedeki çizgi", value=float(row["Çizgi"]), step=0.5, format="%.1f")
        po = nba.custom_prob(row, ln)
        pl = next((p for side in d["profiles"].values() for p in side if p["id"] == row["pid"]), None)
        last = [r[row["İstatistik"]] for r in (pl or {}).get("rows", [])[:10]]
        hit = sum(1 for v in last if v > ln)
        kpis([("Tahmin", f"{row['Tahmin']:.1f}"), (f"Üst {ln:g}", pct(po)), (f"Alt {ln:g}", pct(1 - po)),
              ("Son 10'da üst", f"{hit}/{len(last)}"), ("Başa baş oran", f"{1 / max(po, 1 - po):.2f}")])
        if last:
            st.caption("Son 10 maç: " + ", ".join(f"{v:.0f}" for v in last))

    with st.expander("Sakatlık listesi", expanded=False):
        for side in ("away", "home"):
            t = g[side]
            items = d["inj"].get(t["id"], {})
            st.write(f"**{t['name']}**: " + ("; ".join(f"{v[2]} — {v[0]} ({v[1]})" for v in items.values()) if items else "bildirilen yok"))


@guard
def nba_live_tab():
    lst = espn.nba_live()
    if not lst:
        st.info("Şu an canlı NBA maçı yok.")
        return
    eid = st.selectbox("Canlı maç", [e["id"] for e in lst], format_func=lambda i: nba_label(next(e for e in lst if e["id"] == i)))
    ev = next(e for e in lst if e["id"] == eid)
    try:
        pre = c_nba_analysis(ev, market_w, odds_key, 0)
    except Exception:
        pre = None
    props = (pre or {}).get("props") or []
    opts = [(r["pid"], r["İstatistik"]) for r in props]
    default = [(r["pid"], r["İstatistik"]) for r in props if r["Yıldız"] >= 3][:6]
    lab = {(r["pid"], r["İstatistik"]): f"{r['Oyuncu']} · {r['İstatistik']} {r['Seçim']} {r['Çizgi']:g}" for r in props}
    chosen = st.multiselect("Takip edilen oyuncu çizgileri", opts, default=default, format_func=lab.get)
    track = st.toggle("Takibi başlat", value=True, key="nt")
    tracked = [r for r in props if (r["pid"], r["İstatistik"]) in chosen]

    @st.fragment(run_every=interval if track else None)
    def panel():
        S = espn.nba_summary(eid, ttl=max(10, interval - 5))
        s = nba.live_state(S)
        h = ss.hist.setdefault(f"n{eid}", [])
        nba.update_history(h, s)
        r = nba.live_analyze(s, h, (pre or {}).get("g"), tracked)
        T = s["teams"]
        st.markdown(f"<div class='score'>{html.escape(T['away'].get('abbr') or '')} {s['score'][1]:.0f} – {s['score'][0]:.0f} {html.escape(T['home'].get('abbr') or '')}</div>"
                    f"<div class='sub' style='text-align:center'>{s['period']}. çeyrek · {html.escape(str(s['clock']))} · güncellendi {datetime.now(TZ):%H:%M:%S}</div>",
                    unsafe_allow_html=True)
        kpis([("Tahmini toplam", f"{r['proj_t']:.0f}"), ("Çizgi", f"{r['line']:g}" if r["line"] else "—"),
              ("Üst olasılığı", pct(r["p_over"]) if r["p_over"] is not None else "—"), ("48 dk tempo", f"{r['pace48']:.0f}" if r["pace48"] else "—"),
              (f"{T['home'].get('abbr')} kazanır", pct(r["p_home"])), ("Kalan dk", f"{r['rem']:.0f}")])
        show_alerts(f"n{eid}", r["alerts"], None)
        if r["players"]:
            st.markdown("#### Oyuncu çizgileri")
            st.dataframe(pd.DataFrame([{**x, "Tahmini bitiş": f"{x['Tahmini bitiş']:.1f}", "Üst %": pct(x["Üst %"]),
                                        "Şu an": f"{x['Şu an']:.0f}", "Dakika": f"{x['Dakika']:.0f}"} for x in r["players"]]),
                         hide_index=True, width="stretch")
    panel()



# ================================================================ GÜNÜN ÖNERİLERİ
@st.cache_data(ttl=600, show_spinner=False)
def c_day_pool(day, lgs, mw, key, with_nba):
    now = datetime.now(TZ)
    pool, n, errs = [], 0, 0
    evs = [e for e in espn.soccer_events(list(lgs), day)
           if ((e.get("status") or {}).get("type") or {}).get("state") == "pre" and espn.local_dt(e["date"]) > now]

    def one(e):
        try:
            return e, soccer_analysis_raw(e, mw, key)
        except Exception:
            return e, None
    for e, a in espn.pmap(one, evs, workers=6):
        if not a:
            errs += 1
            continue
        n += 1
        m = {"id": e["id"], "label": f"{a['home']['name']} – {a['away']['name']}", "time": f"{a['kickoff']:%H:%M}"}
        extra = coupons.special_markets(a["lam"], soccer.score_matrix(*a["lam"]))
        pool += coupons.candidates(m, a["recs"], extra, a["confidence"], "⚽")
    if with_nba:
        stand = espn.nba_standings()
        for e in espn.nba_events(day):
            if ((e.get("status") or {}).get("type") or {}).get("state") != "pre":
                continue
            try:
                S = espn.nba_summary(e["id"], ttl=300)
                g = nba.analyze_game(e, S, stand, espn.espn_odds_list(S, e), {"home": [], "away": []}, mw)
            except Exception:
                errs += 1
                continue
            n += 1
            m = {"id": e["id"], "label": f"{g['away']['abbr']} @ {g['home']['abbr']}", "time": f"{g['kickoff']:%H:%M}"}
            pool += coupons.candidates(m, g["recs"], None, 0.6, "🏀")
    return pool, n, errs


def sel_table(sel):
    return pd.DataFrame([{"Bahis": c["Bahis"], "Oran": f"{c['Oran']:.2f}" + ("" if c["Gerçek"] else " ≈"), "Olasılık": pct(c["p"]),
                          "Maç": f"{c['Spor']} {c['Saat']} {c['Maç']}", "Adil oran": f"{1 / c['p']:.2f}", "Site": c["Site"] or ""} for c in sel])


@guard
def day_tab():
    today = datetime.now(TZ).date()
    c = st.columns([2, 1])
    day = c[0].date_input("Gün", today, min_value=today, max_value=today + timedelta(days=7), format="DD.MM.YYYY", key="dd")
    with_nba = c[1].toggle("NBA dahil", value=True)
    unit = st.number_input("Kupon / kombinasyon başına bahis (TL)", min_value=1.0, value=10.0, step=5.0)
    with st.spinner("Günün tüm maçları analiz ediliyor (ilk seferde 15-40 sn)…"):
        pool, n, errs = c_day_pool(day, tuple(leagues), market_w, odds_key, with_nba)
    st.caption(f"{n} maç analiz edildi" + (f", {errs} maç verisi alınamadı" if errs else "") + ". Sonuçlar 10 dk önbellekte tutulur.")
    if not pool:
        st.info("Bu gün için başlamamış maç ya da oran bulunamadı.")
        return

    st.markdown("#### En önerilen seçimler")
    tp = coupons.top_picks(pool)
    if tp:
        st.dataframe(pd.DataFrame([{"Derece": stars(x["Yıldız"]), "Bahis": x["Bahis"], "Oran": f"{x['Oran']:.2f}", "Olasılık": pct(x["p"]),
                                    "Maç": f"{x['Spor']} {x['Saat']} {x['Maç']}", "Değer": f"{x['Değer'] * 100:+.1f}%",
                                    "Site": x["Site"]} for x in tp]), hide_index=True, width="stretch")
    else:
        st.write("Bugün oranlarda belirgin değer bulunan seçim yok.")

    st.markdown("#### Kombine kuponlar")
    ks = coupons.kombine(pool)
    if not ks:
        st.write("Kombine oluşturacak kadar uygun seçim yok.")
    for name, desc, k in ks:
        with st.container(border=True):
            st.markdown(f"**{name}** — {desc}")
            st.dataframe(sel_table(k["secimler"]), hide_index=True, width="stretch")
            kpis([("Toplam oran", f"{k['oran']:.2f}"), ("Tutma ihtimali", pct(k["p"])), ("Beklenen değer", f"{k['ev'] * 100:+.0f}%"),
                  (f"{unit:.0f} TL → kazanç", f"{unit * k['oran']:.0f} TL")])

    st.markdown("#### 10 maçlık sistem kuponları")
    st.caption("Sistem k/10: 10 seçimden herhangi k tanesi tutarsa kazanırsınız; her k'lı kombinasyon ayrı bir kupondur. "
               "Toplam maliyet = kombinasyon sayısı × birim bahis.")
    for mode, title in (("karma", "Yüksek oranlı karma sistem (1.80–4.50 oranlar)"),
                        ("ozel", "Yarı pazarları sistemi: İY/2Y 1.5 üst, İY/2Y KG, KG & 2.5 üst …"),
                        ("surpriz", "Sürpriz sistem: iki yarı da 1.5 üst / iki takım da iki yarıda gol")):
        sc = coupons.system_coupon(pool, mode)
        with st.container(border=True):
            st.markdown(f"**{title}**")
            if not sc:
                st.write("Bu gün için yeterli uygun seçim yok (en az 5 maç gerekir).")
                continue
            if len(sc["secimler"]) < 10:
                st.caption(f"Bugün uygun {len(sc['secimler'])} maç bulundu; sistem {len(sc['secimler'])} maç üzerinden kuruldu.")
            st.dataframe(sel_table(sc["secimler"]), hide_index=True, width="stretch")
            r = sc["oneri"]
            kpis([("Önerilen sistem", r["Sistem"]), ("Kupon sayısı", f"{r['Kombinasyon']}"), ("Maliyet", f"{r['Kombinasyon'] * unit:.0f} TL"),
                  ("Tutma ihtimali", pct(r["Tutma ihtimali"])), (f"{r['k']} tutunca ~", f"{r['k tutunca (x birim)'] * unit:.0f} TL"),
                  ("En yüksek kazanç", f"{r['En yüksek kazanç (x birim)'] * unit:.0f} TL")])
            with st.expander("Tüm sistem seçenekleri"):
                st.dataframe(pd.DataFrame([{"Sistem": o["Sistem"], "Kupon": o["Kombinasyon"], "Maliyet": f"{o['Kombinasyon'] * unit:.0f} TL",
                                            "Tutma ihtimali": pct(o["Tutma ihtimali"]), "k tutunca ~": f"{o['k tutunca (x birim)'] * unit:.0f} TL",
                                            "Beklenen değer": f"{o['Beklenen değer'] * 100:+.0f}%" if sc["gercek"] else "sitedeki orana bağlı",
                                            "Min kazanç": f"{o['En düşük kazanç (x birim)'] * unit:.0f} TL",
                                            "Maks kazanç": f"{o['En yüksek kazanç (x birim)'] * unit:.0f} TL"} for o in sc["secenekler"]]),
                             hide_index=True, width="stretch")
            if not sc["gercek"]:
                st.caption("≈ işaretli oranlar tahminidir (adil oranın %90'ı); bu pazarların oranı veri kaynağında yok. "
                           "Sitede oran \"Adil oran\"dan yüksekse o seçim değerlidir; düşükse beklenen değer eksiye döner.")
    st.caption("Olasılıklar maçlar birbirinden bağımsız varsayılarak çarpılır. Yüksek oranlı sistemler çoğu zaman kaybeder; "
               "kazandığında büyük öder. Kaybetmeyi göze alabileceğiniz tutarla oynayın.")


# ================================================================ sekmeler
with tab_day:
    day_tab()
with tab_pre:
    soccer_pre() if sport.startswith("⚽") else nba_pre()
with tab_live:
    soccer_live_tab() if sport.startswith("⚽") else nba_live_tab()
with tab_help:
    st.markdown("""
**Veri:** ESPN'in herkese açık verisi (ücretsiz, anahtarsız, güncel sezon): fikstür, canlı istatistik, ilk 11, puan durumu,
DraftKings ve bet365 oranları, NBA sakatlık listesi ve oyuncu maç kayıtları. İsteğe bağlı **The Odds API** anahtarı
(ücretsiz, ayda 500 kredi) ile daha çok sitenin oranı ve gerçek NBA oyuncu çizgileri eklenir.

**Futbol maç önü:** Sezon attığı/yediği gol (puan tablosu) → son 5 maç formu → aralarındaki maçlar → motivasyon
(şampiyonluk, Avrupa, düşme hattı, hedefsizlik) → eleme turu → dinlenme süresi → ilk 11 değişikliği → hava durumu.
Sonra oranlardan (marj silinerek) piyasanın gol beklentisi çıkarılır ve "Oranlara güven" ayarıyla harmanlanır.
Her bahis için olasılık × en iyi oran − 1 = **değer**; yıldızlar değere ve güvene göre verilir. Asya gol çizgileri (2.25, 3.0 …) doğru hesaplanır.

**Futbol canlı:** Son ~10 dakikadaki isabetli şut, şut, blok, korner ve ortalardan baskı endeksi. Uyarılar: gol baskısı,
korner beklentisi, kırmızı kart, kazanamayan favori, düşük tempo (alt), golsüz ama pozisyon çok, son dakika, kart riski,
bet365 canlı oranında değer.

**NBA:** Takım sayı ortalamaları + sakatlıklar + arka arkaya maç, piyasa handikabı/toplamıyla harmanlanır.
Oyuncu çizgileri: son 10/5 maç ve sezon ortalaması; maç temposu, eksik takım arkadaşının bıraktığı pay,
fark açılma riski, iç/dış saha farkı. Canlıda: tempo (üst/alt), seriler, fark açılınca yıldızların dinlenmesi,
faul sorunu ve takip ettiğiniz oyuncuların çizgiye gidişi.

**Günün önerileri:** Günün başlamamış tüm maçları taranır. En değerli seçimler, 3 kombine kupon (Güvenli, Dengeli,
Değer avcısı) ve 10 maçlık sistem kuponları (karma, yarı pazarları, sürpriz) önerilir. İki yarıda 1.5 üst, iki takım da
iki yarıda gol, İY/2Y KG gibi pazarlar gol beklentisinin yarılara bölünmesiyle hesaplanır; bu pazarların oranı veri
kaynağında olmadığı için "≈" ile gösterilen oran tahminidir. Sitedeki oran "Adil oran"dan yüksekse seçim değerlidir.

**Dürüst sınırlar:** Hiçbir model sonucu garanti etmez; değer ancak çok sayıda bahiste ortaya çıkar. Piyasa genelde
çok isabetlidir; model ondan çok ayrışıyorsa çoğu zaman piyasa haklıdır. ESPN futbolda sakatlık listesi vermez.
Kendinize bütçe koyun, kaybı kovalamayın.
""")
