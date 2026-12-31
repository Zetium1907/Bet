"""Bahis Analiz Paneli — Futbol (7 lig) + NBA (oyuncu sayı/ribaund/asist).
Veri: ESPN (ücretsiz, anahtarsız). İsteğe bağlı: The Odds API anahtarı (ücretsiz 500 kredi/ay).
Çalıştırma: streamlit run app.py
"""
from __future__ import annotations

import html
import io
import math
import struct
import traceback
import wave
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st


st.set_page_config(page_title="Bahis Analiz", page_icon="⚽", layout="wide")
APP_VERSION = "v39"
REQUIRED = {"espn": "v39", "soccer": "v36", "nba": "v39", "coupons": "v38", "results": "v39", "extra": "v39", "ledger": "v38", "backtest": "v26", "euroleague": "v33", "nbaml": "v35", "matchup": "v35", "styles": "v36", "learn": "v39"}  # her dosyanın beklenen sürümü


def _check_versions():
    """GitHub'a eksik/eski yüklenen dosyaları adıyla söyler (en sık hata kaynağı)."""
    import importlib
    old = []
    for name, need in REQUIRED.items():
        try:
            mod = importlib.import_module(name)
            if getattr(mod, "__version__", None) != need:
                mod = importlib.reload(mod)  # GitHub'dan yeni dosya geldiyse bellekteki eskisini yenile
            if getattr(mod, "__version__", None) != need:
                old.append(f"{name}.py (eski: {getattr(mod, '__version__', 'v10 öncesi')})")
        except Exception as e:  # dosya hiç yok
            old.append(f"{name}.py (yok: {type(e).__name__})")
    if old:
        st.error(f"Bazı dosyalar güncel değil (app.py {APP_VERSION}). Şunlar eski ya da eksik: " + ", ".join(old)
                 + ". Bu dosyaları son zip'ten GitHub'a yeniden yükleyin (Upload files → Commit changes).")
        st.stop()


_check_versions()

import espn  # noqa: E402  (önce sürüm kontrolü)
import nba  # noqa: E402
import soccer  # noqa: E402
import coupons  # noqa: E402
import results  # noqa: E402
import ledger  # noqa: E402
import euroleague as elg  # noqa: E402
import backtest  # noqa: E402
import nbaml  # noqa: E402
import matchup  # noqa: E402
import styles  # noqa: E402
import learn  # noqa: E402
import extra  # noqa: E402
from espn import SOCCER, TZ, DataError  # noqa: E402
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;800&display=swap');
:root{--navy:#081a3a;--navy2:#0f2a5c;--navy3:#163a7a;--yel:#ffd60a;--yel2:#ffe680;--grn:#2ee27a;--line:rgba(255,214,10,.22)}
html,body,.stApp,button,input,textarea,select{font-family:'Inter',system-ui,sans-serif!important}
.stApp,[data-testid="stAppViewContainer"]{background:radial-gradient(1200px 600px at 10% -10%,#163a7a 0%,transparent 60%),var(--navy)!important}
[data-testid="stHeader"]{background:transparent!important}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0f2a5c,#081a3a)!important;border-right:1px solid var(--line)}
.stApp,.stApp p,.stApp span,.stApp label,.stApp li,.stApp h1,.stApp h2,.stApp h3,.stApp h4,
.stApp div[data-testid="stMarkdownContainer"],[data-testid="stCaptionContainer"]{color:var(--yel)!important}
[data-testid="stCaptionContainer"]{opacity:.75}
.block-container{padding-top:3rem;max-width:1180px}
h4{font-weight:800!important;letter-spacing:-.01em;border-left:4px solid var(--yel);padding-left:.55rem!important;margin-top:1.2rem!important}
.hero{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 16px;margin:0 0 10px;border-radius:16px;
background:linear-gradient(135deg,#163a7a 0%,#0f2a5c 55%,#081a3a 100%);border:1px solid var(--line);box-shadow:0 10px 30px rgba(0,0,0,.25)}
.hero b{font-size:1.35rem;font-weight:800;letter-spacing:-.02em}.hero small{display:block;opacity:.8;font-size:.8rem;margin-top:2px}
.hero .dot{width:10px;height:10px;border-radius:50%;background:var(--grn);box-shadow:0 0 0 4px rgba(46,226,122,.2)}
[data-testid="stTabs"] button[role="tab"]{border-radius:999px;padding:6px 12px;margin-right:4px}
[data-testid="stTabs"] button[aria-selected="true"]{background:rgba(255,214,10,.12)}
[data-testid="stVerticalBlockBorderWrapper"]{border-radius:16px!important;border-color:var(--line)!important;
background:linear-gradient(180deg,rgba(22,58,122,.55),rgba(15,42,92,.35))}
.card{border:1px solid var(--line);border-radius:16px;padding:12px 14px;margin:.4rem 0;background:linear-gradient(180deg,var(--navy3),var(--navy2))}
.card.must{border:2px solid var(--grn);box-shadow:0 0 0 3px rgba(46,226,122,.15)}
.card .mh{font-size:1.08rem;font-weight:800;color:var(--grn)}.card .ms{font-size:.86rem;opacity:.9;margin-top:3px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(108px,1fr));gap:8px;margin:.45rem 0 .9rem}
.kpi{border:1px solid var(--line);background:linear-gradient(180deg,var(--navy3),var(--navy2));border-radius:14px;padding:9px 11px}
.kpi b{display:block;font-size:1.28rem;line-height:1.2;font-weight:800;color:var(--grn)!important;font-variant-numeric:tabular-nums}
.kpi span{font-size:.74rem;opacity:.85}
.sub{opacity:.8;font-size:.86rem}
.sb{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:10px;border:1px solid var(--line);border-radius:18px;
padding:12px 14px;margin:.35rem 0;background:linear-gradient(135deg,#163a7a,#0f2a5c);box-shadow:0 8px 24px rgba(0,0,0,.25)}
.sb .tm{display:flex;flex-direction:column;align-items:flex-start;gap:4px;min-width:0}.sb .tm.r{align-items:flex-end;text-align:right}
.sb img{width:40px;height:40px;object-fit:contain;filter:drop-shadow(0 2px 4px rgba(0,0,0,.4))}
.sb small{font-size:.66rem;font-weight:600;opacity:.8}.sb b{font-size:1rem;font-weight:700;overflow-wrap:anywhere;line-height:1.2}
.sb .sc{font-size:2rem;font-weight:800;white-space:nowrap;color:#fff!important;font-variant-numeric:tabular-nums}
.chip{display:inline-block;padding:2px 9px;border-radius:999px;font-size:.78rem;font-weight:600;margin:2px 4px 2px 0;
background:rgba(255,214,10,.12);border:1px solid var(--line)}
.chip.hot{background:rgba(255,99,71,.18);border-color:rgba(255,99,71,.5)}
.al{border-radius:14px;padding:11px 13px;margin:8px 0;border:1px solid rgba(255,255,255,.2);box-shadow:0 6px 18px rgba(0,0,0,.25)}
.al,.al *{color:#fff!important}.al.high{background:linear-gradient(135deg,#dc2626,#991b1b)}
.al.mid{background:linear-gradient(135deg,#ea580c,#9a3412)}.al.low{background:linear-gradient(135deg,#2563eb,#1e3a8a)}
.al.new{animation:blink 1s steps(2,start) infinite}
@keyframes blink{50%{opacity:.3}}
@media (prefers-reduced-motion:reduce){.al.new{animation:none}}
[data-testid="stAudio"]{height:0;overflow:hidden;opacity:0}
.cp{border:1px solid var(--line);border-radius:18px;padding:12px 14px 6px;margin:.55rem 0;
background:linear-gradient(160deg,rgba(22,58,122,.9),rgba(8,26,58,.9));box-shadow:0 8px 22px rgba(0,0,0,.25)}
.cp .t{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.cp .t b{font-size:1.02rem;font-weight:800}.cp .t i{font-style:normal;font-size:.8rem;opacity:.85}
.cp .ds{font-size:.78rem;opacity:.75;margin:2px 0 6px}
.leg{display:grid;grid-template-columns:1fr auto;column-gap:10px;padding:8px 0;border-top:1px dashed var(--line)}
.leg .m{font-size:.74rem;opacity:.8;overflow-wrap:anywhere}.leg .b{font-weight:800;color:var(--grn)!important;font-size:.98rem;line-height:1.25}
.leg .d{font-size:.74rem;opacity:.8}
.leg .o{grid-row:1/4;grid-column:2;align-self:center;min-width:52px;text-align:center;border-radius:12px;padding:6px 8px;font-weight:800;
font-variant-numeric:tabular-nums;background:rgba(46,226,122,.14);border:1px solid rgba(46,226,122,.55);color:#fff!important}
.slot{position:sticky;top:0;z-index:2;margin:10px 0 4px;padding:4px 12px;border-radius:999px;display:inline-block;font-weight:800;
background:var(--yel);color:var(--navy)!important;font-size:.85rem}.slot span{color:var(--navy)!important;font-weight:600;opacity:.8}
[class*="st-key-ml_"] button{justify-content:flex-start!important;text-align:left!important;border-radius:14px!important;
min-height:46px;padding:6px 12px!important;border:1px solid var(--line)!important;background:rgba(15,42,92,.75)!important}
[class*="st-key-ml_"] button[kind="primary"],[class*="st-key-ml_"] button[data-testid="stBaseButton-primary"]{
background:linear-gradient(90deg,rgba(46,226,122,.25),rgba(15,42,92,.9))!important;border:1.5px solid var(--grn)!important}
[class*="st-key-ml_"] button p{text-align:left!important;font-size:.92rem}
[class*="st-key-ml_"] button>div,[class*="st-key-ml_"] button [data-testid="stMarkdownContainer"]{justify-content:flex-start!important;width:100%}
[class*="st-key-ml_"] button img{max-height:1.25em;vertical-align:middle;margin-right:2px}
[class*="st-key-ml_"] [data-testid="stVerticalBlock"]{gap:.35rem}
/* alt menü çubuğu */
.st-key-nav{position:fixed!important;left:0!important;right:0!important;bottom:0;width:100vw!important;max-width:100vw!important;z-index:1000;
padding:6px 6px calc(6px + env(safe-area-inset-bottom));background:rgba(8,26,58,.97);backdrop-filter:blur(10px);
border-top:1px solid var(--line);box-shadow:0 -6px 18px rgba(0,0,0,.35)}
.st-key-nav [data-testid="stButtonGroup"],.st-key-nav [data-testid="stButtonGroup"]>div{width:100%!important;max-width:none!important}
.st-key-nav [data-testid="stButtonGroup"]>div{display:flex!important;flex-wrap:nowrap!important;gap:4px}
.st-key-nav button{flex:1 1 0!important;min-width:0!important;padding:6px 2px!important;min-height:54px;border-radius:12px!important;margin:0!important}
.st-key-nav button>div,.st-key-nav button>div>span{width:100%;display:flex!important;flex-direction:column!important;align-items:center!important;gap:2px}
.st-key-nav button span{font-size:.7rem!important;white-space:nowrap;line-height:1.1}
.st-key-nav button>div>span>span:first-child{font-size:1.15rem!important}
[data-testid="stMainBlockContainer"],.block-container{padding-bottom:110px!important}
.hero{padding:10px 14px!important}.hero b{font-size:1.15rem!important}
.cmp{display:grid;grid-template-columns:52px 1fr 52px;align-items:center;margin-top:10px}
.cmp b{font-size:1.05rem;font-weight:800;font-variant-numeric:tabular-nums}.cmp b:last-child{text-align:right}
.cmp span{text-align:center;font-weight:700;font-size:.9rem}.cmp small{display:block;font-weight:500;opacity:.7;font-size:.72rem}
.cbar{display:flex;gap:3px;height:8px;margin-top:4px}.cbar div{height:100%;border-radius:999px}
.cbar .ch{background:linear-gradient(90deg,#2ee27a,#22c55e)}.cbar .ca{background:linear-gradient(90deg,#60a5fa,#3b82f6)}
details.more summary{cursor:pointer;padding:8px 0;font-weight:700;color:var(--yel)!important;border-top:1px dashed var(--line);list-style:none}
details.more summary::before{content:"▸ "}details.more[open] summary::before{content:"▾ "}
.pills{display:flex;flex-wrap:wrap;gap:6px;padding:8px 0 6px;border-top:1px solid var(--line)}
.pill{border-radius:999px;padding:3px 10px;font-size:.78rem;font-weight:700;background:rgba(255,214,10,.10);border:1px solid var(--line)}
.pill.g{background:rgba(46,226,122,.14);border-color:rgba(46,226,122,.5)}.pill.r{background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.5)}
.leg .tg{display:flex;flex-wrap:wrap;gap:5px;margin-top:4px}.leg .tg span{font-size:.7rem;font-weight:700;border-radius:999px;padding:1px 8px;
background:rgba(255,214,10,.10);border:1px solid var(--line)}.leg .tg span.g{background:rgba(46,226,122,.14);border-color:rgba(46,226,122,.5)}
.dots{display:inline-flex;gap:3px;vertical-align:middle;margin-left:4px}.dots i{width:8px;height:8px;border-radius:50%;background:rgba(239,68,68,.65)}
.dots i.y{background:var(--grn)}
.bars{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;align-items:end;column-gap:5px;height:90px!important;min-height:90px;position:relative;
margin:22px 0 2px;border-bottom:1px solid var(--line)}
.bars .bv{border-radius:5px 5px 0 0;background:rgba(239,68,68,.7);position:relative}.bars .bv.y{background:var(--grn)}
.bars .bv small{position:absolute;top:-16px;left:-6px;right:-6px;text-align:center;font-size:.64rem;font-weight:700}
.bars .ln{position:absolute;left:0;right:0;height:0;border-top:2px dashed var(--yel);z-index:1;pointer-events:none}
.ax{display:flex;justify-content:space-between;font-size:.66rem;opacity:.7;margin-bottom:6px}
.big{display:flex;align-items:baseline;gap:8px;margin:6px 0 2px}.big b{font-size:1.9rem;font-weight:800;color:var(--grn)!important;line-height:1}
.big span{font-size:.85rem;opacity:.85}
.gauge{height:12px;border-radius:999px;background:rgba(255,255,255,.08);position:relative;margin:10px 0 4px}
.gauge .f{height:100%;border-radius:999px;background:linear-gradient(90deg,#2ee27a,#22c55e)}.gauge .f.r{background:linear-gradient(90deg,#f87171,#ef4444)}
.gauge .mk{position:absolute;top:-5px;bottom:-5px;width:3px;background:var(--yel);border-radius:2px}
.gl{display:flex;justify-content:space-between;font-size:.74rem;opacity:.85}
.mx{display:grid;grid-template-columns:1.35fr repeat(4,1fr);gap:4px;margin:8px 0 4px;font-size:.76rem;align-items:center}
.mx .h{opacity:.7;text-align:center;font-weight:700}.mx .r{font-weight:700}
.mx .c{text-align:center;border-radius:8px;padding:4px 0;font-weight:800;background:rgba(255,255,255,.05)}
.mx .c.g{background:rgba(46,226,122,.22);color:var(--grn)!important}.mx .c.r{background:rgba(239,68,68,.2);color:#fca5a5!important}
.mx .c.x{opacity:.35;font-weight:600}
button[data-variant="segmented_control"]{border-radius:12px!important;margin:2px!important;border:1px solid var(--line)!important;
background:rgba(15,42,92,.75)!important}
button[data-variant="segmented_control"][aria-checked="true"],button[data-variant="segmented_control"][aria-pressed="true"]{background:var(--yel)!important;border-color:var(--yel)!important;
box-shadow:0 4px 14px rgba(255,214,10,.25)}
button[data-variant="segmented_control"][aria-checked="true"] *,button[data-variant="segmented_control"][aria-pressed="true"] *{color:var(--navy)!important;font-weight:700!important}
.simbar{display:flex;height:12px;border-radius:999px;overflow:hidden;margin:6px 0 2px;border:1px solid var(--line)}
.simbar div{height:100%}
.bars{display:grid;grid-template-columns:repeat(8,1fr);gap:4px;align-items:end;height:70px;margin-top:6px}
.bars div{background:linear-gradient(180deg,var(--grn),rgba(46,226,122,.35));border-radius:6px 6px 0 0;position:relative}
.bars small{position:absolute;bottom:-16px;left:0;right:0;text-align:center;font-size:.68rem}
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
        if "mk_saved" not in ss:  # bir kez yazılan anahtar gizli gist'ten okunur (her seferinde yazmaya gerek yok)
            try:
                ss.mk_saved = (ledger.Ledger(secret("GITHUB_TOKEN")).load_file("ayarlar.json", {}) or {}).get("odds_key", "")
            except Exception:
                ss.mk_saved = ""
            ss.mk = ss.mk_saved
        ss.mk = st.text_input("The Odds API anahtarı (isteğe bağlı)", value=ss.get("mk", ""), type="password",
                              help="Bir kez yazmanız yeter: anahtar bahis defterinizin durduğu gizli GitHub gist'ine kaydedilir. "
                                   "Boşsa yalnız ESPN oranları kullanılır.").strip()
        odds_key = ss.mk
        if ss.mk != ss.get("mk_saved", ""):
            try:
                L_ = ledger.Ledger(secret("GITHUB_TOKEN"))
                okk = L_.save_file("ayarlar.json", {**(L_.load_file("ayarlar.json", {}) or {}), "odds_key": ss.mk})
            except Exception:
                okk = False
            if okk:
                ss.mk_saved = ss.mk
                st.caption("✅ Anahtar kaydedildi; bir daha yazmanıza gerek yok." if ss.mk else "Anahtar silindi.")
            else:
                st.caption("⚠️ Kaydedilemedi (Secrets'ta GITHUB_TOKEN yok). Kalıcı olması için anahtarı Secrets'a ODDS_API_KEY olarak ekleyin.")
        elif ss.mk:
            st.caption("🔒 Kayıtlı anahtar kullanılıyor.")
    q = espn.odds_quota()
    if odds_key and q:
        st.caption(f"Odds API kalan kredi: {q.get('remaining')} ({q.get('at')})")
    st.toggle("Test sonuçlarına göre ayarla", value=True, key="bt_on",
              help="🔬 Test bölümünde geçmiş maç testi yapıldıysa, her lig için 'oranlara güven' ağırlığı ve simülasyon belirsizlik "
                   "payı testte en iyi sonucu veren değerlere ayarlanır; testte değer bulamayan liglerden 💎 öneri çıkmaz.")
    market_w = st.slider("Oranlara güven", 0.0, 1.0, 0.6, 0.05, help="Bahis piyasası genelde en iyi tahmindir. 0 = sadece model.")
    bankroll = st.number_input("Kasa (TL)", min_value=0.0, value=1000.0, step=100.0, help="Önerilen bahis tutarı (Kelly) için.")
    kelly_f = st.select_slider("Kelly oranı", [0.1, 0.25, 0.5], value=0.25, format_func=lambda x: {0.1: "1/10 (temkinli)", 0.25: "1/4 (önerilen)", 0.5: "1/2 (agresif)"}[x])
    interval = st.select_slider("Canlı yenileme (sn)", [20, 30, 45, 60, 90, 120], value=45)
    leagues = st.multiselect("Futbol ligleri", list(SOCCER), default=list(SOCCER), format_func=SOCCER.get)
    ss.sound = st.toggle("🔔 Canlı uyarıda ses", value=ss.get("sound", True),
                         help="iPhone'da sessiz mod kapalı olmalı. Safari otomatik sesi engelleyebilir; yanıp sönen uyarı yine görünür.")

_GN = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
st.markdown(f"<div class='hero'><div><b>Bahis Analiz</b><small>{datetime.now(TZ):%d.%m.%Y} {_GN[datetime.now(TZ).weekday()]} · {datetime.now(TZ):%H:%M}</small></div>"
            "<div class='dot' title='Veri canlı'></div></div>", unsafe_allow_html=True)
sport = st.segmented_control("Spor", ["⚽ Futbol", "🏀 NBA", "🇪🇺 EuroLeague"], default="⚽ Futbol",
                             label_visibility="collapsed") or "⚽ Futbol"
EL = sport.startswith("🇪🇺")
NAV = ["⭐ Öneri", "📋 Maçlar", "🔴 Canlı", "📒 Defter", "⚙️ Diğer"]
# Yalnız seçili bölüm çalışır. Menü telefonda ekranın altında sabit durur (başparmakla ulaşılır).
if ss.get("nav") not in NAV:
    ss.nav = NAV[0]
nav = st.segmented_control("Bölüm", NAV, key="nav", label_visibility="collapsed") or NAV[0]


# ------------------------------------------------------------------ yardımcılar
def kpis(items):
    st.markdown("<div class='kpis'>" + "".join(
        f"<div class='kpi'><span>{html.escape(str(a))}</span><b>{html.escape(str(b))}</b></div>" for a, b in items) + "</div>",
        unsafe_allow_html=True)


GREEN = "color:#22c55e;font-weight:700"


def green(df, cols=("Bahis", "Seçim")):
    """Seçim sütunlarını yeşil göster."""
    cols = [c for c in cols if c in df.columns]
    if not cols or df.empty:
        return df
    sty = df.style.map(lambda v: GREEN, subset=cols)
    if "Sonuç" in df.columns:
        sty = sty.map(lambda v: "font-size:1.1em", subset=["Sonuç"])
    return sty


def _logo(u):
    return (f"<img src='{html.escape(u)}' alt='' onerror=\"this.style.display='none'\">"
            if u and str(u).startswith("https://") else "")


def score_html(home, away, hs, as_, sub="", hl=None, al=None, mid=None):
    mid = mid if mid is not None else f"{hs} – {as_}"
    return (f"<div class='sb'><div class='tm'>{_logo(hl)}<small>🏠 EV SAHİBİ</small><b>{html.escape(str(home))}</b></div>"
            f"<div class='sc'>{mid}</div><div class='tm r'>{_logo(al)}<small>DEPLASMAN ✈️</small><b>{html.escape(str(away))}</b></div></div>"
            + (f"<div class='sub' style='text-align:center;margin-bottom:6px'>{sub}</div>" if sub else ""))


def teams_html(home, away, sub="", hl=None, al=None):
    return score_html(home, away, "", "", sub, hl, al, mid="<span style='font-size:1.05rem;opacity:.85'>vs</span>")


def kelly(p, o):
    """Kesirli Kelly: kasa × f × (p·o − 1)/(o − 1), en fazla kasanın %3'ü."""
    if not p or not o or o <= 1 or p * o <= 1 or not bankroll:
        return None
    return min(0.03, kelly_f * (p * o - 1) / (o - 1)) * bankroll


def tl(x):
    return f"{x:,.0f} TL".replace(",", ".") if x else "—"


def book():
    if "ledger" not in ss:
        ss.ledger = ledger.Ledger(secret("GITHUB_TOKEN"))
        ss.bets = ss.ledger.load()
    return ss.ledger


def save_bets():
    book().save(ss.bets)


def add_bet_ui(key, picks, title="➕ Oynadığım bahsi deftere ekle"):
    """Önerilerden seçip oynadığınız oran ve tutarla deftere kaydeder (form: yazarken sayfa yenilenmez)."""
    picks = [p for p in picks if p.get("kod")]
    if not picks:
        return
    with st.expander(title):
        with st.form(f"bf{key}", clear_on_submit=False, border=False):
            one = len({p["Maç"] for p in picks}) == 1

            def lbl(j):  # kısa etiket; tek maçsa maç adı tekrar edilmez
                p = picks[j]
                s = f"**{p['Bahis']}** · {p['Oran']:.2f}"
                if p.get("p"):
                    s += f" · asgari {ledger.min_odds(p['p']):.2f}"
                return s if one else f"{s}  \n:small[{p['Maç']}]"
            st.markdown(f"**Hangi bahsi oynadınız?**" + (f" · {html.escape(picks[0]['Maç'])}" if one else ""))
            # klavye açmayan, kaydırılabilir liste (açılır kutu telefonda yazı alanı açıyor ve satırları kesiyordu)
            with st.container(height=min(60 + 52 * len(picks), 280), border=True):
                i = st.radio("Bahis", range(len(picks)), key=f"bp{key}", format_func=lbl, label_visibility="collapsed")
            c = st.columns(2)
            odd = c[0].number_input("Sitedeki oran (0 = önerilen)", min_value=0.0, value=0.0, step=0.05,
                                    key=f"bo{key}", help="Sitenizdeki oranı yazın; kâr/zarar buna göre hesaplanır.")
            stake = c[1].number_input("Tutar (TL)", min_value=1.0, value=10.0, step=5.0, key=f"bs{key}")
            ok = st.form_submit_button("Deftere ekle", type="primary", width="stretch")
        if ok:
            p = picks[i]
            o = odd if odd and odd > 1.0 else float(p["Oran"])
            book()
            ss.bets.append(ledger.new_bet([p], o, stake))
            save_bets()
            st.success(f"Eklendi: {p['Bahis']} @ {o:.2f}, {stake:.0f} TL. Maç bitince sonuç kendiliğinden işlenir.")
            mo = ledger.min_odds(p.get("p"))
            if mo and o < mo:
                st.warning(f"Dikkat: {o:.2f} oran asgari oranın ({mo:.2f}) altında. Model olasılığı %{p['p'] * 100:.0f}; bu oranla beklenen "
                           f"getiri {(p['p'] * o - 1) * 100:+.0f}%. Uzun vadede kaybettiren bahis türü budur.")


def add_combo_ui(key, legs, odds):
    with st.form(f"cf{key}", border=False):
        c = st.columns([1, 1, 1])
        odd = c[0].number_input("Oran", min_value=1.01, value=float(round(odds, 2)), step=0.1, key=f"co{key}")
        stake = c[1].number_input("Tutar (TL)", min_value=1.0, value=10.0, step=5.0, key=f"cs{key}")
        ok = c[2].form_submit_button("Bu kuponu oynadım", width="stretch")
    if ok:
        book()
        ss.bets.append(ledger.new_bet(legs, odd, stake))
        save_bets()
        st.success("Kupon deftere eklendi.")


def star_mark(name, stars_):
    return f"⭐ {name}" if stars_ and stars_ >= 4 else name


@st.cache_data
def beep():
    rate, buf = 16000, io.BytesIO()
    frames = b""
    for f, dur in ((880, .18), (0, .08), (1320, .22), (0, .08), (1760, .25)):
        for i in range(int(rate * dur)):
            v = int(12000 * math.sin(2 * math.pi * f * i / rate)) if f else 0
            frames += struct.pack("<h", v)
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return buf.getvalue()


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


def register_alerts(key, alerts, prefix=""):
    """Yeni uyarıları akışa ekler; yeni (orta/yüksek) uyarıları döndürür."""
    feed = ss.feed.setdefault(key, [])
    seen = ss.seen.setdefault(key, {})
    now = datetime.now(TZ)
    fresh = []
    for al in alerts:
        if al["key"] not in seen:
            seen[al["key"]] = True
            al["at"] = now.strftime("%H:%M:%S")
            al["ts"] = now.timestamp()
            feed.insert(0, al)
            st.toast((prefix + " · " if prefix else "") + al["title"], icon="🚨" if al["level"] == "high" else "⚠️")
            if al["level"] in ("high", "mid"):
                fresh.append(al)
    return fresh


def render_feed(key):
    feed = ss.feed.get(key) or []
    now = datetime.now(TZ)
    st.markdown("#### Uyarılar")
    if not feed:
        st.write("Henüz uyarı yok; izleniyor.")
        return
    out = []
    for al in feed[:12]:
        new = " new" if now.timestamp() - al.get("ts", 0) < 120 else ""
        m = al["minute"]
        m = f"{m}′" if isinstance(m, int) else (m or "")
        out.append(f"<div class='al {al['level']}{new}'><b>{html.escape(str(m))} · {html.escape(al['title'])}</b>"
                   f"<div style='margin-top:4px'>{html.escape(al['body'])}</div><small>{al.get('at', '')}</small></div>")
    st.markdown("".join(out), unsafe_allow_html=True)


def beep_once():
    if ss.get("sound", True):
        st.audio(beep(), format="audio/wav", autoplay=True)


def radar_table(rows):
    st.markdown("#### 📡 Tüm canlı maçlar")
    st.dataframe(green(pd.DataFrame(rows), ("Son uyarı",)), hide_index=True, width="stretch")
    st.caption("Takip açıkken tüm canlı maçlar arka planda izlenir. 🎯 açıksa uyarı gelen maç otomatik açılır; "
               "🔔 = son 5 dakikada uyarı var.")


def _last_alert(key):
    f = ss.feed.get(key) or []
    if not f:
        return "", ""
    recent = "🔔 " if datetime.now(TZ).timestamp() - f[0].get("ts", 0) < 300 else ""
    return recent, f[0]["title"]


def rec_table(recs, value_col=True, scen=None, mid=None, lam=None):
    rows = []
    for r in recs:
        single = r["Değer"] >= coupons.MIN_EDGE and r["Olasılık"] >= 0.30 and "Asya" not in r["Bahis"]
        fit = coupons.scenario_fit({"Spor": "⚽", "mid": mid, "kod": r.get("kod"), "lam": lam}, scen) if scen else None
        rows.append({"Derece": stars(r["Yıldız"]), "Bahis": star_mark(r["Bahis"], r["Yıldız"]), "Tekli öneri": "✅" if single else "",
                     **({"Senaryo": fit} if fit is not None else {}),
                     "Oran": f"{r['En iyi oran']:.2f}",
                     "Olasılık": pct(r["Olasılık"]), "Değer": f"{r['Değer'] * 100:+.1f}%", "Tutar": tl(kelly(r["Olasılık"], r["En iyi oran"])),
                     "Asgari oran": f"{ledger.min_odds(r['Olasılık']):.2f}" if r["Olasılık"] else "—",
                     "Adil oran": f"{r['Adil oran']:.2f}" if r.get("Adil oran") else "—", "Site": r["Site"]})
    return green(pd.DataFrame(rows))


# ================================================================ FUTBOL
@st.cache_data(ttl=300, show_spinner=False)
def c_soccer_events(lgs, day):
    return espn.soccer_events(list(lgs), day)


@st.cache_data(ttl=180, show_spinner=False)
def c_soccer_analysis(ev, mw, key, nonce, refn=None):
    return soccer_analysis_raw(ev, mw, key, refn)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def c_style(lg):
    """⚽ Takım oyun tarzı + rakibe göre ayarlı istatistik modeli (tüm sezon)."""
    obs = styles.observations(extra.league_scan(lg) or [])
    if len(obs) < 60:
        return None
    tids = sorted({o["tm"] for o in obs})
    return {"model": styles.fit(obs), "prof": {t: styles.style_profile(obs, t) for t in tids}, "norms": styles.league_norms(obs),
            "rho": soccer.trio_corr(extra.league_scan(lg) or [])}


def refov():
    """Kullanıcının seçtiği hakemler (maç → isim); gizli gist'te saklanır."""
    if "refov" not in ss:
        try:
            ss.refov = book().load_file("hakemler.json", {}) or {}
        except Exception:
            ss.refov = {}
    return ss.refov


def _drop_in_squad(lst, S, side):
    """Kadro açıklandıysa maç kadrosunda (ilk 11 ya da yedek) olan oyuncu eksik sayılmaz."""
    squad = [((p.get("athlete") or {}).get("displayName") or "") for r in (S or {}).get("rosters") or [] if r.get("homeAway") == side
             for p in r.get("roster") or []]
    if len(squad) < 11:
        return lst
    toks = [soccer._tok(n) for n in squad]
    def inside(name):
        t = soccer._tok(name)
        return any(t and (t <= x or x <= t or len(t & x) >= 2) for x in toks)
    return [x for x in lst if not inside(x["Oyuncu"])]


def soccer_analysis_raw(ev, mw, key, refn=None):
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
    # ek veri: xG, sakat/cezalı, hakem (her biri ayrı ayrı başarısız olabilir)
    T, _ = soccer.teams(S, ev)
    ko_ = espn.local_dt(ev["date"])
    xg = absn = ref = None
    past = {"home": [], "away": []}
    try:
        for side in ("home", "away"):
            l5 = [r for r in soccer.last_five(S, T[side]["id"]) if not ko_ or (espn.local_dt(r["date"]) or ko_) < ko_][:4]
            past[side] = [p for p in espn.pmap(lambda r: espn.soccer_past_summary(r["id"], lg, r.get("lgname")), l5, workers=4) if p]
    except Exception:
        pass
    try:
        if lg in extra.UNDERSTAT:
            xg = (extra.xg_profile(lg, T["home"]["name"]), extra.xg_profile(lg, T["away"]["name"]))
    except Exception:
        xg = None
    try:
        tm = extra.tm_injuries(lg)
        absn = tuple(_drop_in_squad(extra.absences(lg, T[s_], extra.roster(lg, T[s_]["id"]), tm, (past[s_] or [None])[0]), S, s_)
                     for s_ in ("home", "away"))
    except Exception:
        absn = None
    try:  # 🌦️ maç saatinde stadyumda hava
        res_wx = extra.weather(S, espn.local_dt(ev.get("date")))
    except Exception:
        res_wx = None
    try:
        ref = extra.referee_info(lg, S, refn, (T["home"]["name"], T["away"]["name"]))
    except Exception:
        ref = {"name": refn, "n": 0, "manual": True} if refn else None
    dc = h1s = rho = None
    if lg not in espn.CUPS:
        try:
            comp_ = ((S.get("header") or {}).get("competitions") or [{}])[0]
            dc = extra.dc_lambda(lg, T["home"]["id"], T["away"]["id"], bool(comp_.get("neutralSite")))
            h1s = extra.h1_share(lg, T["home"]["id"], T["away"]["id"])
            rho = extra.league_rho(lg)
        except Exception:
            dc = h1s = rho = None
    try:
        elo = extra.elo_pair(lg, T["home"]["name"], T["away"]["name"])
    except Exception:
        elo = None
    bt = backtest.tuned(lg) if ss.get("bt_on", True) else None
    mw_eff, sigma = (bt["w"], bt["sigma"]) if bt else (mw, 0.12)
    share_ = (h1s or (None,))[0]
    lfx = None
    if prev is not None:  # ilk 11'ler açıklandı: düzenli 11 ile karşılaştır, kadro öncesi analizi de sakla
        try:
            lfx = {s_: soccer.lineup_effect(lu.get(s_), past[s_], T[s_]["id"], extra.roster(lg, T[s_]["id"])) for s_ in ("home", "away")}
        except Exception:
            lfx = None
    xgbp = None
    if ss.get("bt_on", True) and lg in backtest.FD:
        try:
            bm = espn._best_main(books) or {}
            o3 = backtest.novig(bm.get("1"), bm.get("X"), bm.get("2")) if all(bm.get(k) for k in ("1", "X", "2")) else None
            oo = backtest.novig(bm.get("Ü2.5"), bm.get("A2.5")) if bm.get("Ü2.5") and bm.get("A2.5") else None
            xgbp = backtest.xgb_predict(lg, T["home"]["name"], T["away"]["name"], espn.local_dt(ev["date"]), o3, oo)
        except Exception:
            xgbp = None
    res = soccer.analyze(ev, S, stand, books, wx, mw_eff, prev, xg, absn, ref, dc, rho, elo, sigma, share_, lfx, xgbp)
    res["xgb"] = xgbp
    res["bt"], res["lineup_fx"] = bt, lfx
    if res.get("confirmed"):
        try:
            S0 = {**S, "rosters": [{**r, "roster": [{**p, "starter": False} for p in r.get("roster") or []]} for r in S.get("rosters") or []]}
            absn0 = tuple(extra.absences(lg, T[s_], extra.roster(lg, T[s_]["id"]), extra.tm_injuries(lg), (past[s_] or [None])[0])
                          for s_ in ("home", "away")) if absn is not None else None
            r0 = soccer.analyze(ev, S0, stand, books, wx, mw_eff, None, xg, absn0, ref, dc, rho, elo, sigma, share_)
            res["pre"] = {"probs": r0["probs"], "lam": r0["lam"],
                          "recs": {r["Bahis"]: (r["Değer"], r["Olasılık"]) for r in r0["recs"]}}
        except Exception:
            res["pre"] = None
    res["elo"] = elo
    res["h1_share"] = h1s
    res["eid"], res["lg"] = eid, lg
    res["xg"], res["absn"], res["ref"], res["wx"] = xg, absn, ref, res_wx
    espn.record_odds(eid, books)
    res["steam"] = espn.steam(eid, books)
    res["margins"] = [(b["bm"], espn.margin(b)) for b in books if espn.margin(b) is not None]
    # takım istatistikleri: son 4'er maçın kutu skorları
    try:
        prof = {}
        ko = res["kickoff"]
        for side in ("home", "away"):
            sp = extra.season_profile(lg, res[side]["id"]) if lg not in espn.CUPS else None
            prof[side] = sp or soccer.team_profile(past[side], res[side]["id"])
        sty = c_style(lg) if lg not in espn.CUPS else None
        hid, aid = res["home"]["id"], res["away"]["id"]
        if sty and min(sty["model"]["n"].get(hid, 0), sty["model"]["n"].get(aid, 0)) >= 4:
            ev_ = (styles.saved_eval() or {}).get("stats") or {}
            ph_, pa_ = sty["prof"].get(hid), sty["prof"].get(aid)
            poss = ((ph_ or {}).get("poss", 50), (pa_ or {}).get("poss", 50))
            exp_, rinfo = styles.expect(sty["model"], hid, aid, (ref or {}).get("name"), poss, ev_)
            if res.get("derby"):
                for s_ in ("home", "away"):
                    for k_ in ("cards", "fouls"):
                        if k_ in exp_[s_]:
                            exp_[s_][k_] *= 1.10
            phi = {k_: v_["phi"] for k_, v_ in ev_.items() if v_.get("phi")}
            res["tstat_exp"] = exp_
            res["tstat_sel"] = soccer.stat_markets(exp_, res["home"]["name"], res["away"]["name"], phi)
            res["tstat_n"] = (sty["model"]["n"].get(hid, 0), sty["model"]["n"].get(aid, 0))
            res["style"] = {"home": ph_, "away": pa_, "tags": (styles.tags(ph_, sty["norms"]), styles.tags(pa_, sty["norms"])),
                            "clash": styles.clash(ph_, pa_, res["home"]["name"], res["away"]["name"]), "ref": rinfo, "model": True}
        else:
            res["tstat_exp"], res["tstat_sel"] = soccer.team_stat_markets(res["lam"], prof["home"], prof["away"],
                                                                          res["home"]["name"], res["away"]["name"],
                                                                          (ref or {}).get("k", 1.0) * (1.15 if res.get("derby") else 1.0))
            res["tstat_n"] = (prof["home"] or {}).get("n", 0), (prof["away"] or {}).get("n", 0)
            res["style"] = None
    except Exception:
        res["tstat_exp"], res["tstat_sel"], res["tstat_n"], res["style"] = None, [], (0, 0), None
        prof = {"home": None, "away": None}
    try:  # 🎲 3+ gol · 9+ korner · 3+ kart birlikte
        sty_ = c_style(lg) if lg not in espn.CUPS else None
        phi_ = {k_: v_["phi"] for k_, v_ in ((styles.saved_eval() or {}).get("stats") or {}).items() if v_.get("phi")}
        res["trio"] = soccer.trio(res["probs"].get("Ü2.5"), res.get("tstat_exp"), phi_, (sty_ or {}).get("rho"))
    except Exception:
        res["trio"] = None
    # 👟 oyuncu bahisleri: şut · isabetli şut · gol (yalnız üst)
    try:
        lu_ = soccer.lineups(S)
        fp, fsel = {}, []
        for i, s_ in enumerate(("home", "away")):
            lam_t = res["lam"][i]
            pf = prof.get(s_) or {}
            ex = ((res.get("tstat_exp") or {}).get(s_) or {}).get("total")
            kS = max(0.8, min(1.25, ex / pf["for"]["total"])) if ex and pf.get("for", {}).get("total") else \
                max(0.85, min(1.15, (lam_t / max(0.4, pf.get("gf") or 1.35)) ** 0.4))
            kG = max(0.7, min(1.4, (lam_t / max(0.4, pf.get("gf") or 1.35)) ** 0.85))
            absent = [x.get("Oyuncu") for x in (absn[i] if absn else []) if not x.get("uyari")]
            fp[s_] = soccer.player_shot_props(lu_.get(s_) if res.get("confirmed") else None, past[s_], res[s_]["id"],
                                              extra.roster(lg, res[s_]["id"]), lam_t, kS, kG, absent, res[s_]["name"])
            fsel += soccer.fprop_picks(fp[s_], s_)
        res["fprops"], res["fprop_sel"] = fp, fsel
    except Exception:
        res["fprops"], res["fprop_sel"] = {}, []
    return res


def _hot(e):
    """Oran düşüşü kontrolü 5 dk bellekte (liste her çizildiğinde dosya okumamak için)."""
    memo = ss.setdefault("_hot", {})
    t = datetime.now(TZ).timestamp()
    v = memo.get(e["id"])
    if v and t - v[0] < 300:
        return v[1]
    r = bool(espn.steam(e["id"], espn.espn_odds_list(None, e)))
    memo[e["id"]] = (t, r)
    return r


def pick(label, ids, fmt, key):
    """Telefonda klavye açmayan maç seçici: kaydırılabilir liste (açılır kutu yazı alanı açıyordu)."""
    if ss.get(key) not in ids:
        ss[key] = ids[0]
    with st.container(height=min(64 + 44 * len(ids), 260), border=True):
        return st.radio(label, ids, key=key, format_func=fmt, label_visibility="collapsed")


def _teams(e):
    c = (e.get("competitions") or [{}])[0]
    return {x.get("homeAway"): (x.get("team") or {}) for x in c.get("competitors") or []}


def _img(url):
    return f"![]({url}) " if url and str(url).startswith("http") else ""


def match_list(key, evs, label, nba_=False):
    """Maç listesi: başlama saatine göre şeritler, lig/takım logolu kartlar. Dokununca seçilir (klavye açılmaz)."""
    evs = list({e["id"]: e for e in evs}.values())  # aynı maç iki kez gelirse (iki gün/turnuva listesi) tek göster
    ids = [e["id"] for e in evs]
    if ss.get(key) not in ids:
        ss[key] = ids[0]

    def choose(i):
        ss[key] = i
    slots = {}
    for e in evs:
        slots.setdefault(espn.local_dt(e["date"]).strftime("%H:%M"), []).append(e)
    h = min(90 + 80 * len(evs) + 34 * len(slots), 380)
    with st.container(height=h, border=False, key=f"ml_{key}"):
        for t, group in slots.items():
            st.markdown(f"<div class='slot'>🕒 {t} <span>· {len(group)} maç</span></div>", unsafe_allow_html=True)
            for e in group:
                st.button(label(e), key=f"mb_{key}_{e['id']}", on_click=choose, args=(e["id"],), width="stretch",
                          type="primary" if e["id"] == ss[key] else "secondary")
    return ss[key]


def soccer_card(e):
    """İki satırlı maç kartı: ev sahibi üstte, deplasman altta; lig logosu ve adı küçük."""
    tm = _teams(e)
    h, w = tm.get("home", {}), tm.get("away", {})
    hot = " 🔥" if _hot(e) else ""
    return (f"{_img(h.get('logo'))}**{h.get('displayName')}**{hot}  \n"
            f"{_img(w.get('logo'))}**{w.get('displayName')}** · {_img(e.get('_lglogo'))}:small[{SOCCER.get(e.get('_lg'), '')}]")


def nba_card(e):
    tm = _teams(e)
    h, w = tm.get("home", {}), tm.get("away", {})
    hot = " 🔥" if _hot(e) else ""
    return (f"{_img(h.get('logo'))}**{h.get('displayName') or h.get('abbreviation')}**{hot}  \n"
            f"{_img(w.get('logo'))}**{w.get('displayName') or w.get('abbreviation')}** · :small[deplasman]")


def soccer_label(e):
    st_ = (e.get("status") or {}).get("type") or {}
    c = e["competitions"][0]
    tm = {x.get("homeAway"): (x.get("team") or {}).get("displayName") for x in c.get("competitors") or []}
    tag = {"pre": "", "in": " · CANLI", "post": " · bitti"}.get(st_.get("state"), "")
    hot = "🔥 " if _hot(e) else ""
    return f"{hot}{espn.local_dt(e['date']):%H:%M} · {SOCCER.get(e['_lg'])} · 🏠 {tm.get('home')} – {tm.get('away')} ✈️{tag}"


GUN = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
AY = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def trdate(d):
    return f"{d.day} {AY[d.month - 1]} {GUN[d.weekday()]}"


def day_pick(key, past=False, span=7, show=True):
    """Tarih seçimi kutucuklarla: Bugün / Yarın (geçmişte Dün / Önceki gün) / 📅 Diğer gün (takvim yalnız gerekince)."""
    today = datetime.now(TZ).date()
    opts = ({"Dün": -1, "Önceki gün": -2, "Bugün": 0} if past else {"Bugün": 0, "Yarın": 1, "Öbür gün": 2})
    labels = list(opts) + ["📅 Diğer"]
    ch = st.segmented_control("Gün", labels, default=labels[0], key=f"{key}_c", label_visibility="collapsed") or labels[0]
    if ch == "📅 Diğer":
        lo, hi = (today - timedelta(days=span), today) if past else (today, today + timedelta(days=span))
        d = st.date_input("Tarih", today - timedelta(days=3) if past else today + timedelta(days=3), min_value=lo, max_value=hi,
                          format="DD.MM.YYYY", key=key, label_visibility="collapsed")
    else:
        d = today + timedelta(days=opts[ch])
    if show:
        st.caption(f"📅 {trdate(d)}")
    return d


@guard
def soccer_pre():
    today = datetime.now(TZ).date()
    day = day_pick("sd", span=10)
    with st.spinner("Fikstür yükleniyor…"):
        now = datetime.now(TZ)
        evs = [e for e in c_soccer_events(tuple(leagues), day)
               if ((e.get("status") or {}).get("type") or {}).get("state") == "pre" and espn.local_dt(e["date"]) > now]
    if not evs:
        st.info("Bu tarihte seçili liglerde başlamamış maç yok. Başlamış maçlar için 🔴 Canlı sekmesine bakın.")
        return
    ids = [e["id"] for e in evs]
    byid = {e["id"]: e for e in evs}
    eid = match_list("pre_sel_s", evs, soccer_card)
    ev = next(e for e in evs if e["id"] == eid)
    c = st.columns(2)
    if c[0].button("Yenile (oran / kadro)", width="stretch"):
        ss[f"n{eid}"] = ss.get(f"n{eid}", 0) + 1
    auto = c[1].toggle("Kadro gelince otomatik güncelle", value=True)
    with st.spinner("Analiz ediliyor…"):
        a = c_soccer_analysis(ev, market_w, odds_key, ss.get(f"n{eid}", 0), refov().get(str(eid)))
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


def fprop_panel(a):
    """👟 Oyuncu bahisleri: şut · isabetli şut · gol — yalnız ÜST, sağdaki asgari oran."""
    fp = a.get("fprops") or {}
    if not any(fp.values()):
        st.write("Oyuncu verisi alınamadı (son maç kutuları ya da kadro yok).")
        return
    if not a.get("confirmed"):
        st.caption("İlk 11 henüz açıklanmadı: yalnız son maçlarda düzenli ilk 11'de başlayanlar gösteriliyor ve yedek kalma ihtimali "
                   "olasılığa katıldı. Kadro açıklanınca (maçtan ~1 saat önce) hesap kesinleşir.")
    picks = sorted(a.get("fprop_sel") or [], key=lambda x: (-x["Yıldız"], -x["p"]))[:6]
    if picks:
        st.markdown("<div class='cp'><div class='t'><b>⭐ Öne çıkan oyuncu bahisleri</b><i>sağdaki = asgari oran</i></div>"
                    + "".join(f"<div class='leg'><div class='m'>{stars(x['Yıldız'])} {pct(x['p'])} · adil oran {1 / x['p']:.2f}</div>"
                              f"<div class='b'>{html.escape(x['Bahis'])}</div><div class='o'>{ledger.min_odds(x['p']):.2f}</div></div>"
                              for x in picks) + "</div>", unsafe_allow_html=True)
    for side, team in (("home", a["home"]), ("away", a["away"])):
        pl = (fp.get(side) or [])[:7]
        if not pl:
            continue
        cards = []
        for x in pl:
            pills = []
            for r in x["rows"]:
                if 0.30 <= r["p"] <= 0.92:
                    lbl = "Gol" if r["stat"] == "goal" else f"{'Şut' if r['stat'] == 'shots' else 'İsabetli'} {int(r['line'] + 0.5)}+"
                    pills.append(f"<span class='pill {'g' if 0.52 <= r['p'] <= 0.76 else ''}'>{lbl}: {pct(r['p'])} · {ledger.min_odds(r['p']):.2f}</span>")
            cards.append(f"<div class='cp' style='padding-bottom:8px'><div class='t'><b>{html.escape(x['Oyuncu'])}</b>"
                         f"<i>{x['Mevki']} · ~{x['Dk']:.0f} dk</i></div>"
                         f"<div class='ds'>Beklenen: {x['Şut']:.1f} şut · {x['İsabetli']:.1f} isabetli · gol %{x['Gol'] * 100:.0f}"
                         f" · {x['n']} maçlık veri</div><div class='pills'>{''.join(pills)}</div></div>")
        st.markdown(f"**{'🏠' if side == 'home' else '✈️'} {html.escape(team['name'])}**")
        st.markdown("".join(cards), unsafe_allow_html=True)
    st.caption("Şut 2+ = en az 2 şut (2.5 değil 1.5 üstü). Her kutuda olasılık · asgari oran. Nesine'deki oran asgari orandan yüksekse "
               "değerli. Yeşil olanlar ne çok kolay (düşük oranlı) ne de piyango. Oyuncu oynamazsa bahis genelde iade edilir.")


def referee_box(a):
    """🟨 Hakem kartı + (ESPN'de yoksa) elle seçim. Seçim kart/faul tahminlerine ve kart bahislerine işler."""
    rf = a.get("ref")
    sm = (a.get("style") or {}).get("ref") or {}
    if rf and rf.get("n"):
        mf = sm.get("cards")
        src_ = {"tm": "Transfermarkt sezon verisi"}.get(rf.get("src"), (LG_NAME.get(rf["src"], rf["src"]) + " verisi") if rf.get("src") else "")
        st.markdown(f"<div class='cp'><div class='t'><b>🟨 Hakem: {html.escape(rf['name'])}</b><i>{html.escape(rf.get('origin') or 'ESPN')}"
                    f"{' · ' + html.escape(src_) if src_ else ''}</i></div>"
                    f"<div class='pills'><span class='pill'>{rf['n']} maç</span><span class='pill {'r' if rf['cards'] > rf['lg_cards'] else 'g'}'>"
                    f"ort. {rf['cards']:.1f} kart (lig {rf['lg_cards']:.1f})</span>" + (f"<span class='pill'>{rf['fouls']:.0f} faul/maç</span>" if rf.get("fouls") else "")
                    + (f"<span class='pill'>kartların %{rf['home_share'] * 100:.0f}'i ev sahibine</span>" if rf.get("home_share") is not None else "")
                    + (f"<span class='pill g'>takım sertliği ayrılınca hakem etkisi: kart {(mf - 1) * 100:+.0f}%</span>" if mf else "")
                    + "</div></div>", unsafe_allow_html=True)
    elif rf:
        st.caption(f"Hakem {rf['name']}: bu sezon kayıtlı maçı bulunamadı; kart tahmini lig ortalamasıyla yapıldı.")
    else:
        st.caption("Hakem henüz açıklanmadı: ESPN'de ve Transfermarkt'ta yok (genelde maçtan 1-3 gün önce atanır; atanınca kendiliğinden gelir).")
    try:
        refs = extra.referee_list(a["lg"])
    except Exception:
        refs = {}
    if not refs:
        return
    if rf and rf.get("origin") in ("ESPN", "Transfermarkt"):
        return  # hakem otomatik bulundu: elle seçime gerek yok
    eid = str(a["eid"])
    cur = refov().get(eid)
    opts = ["—"] + list(refs)
    lbl = lambda n: n if n == "—" else f"{n} · {refs[n]['cards']:.1f} kart · {refs[n]['n']} maç" + (
        f" ({LG_NAME.get(refs[n]['lg'], refs[n]['lg'])})" if refs[n]["lg"] != a["lg"] else "")
    with st.expander("✏️ Hakemi seç / değiştir", expanded=not rf):
        with st.form(f"reff{eid}", border=False):
            pick = st.selectbox("Hakem", opts, index=opts.index(cur) if cur in opts else 0, format_func=lbl, label_visibility="collapsed")
            if st.form_submit_button("Uygula", type="primary", width="stretch"):
                ov = refov()
                if pick == "—":
                    ov.pop(eid, None)
                else:
                    ov[eid] = pick
                try:
                    book().save_file("hakemler.json", ov)
                except Exception:
                    pass
                st.rerun()


def trio_card(t):
    """🎲 3+ gol · 9+ korner · 3+ kart: tek tek, ikili, üçlü olasılık + asgari oran."""
    if not t:
        return
    p = t["p"]
    rows = [("⚽ 3+ gol (2.5 üst)", p[0]), (f"🚩 9+ korner (8.5 üst · bekl. {t['mc']:.1f})", p[1]), (f"🟨 3+ kart (2.5 üst · bekl. {t['mk']:.1f})", p[2]),
            ("Gol + korner", t["gc"]), ("Gol + kart", t["gk"]), ("Korner + kart", t["ck"]), ("🎲 Üçü birden", t["all"])]
    legs = "".join(f"<div class='leg'><div class='m'>{pct(q)} · adil oran {1 / max(q, 0.01):.2f}</div><div class='b'>{html.escape(n)}</div>"
                   f"<div class='o'>{ledger.min_odds(q):.2f}</div></div>" for n, q in rows)
    rho = t.get("rho") or {}
    st.markdown("<div class='cp'><div class='t'><b>🎲 3 gol · 9 korner · 3 kart</b><i>sağdaki = asgari oran</i></div>" + legs
                + f"<div class='ds' style='margin-top:6px'>Birlikte gelme hesabı ligdeki ilişkiyi de katar (gol–korner {rho.get('gc', 0):+.2f}, "
                  f"gol–kart {rho.get('gk', 0):+.2f}, korner–kart {rho.get('ck', 0):+.2f}); bağımsız sayılsa üçlü %{t['indep'] * 100:.1f} olurdu. "
                  "Kombine/hazır kupon oranı asgari orandan yüksekse değerlidir.</div></div>", unsafe_allow_html=True)


def show_soccer(a):
    H, A = a["home"], a["away"]
    st.markdown(teams_html(H["name"], A["name"], "", H.get("logo"), A.get("logo")), unsafe_allow_html=True)
    if a.get("steam"):
        st.markdown("".join(f"<span class='chip hot'>🔥 {html.escape(x['Pazar'])}: {x['Önce']:.2f} → {x['Şimdi']:.2f} "
                            f"(−%{x['Düşüş'] * 100:.0f}, {html.escape(x['Süre'])})</span>" for x in a["steam"][:4]), unsafe_allow_html=True)
    st.markdown(f"<div class='sub'>{a['kickoff']:%d.%m %H:%M} · {html.escape(a['note'] or '')} · {html.escape(a['venue'] or '')} · "
                f"Hakem: {html.escape(a['referee'] or 'açıklanmadı')} · Oran kaynakları: {html.escape(', '.join(a['books']) or 'yok')}</div>",
                unsafe_allow_html=True)
    coupons.register_match(a["eid"], a["lam"], (a.get("h1_share") or (None,))[0])
    scen, comm = soccer.commentary(a, a.get("steam"))
    with st.container(border=True):
        st.markdown("**🧠 Analist yorumu**")
        st.markdown("\n\n".join(comm))
    if a["confirmed"]:
        st.success("İlk 11'ler açıklandı — analiz ve 100.000 simülasyon kadrolara göre yeniden yapıldı.")
        lineup_panel(a)
    else:
        st.info("Ön analiz. Kadrolar genelde maçtan ~60 dk önce açıklanır; otomatik güncellenir.")
    p = a["probs"]

    def od(k):
        o = a["odds"].get(k)
        alts = [v for bm, v in (o or {}).get("all", []) if "pinnacle" not in bm.lower()]
        return f" · oran {max(alts):.2f}" if alts else ""
    st.markdown("#### Maç sonucu olasılıkları")
    kpis([(f"1 · 🏠 {H['name']} kazanır{od('1')}", pct(p["1"])), (f"X · Beraberlik{od('X')}", pct(p["X"])),
          (f"2 · ✈️ {A['name']} kazanır{od('2')}", pct(p["2"]))])
    st.markdown("#### Gol beklentisi")
    kpis([(f"🏠 {H['name']} gol beklentisi", f"{a['lam'][0]:.2f}"), (f"✈️ {A['name']} gol beklentisi", f"{a['lam'][1]:.2f}"),
          (f"Toplam 2.5 gol ÜST{od('Ü2.5')}", pct(p["Ü2.5"])), ("Karşılıklı gol VAR", pct(p["KG Var"]))])
    sim_panel(a)
    lvl = "Yüksek" if a["confidence"] >= 0.7 else ("Orta" if a["confidence"] >= 0.5 else "Düşük")
    with st.container(border=True):
        st.markdown(f"**Analiz güveni: {pct(a['confidence'])} ({lvl})**")
        st.caption("Bu, bir bahsin tutma ihtimali değildir; yukarıdaki olasılıkların ne kadar sağlam veriye dayandığını gösterir. "
                   "Düşükse olasılıklara daha temkinli yaklaşın.")
        if a.get("conf_parts"):
            st.markdown(" ".join(f"<span class='chip'>{html.escape(n)} {'+' if v >= 0 else '−'}%{abs(v) * 100:.0f}</span>"
                                 for n, v in a["conf_parts"]), unsafe_allow_html=True)
    st.markdown("#### Önerilen bahisler")
    if a["recs"]:
        df = rec_table(a["recs"], scen=scen, mid=a["eid"], lam=a["lam"])
        base = getattr(df, "data", df)
        good = base[[r["Yıldız"] >= 2 for r in a["recs"]]]
        st.dataframe(green(good) if len(good) else good, hide_index=True, width="stretch")
        if not len(good):
            st.write("Oranlarda belirgin değer yok. Bu maçı pas geçmek de bir karardır.")
        with st.expander("Tüm pazarlar"):
            st.dataframe(df, hide_index=True, width="stretch")
        st.caption("Senaryo: ✓ maçın model senaryosuyla uyumlu, ⚠️ ters = değer fiyattan geliyor ama senaryonun tersine (daha riskli). "
                   "✅ Tekli öneri = Günün önerileri'ndeki kurala uyan (gerçek oran, değer ≥ %5) bahis. "
                   "⭐ = en değerli bahisler (4-5 yıldız). Olasılık = o bahsin tutma ihtimali. Değer = olasılık × oran − 1. "
                   "Tutar = kasanıza göre kesirli Kelly (en fazla kasanın %3'ü). Tek maçta garanti değildir.")
        m_ = {"id": a["eid"], "lg": a["lg"], "label": f"{H['name']} – {A['name']}", "time": f"{a['kickoff']:%H:%M}"}
        add_bet_ui(f"s{a['eid']}", coupons.candidates(m_, a["recs"], None, a["confidence"], "⚽", a.get("tstat_sel"), allow_asian=True)
                   + coupons.fprop_candidates(m_, a.get("fprop_sel")))
        if a.get("margins"):
            st.caption("Site marjı (1X2): " + " · ".join(f"{bm} %{m * 100:.1f}" for bm, m in a["margins"]) + " — düşük marj = daha adil oran.")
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
    st.markdown("#### Ayrıntılar")
    d1, d2, d4, d3 = st.tabs(["🩹 Eksikler · hakem", "📊 İstatistik", "👟 Oyuncular", "🧠 Neden?"])
    with d4:
        fprop_panel(a)
    with d1:
        xg = a.get("xg")
        if xg and xg[0] and xg[1]:
            xh, xa = xg
            kpis([(f"🏠 xG/maç (iç saha)", f"{(xh['xg_home'] or xh['xg']):.2f}"), (f"🏠 xG yediği", f"{(xh['xga_home'] or xh['xga']):.2f}"),
                  (f"🏠 son 6 maç xG", f"{xh['l_xg']:.2f}"), (f"✈️ xG/maç (dış saha)", f"{(xa['xg_away'] or xa['xg']):.2f}"),
                  (f"✈️ xG yediği", f"{(xa['xga_away'] or xa['xga']):.2f}"), (f"✈️ son 6 maç xG", f"{xa['l_xg']:.2f}")])
        else:
            st.caption("xG verisi bu lig için yok (Understat yalnız ilk 5 ligi kapsar) ya da alınamadı.")
        ab = a.get("absn")
        if ab:
            cols = st.columns(2)
            for i, (side, team) in enumerate((("home", H), ("away", A))):
                with cols[i]:
                    st.markdown(f"**{'🏠' if side == 'home' else '✈️'} {html.escape(team['name'])}**")
                    miss = [x for x in ab[i] if not x.get("uyari")]
                    risk = [x for x in ab[i] if x.get("uyari")]
                    if miss:
                        st.dataframe(pd.DataFrame([{k: x[k] for k in ("Oyuncu", "Durum", "Neden", "Dönüş", "Mevki", "G+A")} for x in miss]),
                                     hide_index=True, width="stretch")
                    else:
                        st.write("Bildirilen eksik yok.")
                    if risk:
                        st.caption("🟨 Kart sınırında (bu maçta oynayabilir, bir sarı kartta sonraki maç cezalı): "
                                   + ", ".join(html.escape(x["Oyuncu"]) for x in risk))
        else:
            st.caption("Sakat/cezalı bilgisi alınamadı.")
        wx = a.get("wx")
        if wx:
            st.markdown(f"<div class='pills'><span class='pill {'r' if wx['bad'] else ''}'>{wx['icon']} {html.escape(wx['city'])}: "
                        f"{wx['temp']:.0f}°C · yağış {wx['rain']:.1f} mm/s · rüzgâr {wx['wind']:.0f} km/s</span></div>", unsafe_allow_html=True)
        referee_box(a)
        stt = extra.status()
        if stt:
            st.caption("Kaynak durumu: " + " · ".join(f"{k}: {v}" for k, v in stt.items()))
    with d2:
        ex = a.get("tstat_exp")
        sty = a.get("style")
        if sty and (sty.get("home") or sty.get("away")):
            cards_ = []
            for i, (side, tm) in enumerate((("home", H), ("away", A))):
                p = sty.get(side) or {}
                tg = (sty.get("tags") or ([], []))[i]
                nums = [f"Top %{p['poss']:.0f}" if p.get("poss") is not None else None,
                        f"{p['total']:.1f} şut" if p.get("total") is not None else None,
                        f"{p['crosses']:.0f} orta" if p.get("crosses") is not None else None,
                        f"{p['fouls']:.0f} faul" if p.get("fouls") is not None else None]
                num_h = "".join("<span class='pill'>" + html.escape(t) + "</span>" for t in nums if t)
                tag_h = "".join("<span class='pill g'>" + e_ + " " + html.escape(t_) + "</span>" for e_, t_ in tg) or \
                    "<span class='pill'>Lig ortalamasına yakın, belirgin tarz yok</span>"
                icon = "🏠" if side == "home" else "✈️"
                cards_.append(f"<div class='cp' style='padding-bottom:8px'><div class='t'><b>{icon} {html.escape(tm['name'])}</b>"
                              f"<i>oyun tarzı</i></div><div class='pills'>{num_h}</div><div class='pills'>{tag_h}</div></div>")
            st.markdown("".join(cards_), unsafe_allow_html=True)
            if sty.get("clash"):
                st.markdown("<div class='cp'><div class='t'><b>⚔️ Tarz çatışması</b></div>"
                            + "".join(f"<div class='ds' style='margin:4px 0'>• {html.escape(c_)}</div>" for c_ in sty["clash"]) + "</div>",
                            unsafe_allow_html=True)
        if ex:
            names = [("🎯 Şut", "total"), ("🥅 İsabetli şut", "on"), ("🧤 Kaleci kurtarışı", "saves"), ("🚩 Korner", "corners"),
                     ("🟨 Kart", "cards"), ("🦵 Faul", "fouls")]
            rows_ = []
            for n_, k in names:
                if k not in ex["home"] or k not in ex["away"]:
                    continue
                h, w = ex["home"][k], ex["away"][k]
                sh = h / (h + w) * 100 if h + w > 0 else 50
                rows_.append(f"<div class='cmp'><b>{h:.1f}</b><span>{n_}<small>toplam {h + w:.1f}</small></span><b>{w:.1f}</b></div>"
                             f"<div class='cbar'><div class='ch' style='width:{sh:.0f}%'></div><div class='ca' style='width:{100 - sh:.0f}%'></div></div>")
            how = ("tüm sezon, rakip gücüne göre ayarlı" + (" · hakem dahil" if (sty or {}).get("ref", {}).get("key") else "")) \
                if (sty or {}).get("model") else "son maçların ortalaması"
            st.markdown(f"<div class='cp'><div class='t'><b>🏠 {html.escape(H['name'])}</b><i>{html.escape(A['name'])} ✈️</i></div>"
                        + "".join(rows_) + "<div class='ds' style='margin-top:8px'>Maç başına beklenen değerler · "
                        f"{how} · ev {a['tstat_n'][0]}, dep {a['tstat_n'][1]} maç</div></div>", unsafe_allow_html=True)
            sel = sorted([s for s in a["tstat_sel"] if 0.50 <= s["p"] <= soccer.MAX_P], key=lambda s: -s["p"])
            seen, legs = set(), []
            for s in sel:
                key = s["kod"][:3] if s["kod"][0] == "TS" else s["kod"][:2]
                if key in seen:
                    continue
                seen.add(key)
                mo = ledger.min_odds(s["p"])
                legs.append(f"<div class='leg'><div class='m'>{pct(s['p'])} · adil oran {1 / s['p']:.2f}</div>"
                            f"<div class='b'>{html.escape(s['Bahis'])}</div><div class='o'>{mo:.2f}</div></div>")
                if len(legs) >= 10:
                    break
            if legs:
                st.markdown("<div class='cp'><div class='t'><b>📊 İstatistik bahisleri</b><i>sağdaki = asgari oran</i></div>"
                            + "".join(legs) + "</div>", unsafe_allow_html=True)
                st.caption("Yalnız üst seçenekleri; asgari oranı 1.40'ın altında kalan (neredeyse kesin) çizgiler gösterilmez. "
                           "Bu pazarların oranı veri kaynağında yok: sitenizdeki oran sağdaki asgari orandan yüksekse değerlidir.")
            else:
                st.caption("Asgari oranı 1.40'ın üstünde, tutma ihtimali %50+ istatistik bahsi yok.")
            trio_card(a.get("trio"))
        else:
            st.write("Bu takımların geçmiş maç istatistikleri alınamadı.")
    with d3:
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
    c = st.columns(2)
    track = c[0].toggle("Takibi başlat", value=True, help=f"Her {interval} sn'de tüm canlı maçlar güncellenir.")
    auto = c[1].toggle("🎯 Uyarı gelen maça otomatik geç", value=True, key="auto_s")
    ss.setdefault("pre_lam", {})

    @st.fragment(run_every=interval if track else None)
    def panel():
        lst = espn.soccer_live(leagues)
        if not lst:
            st.info("Şu an seçili liglerde canlı maç yok.")
            return
        ids = [e["id"] for e in lst]
        byid = {e["id"]: e for e in lst}
        cur = ss.get("live_sel_s")
        scanned = espn.pmap(lambda e: (e, espn.soccer_summary(e["_lg"], e["id"], ttl=max(10, interval - 5))), lst, workers=8)
        states, jump, any_fresh, rows = {}, None, False, []
        for e, S in scanned:
            if not S:
                continue
            s = soccer.live_state(S)
            h = ss.hist.setdefault(f"s{e['id']}", [])
            if not h:
                try:
                    h.extend(soccer.backfill(S, s))  # maç ortasında açıldıysa geçmişi anlatımdan kur
                except Exception:
                    pass
            soccer.update_history(h, s)
            books = espn.espn_odds_list(S)
            if ss.pre_lam.get(e["id"]) is None and f"q{e['id']}" not in ss.pre_lam:
                try:  # arka plandaki maçlar için maç önü oranlarından hızlı gol beklentisi
                    ss.pre_lam[f"q{e['id']}"] = soccer.fit_market(soccer.fair_probs(soccer.build_odds(books)))
                except Exception:
                    ss.pre_lam[f"q{e['id']}"] = None
            pre_ = ss.pre_lam.get(e["id"]) or ss.pre_lam.get(f"q{e['id']}")
            r = soccer.live_analyze(s, h, pre_, books)
            states[e["id"]] = (s, r, books)
            nm = f"{s['teams']['home']['name']} – {s['teams']['away']['name']}"
            fresh = register_alerts(f"s{e['id']}", r["alerts"], nm)
            if fresh:
                any_fresh = True
                hi = any(f["level"] == "high" for f in fresh)
                if e["id"] != cur and (jump is None or hi):
                    jump = (e["id"], nm, fresh[0]["title"])
            bell, last = _last_alert(f"s{e['id']}")
            rows.append({"Maç": f"{bell}🏠 {nm} ✈️", "Skor": f"{r['score'][0]}-{r['score'][1]}", "Dk": s["clock"] or "", "Son uyarı": last})
        if any_fresh:
            beep_once()
        if auto and jump and datetime.now(TZ).timestamp() - ss.get("jump_ts_s", 0) > 90:  # 90 sn'de bir geçişten fazla değil
            ss["jump_ts_s"] = datetime.now(TZ).timestamp()
            ss.live_sel_s = jump[0]
            st.toast(f"🎯 {jump[1]} açıldı: {jump[2]}", icon="🎯")
        if ss.get("live_sel_s") not in ids:
            ss.live_sel_s = ids[0]
        eid = pick("Canlı maç", ids, lambda i: soccer_label(byid[i]), "live_sel_s")
        ev = byid[eid]
        if eid not in ss.pre_lam:
            try:
                ss.pre_lam[eid] = c_soccer_analysis(ev, market_w, odds_key, 0)["lam"]
            except Exception:
                ss.pre_lam[eid] = None
        if eid not in states:
            st.warning("Bu maçın verisi alınamadı.")
            return
        s, _, books = states[eid]
        r = soccer.live_analyze(s, ss.hist[f"s{eid}"], ss.pre_lam.get(eid) or ss.pre_lam.get(f"q{eid}"), books)
        hn, an = s["teams"]["home"]["name"], s["teams"]["away"]["name"]
        st.markdown(score_html(hn, an, r["score"][0], r["score"][1],
                               f"{html.escape(s['clock'] or '')} · {r['short']} · güncellendi {datetime.now(TZ):%H:%M:%S}",
                               s["teams"]["home"].get("logo"), s["teams"]["away"].get("logo")), unsafe_allow_html=True)
        st.markdown(f"<span class='chip'>Canlı veri: {html.escape(r['src'])}</span>"
                    f"<span class='chip'>{'xG (şut konumundan)' if r['real_xg'] else 'xG (kaba tahmin)'}: 🏠 {r['xg'][0]:.2f} – {r['xg'][1]:.2f} ✈️</span>"
                    + (f"<span class='chip'>Net pozisyon: {r['big'][0]:.0f} – {r['big'][1]:.0f}</span>" if sum(r["big"]) else "")
                    ,
                    unsafe_allow_html=True)
        kpis([("15 dk içinde gol", pct(r["p15"])), ("Kalan sürede gol", pct(r["prest"])), ("2+ gol daha", pct(r["p2"])),
              (f"Sonraki gol · 🏠 {hn}", pct(r["pnext"])), ("10 dk'da korner", pct(r["pc10"])), ("Korner (maç sonu)", f"{r['exp_c']:.1f}"),
              ("Kart (maç sonu)", f"{r['exp_k']:.1f}"), ("Beklenen skor", f"{r['exp_final'][0]:.1f} – {r['exp_final'][1]:.1f}")])
        st.markdown(f"**Baskı ({r['window']})** — 🏠 {html.escape(hn)} {pct(r['share'])} · ✈️ {html.escape(an)} {pct(1 - r['share'])} · tempo {pct(r['inten'])} (ortalama %100)")
        st.progress(min(1.0, max(0.0, r["share"])))
        render_feed(f"s{eid}")
        H, A = s["stats"]["home"], s["stats"]["away"]
        names = [("xG" if r["real_xg"] else "Tahmini xG", "xg"), ("Net pozisyon", "big"), ("İsabetli şut", "on"), ("Toplam şut", "total"),
                 ("Ceza sahası şutu", "inside"), ("Ceza sahasında topla buluşma", "touch"), ("Bloklanan şut", "blocked"), ("Korner", "corners"),
                 ("Orta", "crosses"), ("Topla oynama %", "poss"), ("Faul", "fouls"), ("Sarı kart", "yc"), ("Kırmızı kart", "rc")]
        names = [(n, k) for n, k in names if k in ("xg", "on", "total", "corners", "poss", "fouls", "yc", "rc") or H.get(k) or A.get(k)]
        with st.expander("İstatistikler", expanded=False):
            st.dataframe(pd.DataFrame([{"İstatistik": n, f"🏠 {hn}": f"{H.get(k, 0):.2f}" if k == "xg" else f"{H.get(k, 0):.0f}",
                                        f"✈️ {an}": f"{A.get(k, 0):.2f}" if k == "xg" else f"{A.get(k, 0):.0f}"} for n, k in names]),
                         hide_index=True, width="stretch")
        radar_table(rows)
    panel()


# ================================================================ NBA
@st.cache_data(ttl=300, show_spinner=False)
def c_nba_events(day):
    return espn.nba_events(day)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def c_nba_defense(*tids):
    """Takımların son 15 maçının kutu skorlarından pozisyona göre savunma tabloları (rakip zaafları)."""
    games = {}
    for tid in tids:
        ids = [x["id"] for x in espn.nba_team_schedule(tid) if x["done"]][-15:]
        games[str(tid)] = [s for s in espn.pmap(lambda i: espn.nba_summary(i, ttl=14 * 86400), ids, workers=8) if s]
    return nba.defense_tables(games)


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def c_team_profiles(tid, inj_items, kickoff):
    inj = dict(inj_items)
    ros = espn.nba_roster(tid)
    logs = espn.pmap(lambda a: espn.nba_gamelog(a.get("id")), ros, workers=10)
    return [nba.profile(a, lg, inj.get(str(a.get("id"))) or inj.get(nba.nkey(a.get("displayName"))), kickoff)
            for a, lg in zip(ros, logs)]


@st.cache_data(ttl=240, show_spinner=False)
def c_nba_analysis(ev, mw, key, nonce):
    S = espn.nba_summary(ev["id"], ttl=120)
    if not S:
        raise DataError("Maç ayrıntısı bulunamadı.")
    T, comp = nba.game_teams(S, ev)
    try:  # lig geneli sakatlık raporu maç özetinden daha sık güncellenir
        inj = nba.merge_injuries(nba.injuries(S), nba.league_injuries(espn.nba_injuries_all()))
    except Exception:
        inj = nba.injuries(S)
    ko = espn.local_dt(comp.get("date") or ev["date"])
    profiles = {side: c_team_profiles(T[side]["id"], tuple(sorted(inj.get(T[side]["id"], {}).items())), ko) for side in ("home", "away")}
    try:  # son 48 saatin haberleri: olumsuz haberi olan oyuncu şüpheli sayılır
        news = nba.team_news(espn.nba_news(), T, {s_: [(p["id"], p["name"]) for p in profiles[s_]] for s_ in ("home", "away")})
        profiles = nba.apply_news(profiles, news)
    except Exception:
        news = None
    books = espn.espn_odds_list(S, ev) + (espn.oddsapi_nba_books(key, T["home"]["name"], T["away"]["name"], ko) if key else [])
    g = nba.analyze_game(ev, S, espn.nba_standings(), books, profiles, mw)
    try:  # 😮‍💨 takım yorgunluğu: 4 gecede kaçıncı maç, üst üste kaçıncı deplasman
        g["fat"] = {s_: nba.fatigue(espn.nba_team_schedule(T[s_]["id"]), ko, ev["id"]) for s_ in ("home", "away")}
    except Exception:
        g["fat"] = {}
    lines = espn.oddsapi_nba_props(key, T["home"]["name"], T["away"]["name"], ko) if key else {}
    try:
        defense = c_nba_defense(T["home"]["id"], T["away"]["id"])
    except Exception:
        defense = {}
    mx = matchup.saved() if ss.get("bt_on", True) else None
    if mx and not mx.get("error"):
        defense = {**defense, "_mx": mx}
    ml = nbaml.predict if (ss.get("bt_on", True) and nbaml.saved()) else None
    props, projs = nba.player_props(g, profiles, lines, defense, ml, want_proj=True)
    espn.record_odds(ev["id"], books)
    return {"g": g, "props": props, "esik": nba.thresholds(projs), "projs": projs, "profiles": profiles, "inj": inj, "real_lines": bool(lines),
            "steam": espn.steam(ev["id"], books),
            "news": news, "defense": defense,
            "eid": ev["id"],
            "margins": [(b["bm"], espn.margin(b)) for b in books if espn.margin(b) is not None]}


def nba_label(e):
    c = e["competitions"][0]
    tm = {x.get("homeAway"): (x.get("team") or {}).get("abbreviation") for x in c.get("competitors") or []}
    state = ((e.get("status") or {}).get("type") or {}).get("state")
    hot = "🔥 " if _hot(e) else ""
    return f"{hot}{espn.local_dt(e['date']):%d.%m %H:%M} · 🏠 {tm.get('home')} – {tm.get('away')} ✈️" + {"in": " · CANLI", "post": " · bitti"}.get(state, "")


@guard
def nba_pre():
    today = datetime.now(TZ).date()
    day = day_pick("nd")
    with st.spinner("Maçlar yükleniyor…"):
        now = datetime.now(TZ)
        evs = [e for e in c_nba_events(day)
               if ((e.get("status") or {}).get("type") or {}).get("state") == "pre" and espn.local_dt(e["date"]) > now]
    if not evs:
        st.info("Bu tarihte (TR saatiyle) NBA maçı yok. NBA maçları genelde gece 02:00–06:00 arası oynanır; bir sonraki günü deneyin.")
        return
    nb = {e["id"]: e for e in evs}
    eid = match_list("pre_sel_n", evs, nba_card, True)
    ev = next(e for e in evs if e["id"] == eid)
    if st.button("Yenile (oran / sakatlık)"):
        ss[f"n{eid}"] = ss.get(f"n{eid}", 0) + 1
    with st.spinner("Oyuncu kayıtları çekiliyor (ilk seferde ~10 sn)…"):
        d = c_nba_analysis(ev, market_w, odds_key, ss.get(f"n{eid}", 0))
    show_nba(d)


SNAME_TR = {"PTS": "Sayı", "REB": "Ribaund", "AST": "Asist", "PRA": "Sayı+Rib+Ast", "3PM": "Üçlük"}


def nba_rec_cards(recs):
    """Maç bahisleri: tablo yerine kartlar (öne çıkanlar açık, diğerleri katlanır)."""
    def leg(r):
        single = r["Değer"] >= coupons.MIN_EDGE and r["Olasılık"] >= 0.30
        tags = [f"<span class='{'g' if r['Değer'] > 0 else ''}'>Değer {r['Değer'] * 100:+.0f}%</span>",
                f"<span>Asgari {ledger.min_odds(r['Olasılık']):.2f}</span>"]
        if single:
            tags.insert(0, f"<span class='g'>✅ Tekli · {tl(kelly(r['Olasılık'], r['En iyi oran']))}</span>")
        return (f"<div class='leg'><div class='m'>{stars(r['Yıldız'])} · olasılık {pct(r['Olasılık'])} · {html.escape(str(r.get('Site') or ''))}</div>"
                f"<div class='b'>{html.escape(star_mark(r['Bahis'], r['Yıldız']))}</div><div class='o'>{r['En iyi oran']:.2f}</div>"
                f"<div class='tg'>{''.join(tags)}</div></div>")
    recs = sorted(recs, key=lambda r: (-r["Yıldız"], -r["Değer"]))
    top = [r for r in recs if r["Yıldız"] >= 2] or recs[:1]
    rest = [r for r in recs if r not in top]
    st.markdown("<div class='cp'><div class='t'><b>🎯 Öne çıkanlar</b><i>sağdaki = en iyi oran</i></div>" + "".join(leg(r) for r in top)
                + (f"<details class='more'><summary>Diğer pazarlar ({len(rest)})</summary>{''.join(leg(r) for r in rest)}</details>" if rest else "")
                + "</div>", unsafe_allow_html=True)


def _dots(vals, line):
    return "<span class='dots'>" + "".join(f"<i class='{'y' if v > line else ''}'></i>" for v in reversed(vals)) + "</span>"


def nba_prop_cards(rows, last_of):
    """Oyuncu seçimleri: oyuncu başına bir kart; her istatistik bir satır, son 10 maç noktaları (yeşil = çizgi üstü)."""
    groups = {}
    for r in rows:
        groups.setdefault(r["pid"], []).append(r)
    cards = []
    for pid, rs in sorted(groups.items(), key=lambda kv: (-max(x["Yıldız"] for x in kv[1]), -max(x["Olasılık"] for x in kv[1]))):
        r0 = rs[0]
        legs = []
        for r in sorted(rs, key=lambda x: -x["Yıldız"]):
            last = last_of(pid, r["İstatistik"])
            tags = [f"<span class='g'>{pct(r['Olasılık'])}</span>"]
            if r["Değer"] is not None:
                tags.append(f"<span class='{'g' if r['Değer'] > 0 else ''}'>Değer {r['Değer'] * 100:+.0f}%</span>")
            tags.append(f"<span>Asgari {ledger.min_odds(r['Olasılık']):.2f}</span>")
            tags.append(f"<span>Son 10: {html.escape(r['Son 10'])}{_dots(last, r['Çizgi']) if last else ''}</span>")
            legs.append(f"<div class='leg'><div class='m'>{stars(r['Yıldız'])} · tahmin {r['Tahmin']:.1f} · sezon {r['Sezon']:.1f} · son 5 {r['L5']:.1f}</div>"
                        f"<div class='b'>{html.escape(star_mark(SNAME_TR.get(r['İstatistik'], r['İstatistik']) + ' ' + r['Seçim'] + ' ' + format(r['Çizgi'], 'g'), r['Yıldız']))}</div>"
                        f"<div class='o'>{r['Oran']:.2f}{'' if r['Gerçek çizgi'] else '*'}</div><div class='tg'>{''.join(tags)}</div></div>")
        notes = sorted({n.strip() for x in rs for n in (x.get("Not") or "").split(",") if n.strip()})
        cards.append(f"<div class='cp' style='padding-bottom:6px'><div class='t'><b>{html.escape(r0['Oyuncu'])}</b><i>{html.escape(r0['Takım'] or '')}"
                     f" · {r0['MIN']:.0f} dk</i></div>" + (f"<div class='ds'>{html.escape(' · '.join(notes))}</div>" if notes else "")
                     + "".join(legs) + "</div>")
    st.markdown("".join(cards), unsafe_allow_html=True)


def line_check_card(title, prob, line, est, last, extra_pills=()):
    """Kendi çizgin: büyük olasılık + son 10 maç çubukları (kesikli çizgi = sitedeki çizgi)."""
    pills = [f"<span class='pill'>Tahmin {est:.1f}</span>", f"<span class='pill g'>Asgari oran {ledger.min_odds(prob):.2f}</span>"]
    if last:
        hit = sum(1 for v in last if v > line)
        pills.append(f"<span class='pill {'g' if hit >= len(last) / 2 else 'r'}'>Son {len(last)}'da üst {hit}/{len(last)}</span>")
    pills += [f"<span class='pill'>{html.escape(p)}</span>" for p in extra_pills]
    bars = ""
    if last:
        vals = list(reversed(last))
        top = max(max(vals), line) * 1.12 or 1
        bars = ("<div class='bars'>" + "".join(f"<div class='bv{' y' if v > line else ''}' style='height:{max(3, v / top * 86):.0f}px'><small>{v:.0f}</small></div>"
                                              for v in vals)
                + f"<div class='ln' style='bottom:{line / top * 86:.0f}px'></div></div><div class='ax'><span>← eski</span><span>çizgi {line:g}</span><span>yeni →</span></div>")
    st.markdown(f"<div class='cp'><div class='t'><b>{html.escape(title)}</b><i>{line:g} üst</i></div>"
                f"<div class='big'><b>{pct(prob)}</b><span>üst olasılığı · adil oran {1 / max(prob, 0.01):.2f}</span></div>"
                f"{bars}<div class='pills'>{''.join(pills)}</div></div>", unsafe_allow_html=True)


SNAME_TR2 = {"PTS": "sayı", "REB": "ribaund", "AST": "asist", "3PM": "üçlük", "PRA": "sayı+rib+ast"}


def esik_card(sel, title="🎯 Eşik bahisleri (20+ sayı gibi)", limit=10, R=None):
    """Yuvarlak eşikler: her oyuncu/istatistik için olasılığı %55+ ve asgari oranı 1.40+ olan en yüksek eşik."""
    if not sel:
        return
    legs = []
    for x in sel[:limit]:
        res_ = f"{results.ICON[results.settle(x, R.get(x['mid']))]} " if (R is not None and x.get("mid")) else ""
        legs.append(f"<div class='leg'><div class='m'>{html.escape(x.get('Saat', '') + ' · ' if x.get('Saat') else '')}{html.escape(x.get('team') or '')}"
                    f" · tahmin {x['mu']:.1f} · {pct(x['p'])}</div>"
                    f"<div class='b'>{res_}{html.escape(x['name'])} {x['T']}+ {SNAME_TR2.get(x['k'], x['k'])}</div>"
                    f"<div class='o'>{ledger.min_odds(x['p']):.2f}</div></div>")
    st.markdown(f"<div class='cp'><div class='t'><b>{title}</b><i>sağdaki = asgari oran</i></div>{''.join(legs)}</div>", unsafe_allow_html=True)
    st.caption("Nesine'deki '20+ sayı' gibi pazarlar için: sitedeki oran asgari orandan yüksekse değerli. Çok kesin (1.40 altı) eşikler gösterilmez.")


def ladder_box(projs):
    """Yıldız oyuncular için tüm eşiklerin olasılığı (ör. Randle: 15+ %93 · 20+ %74 · 25+ %43)."""
    stars_ = sorted({(p["pid"], p["name"], p["team"]) for p in projs if p["min"] >= 28 and not p.get("doubt")}, key=lambda x: x[1])
    if not stars_:
        return
    with st.expander("📶 Yıldız oyuncularda tüm eşikler", expanded=False):
        cards = []
        for pid, name, team in stars_:
            rows = []
            for pr in (p for p in projs if p["pid"] == pid and p["k"] in ("PTS", "REB", "AST", "3PM")):
                chips = []
                for T in nba.THRESH[pr["k"]]:
                    p = 1 - nba.Phi((T - 0.5 - pr["mu"]) / pr["sd"])
                    if 0.15 <= p <= 0.97:
                        cls = "g" if 0.55 <= p <= 1.02 / 1.40 else ""
                        chips.append(f"<span class='pill {cls}'>{T}+ %{p * 100:.0f} · {ledger.min_odds(p):.2f}</span>")
                if chips:
                    rows.append(f"<div class='ds' style='margin-top:6px'><b>{SNAME_TR2[pr['k']].capitalize()}</b> · tahmin {pr['mu']:.1f}</div>"
                                f"<div class='pills'>{''.join(chips)}</div>")
            if rows:
                cards.append(f"<div class='cp' style='padding-bottom:8px'><div class='t'><b>{html.escape(name)}</b><i>{html.escape(team or '')}</i></div>"
                             + "".join(rows) + "</div>")
        st.markdown("".join(cards), unsafe_allow_html=True)
        st.caption("Her kutuda: eşik · olasılık · asgari oran. Yeşil = önerilebilir aralık (%55+ ve asgari oran 1.40+). Sitedeki oran asgari "
                   "orandan yüksekse değerli; düşükse olasılık yüksek olsa da değersizdir.")


def show_nba(d):
    g = d["g"]
    H, A = g["home"], g["away"]
    st.markdown(teams_html(f"{H['name']} ({H.get('record') or ''})", f"{A['name']} ({A.get('record') or ''})",
                           f"{g['kickoff']:%d.%m %H:%M} (TR saati)", H.get("logo"), A.get("logo")), unsafe_allow_html=True)
    if d.get("steam"):
        st.markdown("".join(f"<span class='chip hot'>🔥 {html.escape(x['Pazar'])}: {x['Önce']:.2f} → {x['Şimdi']:.2f} "
                            f"(−%{x['Düşüş'] * 100:.0f}, {html.escape(x['Süre'])})</span>" for x in d["steam"][:4]), unsafe_allow_html=True)
    kpis([("Beklenen skor (Ev – Dep)", f"{g['exp'][0]:.0f} – {g['exp'][1]:.0f}"), (f"🏠 {H['abbr']} kazanır", pct(g["p_home"])),
          (f"✈️ {A['abbr']} kazanır", pct(1 - g["p_home"])), ("Handikap", f"{H['abbr']} {g['spread']:+g}" if g["spread"] is not None else "—"),
          ("Toplam çizgi", f"{g['total']:g}" if g["total"] else "—"), ("Beklenen toplam", f"{g['mu_t']:.0f}")])
    defense_panel(d)
    nw = d.get("news")
    if nw is not None:
        bad = [n for n in nw if n["Durum"].startswith("⚠️")]
        with st.expander(f"📰 Son 48 saatin haberleri ({len(nw)} haber" + (f", {len(bad)} olumsuz" if bad else "") + ")", expanded=bool(bad)):
            if nw:
                st.dataframe(pd.DataFrame([{k: n[k] for k in ("Durum", "Takım", "Oyuncu", "Başlık", "Saat")} for n in nw]),
                             hide_index=True, width="stretch")
                st.caption("Olumsuz haberi olan ve raporda hâlâ aktif görünen oyuncu 'şüpheli' sayılır ve oyuncu kuponlarına alınmaz.")
            else:
                st.write("İki takımla ilgili son 48 saatte haber yok.")
    else:
        st.caption("Haberler alınamadı; maç öncesi sakatlıkları sitede kontrol edin.")
    st.markdown("#### Maç bahisleri")
    if g["recs"]:
        nba_rec_cards(g["recs"])
    else:
        st.write("Oran henüz yayınlanmadı.")
    with st.expander("Neden? — faktörler", expanded=False):
        st.dataframe(pd.DataFrame([{k: v for k, v in f.items() if k != "yon"} for f in g["factors"]]), hide_index=True, width="stretch")

    fat = g.get("fat") or {}
    fchips = [f"{'🏠' if s_ == 'home' else '✈️'} {g[s_]['abbr']}: {fat[s_]['g4']} maç / 4 gece"
              + (f" · {fat[s_]['road']}. üst üste deplasman" if fat[s_].get("road", 0) >= 3 else "") for s_ in ("home", "away")
              if fat.get(s_) and (fat[s_].get("g4", 1) >= 3 or fat[s_].get("road", 0) >= 3)]
    if fchips:
        st.markdown("<div class='pills'>" + "".join(f"<span class='pill {'r' if '3 maç' in c_ or '4 maç' in c_ else ''}'>😮‍💨 {html.escape(c_)}</span>"
                                                    for c_ in fchips) + "</div>", unsafe_allow_html=True)
    esik_card(d.get("esik") or [])
    ladder_box(d.get("projs") or [])
    st.markdown("#### Oyuncu seçimleri (sayı · ribaund · asist)")
    if not d["real_lines"]:
        st.caption("Gerçek çizgi yok: çizgi = sezon ortalamasının altındaki ilk .5 (sitelerin çizgisi farklı olabilir). "
                   "Sitedeki çizgiyi aşağıdaki hesaplayıcıya girin. Odds API anahtarı eklerseniz gerçek çizgiler ve oranlar gelir.")
    props = d["props"]
    stat = st.segmented_control("İstatistik", ["PTS", "REB", "AST", "PRA", "3PM"], selection_mode="multi", default=["PTS", "REB", "AST"],
                                format_func=SNAME_TR.get, key=f"pst{d.get('eid')}", label_visibility="collapsed") or ["PTS", "REB", "AST"]
    ms = st.segmented_control("En az derece", ["★2+", "★3+", "★4+", "Tümü"], default="★2+", key=f"pms{d.get('eid')}",
                              label_visibility="collapsed") or "★2+"
    min_star = 1 if ms == "Tümü" else int(ms[1])
    rows = [r for r in props if r["İstatistik"] in stat and r["Yıldız"] >= min_star]
    prof_by = {p["id"]: p for side in (d.get("profiles") or {}).values() for p in side}

    def last_of(pid, k):
        return [x[k] for x in (prof_by.get(pid) or {}).get("rows", [])[:10] if k in x]
    if rows:
        nba_prop_cards(rows, last_of)
        st.caption("Sağdaki oran (* = sitenin çizgisi yok, varsayılan oran). Noktalar son 10 maç: yeşil = çizginin üstü, en sağdaki en yeni. "
                   "Tahmin; son 10/5 maç ve sezon ortalaması, maç temposu, eksik takım arkadaşları, fark açılma riski, arka arkaya maç "
                   "ve iç/dış saha farkıyla düzeltilir.")
    else:
        st.write("Bu filtreye uyan seçim yok.")

    m_ = {"id": d.get("eid"), "lg": "nba", "label": f"{H['abbr']} – {A['abbr']}", "time": f"{g['kickoff']:%H:%M}"}
    add_bet_ui(f"n{d.get('eid')}", coupons.candidates(m_, g["recs"], None, 0.6, "🏀") + coupons.prop_candidates(m_, props))
    st.markdown("#### Kendi çizgini hesapla")
    names = sorted({(r["Oyuncu"], r["İstatistik"]) for r in props})
    if names:
        c = st.columns([2, 1])
        pick = c[0].selectbox("Oyuncu / istatistik", names, format_func=lambda x: f"{x[0]} · {x[1]}")
        row = next(r for r in props if (r["Oyuncu"], r["İstatistik"]) == pick)
        ln = c[1].number_input("Sitedeki çizgi", value=float(row["Çizgi"]), step=0.5, format="%.1f")
        po = nba.custom_prob(row, ln)
        line_check_card(f"{row['Oyuncu']} · {SNAME_TR.get(row['İstatistik'], row['İstatistik'])}", po, ln, row["Tahmin"],
                        last_of(row["pid"], row["İstatistik"]))
        st.caption("Sitenizdeki oran asgari orandan yüksekse üst değerlidir.")

    with st.expander("Sakatlık listesi", expanded=False):
        for side in ("away", "home"):
            t = g[side]
            items = d["inj"].get(t["id"], {})
            st.write(f"**{t['name']}**: " + ("; ".join(f"{v[2]} — {v[0]} ({v[1]})" for v in items.values()) if items else "bildirilen yok"))


def live_nba_card(r, T):
    """Canlı NBA: toplam göstergesi (çizgi işaretli) + kazanma olasılığı çubuğu."""
    rem = max(0.0, r.get("rem") or 0)
    rem_s = f"{int(rem)}:{int(round(rem % 1 * 60)):02d}"
    ha, aa = T["home"].get("abbr") or "Ev", T["away"].get("abbr") or "Dep"
    ph = r.get("p_home") or 0.5
    parts = [f"<div class='cmp'><b>{pct(ph)}</b><span>Kazanma olasılığı<small>🏠 {html.escape(ha)} · {html.escape(aa)} ✈️</small></span><b>{pct(1 - ph)}</b></div>"
             f"<div class='cbar'><div class='ch' style='width:{ph * 100:.0f}%'></div><div class='ca' style='width:{100 - ph * 100:.0f}%'></div></div>"]
    if r.get("line"):
        proj, ln = r["proj_t"], r["line"]
        top = max(proj, ln) * 1.12
        po = r.get("p_over")
        parts.append(f"<div class='big' style='margin-top:14px'><b>{proj:.0f}</b><span>tahmini toplam · çizgi {ln:g}"
                     + (f" · üst {pct(po)}" if po is not None else "") + "</span></div>"
                     f"<div class='gauge'><div class='f {'' if proj > ln else 'r'}' style='width:{proj / top * 100:.0f}%'></div>"
                     f"<div class='mk' style='left:{ln / top * 100:.0f}%'></div></div>"
                     f"<div class='gl'><span>{'çizginin üstünde' if proj > ln else 'çizginin altında'} ({proj - ln:+.0f})</span><span>sarı = çizgi</span></div>")
    else:
        parts.append(f"<div class='big' style='margin-top:14px'><b>{r['proj_t']:.0f}</b><span>tahmini toplam (çizgi yok)</span></div>")
    pills = [f"<span class='pill'>⏱️ Kalan {rem_s}</span>"]
    if r.get("pace48"):
        pills.append(f"<span class='pill'>48 dk tempo {r['pace48']:.0f}</span>")
    st.markdown("<div class='cp'>" + "".join(parts) + f"<div class='pills' style='margin-top:10px'>{''.join(pills)}</div></div>",
                unsafe_allow_html=True)


@guard
def nba_live_tab():
    c = st.columns(2)
    track = c[0].toggle("Takibi başlat", value=True, key="nt")
    auto = c[1].toggle("🎯 Uyarı gelen maça otomatik geç", value=True, key="auto_n")
    ss.setdefault("pre_g", {})

    @st.fragment(run_every=interval if track else None)
    def panel():
        lst = espn.nba_live()
        if not lst:
            st.info("Şu an canlı NBA maçı yok.")
            return
        ids = [e["id"] for e in lst]
        byid = {e["id"]: e for e in lst}
        cur = ss.get("live_sel_n")
        scanned = espn.pmap(lambda e: (e, espn.nba_summary(e["id"], ttl=max(10, interval - 5))), lst, workers=8)
        states, jump, any_fresh, rows = {}, None, False, []
        for e, S in scanned:
            if not S:
                continue
            s = nba.live_state(S)
            h = ss.hist.setdefault(f"n{e['id']}", [])
            nba.update_history(h, s)
            r = nba.live_analyze(s, h, ss.pre_g.get(e["id"]), None)
            states[e["id"]] = s
            T = s["teams"]
            nm = f"{T['home'].get('abbr')} – {T['away'].get('abbr')}"
            fresh = register_alerts(f"n{e['id']}", r["alerts"], nm)
            if fresh:
                any_fresh = True
                hi = any(f["level"] == "high" for f in fresh)
                if e["id"] != cur and (jump is None or hi):
                    jump = (e["id"], nm, fresh[0]["title"])
            bell, last = _last_alert(f"n{e['id']}")
            rows.append({"Maç": f"{bell}🏠 {nm} ✈️", "Skor": f"{s['score'][0]:.0f}-{s['score'][1]:.0f}",
                         "Dk": f"Ç{s['period']} {s['clock']}", "Son uyarı": last})
        if any_fresh:
            beep_once()
        if auto and jump and datetime.now(TZ).timestamp() - ss.get("jump_ts_n", 0) > 90:  # 90 sn'de bir geçişten fazla değil
            ss["jump_ts_n"] = datetime.now(TZ).timestamp()
            ss.live_sel_n = jump[0]
            st.toast(f"🎯 {jump[1]} açıldı: {jump[2]}", icon="🎯")
        if ss.get("live_sel_n") not in ids:
            ss.live_sel_n = ids[0]
        eid = pick("Canlı maç", ids, lambda i: nba_label(byid[i]), "live_sel_n")
        if eid not in ss.pre_g:
            try:
                ss.pre_g[eid] = c_nba_analysis(byid[eid], market_w, odds_key, 0)["g"]
            except Exception:
                ss.pre_g[eid] = None
        if eid not in states:
            st.warning("Bu maçın verisi alınamadı.")
            return
        s = states[eid]
        r = nba.live_analyze(s, ss.hist[f"n{eid}"], ss.pre_g.get(eid), None)
        T = s["teams"]
        st.markdown(score_html(T["home"].get("name"), T["away"].get("name"), f"{s['score'][0]:.0f}", f"{s['score'][1]:.0f}",
                               f"{s['period']}. çeyrek · {html.escape(str(s['clock']))} · güncellendi {datetime.now(TZ):%H:%M:%S}",
                               T["home"].get("logo"), T["away"].get("logo")), unsafe_allow_html=True)
        live_nba_card(r, T)
        render_feed(f"n{eid}")
        radar_table(rows)
    panel()


# ================================================================ GÜNÜN ÖNERİLERİ
@st.cache_data(ttl=600, show_spinner=False)
def c_day_pool(day, lgs, mw, key, with_nba, with_props, finished=False, refs=()):
    refs = dict(refs)
    now = datetime.now(TZ)
    pool, n, errs, hot = [], 0, 0, []

    def ok(e):
        state = ((e.get("status") or {}).get("type") or {}).get("state")
        return finished or (state == "pre" and espn.local_dt(e["date"]) > now)
    evs = [e for e in espn.soccer_events(list(lgs), day) if ok(e)]

    def one(e):
        try:
            return e, soccer_analysis_raw(e, mw, key, refs.get(str(e["id"])))
        except Exception:
            return e, None
    for e, a in espn.pmap(one, evs, workers=6):
        if not a:
            errs += 1
            continue
        n += 1
        lbl = f"{a['home']['name']} – {a['away']['name']}"
        if a.get("steam"):
            hot.append({"Maç": f"⚽ {a['kickoff']:%H:%M} {lbl}", "Hareket": a["steam"]})
            lbl = "🔥 " + lbl
        m = {"id": e["id"], "lg": e["_lg"], "label": lbl, "time": f"{a['kickoff']:%H:%M}", "ko": e.get("date"),
             "lam": a["lam"], "share": (a.get("h1_share") or (None,))[0], "bt": (a.get("bt") or {}).get("verdict"),
             "k11": bool(a.get("confirmed"))}
        extra_m = (a.get("sim") or {}).get("special") or coupons.special_markets(
            a["lam"], soccer.score_matrix(*a["lam"]), (a.get("h1_share") or (None,))[0])
        n0 = len(pool)
        pool += coupons.candidates(m, a["recs"], extra_m, a["confidence"], "⚽", a.get("tstat_sel"))
        wx = a.get("wx") or {}
        for c_ in pool[n0:]:  # 🧠 öğrenme için: hava durumu
            c_["f"] = {**(c_.get("f") or {}), "wind": wx.get("wind") or 0.0, "rain": wx.get("rain") or 0.0}
        pool += coupons.fprop_candidates(m, a.get("fprop_sel"))
        if a.get("trio"):
            pool.append({**coupons._base(m, "⚽"), "Bahis": "3+ gol · 9+ korner · 3+ kart", "Tür": "trio", "kod": ("TRIO", 2.5, 8.5, 2.5),
                         "p": a["trio"]["all"], "Oran": round(1 / max(a["trio"]["all"], 0.01), 2), "Gerçek": False, "parts": a["trio"]["p"]})
    if with_nba:
        stand = espn.nba_standings()
        for e in espn.nba_events(day):
            if not ok(e):
                continue
            try:
                if with_props:
                    d = c_nba_analysis(e, mw, key, 0)
                    g = d["g"]
                else:
                    S = espn.nba_summary(e["id"], ttl=300)
                    bks = espn.espn_odds_list(S, e)
                    g = nba.analyze_game(e, S, stand, bks, {"home": [], "away": []}, mw)
                    espn.record_odds(e["id"], bks)
                    d = None
                stm = d["steam"] if d else espn.steam(e["id"], bks)
            except Exception:
                errs += 1
                continue
            n += 1
            lbl = f"{g['home']['abbr']} – {g['away']['abbr']}"
            if stm:
                hot.append({"Maç": f"🏀 {g['kickoff']:%H:%M} {lbl}", "Hareket": stm})
                lbl = "🔥 " + lbl
            m = {"id": e["id"], "lg": "nba", "label": lbl, "time": f"{g['kickoff']:%H:%M}", "ko": e.get("date")}
            pool += coupons.candidates(m, g["recs"], None, 0.6, "🏀")
            if d:
                pool += coupons.prop_candidates(m, [r for r in d["props"] if r["Yıldız"] >= 2 and "durumu:" not in (r.get("Not") or "")])
                pool += [{**coupons._base(m, "🏀"), "Bahis": f"{r['Oyuncu']} {r['İstatistik']} Üst {r['Çizgi']:g}", "Tür": "plog",
                          "kod": ("PP", r["pid"], r["İstatistik"], "Üst", r["Çizgi"]), "p": r["Olasılık"], "Oran": r["Oran"],
                          "Gerçek": False, "real": bool(r.get("Gerçek çizgi")), "f": r.get("f"), "Tahmin": r["Tahmin"],
                          "sd": r["sd"], "Oyuncu": r["Oyuncu"], "İst": r["İstatistik"], "Yıldız": r["Yıldız"], "Değer": r["Değer"]}
                         for r in d["props"] if r["Olasılık"] >= 0.5]
                pool += [{**coupons._base(m, "🏀"), "Bahis": f"{x['name']} {x['T']}+ {SNAME_TR2.get(x['k'], x['k'])}", "Tür": "esik",
                          "kod": x["kod"], "p": x["p"], "Oran": round(1 / x["p"], 2), "Gerçek": False, "f": x["f"], "Tahmin": x["mu"],
                          "sd": x["sd"], "name": x["name"], "T": x["T"], "k": x["k"], "team": x["team"], "mu": x["mu"]}
                         for x in d.get("esik") or []]
    return pool, n, errs, hot


# ============================================================ 🧠 hatalardan öğrenme
LEARN_FILE = "ogrenme.json"
_LEARN_ROWS = {}


def learn_data():
    if "learn" not in ss:
        try:
            ss.learn = book().load_file(LEARN_FILE, {}) or {}
        except Exception:
            ss.learn = {}
    d = ss.learn
    d.setdefault("days", {})
    d.setdefault("rev", {})
    d.setdefault("done", [])
    return d


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def c_learn_model(sig):
    return learn.fit(_LEARN_ROWS.get(sig, []))


def learn_model():
    d = learn_data()
    rows = [r for v in d["days"].values() for r in v]
    sig = f"{len(rows)}:{max(d['days']) if d['days'] else ''}"
    _LEARN_ROWS[sig] = rows
    try:
        return c_learn_model(sig)
    except Exception:
        return None


def _ledger_legs(day):
    try:
        bets = book().load() or []
    except Exception:
        return []
    out = []
    for bt in bets:
        for lg_ in bt.get("legs") or []:
            ko = espn.local_dt(lg_.get("ko") or lg_.get("kickoff")) if (lg_.get("ko") or lg_.get("kickoff")) else None
            d_ = ko.date() if ko else (datetime.fromisoformat(bt["t"]).date() if bt.get("t") else None)
            if d_ == day and lg_.get("kod") and lg_.get("mid") and lg_.get("p"):
                out.append({**lg_, "_tutar": bt.get("tutar"), "_tür": bt.get("tür")})
    return out


def learn_sync(max_days=2):
    """Geçmiş günleri (son 10 gün) sonuçlarla işle: veri setine ekle + günlük otopsi. Gist'e kaydedilir."""
    d = learn_data()
    today = datetime.now(TZ).date()
    done_n, changed = 0, False
    for i in range(1, 11):
        day = today - timedelta(days=i)
        iso = day.isoformat()
        if iso in d["done"] or done_n >= max_days:
            continue
        b = snap_load(day)
        if not b:
            if i >= 3:
                d["done"].append(iso)
                changed = True
            continue
        done_n += 1
        rec = all_selections(b)
        plog = b.get("plog") or []
        if len(plog) > 220:  # veri seti dengeli kalsın: olasılık sırasına göre eşit aralıklı örnek
            plog = sorted(plog, key=lambda x: x["p"])[::max(1, len(plog) // 220)]
        mine = _ledger_legs(day)
        R = results.fetch_results(rec + plog + mine)
        rows, seen, pending = [], set(), 0
        for s in rec + plog:
            key = (s.get("mid"), tuple(s.get("kod") or ()))
            if key in seen or s.get("p") is None:
                continue
            seen.add(key)
            o = results.settle(s, R.get(s["mid"]))
            if o is None:
                pending += 1
            elif o in (True, False):
                rows.append(learn.row(s, o, iso))
        d["days"][iso] = rows
        rv = learn.day_review(rec, R, results.settle, results.clv)
        mv = learn.day_review(mine, R, results.settle, results.clv) if mine else None

        def compact(r):
            if not r:
                return None
            return {"n": r["n"], "hit": r["hit"], "exp": r["exp"], "p_bad": r["p_bad"], "kinds": r["kinds"],
                    "lost": [{"b": it["sel"].get("Bahis"), "m": it["sel"].get("Maç"), "p": it["sel"]["p"], "icon": it["icon"], "text": it["text"],
                              "kind": it["kind"], "fam": learn.family(it["sel"])}
                             for it in sorted(r["items"], key=lambda x: -x["sel"]["p"]) if it["o"] is False][:25]}
        d["rev"][iso] = {"rec": compact(rv), "mine": compact(mv)}
        if pending == 0 or i >= 2:
            d["done"].append(iso)
        changed = True
    if changed:
        keep = sorted(d["days"])[-75:]  # son ~75 gün
        d["days"] = {k: d["days"][k] for k in keep}
        d["rev"] = {k: v for k, v in d["rev"].items() if k in keep or k >= keep[0]} if keep else d["rev"]
        d["done"] = sorted(set(d["done"]))[-120:]
        try:
            book().save_file(LEARN_FILE, d)
        except Exception:
            pass
    return changed


def _review_block(title, r):
    if not r:
        return ""
    pb = r["p_bad"]
    verdict = ("normal dalgalanma, modelde sorun göstermiyor" if pb >= 0.2 else
               "kötü gün ama şans sınırları içinde" if pb >= 0.05 else "olağan dışı kötü: tek tek nedenlere bakılmalı")
    kn = {"şans": "🎲 şans/kıl payı", "süre": "⏱️ süre kaybı", "model": "📉 model hatası", "piyasa": "💹 piyasa aleyhe", "olay": "🟥 olay"}
    pills = "".join(f"<span class='pill {'r' if k_ == 'model' else ''}'>{kn.get(k_, k_)}: {v}</span>" for k_, v in
                    sorted(r["kinds"].items(), key=lambda kv: -kv[1]))
    legs = "".join(f"<div class='leg'><div class='m'>{html.escape(x.get('m') or '')} · model %{x['p'] * 100:.0f}</div>"
                   f"<div class='b'>❌ {html.escape(x.get('b') or '')}</div><div class='o'>{x['icon']}</div>"
                   f"<div class='ds'>{html.escape(x['text'])}</div></div>" for x in r["lost"][:12])
    return (f"<div class='cp'><div class='t'><b>{html.escape(title)}</b><i>{r['hit']}/{r['n']} tuttu · beklenen {r['exp']:.1f}</i></div>"
            f"<div class='ds'>Bu kadar ya da daha kötü bir günün şans eseri olma ihtimali %{pb * 100:.0f} → {verdict}.</div>"
            f"<div class='pills'>{pills}</div>{legs}</div>")


@guard
def lessons_box():
    """🧠 Dünün dersleri + öğrenilen düzeltmeler (Öneri sayfasında)."""
    if book().mode != "gist":
        return
    try:
        import time as _t
        if _t.time() - ss.get("lsync_t", 0) > 1800:  # oturum başına 30 dk'da bir
            ss.lsync_t = _t.time()
            with st.spinner("🧠 Dünkü sonuçlar inceleniyor…"):
                learn_sync()
    except Exception as e_:
        st.caption(f"Öğrenme verisi güncellenemedi ({type(e_).__name__}).")
    d = learn_data()
    revs = sorted(k for k, v in d["rev"].items() if v and (v.get("rec") or v.get("mine")))
    lm = learn_model() or {}
    last = revs[-1] if revs else None
    with st.expander(f"🧠 Hatalardan öğrenme{' · ' + datetime.fromisoformat(last).strftime('%d.%m') + ' dersleri' if last else ''}",
                     expanded=bool(last and last == (datetime.now(TZ).date() - timedelta(days=1)).isoformat())):
        if last:
            rv = d["rev"][last]
            st.markdown(_review_block("📋 Önerilerimiz", rv.get("rec")) + _review_block("📒 Senin bahislerin", rv.get("mine")),
                        unsafe_allow_html=True)
        else:
            st.write("Henüz sonuçlanmış kayıtlı gün yok.")
        n_ = lm.get("n", 0)
        if lm.get("use"):
            st.markdown(f"<div class='cp'><div class='t'><b>✅ Öğrenilenler uygulanıyor</b><i>{n_} seçim · "
                        f"{'XGBoost' if lm.get('kind') == 'xgboost' else 'lojistik model'}</i></div>"
                        + "".join(f"<div class='ds' style='margin:4px 0'>• {html.escape(t)}</div>" for t in lm.get("lessons") or [])
                        + f"<div class='ds' style='margin-top:6px'>Son günlerde test: tahmin kaybı {lm['ll_raw']:.4f} → {lm['ll_new']:.4f}. "
                          "Bugünkü önerilerin olasılık ve değeri buna göre düzeltildi.</div></div>", unsafe_allow_html=True)
        else:
            why = lm.get("why") or ("düzeltme, son günlerin testinde ham olasılıktan iyi çıkmadı" if n_ else "veri yok")
            st.markdown(f"<div class='cp'><div class='t'><b>⏳ Öğrenme birikiyor</b><i>{n_} seçim</i></div>"
                        f"<div class='ds'>Henüz uygulanmıyor: {html.escape(why)}.</div>"
                        + "".join(f"<div class='ds' style='margin:4px 0'>• {html.escape(t)}</div>" for t in lm.get("lessons") or [])
                        + "</div>", unsafe_allow_html=True)
        st.caption("Her gün önerilerimiz ve NBA'de %50+ olasılıklı tüm oyuncu tahminleri seçim anındaki bilgileriyle (lig, bahis türü, "
                   "dakika, rakip zaafı, B2B, fark riski, gerçek çizgi, ilk 11 vb.) sonuçla karşılaştırılır. Model hangi tür seçimde "
                   "sistemli olarak yanıldığını öğrenir; tek kötü gün kuralları değiştirmez (güçlü düzenlileştirme, tarih sıralı test). "
                   "Kıl payı ve şans kaynaklı kayıplar ders sayılmaz, süre/model/piyasa kaynaklı olanlar düzeltmeye yansır.")


@st.cache_data(ttl=600, show_spinner=False, max_entries=6)
def c_day_bundle(day, lgs, mw, key, with_nba, with_props, bucket, lmodel=None):
    """Kupon paketi 5 dakikalık dilimlerde önbellekte; her dokunuşta yeniden kurulmaz.
    lmodel: 🧠 hatalardan öğrenen düzeltme modeli (olasılıklar ve değer yeniden hesaplanır)."""
    pool, n, errs, hot = c_day_pool(day, lgs, mw, key, with_nba, with_props, False, tuple(sorted(refov().items())))
    pool = learn.apply(pool, lmodel)
    now_ = datetime.now(TZ)
    started = {c["mid"] for c in pool if c.get("ko") and espn.local_dt(c["ko"]) <= now_}
    pool = [c for c in pool if c["mid"] not in started]
    return (build_bundle(pool) if pool else None), n, errs, hot, len(started)


def build_bundle(pool):
    """Kuponları öncelik sırasıyla kurar; bir maç için seçilen yöne ters seçim sonraki kuponlara giremez.
    Futbol ve NBA kuponları ayrı kurulur (karışık kupon yok)."""
    reg = coupons.Consistency()
    scen_cache = {}
    fpool = [x for x in pool if x.get("Tür") == "fprop"]
    plog = [{k_: x.get(k_) for k_ in ("Bahis", "mid", "Spor", "Saat", "Maç", "kod", "p", "Oran", "Gerçek", "real", "lg", "f", "Tahmin",
                                      "sd", "Oyuncu", "İst", "Yıldız", "Değer")}
            for x in pool if x.get("Tür") == "plog"][:400]
    trio = sorted([x for x in pool if x.get("Tür") == "trio"], key=lambda x: -x["p"])[:8]
    esik, per_e = [], {}
    for x in sorted([x for x in pool if x.get("Tür") == "esik"], key=lambda x: -x["p"]):
        if per_e.get(x["mid"], 0) < 3 and len(esik) < 15:
            per_e[x["mid"]] = per_e.get(x["mid"], 0) + 1
            esik.append(x)
    pool = [x for x in pool if x.get("Tür") not in ("fprop", "plog", "trio", "esik")]
    fprops, per = [], {}
    for x in sorted(fpool, key=lambda x: (-(x.get("Yıldız") or 1), -x["p"])):
        if per.get(x["mid"], 0) >= 2 or len(fprops) >= 10:
            continue
        per[x["mid"]] = per.get(x["mid"], 0) + 1
        fprops.append(x)

    def fit(x):
        if not x.get("lam"):
            return ""
        if x["mid"] not in scen_cache:
            scen_cache[x["mid"]] = coupons.scenario(x["lam"], soccer.market_probs(soccer.score_matrix(*x["lam"])))
        return coupons.scenario_fit(x, scen_cache[x["mid"]])
    israr = coupons.must_play(pool, fit)
    reg.add(israr)
    top = coupons.top_picks(reg.filter(pool))
    reg.add(top)
    foot = [x for x in pool if x["Spor"] == "⚽"]
    nbap = [x for x in pool if x["Spor"] == "🏀"]
    kom = coupons.kombine(foot, reg)
    for _, _, k in kom:
        reg.add(k["secimler"])
    kom_n = coupons.kombine(nbap, reg)
    for _, _, k in kom_n:
        reg.add(k["secimler"])
    stat = coupons.stat_coupons(foot, reg=reg)
    for _, k in stat:
        reg.add(k["secimler"])
    props = coupons.prop_coupons(nbap, reg)
    for _, _, k in props:
        reg.add(k["secimler"])
    system = []
    for m in ("karma", "ozel", "surpriz"):
        sc = coupons.system_coupon(reg.filter(foot), m)
        if sc:
            reg.add(sc["secimler"])
        system.append((m, sc))
    scen = {}
    for mid, sels in reg.chosen.items():
        c0 = sels[0]
        if c0["Spor"] == "⚽" and c0.get("lam"):
            sc_ = coupons.scenario(c0["lam"], soccer.market_probs(soccer.score_matrix(*c0["lam"])))
            scen[mid] = {"Maç": f"{c0['Saat']} {c0['Maç']}", "Senaryo": sc_["text"], "Kuponlardaki seçimler": " · ".join(x["Bahis"] for x in sels)}
        else:
            scen[mid] = {"Maç": f"{c0['Spor']} {c0['Saat']} {c0['Maç']}", "Senaryo": "", "Kuponlardaki seçimler": " · ".join(x["Bahis"] for x in sels)}
    return {"israr": israr, "top": top, "kombine": kom, "kombine_nba": kom_n, "stat": stat, "props": props, "system": system,
            "scen": list(scen.values()), "fprops": fprops, "plog": plog, "trio": trio, "esik": esik}


SYS_TITLE = {"karma": "Yüksek oranlı karma sistem (1.80–4.50 oranlar)",
             "ozel": "Yarı pazarları sistemi: İY/2Y 1.5 üst, İY/2Y KG, KG & 2.5 üst …",
             "surpriz": "Sürpriz sistem: iki yarı da 1.5 üst / iki takım da iki yarıda gol"}


def mx_panel(d, mx):
    """🛡️ Rol bazlı rakip zaafları (test edilmiş model)."""
    g = d["g"]
    P = mx.get("params") or {}
    cols = ("PTS", "REB", "AST", "3PM")
    with st.expander("🛡️ Rakip zaafları (oyuncu rolüne göre · test edilmiş)", expanded=False):
        for side in ("home", "away"):
            tm, other = g[side], g["away" if side == "home" else "home"]
            tab = (mx.get("tables") or {}).get(tm.get("abbr"))
            if not tab:
                continue
            cells = "<div></div>" + "".join(f"<div class='h'>{matchup.SN[k].capitalize()}</div>" for k in cols)
            for r in matchup.ROLES:
                cells += f"<div class='r'>{matchup.RSHORT[r]}</div>"
                for k in cols:
                    al = P.get(k, {}).get("alpha", 0)
                    if not al:
                        cells += "<div class='c x'>—</div>"
                        continue
                    v = tab[r][k] ** al - 1
                    cls = "g" if v >= 0.03 else ("r" if v <= -0.03 else "")
                    cells += f"<div class='c {cls}'>{v * 100:+.0f}%</div>"
            opp_side = "away" if side == "home" else "home"
            prof = d["profiles"].get(opp_side) or []
            hits = []
            for p in nba.rotation(prof):
                if nba.is_out(p):
                    continue
                for k in cols:
                    f, _ = matchup.factor(mx, p, k, tm.get("abbr"))
                    if abs(f - 1) >= 0.04 and (p.get(k) or {}).get("season", 0) >= (0.8 if k == "3PM" else 2):
                        hits.append((abs(f - 1), f, p, k))
            hits.sort(key=lambda x: -x[0])
            seen_ = set()
            hits = [h for h in hits if not (h[2]["id"] in seen_ or seen_.add(h[2]["id"]))]  # oyuncu başına en güçlü etki
            roles = mx.get("roles") or {}
            pills = "".join(f"<span class='pill {'g' if f > 1 else 'r'}'>{html.escape(p['name'])} "
                            f"({matchup.RSHORT.get(roles.get(str(p['id'])) or matchup.role_of(p.get('pos'), p.get('rows')), '')}) "
                            f"{matchup.SN[k]} {(f - 1) * 100:+.0f}%</span>" for _, f, p, k in hits[:6])
            st.markdown(f"<div class='cp'><div class='t'><b>🛡️ {html.escape(tm.get('name') or '')} savunması</b>"
                        f"<i>~{tab.get('n', 0)} maç</i></div>"
                        f"<div class='ds'>Rakip oyunculara yedirdiği, ligdeki aynı rolün ortalamasına göre. Yeşil = zaaf "
                        f"({html.escape(other.get('abbr') or '')} oyuncuları için üst fırsatı).</div>"
                        f"<div class='mx'>{cells}</div>"
                        + (f"<div class='ds' style='margin-top:6px'>Bu maçta en çok etkilenecek {html.escape(other.get('abbr') or '')} oyuncuları:</div>"
                           f"<div class='pills'>{pills}</div>" if pills else "") + "</div>", unsafe_allow_html=True)
        gains = [f"{matchup.SN[k]} %{P[k]['gain']:.1f}" for k in ("PTS", "REB", "AST", "3PM", "PRA") if P.get(k, {}).get("use")]
        st.caption("Roller: oyun kurucu (36 dk'da 6+ asist), şutör/kanat, forvet, uzun (pivot ya da 36 dk'da 10+ ribaund). "
                   "Yakın maçlar daha ağır, az veri ortalamaya çekilir. Etki gücü sezon verisiyle test edilip seçildi"
                   + (f"; tahmin hatasını azalttığı istatistikler: {', '.join(gains)}." if gains else ".")
                   + " '—' = testte fayda görülmedi, kullanılmıyor. Rakipte aynı roldeki düzenli oyuncu eksikse ve rakip art arda "
                   "ikinci maçındaysa (testte işe yaradıysa) o da eklenir.")


def defense_panel(d):
    """🛡️ Rakip zaafları: her takımın savunmasının pozisyonlara göre yedirdikleri ve bundan en çok etkilenen oyuncular."""
    dv = d.get("defense") or {}
    g = d["g"]
    if dv.get("_mx"):
        return mx_panel(d, dv["_mx"])
    if not dv:
        return
    with st.expander("🛡️ Rakip zaafları (pozisyona göre savunma)", expanded=False):
        for side in ("home", "away"):
            tm = g[side]
            tab = dv.get(str(tm.get("id")))
            if not tab:
                continue
            notes = nba.weakness_notes(tab)
            other = g["away" if side == "home" else "home"]
            rows = "".join(
                f"<div class='leg'><div class='m'>{lbl}</div><div class='b'>"
                + " · ".join(f"{nba.SNAME[k]} {(tab[p][k] - 1) * 100:+.0f}%" for k in ("PTS", "REB", "AST")) + "</div></div>"
                for p, lbl in (("G", "Guardlara"), ("F", "Forvetlere"), ("C", "Pivotlara")))
            hits = sorted([r for r in d["props"] if r["side"] != side and "rakip" in (r.get("Not") or "")],
                          key=lambda r: -abs(r["Tahmin"] / max(r["Sezon"], 0.1) - 1))[:4]
            st.markdown(f"<div class='cp'><div class='t'><b>🛡️ {html.escape(tm.get('name') or '')} savunması</b><i>son {tab['n']} maç</i></div>"
                        + (f"<div class='ds'>{html.escape(' · '.join(notes))}</div>" if notes else "<div class='ds'>Belirgin zaaf yok.</div>")
                        + rows
                        + ("<div class='pills'>" + "".join(
                            f"<span class='pill {'g' if r['Tahmin'] > r['Sezon'] else 'r'}'>{html.escape(r['Oyuncu'])} {r['İstatistik']}: "
                            f"{r['Sezon']:.1f} → {r['Tahmin']:.1f}</span>" for r in hits) + "</div>" if hits else "")
                        + "</div>", unsafe_allow_html=True)
        st.caption("Rakip oyuncuların bu takıma karşı dakika başına ürettiği, ligdeki aynı pozisyonun ortalamasıyla karşılaştırılır. "
                   "Az maçlık veri ortalamaya çekilir, etki ±%12 ile sınırlıdır. Ayrıca rakipte eksik ilk 5 oyuncusu (özellikle pivot) "
                   f"ve rakibin art arda ikinci maçı hesaba katılır. Yeşil: {html.escape(g['home'].get('abbr') or '')}/"
                   f"{html.escape(g['away'].get('abbr') or '')} oyuncusunun bu maçtaki tahmini sezon ortalamasının üstünde.")


def lineup_panel(a):
    """Kadro öncesi → sonrası karşılaştırması."""
    pre, fx = a.get("pre"), a.get("lineup_fx") or {}
    if not pre:
        return
    p0, p1 = pre["probs"], a["probs"]
    H, A = a["home"]["name"], a["away"]["name"]

    def row(lbl, x0, x1, fmt=lambda v: f"%{v * 100:.0f}", scale=100):
        d = (x1 - x0) * scale
        cls = "g" if d > 0.5 else ("r" if d < -0.5 else "")
        return (f"<div class='leg'><div class='m'>{html.escape(lbl)}</div><div class='b'>{fmt(x0)} → {fmt(x1)}</div>"
                f"<div class='o' style='background:none;border:none;padding:0'><span class='pill {cls}'>{d:+.0f}{'' if scale == 1 else ' puan'}</span></div></div>")
    rows = [row(f"🏠 {H} kazanır", p0["1"], p1["1"]), row("Beraberlik", p0["X"], p1["X"]), row(f"✈️ {A} kazanır", p0["2"], p1["2"]),
            row("2.5 Üst", p0["Ü2.5"], p1["Ü2.5"]), row("Karşılıklı gol", p0["KG Var"], p1["KG Var"])]
    lam_txt = f"Gol beklentisi {pre['lam'][0]:.2f}–{pre['lam'][1]:.2f} → {a['lam'][0]:.2f}–{a['lam'][1]:.2f}"
    who = []
    for side, nm in (("home", H), ("away", A)):
        f = fx.get(side)
        if not f:
            continue
        if f["missing"]:
            who.append(f"<b>{html.escape(nm)}</b> düzenli 11'inden yok: " + ", ".join(
                html.escape(m["name"]) + (f" ({m['ga']} G+A)" if m["ga"] else "") for m in f["missing"][:5]))
        else:
            who.append(f"<b>{html.escape(nm)}</b> düzenli 11'iyle çıkıyor ✓")
        if f["new"]:
            who.append(f"{html.escape(nm)} sürpriz isimler: " + ", ".join(html.escape(x) for x in f["new"][:4]))
    chg = []
    for r in a["recs"]:
        old = pre["recs"].get(r["Bahis"])
        if not old or "Asya" in r["Bahis"]:
            continue
        e0, e1 = old[0], r["Değer"]
        if e0 < 0.05 <= e1:
            chg.append(f"<span class='pill g'>✅ {html.escape(r['Bahis'])}: değer {e0 * 100:+.0f}% → {e1 * 100:+.0f}%</span>")
        elif e1 < 0.05 <= e0:
            chg.append(f"<span class='pill r'>❌ {html.escape(r['Bahis'])}: değer {e0 * 100:+.0f}% → {e1 * 100:+.0f}%</span>")
    st.markdown("<div class='cp'><div class='t'><b>🔄 Kadro öncesi → sonrası</b><i>yeniden test edildi</i></div>"
                f"<div class='ds'>{lam_txt}</div>" + "".join(rows)
                + ("<div class='pills' style='display:block'>" + "<br>".join(f"<span class='sub'>{w}</span>" for w in who) + "</div>" if who else "")
                + ("<div class='pills'>" + "".join(chg) + "</div>" if chg else
                   "<div class='pills'><span class='pill'>Kadrolar önerileri değiştirmedi</span></div>")
                + "</div>", unsafe_allow_html=True)


def sim_panel(a):
    """🎲 100.000 maç simülasyonunun özeti."""
    sm = a.get("sim")
    if not sm:
        return
    p = sm["p"]
    H, A = a["home"]["name"], a["away"]["name"]
    with st.expander(f"🎲 {sm['n']:,} maç simülasyonu".replace(",", "."), expanded=False):
        st.markdown(f"<div class='simbar'><div style='width:{p['1'] * 100:.1f}%;background:#2ee27a'></div>"
                    f"<div style='width:{p['X'] * 100:.1f}%;background:#ffd60a'></div>"
                    f"<div style='width:{p['2'] * 100:.1f}%;background:#60a5fa'></div></div>"
                    f"<div class='sub'>🏠 {html.escape(H)} %{p['1'] * 100:.0f} · beraberlik %{p['X'] * 100:.0f} · ✈️ {html.escape(A)} %{p['2'] * 100:.0f}</div>",
                    unsafe_allow_html=True)
        d = sm["dist"]
        mx = max(d) or 1
        st.markdown("<div class='sub' style='margin-top:10px'>Toplam gol dağılımı</div><div class='bars'>" + "".join(
            f"<div style='height:{v / mx * 100:.0f}%' title='%{v * 100:.0f}'><small>{i if i < 7 else '7+'}</small></div>" for i, v in enumerate(d))
            + "</div><div style='height:26px'></div>", unsafe_allow_html=True)
        lo, hi = sm["range90"]
        st.markdown(" ".join(f"<span class='chip'>{s} · %{v * 100:.1f}</span>" for s, v in sm["top"]), unsafe_allow_html=True)
        st.caption(f"En olası skorlar yukarıda. Simülasyonların %90'ında toplam gol {lo}–{hi} arası. Ortalama skor "
                   f"{sm['mean'][0]:.2f}–{sm['mean'][1]:.2f}. Her simülasyonda takımların gol beklentisi ±%{sm['sigma'] * 100:.0f} "
                   "oynatılır (kadro, form ve tahmin hatası payı); bu, olasılıkları aşırı kesinlikten korur."
                   + (" Belirsizlik payı bu lig için geçmiş maç testinden seçildi." if a.get("bt") else ""))


def _kt(c):
    """Başlama saatine göre sıralama anahtarı (gece yarısından sonraki NBA maçları doğru sırada)."""
    try:
        return espn.local_dt(c["ko"]).timestamp()
    except Exception:
        return 0.0 if not c.get("Saat") else int(c["Saat"].replace(":", "") or 0)


def by_time(sel):
    return sorted(sel, key=lambda c: (_kt(c), c.get("Maç") or ""))


def leg_cards(sel, result=False, fold=4):
    """Kupon ayakları telefona sığan kartlar halinde (tablo yerine), başlama saatine göre sıralı."""
    out = []
    for c in by_time(sel):
        res_ = f"{c['Sonuç']} " if result and c.get("Sonuç") else ""
        star = " ⭐" if (c.get("Yıldız") or 0) >= 4 else ""
        info = [pct(c["p"]), f"adil {1 / c['p']:.2f}" if c.get("p") else "", c.get("Site") or "", "ilk 11 ✓" if c.get("k11") else ""]
        if c.get("Gerçek") and c.get("Değer") is not None:
            info.insert(1, f"değer {c['Değer'] * 100:+.0f}%")
        out.append(f"<div class='leg'><div class='m'>{c['Spor']} {html.escape(c['Saat'])} · {html.escape(c['Maç'])}</div>"
                   f"<div class='b'>{res_}{html.escape(c['Bahis'])}{star}</div>"
                   f"<div class='d'>{' · '.join(html.escape(x) for x in info if x)}</div>"
                   f"<div class='o'>{c['Oran']:.2f}{'' if c['Gerçek'] else '≈'}</div></div>")
    if fold and len(out) > fold + 1:  # uzun kuponlarda kalan seçimler dokununca açılır
        return "".join(out[:fold]) + f"<details class='more'><summary>+{len(out) - fold} seçim daha</summary>" + "".join(out[fold:]) + "</details>"
    return "".join(out)


def coupon_card(title, legs_html, pills, desc="", badge=""):
    st.markdown(f"<div class='cp'><div class='t'><b>{html.escape(title)}</b><i>{html.escape(badge)}</i></div>"
                + (f"<div class='ds'>{html.escape(desc)}</div>" if desc else "") + legs_html
                + "<div class='pills'>" + "".join(f"<span class='pill {cls}'>{html.escape(t)}</span>" for t, cls in pills) + "</div></div>",
                unsafe_allow_html=True)


def sel_table(sel, result=False):
    rows = []
    for c in sel:
        r = {"Bahis": star_mark(c["Bahis"], c.get("Yıldız")), "Oran": f"{c['Oran']:.2f}" + ("" if c["Gerçek"] else " ≈"), "Olasılık": pct(c["p"]),
             "Maç": f"{c['Spor']} {c['Saat']} {c['Maç']}", "Adil oran": f"{1 / c['p']:.2f}", "Site": c["Site"] or ""}
        if result:
            r = {"Sonuç": c["Sonuç"], **r}
        rows.append(r)
    return green(pd.DataFrame(rows))


def combo_box(name, desc, k, unit, graded=None):
    badge = ""
    if graded is not None:
        rows, status, _ = graded
        badge = {True: "✅ TUTTU", False: "❌ YATTI", None: "⏳ bekliyor", "iade": "↩️ iade"}[status]
    kel = kelly(k["p"], k["oran"]) if k["gercek"] else None
    ev_ = k["ev"] if k["gercek"] else None
    pills = [(f"Oran {k['oran']:.2f}", "g"), (f"Tutma {pct(k['p'])}", ""),
             ((f"Değer {ev_ * 100:+.0f}%", "g" if ev_ > 0 else "r") if ev_ is not None else ("Değer: orana bağlı", "")),
             (f"{unit:.0f} TL → {unit * k['oran']:.0f} TL", "")] + ([(f"Kelly {tl(kel / 2)}", "")] if kel else [])
    coupon_card(name, leg_cards(graded[0] if graded else k["secimler"], graded is not None), pills, desc, badge)
    if graded is None:
        with st.expander("➕ Bu kuponu oynadım"):
            add_combo_ui(f"{name}{len(k['secimler'])}{k['oran']:.2f}", k["secimler"], k["oran"])


def system_box(mode, sc, unit, graded=None):
    with st.container():
        badge = ""
        if graded is not None:
            rows, status, hits, payout, cost = graded
            badge = {True: f" ✅ {hits} tuttu · {payout:.0f} TL döndü (maliyet {cost:.0f} TL)", False: f" ❌ {hits} tuttu · kaybetti",
                     None: " ⏳ bekliyor"}[status]
        if not sc:
            st.markdown(f"**{SYS_TITLE[mode]}**")
            st.write("Bu gün için yeterli uygun seçim yok (en az 5 maç gerekir).")
            return
        r = sc["oneri"]
        desc = (f"Uygun {len(sc['secimler'])} maç bulundu; sistem bu maçlarla kuruldu." if len(sc["secimler"]) < 10 else "")
        coupon_card(SYS_TITLE[mode], leg_cards(graded[0] if graded else sc["secimler"], graded is not None),
                    [(f"Sistem {r['Sistem']}", "g"), (f"{r['Kombinasyon']} kupon · {r['Kombinasyon'] * unit:.0f} TL", ""),
                     (f"Tutma {pct(r['Tutma ihtimali'])}", ""), (f"{r['k']} tutunca ~{r['k tutunca (x birim)'] * unit:.0f} TL", ""),
                     (f"En çok {r['En yüksek kazanç (x birim)'] * unit:.0f} TL", "")], desc, badge.strip())
        if graded is None:
            with st.expander("Tüm sistem seçenekleri"):
                st.dataframe(pd.DataFrame([{"Sistem": o["Sistem"], "Kupon": o["Kombinasyon"], "Maliyet": f"{o['Kombinasyon'] * unit:.0f} TL",
                                            "Tutma ihtimali": pct(o["Tutma ihtimali"]), "k tutunca ~": f"{o['k tutunca (x birim)'] * unit:.0f} TL",
                                            "Beklenen değer": f"{o['Beklenen değer'] * 100:+.0f}%" if sc["gercek"] else "orana bağlı"}
                                           for o in sc["secenekler"]]), hide_index=True, width="stretch")
            if not sc["gercek"]:
                st.caption("≈ oranlar tahminidir (adil oranın %90'ı). Sitede oran \"Adil oran\"dan yüksekse seçim değerlidir.")


@st.cache_data(ttl=600, show_spinner=False)
def c_nba_digest():
    """Günün NBA haber ve sakatlık özeti (tüm takımlar)."""
    rows = []
    try:
        for t in (espn.nba_injuries_all() or {}).get("injuries") or []:
            for i in t.get("injuries") or []:
                stt = (i.get("status") or "").lower()
                if any(w in stt for w in nba.OUT + nba.DOUBT):
                    rows.append({"Takım": t.get("displayName") or "", "Oyuncu": (i.get("athlete") or {}).get("displayName") or "",
                                 "Durum": i.get("status") or "", "Not": (i.get("shortComment") or "")[:140]})
    except Exception:
        pass
    heads = []
    try:
        now = datetime.now(TZ)
        for ar in (espn.nba_news() or {}).get("articles") or []:
            pub = espn.local_dt(ar.get("published") or ar.get("lastModified"))
            if (now - pub).total_seconds() <= 36 * 3600:
                heads.append({"Saat": f"{pub:%d.%m %H:%M}", "Başlık": ar.get("headline") or ""})
    except Exception:
        pass
    return rows, heads[:15]


def nba_news_box():
    rows, heads = c_nba_digest()
    with st.expander(f"📰 NBA son haberler ve sakatlık raporu ({len(rows)} oyuncu oynamayacak/şüpheli)", expanded=False):
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.write("Sakatlık raporu alınamadı.")
        if heads:
            st.markdown("**Son 36 saatin başlıkları**")
            st.dataframe(pd.DataFrame(heads), hide_index=True, width="stretch")
        st.caption("Rapor ve haberler 10 dakikada bir yenilenir. 'Out' oyuncular modelden çıkarılır, kalan oyuncuların payı artırılır; "
                   "şüpheli ya da olumsuz haberi olan oyuncular oyuncu kuponlarına alınmaz. Maç saatine yakın son kararları sitede de kontrol edin.")


def singles_table(sel, R, key):
    sel = by_time(sel)
    last = None
    for x in sel:
        if x.get("Saat") != last:  # saat şeridi
            last = x.get("Saat")
            st.markdown(f"<div class='slot'>🕒 {html.escape(last or '')}</div>", unsafe_allow_html=True)
        res_ = f"{results.ICON[results.settle(x, R.get(x['mid']))]} " if R is not None else ""
        st.markdown(f"<div class='cp' style='padding-bottom:8px'>"
                    + leg_cards([{**x, "Bahis": res_ + x["Bahis"]}])
                    + f"<div class='pills'><span class='pill g'>Değer {x['Değer'] * 100:+.0f}%</span>"
                      f"<span class='pill'>Asgari oran {ledger.min_odds(x['p']):.2f}</span>"
                      f"<span class='pill'>Tutar {tl(kelly(x['p'], x['Oran']))}</span></div></div>", unsafe_allow_html=True)
    if R is None:
        add_bet_ui(key, sel)
    return
    rows = []
    for x in sel:
        r = {"Bahis": star_mark(x["Bahis"], x.get("Yıldız")), "Oran": f"{x['Oran']:.2f}", "Asgari oran": f"{ledger.min_odds(x['p']):.2f}",
             "Olasılık": pct(x["p"]),
             "Değer": f"{x['Değer'] * 100:+.1f}%", "Tutar": tl(kelly(x["p"], x["Oran"])), "Maç": f"{x['Spor']} {x['Saat']} {x['Maç']}",
             "Site": x["Site"]}
        if R is not None:
            r = {"Sonuç": results.ICON[results.settle(x, R.get(x["mid"]))], **r}
        rows.append(r)
    st.dataframe(green(pd.DataFrame(rows)), hide_index=True, width="stretch")
    if R is None:
        add_bet_ui(key, sel)


def show_israr(b, R):
    st.markdown("#### 💎 Israrla önerilenler")
    sel = b.get("israr") or []
    if not sel:
        st.markdown("<div class='card'>Bugün tüm süzgeçleri geçen bahis yok. Israrla önerebileceğim bir şey yoksa "
                    "<b>oynamamak en doğru karardır</b>; aşağıdaki seçimler daha zayıf güvenle verilir.</div>", unsafe_allow_html=True)
        return
    for x in by_time(sel):
        res = f" · {results.ICON[results.settle(x, R.get(x['mid']))]}" if R is not None else ""
        why = [f"değer %{x['Değer'] * 100:+.0f}", f"olasılık %{x['p'] * 100:.0f}", f"analiz güveni %{(x.get('Güven') or 0) * 100:.0f}"]
        if x["Spor"] == "⚽":
            why.append("maç senaryosuyla uyumlu")
        st.markdown(f"<div class='card must'><div class='mh'>💎 {html.escape(x['Bahis'])} @ <b>{x['Oran']:.2f}</b>{res}</div>"
                    f"<div class='ms'>{x['Spor']} {html.escape(x['Saat'])} {html.escape(x['Maç'])} · {html.escape(x['Site'] or '')}</div>"
                    f"<div class='ms'>Neden: {' · '.join(why)} · önerilen tutar {tl(kelly(x['p'], x['Oran']))}</div>"
                    f"<div class='ms'><b>Sitenizde oran en az {ledger.min_odds(x['p']):.2f} değilse oynamayın.</b></div></div>",
                    unsafe_allow_html=True)
    if R is None:
        add_bet_ui("israr", sel, "➕ Israrlı öneriyi deftere ekle")
    st.caption("Süzgeç: gerçek oran, değer %6–25, tutma olasılığı ≥ %45, analiz güveni yüksek (futbol ≥ %70), futbolda gol/taraf "
               "senaryosuyla aynı yönde, her maçtan tek seçim. Yine de hiçbir bahis kesin değildir; tutarı kasanın %1-3'ünde tutun.")


def show_bundle(b, unit, results_map=None):
    """Öneriler: en üstte 💎 ısrarlı seçimler, altında tek tek açılan kategoriler (uzun kaydırma yerine)."""
    R = results_map
    show_israr(b, R)
    if sport.startswith("⚽"):
        cats = {"🎯 Tekli": len([x for x in b["top"] if x["Spor"] == "⚽"]), "🔗 Kombine": len(b["kombine"]),
                "👟 Oyuncu": len(b.get("fprops") or []), "📊 İstatistik": len(b["stat"]), "🎲 3-9-3": len(b.get("trio") or []),
                "🧮 Sistem": len([s for _, s in b["system"] if s])}
    else:
        cats = {"🎯 Tekli": len([x for x in b["top"] if x["Spor"] == "🏀"]), "🔗 Kombine": len(b.get("kombine_nba") or []),
                "📏 Eşik": len(b.get("esik") or []), "👤 Oyuncu": len(b["props"])}
    keys = list(cats)
    view = st.segmented_control("Kategori", keys, default=keys[0], key=f"bcat{sport[:1]}{'r' if R is not None else ''}",
                                format_func=lambda k: f"{k} {cats[k]}" if cats[k] else k, label_visibility="collapsed") or keys[0]
    if sport.startswith("⚽"):
        if view == "🎯 Tekli":
            sel = [x for x in b["top"] if x["Spor"] == "⚽"]
            if sel:
                singles_table(sel, R, "dayf")
                st.caption("Gerçek oranlı, değeri en az %5. Tutar kasanıza göre kesirli Kelly. Sitedeki oran düşükse değer azalır.")
            else:
                st.write("Bugün futbolda değeri %5'i geçen seçim yok.")
        elif view == "🔗 Kombine":
            if not b["kombine"]:
                st.write("Kurallara uyan (gerçek oran, pozitif değer) kombine yok.")
            for name, desc, k in b["kombine"]:
                combo_box(name, desc, k, unit, results.grade_combo(k, R) if R is not None else None)
            if b.get("scen") and R is None:
                with st.expander("🧭 Maç senaryoları (kuponlar birbiriyle çelişmez)", expanded=False):
                    st.markdown("".join(
                        f"<div class='cp' style='padding-bottom:8px'><div class='t'><b>{html.escape(s_['Maç'])}</b></div>"
                        + (f"<div class='ds'>{html.escape(s_['Senaryo'])}</div>" if s_.get("Senaryo") else "")
                        + "<div class='pills'>" + "".join(f"<span class='pill g'>{html.escape(x.strip())}</span>"
                                                           for x in s_["Kuponlardaki seçimler"].split(" · ")) + "</div></div>"
                        for s_ in b["scen"]), unsafe_allow_html=True)
        elif view == "👟 Oyuncu":
            fprops_box(b.get("fprops") or [], R)
        elif view == "📊 İstatistik":
            st.caption("Tahmini oranlı (≈) korner · kart · şut · kurtarış kuponları; yalnız üst, asgari oran 1.40+.")
            if not b["stat"]:
                st.write("Takım istatistiği bulunan yeterli maç yok.")
            for name, k in b["stat"]:
                combo_box(name, "", k, unit, results.grade_combo(k, R) if R is not None else None)
        elif view == "🎲 3-9-3":
            trio_box(b.get("trio") or [], R)
        else:
            st.caption("Sistem k/10: herhangi k seçim tutarsa kazanır; her k'lı kombinasyon ayrı kupondur. Maliyet = kupon sayısı × birim. "
                       "Beklenen değer çoğu zaman eksidir; küçük tutarla.")
            for mode, sc in b["system"]:
                system_box(mode, sc, unit, results.grade_system(sc, R, unit) if (R is not None and sc) else None)
    else:
        if R is None:
            nba_news_box()
        if view == "🎯 Tekli":
            sel = [x for x in b["top"] if x["Spor"] == "🏀"]
            if sel:
                singles_table(sel, R, "dayn")
            else:
                st.write("Bugün NBA'de değeri %5'i geçen seçim yok.")
        elif view == "🔗 Kombine":
            kn = b.get("kombine_nba") or []
            if not kn:
                st.write("Kurallara uyan NBA kombinesi yok.")
            for name, desc, k in kn:
                combo_box("🏀 " + name, desc, k, unit, results.grade_combo(k, R) if R is not None else None)
        elif view == "📏 Eşik":
            sel = by_time(b.get("esik") or [])
            if sel:
                esik_card(sel, "🎯 Günün eşik bahisleri", limit=15, R=R)
            else:
                st.write("Bugün uygun eşik bahsi yok.")
        else:
            if not b["props"]:
                st.write("Oyuncu kuponu yok." if odds_key else
                         "Oyuncu kuponları yalnız sitenin gerçek çizgisiyle kurulur; yan menüye The Odds API anahtarı girilmediği için "
                         "verilmiyor. Eşik bahisleri ve maç sayfasındaki oyuncu tahminleri asgari oranla kullanılabilir.")
            for name, desc, k in b["props"]:
                combo_box(name, desc, k, unit, results.grade_combo(k, R) if R is not None else None)
            st.caption("Haberlerde 'oynamayacak / şüpheli' görünen oyuncular kuponlara alınmaz.")


def fprops_box(sel, R):
    st.markdown("#### 👟 Futbol oyuncu bahisleri (şut · isabetli şut · gol)")
    if not sel:
        st.write("Bugün öne çıkan futbol oyuncu bahsi yok.")
        return
    last = None
    for x in by_time(sel):
        if x.get("Saat") != last:
            last = x.get("Saat")
            st.markdown(f"<div class='slot'>🕒 {html.escape(last or '')}</div>", unsafe_allow_html=True)
        res_ = f"{results.ICON[results.settle(x, R.get(x['mid']))]} " if R is not None else ""
        st.markdown(f"<div class='cp' style='padding-bottom:8px'>" + leg_cards([{**x, "Bahis": res_ + x["Bahis"]}])
                    + f"<div class='pills'><span class='pill g'>Olasılık {pct(x['p'])}</span>"
                      f"<span class='pill'>Asgari oran {ledger.min_odds(x['p']):.2f}</span>"
                      f"<span class='pill'>{'✅ ilk 11 açıklandı' if x.get('k11') else '⏳ ilk 11 bekleniyor'}</span></div></div>",
                    unsafe_allow_html=True)
    st.caption("Bu pazarların oranı veri kaynağında yok: Nesine'deki oran asgari orandan yüksekse oynayın, değilse geçin. "
               "Yalnız 'üst' seçilir; ilk 11 açıklandıktan sonra hesap daha güvenilirdir.")
    if R is None:
        add_bet_ui("dayfp", sel)


def trio_box(sel, R):
    st.markdown("#### 🎲 3 gol · 9 korner · 3 kart (aynı maçta)")
    if not sel:
        st.write("Bugün hesaplanabilen maç yok.")
        return
    legs = []
    for x in sel:
        res_ = f"{results.ICON[results.settle(x, R.get(x['mid']))]} " if R is not None else ""
        pr = x.get("parts") or [0, 0, 0]
        legs.append(f"<div class='leg'><div class='m'>{html.escape(x.get('Saat') or '')} · gol %{pr[0] * 100:.0f} · korner %{pr[1] * 100:.0f} · "
                    f"kart %{pr[2] * 100:.0f}</div><div class='b'>{res_}{html.escape(x.get('Maç') or '')}</div>"
                    f"<div class='o'>{ledger.min_odds(x['p']):.2f}</div><div class='tg'><span class='g'>üçü birden {pct(x['p'])}</span></div></div>")
    st.markdown("<div class='cp'><div class='t'><b>En olası maçlar</b><i>sağdaki = asgari oran</i></div>" + "".join(legs) + "</div>",
                unsafe_allow_html=True)
    st.caption("3+ gol, 9+ korner ve 3+ kartın aynı maçta birlikte gelme olasılığı. Sitedeki hazır kombo/kupon oranı asgari orandan "
               "yüksekse değerlidir. Maç sayfasındaki İstatistik sekmesinde ikili kombolar da var.")


def all_selections(b):
    sel = list(b["top"]) + list(b.get("israr") or []) + list(b.get("fprops") or []) + list(b.get("esik") or []) + list(b.get("trio") or [])
    for _, _, k in b["kombine"] + b["props"] + (b.get("kombine_nba") or []):
        sel += k["secimler"]
    for _, k in b["stat"]:
        sel += k["secimler"]
    for _, sc in b["system"]:
        if sc:
            sel += sc["secimler"]
    return sel


def day_pick_all(key):
    """Tek satır gün seçimi: Dün (geçmiş sonuçlar) · Bugün · Yarın · Öbür gün · 📅"""
    today = datetime.now(TZ).date()
    opts = {"Dün": -1, "Bugün": 0, "Yarın": 1, "Öbür gün": 2}
    labels = list(opts) + ["📅"]
    ch = st.segmented_control("Gün", labels, default="Bugün", key=f"{key}_c", label_visibility="collapsed") or "Bugün"
    if ch == "📅":
        return st.date_input("Tarih", today - timedelta(days=2), min_value=today - timedelta(days=21), max_value=today + timedelta(days=7),
                             format="DD.MM.YYYY", key=key, label_visibility="collapsed")
    return today + timedelta(days=opts[ch])


@guard
def day_tab():
    today = datetime.now(TZ).date()
    with_nba, with_props = ss.get("o_nba", True), ss.get("o_props", True)
    unit = ss.get("o_unit", 10.0)
    day = day_pick_all("od")
    if day >= today:
        if EL:
            el_day(day, unit)
        else:
            day_now(day, with_nba, with_props, unit)
    else:
        day_past(day, with_nba, with_props, unit)
    with st.expander("⚙️ Ayarlar", expanded=False):
        c = st.columns(3)
        c[0].toggle("NBA dahil", value=True, key="o_nba")
        c[1].toggle("NBA oyuncu kuponları", value=True, key="o_props", help="Her maç için oyuncu kayıtları çekilir; ilk seferde yavaşlatır.")
        c[2].number_input("Birim bahis (TL)", min_value=1.0, value=10.0, step=5.0, key="o_unit")
    st.caption("Kaybetmeyi göze alabileceğiniz tutarla oynayın.")


def day_now(day, with_nba, with_props, unit):
    with st.spinner("Günün tüm maçları analiz ediliyor (ilk seferde 30-90 sn)…"):
        lm = learn_model()
        b, n, errs, hot, started = c_day_bundle(day, tuple(leagues), market_w, odds_key, with_nba, with_props,
                                                 int(datetime.now(TZ).timestamp() // 300), lm if (lm or {}).get("use") else None)
    if errs:
        st.caption(f"{errs} maçın verisi alınamadı.")
    if started:
        st.caption(f"{started} maç bu arada başladığı için önerilerden çıkarıldı.")
    if day == datetime.now(TZ).date():
        lessons_box()
    if b is None:
        st.info("Bu gün için başlamamış maç ya da oran bulunamadı.")
        return
    snap_save(day, b)
    day_summary(day, b, n, hot)
    show_bundle(b, unit)
    if hot:
        with st.expander(f"🔥 Oranı hızla düşen maçlar ({len(hot)})", expanded=False):
            st.markdown("".join(f"<div class='leg'><div class='m'>{html.escape(x['Ne zaman'] if 'Ne zaman' in x else x['Süre'])} · "
                                f"−%{x['Düşüş'] * 100:.0f}</div><div class='b'>{html.escape(h['Maç'])} · {html.escape(x['Pazar'])}</div>"
                                f"<div class='o'>{x['Şimdi']:.2f}</div></div>" for h in hot for x in h["Hareket"][:2]), unsafe_allow_html=True)
            st.caption("Oranın hızla düşmesi o tarafa büyük para girdiğini gösterir; sağdaki şimdiki oran.")


def day_past(day, with_nba, with_props, unit):
    with st.expander("📊 Öneri karnesi (tüm günler)", expanded=False):
        karne_view()
    b = snap_load(day)
    if b:
        st.success("O gün önerilen kuponlar (kayıtlı ilk öneri) değerlendiriliyor.")
    else:
        st.info("O günün kayıtlı önerisi yok (ücretsiz sunucu uyuyunca kayıtlar silinir). Kuponlar o günün maç öncesi verisiyle "
                "yeniden hesaplanıyor; gerçek öneriyle küçük farklar olabilir.")
        with st.spinner("O günün maçları yeniden hesaplanıyor…"):
            pool, n, errs, _ = c_day_pool(day, tuple(leagues), market_w, odds_key, with_nba, with_props, True, tuple(sorted(refov().items())))
        if not pool:
            st.write("O gün için maç bulunamadı.")
            return
        b = build_bundle(pool)
    with st.spinner("Sonuçlar çekiliyor…"):
        R = results.fetch_results(all_selections(b))
    roi = results.roi(b, R, unit)
    kpis([("Yatırılan", tl(roi["stake"])), ("Dönen", tl(roi["ret"])), ("Kâr / zarar", f"{roi['ret'] - roi['stake']:+,.0f} TL".replace(",", ".")),
          ("ROI", f"{(roi['ret'] / roi['stake'] - 1) * 100:+.0f}%" if roi["stake"] else "—"),
          ("Ortalama CLV", f"{roi['clv'] * 100:+.1f}%" if roi["clv"] is not None else "—")])
    st.caption("ROI: sonuçlanan kombine, istatistik, oyuncu ve sistem kuponları birim bahisle oynanmış sayılır. CLV (kapanış oranı farkı): "
               "önerdiğimiz oran / maç başlarkenki oran − 1. Uzun vadede pozitif CLV, doğru tarafta olduğunuzun en güvenilir işaretidir.")
    # özet
    sg = [results.settle(x, R.get(x["mid"])) for x in b["top"]]
    kp = [results.grade_combo(k, R)[1] for _, _, k in b["kombine"]]
    kpis([("Tekli: ✅ / ❌", f"{sum(1 for x in sg if x is True)} / {sum(1 for x in sg if x is False)}"),
          ("Profesyonel kombine: ✅ / ❌", f"{sum(1 for x in kp if x is True)} / {sum(1 for x in kp if x is False)}"),
          ("⏳ Bekleyen", f"{sum(1 for x in sg + kp if x is None)}")])
    karne_save(day, results.scorecard(b, R))
    show_bundle(b, unit, R)


def day_summary(day, b, n, hot):
    """Günün tek bakışta özeti."""
    israr = len(b.get("israr") or [])
    tek = len(b.get("top") or [])
    kom = len(b.get("kombine") or []) + len(b.get("kombine_nba") or [])
    best = max(b.get("top") or [], key=lambda x: x["Değer"], default=None)
    pills = [(f"{n} maç analiz edildi", "")] + [(t, c) for t, c, v in ((f"💎 {israr} ısrarlı", "g", israr), (f"⭐ {tek} değer bahsi", "g", tek),
                                                                        (f"🎟️ {kom} kombine", "", kom), (f"🔥 {len(hot or [])} oran düşüşü", "r", len(hot or [])))
                                                if v]
    st.markdown(f"<div class='cp'><div class='t'><b>📅 {trdate(day)}</b><i>günün özeti</i></div>"
                + (f"<div class='ds'>En değerli seçim: {html.escape(best['Maç'])} · <b>{html.escape(best['Bahis'])}</b> @ {best['Oran']:.2f} "
                   f"(değer {best['Değer'] * 100:+.0f}%)</div>" if best else "<div class='ds'>Bugün değer eşiğini geçen seçim yok.</div>")
                + "<div class='pills'>" + "".join(f"<span class='pill {c}'>{html.escape(t)}</span>" for t, c in pills) + "</div></div>",
                unsafe_allow_html=True)


def snap_save(day, b):
    """Günün İLK önerisi hem sunucuya hem (token varsa) GitHub gist'e kaydedilir; sunucu yeniden başlasa da kaybolmaz."""
    k = f"snap{day}"
    if ss.get(k):
        return False
    ss[k] = True
    if results.load_snapshot(day) is not None:
        return False
    name = f"kupon_{day.isoformat()}.json"
    old = book().load_file(name)
    if old:  # sunucu yeniden başlamış: gist'teki ilk öneri korunur
        results.save_snapshot(day, old)
        return False
    results.save_snapshot(day, b)
    book().save_file(name, b)
    return True


def snap_load(day):
    b = results.load_snapshot(day)
    if b is None:
        b = book().load_file(f"kupon_{day.isoformat()}.json")
        if b:
            results.save_snapshot(day, b)
    return b


def karne_save(day, sc):
    if not sc:
        return
    kr = ss.get("karne")
    if kr is None:
        kr = book().load_file("karne.json", {}) or {}
    if kr.get(day.isoformat()) == sc:
        ss.karne = kr
        return
    kr[day.isoformat()] = sc
    ss.karne = kr
    book().save_file("karne.json", kr)


def calib_card(title, bins, note="", min_n=1):
    """Kalibrasyon kartı: model '%62' dediğinde gerçekte yüzde kaçı tuttu (çubukla)."""
    rows = []
    for b in bins:
        if b["n"] < min_n:
            continue
        gap = b["hit"] - b["p"]
        cls = "g" if abs(gap) <= 0.03 else ("r" if gap < 0 else "g")
        rows.append(f"<div class='leg'><div class='m'>Model %{b['p'] * 100:.0f} dedi · {b['n']} seçim</div>"
                    f"<div class='b'>Gerçekte %{b['hit'] * 100:.0f} tuttu</div>"
                    f"<div class='o'>{round(gap * 100):+d}</div>"
                    f"<div class='gauge' style='margin:6px 0 2px'><div class='f {'' if gap >= -0.03 else 'r'}' style='width:{b['hit'] * 100:.0f}%'></div>"
                    f"<div class='mk' style='left:{b['p'] * 100:.0f}%'></div></div></div>")
    if not rows:
        return
    st.markdown(f"<div class='cp'><div class='t'><b>{html.escape(title)}</b><i>sarı = modelin dediği</i></div>{''.join(rows)}"
                + (f"<div class='ds' style='margin-top:6px'>{html.escape(note)}</div>" if note else "") + "</div>", unsafe_allow_html=True)


def karne_view():
    """📊 Önerilerin karnesi: türe göre tutma oranı, modelin beklediği oran ve birim kâr."""
    kr = ss.get("karne")
    if kr is None:
        kr = ss.karne = book().load_file("karne.json", {}) or {}
    with st.expander(f"📊 Öneri karnesi ({len(kr)} gün)", expanded=True):
        if not kr:
            st.caption("Henüz karne yok. Bir günün sonuçlarına baktıkça o günün sonuçları karneye eklenir"
                       + ("" if book().mode == "gist" else "; GITHUB_TOKEN olmadığı için karne sunucu yeniden başlayınca silinir") + ".")
        tot, pbins = {}, {}
        for d_, sc in kr.items():
            for lo, v in (sc.get("_pbins") or {}).items():
                c_ = pbins.setdefault(lo, [0, 0, 0.0])
                for i in range(3):
                    c_[i] += v[i]
            for cat, v in sc.items():
                if cat.startswith("_"):
                    continue
                t = tot.setdefault(cat, [0, 0, 0.0, 0.0, 0, 0])
                for i in range(6):
                    t[i] += v[i]
        cards = []
        for cat in results.CATS:
            if cat not in tot:
                continue
            n, h, ep, pnl, nk, hk = tot[cat]
            act, exp_ = (h / n, ep / n) if n else (0, 0)
            gap = act - exp_
            flag = ("🔴 model aşırı iyimser" if n >= 15 and gap < -0.10 else "🟡 az veri" if n < 15 else
                    "🟢 beklentiyle uyumlu" if abs(gap) <= 0.06 else ("🟢 beklentinin üstünde" if gap > 0 else "🟡 beklentinin altında"))
            pills = [(f"Tutan {h}/{n} (%{act * 100:.0f})", "g" if gap >= -0.05 else "r"), (f"Model beklentisi %{exp_ * 100:.0f}", ""),
                     ] + ([(f"Birim kâr {pnl:+.1f}", "g" if pnl > 0 else "r")] if cat not in ("⚽ Oyuncu", "🏀 Olasılık testi", "⚽ 3-9-3", "🏀 Eşik") else []) + ([(f"Kupon {hk}/{nk}", "")] if nk else [])
            cards.append(f"<div class='cp' style='padding-bottom:8px'><div class='t'><b>{cat}</b><i>{flag}</i></div><div class='pills'>"
                         + "".join(f"<span class='pill {c}'>{html.escape(t)}</span>" for t, c in pills) + "</div></div>")
        st.markdown("".join(cards), unsafe_allow_html=True)
        if pbins:
            calib_card("📏 NBA oyuncu olasılıkları gerçekte", [{"lo": float(lo), "n": v[0], "p": v[2] / v[0], "hit": v[1] / v[0]}
                                                             for lo, v in sorted(pbins.items()) if v[0]],
                       "Her gün tüm oyuncu tahminleri (üst %50+) kaydedilir ve maç sonucuyla karşılaştırılır. 30+ seçimli satırlar anlamlıdır.")
        if tot:
            st.caption("Tutan: sonuçlanan seçimlerin kaçı tuttu. Model beklentisi: o seçimlere verdiğimiz olasılıkların ortalaması; ikisi "
                       "yakınsa olasılıklar dürüst demektir. Birim kâr: her öneriye 1 birim yatırılsaydı. 15 seçimden az veriyle karar vermeyin.")


# ================================================================ MODEL TESTİ
LG_NAME = {"eng.1": "Premier League", "esp.1": "LaLiga", "ita.1": "Serie A", "ger.1": "Bundesliga", "fra.1": "Ligue 1",
           "ned.1": "Eredivisie", "tur.1": "Süper Lig"}
VERDICT = {"güçlü": "🟢 Değer buluyor", "zayıf": "🟡 Sınırda", "değer yok": "🔴 Değer yok"}


XMODE = {"cur": "mevcut model", "xgb": "XGBoost", "ens": "XGBoost+model"}
SN = {"PTS": "Sayı", "REB": "Ribaund", "AST": "Asist", "3PM": "Üçlük", "PRA": "Sayı+Rib+Ast"}


def stat_test_box():
    """⚽ İstatistik modeli: rakibe göre ayarlı tüm sezon modeli ↔ son maç ortalamaları; olasılık kalibrasyonu."""
    st.caption("Her ligin bu sezonu hafta hafta oynatılır: her hafta yalnız o haftadan önceki maçlarla model kurulur ve o haftanın "
               "şut, isabetli şut, korner, kaleci kurtarışı, kart ve faul sayıları tahmin edilir. Eski yöntemle (son maç ortalamaları) "
               "yarışır. Lig taraması ilk seferde lig başına ~1 dk sürebilir.")
    if st.button("İstatistik testini çalıştır", width="stretch", key="sttest"):
        bar = st.progress(0.0, "Lig taraması…")
        lgs = [l_ for l_ in SOCCER if l_ not in espn.CUPS]
        styles.run_eval(lgs, extra.league_scan, progress=lambda f, t: bar.progress(min(1.0, f), t))
        bar.empty()
        st.cache_data.clear()
    ev_ = styles.saved_eval()
    if not ev_ or not ev_.get("stats"):
        st.info("Henüz test yapılmadı.")
        return
    pills = []
    for k in ("total", "on", "corners", "saves", "cards", "fouls"):
        r = ev_["stats"].get(k)
        if not r:
            continue
        cls = "g" if r["gain"] > 0 else "r"
        extra_ = f" · top payı etkisi {r['poss_b'] * 100:+.0f}%/10 puan" if r.get("poss_use") else ""
        pills.append(f"<span class='pill {cls}'>{styles.SNAME[k].capitalize()}: hata {-r['gain']:+.1f}%{extra_}</span>")
    st.markdown(f"<div class='cp'><div class='t'><b>⚽ İstatistik modeli</b><i>{len(ev_.get('leagues') or [])} lig · eski yönteme göre</i></div>"
                f"<div class='pills'>{''.join(pills)}</div></div>", unsafe_allow_html=True)
    ks = [k for k in ("corners", "cards", "on", "saves", "total", "fouls") if k in ev_["stats"]]
    ck = st.segmented_control("İstatistik", ks, default=ks[0], format_func=lambda k: styles.SNAME[k].capitalize(), key="stk",
                              label_visibility="collapsed") or ks[0]
    r = ev_["stats"][ck]
    calib_card(f"📏 {styles.SNAME[ck].capitalize()} 'üst' olasılıkları gerçekte", r.get("bins") or [],
               f"Dağılım genişliği (phi) {r['phi']:.2f} olarak ölçüldü ve olasılık hesabında kullanılıyor. {r['n']} takım-maç.", min_n=30)
    st.caption("Hata eksi = yeni model daha isabetli. Top payı etkisi: topa daha çok sahip olacak takımın şut/korner beklentisine eklenen "
               "pay (yalnız testte işe yaradıysa).")


def nba_test_box():
    """🏀 NBA oyuncu tahmini testi: XGBoost ile mevcut formül yarışır."""
    s = nbaml.saved()
    c = st.columns([1, 1])
    run = c[0].button("NBA testini çalıştır" if not s else "NBA testini yenile", width="stretch", key="nba_ml")
    if s:
        c[1].caption(f"Son test: {datetime.fromtimestamp(s['t'], TZ):%d.%m %H:%M} · {s['players']} oyuncu")
    if run:
        bar = st.progress(0.0, "Oyuncu kayıtları indiriliyor…")
        lg_ = nbaml.collect_league(progress=lambda f, t: bar.progress(min(0.5, f), t))
        s = nbaml.run(progress=lambda f, t: bar.progress(min(0.75, 0.5 + f * 0.25), t), players=lg_["players"])
        try:
            matchup.run(lg_, progress=lambda f, t: bar.progress(min(1.0, 0.75 + f * 0.25), t))
        except Exception as e_:
            st.warning(f"Rakip zaafı testi yapılamadı: {e_}")
        bar.empty()
        st.cache_data.clear()
    if not s:
        st.caption("Ligdeki tüm oyuncuların bu sezonki maçları indirilir (ilk seferde 1-3 dk). Her maç için yalnız o maçtan önceki "
                   "veriyle tahmin yapılır; sezonun son %30'unda XGBoost ile mevcut formül yarışır.")
        mx_test_box()
        return
    if s.get("error"):
        st.warning(s["error"])
        mx_test_box()
        return
    cards = []
    for k, r in (s.get("stats") or {}).items():
        if r.get("error"):
            cards.append(f"<span class='pill'>{SN[k]}: {html.escape(r['error'])}</span>")
            continue
        gain = (1 - r[r["mode"]] / r["cur"]) * 100
        cls = "g" if r["mode"] != "cur" else ""
        cards.append(f"<span class='pill {cls}'>{SN[k]}: {XMODE[r['mode']]}"
                     + (f" (hata −%{gain:.1f})" if r["mode"] != "cur" else f" (XGBoost {r['xgb']:.2f} / formül {r['cur']:.2f})") + "</span>")
    st.markdown("<div class='cp'><div class='t'><b>🤖 İstatistik bazında sonuç</b><i>tahmin hatası (RMSE)</i></div><div class='pills'>"
                + "".join(cards) + "</div></div>", unsafe_allow_html=True)
    st.caption("Yeşil olanlarda oyuncu tahmininin temeli XGBoost'tan gelir (ev/deplasman, dinlenme ve süre eğilimi onun içinde); "
               "tempo, eksik takım arkadaşı, fark açılma riski ve rakip zaafı yine üstüne eklenir. Maç sayfasında notlarda 🤖 görünür.")
    mx_test_box()

def mx_test_box():
    """🛡️ Rakip zaafı testi + 📏 olasılık kalibrasyonu sonuçları."""
    mx = matchup.saved()
    if mx and not mx.get("error"):
        pills = []
        for k in ("PTS", "REB", "AST", "3PM", "PRA"):
            r = (mx.get("params") or {}).get(k)
            if not r:
                continue
            if r["use"]:
                ex = [f"güç {r['alpha']:g}"] + ([f"eksik savunmacı +%{r['beta'] * 100:.0f}"] if r["beta"] else []) + \
                     ([f"rakip B2B +%{r['gamma'] * 100:.1f}"] if r["gamma"] else [])
                pills.append(f"<span class='pill g'>{SN[k]}: hata −%{r['gain']:.1f} ({', '.join(ex)})</span>")
            else:
                pills.append(f"<span class='pill'>{SN[k]}: fayda yok, kullanılmıyor</span>")
        st.markdown("<div class='cp'><div class='t'><b>🛡️ Rakip zaafı testi</b><i>rol bazlı · son %30 maç</i></div><div class='pills'>"
                    + "".join(pills) + "</div></div>", unsafe_allow_html=True)
        st.caption("Her maç için yalnız o maçtan önceki veriyle rakibin o roldeki oyunculara yedirdiği hesaplandı ve tahmin buna göre "
                   "düzeltildi. Etki gücü sezonun ilk %70'inde seçildi, son %30'da zaafsız tahminle karşılaştırıldı. Yeşil olanlar maç "
                   "sayfasındaki oyuncu tahminlerinde kullanılır; diğerlerinde rakip zaafı hesaba katılmaz.")
        cal = mx.get("calib") or {}
        if cal:
            ck = st.segmented_control("Kalibrasyon", [k for k in ("PTS", "REB", "AST", "3PM", "PRA") if k in cal], default="PTS",
                                      format_func=lambda k: SN[k], key="calk", label_visibility="collapsed") or "PTS"
            c_ = cal[ck]
            calib_card(f"📏 {SN[ck]} olasılıkları · geçmiş maç testi", c_["after"],
                       ("Düzeltme uygulandı: " + " · ".join(([f"yayılım ×{c_['c']:.2f}"] if c_["c"] != 1 else [])
                                                             + ([f"tahmin ×{c_['b']:.2f}"] if c_["b"] != 1 else []))
                        + f" (log-kayıp {c_['ll0']:.4f} → {c_['ll1']:.4f})."
                        if c_["use"] else "Model zaten dengeli; düzeltme gerekmedi.")
                       + f" Sezonun son %30'u, {c_['n']} çizgi.", min_n=30)
            if c_["use"]:
                with st.expander("Düzeltme öncesi"):
                    calib_card(f"{SN[ck]} · düzeltme öncesi", c_["before"], min_n=30)


def xgb_pill(r):
    x = r.get("xgb")
    if not x:
        return ""
    gain = x["cur"] - x[x["mode"]]
    txt = (f"🤖 {XMODE[x['mode']]} kullanılıyor (isabet {x['cur']:.3f} → {x[x['mode']]:.3f})" if x["mode"] != "cur"
           else f"🤖 XGBoost fark yaratmadı ({x['xgb']:.3f} vs {x['cur']:.3f})")
    ou = x.get("ou")
    if ou and ou["mode"] != "cur":
        txt += f" · 2.5 Ü/A: {XMODE[ou['mode']]}"
    return f"<span class='pill {'g' if gain > 0 else ''}'>{html.escape(txt)}</span>"



@guard
def test_tab():
    st.markdown("#### 🔬 Model testi (geçmiş maçlar)")
    st.caption("Model son sezonların her haftasında yalnızca o güne kadarki maçlarla yeniden kurulur ve o haftanın maçlarını tahmin eder "
               "(geleceği görmez). Tahminler gerçek sonuçlarla ve Pinnacle'ın kapanış oranlarıyla (piyasanın en isabetli tahmini) "
               "karşılaştırılır. Veri: football-data.co.uk.")
    sv = backtest.saved()
    c = st.columns([1, 1])
    run = c[0].button("Testi çalıştır" if not sv else "Testi yenile", type="primary", width="stretch")
    if sv:
        c[1].caption(f"Son test: {datetime.fromtimestamp(sv['t'], TZ):%d.%m %H:%M}")
    if run:
        bar = st.progress(0.0, "Veri indiriliyor…")
        sv = backtest.run_all(progress=lambda f, lg: bar.progress(f, f"{LG_NAME.get(lg, lg)} test ediliyor…"))
        bar.empty()
        st.cache_data.clear()
    with st.expander("⚽ İstatistik modeli testi (şut · korner · kurtarış · kart · faul)", expanded=False):
        stat_test_box()
    with st.expander("🏀 NBA oyuncu testi (XGBoost · rakip zaafı · olasılık)", expanded=False):
        nba_test_box()
    if not sv:
        st.info("Henüz test yapılmadı. 'Testi çalıştır'a basın (7 lig, ~4 sezon; 1-3 dakika sürebilir).")
        return
    good, html_ = [], []
    for lg, r in sv["leagues"].items():
        nm = LG_NAME.get(lg, lg)
        if r.get("error"):
            html_.append(f"<div class='cp'><div class='t'><b>{nm}</b><i>⚠️ {html.escape(r['error'])}</i></div></div>")
            continue
        if r["verdict"] == "güçlü":
            good.append(nm)
        roi = f"ROI {r['roi'] * 100:+.1f}% ±{(r['roi_se'] or 0) * 100:.0f}" if r["roi"] is not None else "ROI —"
        clv = f"CLV {r['clv'] * 100:+.1f}%" if r["clv"] is not None else "CLV —"
        cls = "g" if (r["clv"] or -1) > 0 else "r"
        html_.append(f"<div class='cp'><div class='t'><b>{nm}</b><i>{VERDICT[r['verdict']]}</i></div>"
                     f"<div class='ds'>{r['n']} maç test edildi · {r['bets']} değer bahsi</div>"
                     f"<div class='pills'><span class='pill {cls}'>{clv}</span><span class='pill {'g' if (r['roi'] or -1) > 0 else 'r'}'>{roi}</span>"
                     f"<span class='pill'>Oranlara güven %{r['best_w'] * 100:.0f}</span><span class='pill'>Belirsizlik ±%{r['sigma'] * 100:.0f}</span>"
                     f"<span class='pill'>İsabet model {r['ll_model']:.3f} · piyasa {r['ll_close']:.3f}</span>"
                     + xgb_pill(r) + "</div></div>")
    st.markdown("".join(html_), unsafe_allow_html=True)
    if sv.get("xgb_error"):
        st.caption(f"🤖 XGBoost adayı çalışmadı: {sv['xgb_error']}")
    elif sv.get("xgb_meta"):
        st.caption(f"🤖 XGBoost {sv['xgb_meta']['n']} maçla, sezon sezon ileriye doğru (geleceği görmeden) eğitildi ve her ligde mevcut "
                   "modelle yarıştırıldı. Yalnız isabeti açıkça artırdığı liglerde kullanılır (log-loss en az 0.002 daha iyi).")
    with st.container(border=True):
        st.markdown("**Nasıl okunur?**")
        st.markdown("- **CLV** en önemli ölçüdür: model değer gördüğünde oran maça kadar düşmüş mü? Pozitifse model piyasanın önünde.\n"
                    "- **ROI ±** : değer bahisleri açılış oranından oynansaydı kâr. ± payı şansın etkisidir; ROI payından küçükse sonuç şans olabilir.\n"
                    "- **Oranlara güven**: o ligde en isabetli tahmini veren model-piyasa karışımı. Yüksekse piyasa modelden iyidir.\n"
                    "- **Model / piyasa isabeti** (log-loss, düşük = iyi): modelin tek başına ve Pinnacle kapanışının isabeti.")
        if good:
            st.success("Model şu liglerde piyasanın önünde görünüyor: " + ", ".join(good) + ". 💎 öneriler bu liglerden gelir.")
        else:
            st.warning("Test, modelin hiçbir ligde piyasayı istikrarlı biçimde yenmediğini gösteriyor. Bu normal: Pinnacle kapanışı çok "
                       "güçlü bir tahmincidir. Uygulama bu durumda ağırlığı piyasaya verir ve yalnızca belirgin fiyat farklarında öneri yapar.")
    ok = {LG_NAME.get(lg, lg): r for lg, r in sv["leagues"].items() if not r.get("error")}
    if ok:
        pick = st.selectbox("Kalibrasyon: lig", list(ok), key="bt_lg")
        r = ok[pick]
        if r.get("cal"):
            st.markdown("**Kalibrasyon — model 'ev sahibi kazanır %X' dediğinde gerçekte ne oldu?**")
            st.dataframe(pd.DataFrame([{"Model dedi": pct(x["Model dedi"]), "Gerçekleşen": pct(x["Gerçekleşen"]), "Maç": x["Maç"],
                                        "Fark": f"{(x['Gerçekleşen'] - x['Model dedi']) * 100:+.0f} puan"} for x in r["cal"]]),
                         hide_index=True, width="stretch")
        if r.get("ou"):
            o = r["ou"]
            st.caption(f"2.5 Alt/Üst: model {o['model']:.3f} · piyasa {o['market']:.3f} · en iyi karışım %{o['best_w'] * 100:.0f} piyasa "
                       f"({o['n']} maç).")
        st.caption(f"Test aralığı {r['from']} – {r['to']}. Varsayılan ayarla (oranlara güven %60) değer bahsi: "
                   f"{r['app_sim']['bets']} bahis, ROI {((r['app_sim']['roi'] or 0) * 100):+.1f}%, "
                   f"CLV {((r['app_sim']['clv'] or 0) * 100):+.1f}%.")


# ================================================================ BAHİS DEFTERİ
@guard
def book_tab():
    L = book()
    bets = ss.bets
    if L.mode == "gist" and not L.error:
        st.caption("📒 Defter GitHub hesabınızda gizli olarak saklanıyor; her cihazdan aynı kayıtlar görünür.")
    else:
        st.warning((L.error + " " if L.error else "") + "Kayıtlar geçici: ücretsiz sunucu uyuyunca silinebilir. Kalıcı olması için "
                   "Secrets'a GITHUB_TOKEN ekleyin (Nasıl çalışır sekmesinde anlatılıyor) ya da düzenli olarak CSV indirin.")
    c = st.columns(2)
    if c[0].button("Sonuçları güncelle", width="stretch") or datetime.now(TZ).timestamp() - ss.get("settled_ts", 0) > 600:
        ss.settled_ts = datetime.now(TZ).timestamp()
        with st.spinner("Maç sonuçları kontrol ediliyor…"):
            if ledger.settle_all(bets):
                save_bets()
    if not bets:
        st.info("Defter boş. Maç önü ya da Günün önerileri sekmelerinde \"➕ Oynadığım bahsi deftere ekle\" ile bahislerinizi kaydedin; "
                "maç bitince sonuç kendiliğinden işlenir.")
    s = ledger.summary(bets)
    kpis([("Toplam bahis", f"{s['n']}"), ("✅ Kazanan / ❌ Kaybeden", f"{s['won']} / {s['lost']}"), ("⏳ Bekleyen", f"{s['open']} · {tl(s['open_stake'])}"),
          ("Yatırılan", tl(s["stake"])), ("Dönen", tl(s["back"])), ("Net kâr / zarar", f"{s['net']:+,.0f} TL".replace(",", ".")),
          ("ROI", f"{s['roi'] * 100:+.1f}%" if s["roi"] is not None else "—"),
          ("Beklenen kâr (model)", f"{s['exp']:+,.0f} TL".replace(",", ".")),
          ("Sizin CLV", f"{s['clv'] * 100:+.1f}%" if s["clv"] is not None else "—"),
          ("Öneri CLV (uygulama)", f"{s['mclv'] * 100:+.1f}%" if s.get("mclv") is not None else "—")])
    drows, notes = ledger.diagnose(bets)
    if notes:
        with st.container(border=True):
            st.markdown("#### 🩺 Teşhis: kâr neden gelmiyor?")
            for ic, t in notes:
                st.markdown(f"{ic} {t}")
            st.caption("CLV: oynadığınız oranın maç başlamadan önceki son orana göre farkı. Pozitifse piyasayı yeniyorsunuz demektir; "
                       "kısa vadeli kâr/zarardan çok daha güvenilir başarı ölçüsüdür. 'Öneri CLV' uygulamanın gösterdiği oranla, "
                       "'Sizin CLV' sizin oynadığınız oranla hesaplanır: ikisi arasındaki fark sitenizin oran farkıdır.")
    st.caption("Beklenen kâr: modelin olasılıklarına göre bu bahislerden ortalama beklenen kazanç. Gerçek kâr bunun etrafında "
               "dalgalanır; ikisi uzun vadede birbirine yaklaşmıyorsa model ya da oran seçimi gözden geçirilmeli.")
    done = sorted([b for b in bets if b.get("durum") is not None], key=lambda b: b["t"])
    if len(done) >= 2:
        cum, rows = 0.0, []
        for b in done:
            cum += ledger.ret(b) - b["tutar"]
            rows.append({"Bahis": len(rows) + 1, "Kümülatif kâr (TL)": round(cum, 2)})
        st.markdown("#### Kâr / zarar seyri")
        st.line_chart(pd.DataFrame(rows).set_index("Bahis"), height=220, color="#2ee27a")
    if bets:
        st.markdown("#### Bahisler")
        flt = st.segmented_control("Göster", ["Tümü", "Bekleyen", "Sonuçlanan"], default="Tümü", label_visibility="collapsed") or "Tümü"
        view = [b for b in reversed(bets) if flt == "Tümü" or (flt == "Bekleyen") == (b.get("durum") is None)]
        rows = []
        for b in view:
            r = ledger.ret(b)
            rows.append({"Sonuç": results.ICON[b.get("durum")] + (" ✍️" if b.get("elle") else ""), "Tarih": b["t"][5:16].replace("T", " "),
                         "Bahis": " | ".join(f"{c['Bahis']}" for c in b["legs"]), "Maç": " | ".join(f"{c['Spor']} {c['Maç']}" for c in b["legs"]),
                         "Oran": f"{b['oran']:.2f}", "Tutar": tl(b["tutar"]),
                         "Net": "—" if r is None else f"{r - b['tutar']:+,.0f} TL".replace(",", "."),
                         "Asgari oran": f"{ledger.min_odds(b['p']):.2f}" if b.get("p") else "—",
                         "Değer": f"{(b['p'] * b['oran'] - 1) * 100:+.0f}%" if b.get("p") else "—",
                         "CLV": f"{b['clv'] * 100:+.1f}%" if b.get("clv") is not None else ""})
        st.dataframe(green(pd.DataFrame(rows)), hide_index=True, width="stretch")
        with st.expander("Bir bahsi düzelt / sil"):
            ids = [b["id"] for b in reversed(bets)]
            lab = {b["id"]: f"{b['t'][5:16].replace('T', ' ')} · {' | '.join(c['Bahis'] for c in b['legs'])} · {b['oran']:.2f}" for b in bets}
            bid = st.selectbox("Bahis", ids, format_func=lab.get)
            b = next(x for x in bets if x["id"] == bid)
            c = st.columns(3)
            res = c[0].selectbox("Sonuç", ["Otomatik", "Kazandı", "Kaybetti", "İade"], key="mr")
            odd = c[1].number_input("Oran", min_value=1.01, value=float(b["oran"]), step=0.05, key=f"mo{bid}")
            stake = c[2].number_input("Tutar", min_value=1.0, value=float(b["tutar"]), step=5.0, key=f"ms{bid}")
            c = st.columns(2)
            if c[0].button("Kaydet", type="primary", width="stretch"):
                b["oran"], b["tutar"] = round(odd, 2), round(stake, 2)
                b.pop("oran_etkin", None)
                if res == "Otomatik":
                    b["elle"], b["durum"] = False, None
                else:
                    b["elle"], b["durum"] = True, {"Kazandı": True, "Kaybetti": False, "İade": "iade"}[res]
                save_bets()
                st.rerun()
            if c[1].button("Sil", width="stretch"):
                ss.bets = [x for x in bets if x["id"] != bid]
                save_bets()
                st.rerun()
    with st.expander("Yedekle / geri yükle (CSV)"):
        st.download_button("CSV indir", ledger.to_csv(bets), file_name=f"bahis_defteri_{datetime.now(TZ):%Y%m%d}.csv", mime="text/csv")
        up = st.file_uploader("CSV yükle (mevcut kayıtlarla birleştirilir)", type=["csv"])
        if up is not None and st.button("Yüklemeyi onayla"):
            have = {b["id"] for b in bets}
            add = [b for b in ledger.from_csv(up.getvalue()) if b.get("id") not in have]
            ss.bets = bets + add
            save_bets()
            st.success(f"{len(add)} bahis eklendi.")


# ================================================================ EUROLEAGUE
@st.cache_data(ttl=600, show_spinner=False)
def c_el_games():
    return elg.games()


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def c_el_pairs(n_played):
    """Oynanmış tüm maçların istatistikleri (n_played değişince yenilenir)."""
    return elg.played_stats(c_el_games())


def _el_events(day):
    now = datetime.now(TZ)
    out = []
    for g in c_el_games():
        if g["date"].date() == day and not g["played"] and g["date"] > now:
            out.append({"id": str(g["gc"]), "date": g["date"].isoformat(), "_g": g})
    return out


def el_card(e):
    g = e["_g"]
    return (f"{_img(g['home']['crest'])}**{g['home']['name']}**  \n{_img(g['away']['crest'])}**{g['away']['name']}** · "
            f":small[{g['round'] or ''}. hafta]")


@st.cache_data(ttl=900, show_spinner=False)
def c_el_analysis(gc, key, nonce=0):
    gs = c_el_games()
    g = next((x for x in gs if x["gc"] == gc), None)
    if not g:
        return None
    books = espn.oddsapi_nba_books(key, g["home"]["name"], g["away"]["name"], g["date"], sport="basketball_euroleague") if key else []
    a = elg.analyze(g, gs, books)
    if not a:
        return None
    pairs = c_el_pairs(sum(1 for x in gs if x["played"]))
    base = elg.baseline(pairs)
    dv = {s_: elg.defense(pairs, g[s_]["code"], base) for s_ in ("home", "away")}
    m = a["model"]
    team_avg = m["mu"]
    a["players"] = {}
    for s_, o_, ex in (("home", "away", a["exp"][0]), ("away", "home", a["exp"][1])):
        a["players"][s_] = elg.projections(elg.player_table(pairs, g[s_]["code"]), ex, team_avg, dv[o_], g["date"])
    a["defense"] = dv
    a["books"] = [b["bm"] for b in books]
    return a


def el_rec_cards(a, only=None):
    rows = []
    for r in a["recs"]:
        if only and not only(r):
            continue
        mo = ledger.min_odds(r["Olasılık"])
        info = [pct(r["Olasılık"]), f"adil {r['Adil oran']:.2f}" if r.get("Adil oran") else ""]
        pills = ""
        if r.get("Oran"):
            pills = (f"<span class='pill {'g' if r['Değer'] > 0 else 'r'}'>Değer {r['Değer'] * 100:+.0f}% @ {r['Oran']:.2f} "
                     f"{html.escape(r['Site'] or '')}</span>")
        rows.append(f"<div class='leg'><div class='m'>{' · '.join(info)}</div><div class='b'>{html.escape(r['Bahis'])}</div>"
                    f"<div class='d'>{pills}</div><div class='o'>{mo:.2f}</div></div>")
    return "".join(rows)


@guard
def el_pre():
    day = day_pick("ed")
    with st.spinner("EuroLeague fikstürü yükleniyor…"):
        evs = _el_events(day)
    if not evs:
        st.info("Bu tarihte başlamamış EuroLeague maçı yok. EuroLeague maçları genelde Salı–Cuma 19:00–22:30 arası oynanır.")
        return
    gc = int(match_list("pre_sel_e", evs, el_card))
    if st.button("Yenile (oran / veri)", width="stretch", key="el_ref"):
        ss["el_n"] = ss.get("el_n", 0) + 1
    with st.spinner("Analiz ediliyor (ilk seferde sezonun tüm maç istatistikleri indirilir, 30-60 sn)…"):
        a = c_el_analysis(gc, odds_key, ss.get("el_n", 0))
    if not a:
        st.warning("Bu maç için yeterli sezon verisi yok (en az 20 oynanmış maç gerekir).")
        return
    g = a["g"]
    H, A = g["home"], g["away"]
    st.markdown(teams_html(H['name'], A['name'], hl=H['crest'], al=A['crest']), unsafe_allow_html=True)
    st.caption(f"{g['date']:%d.%m %H:%M} · EuroLeague {g['round'] or ''}. hafta · Oran: "
               + (", ".join(a["books"]) if a["books"] else "yok (adil oran gösteriliyor)"))
    kpis([(f"1 · {H['short']} kazanır", pct(a["p_home"])), (f"2 · {A['short']} kazanır", pct(1 - a["p_home"])),
          ("Beklenen skor", f"{a['exp'][0]:.0f}–{a['exp'][1]:.0f}"), ("Adil handikap", f"{H['short']} {-a['fair_sp']:+.1f}"),
          ("Adil toplam", f"{a['fair_tot']:.1f}")])
    st.markdown("#### Bahisler")
    st.markdown("<div class='cp'><div class='t'><b>Maç sonucu ve çizgiler</b><i>sağdaki sayı = asgari oran</i></div>"
                + el_rec_cards(a) + "</div>", unsafe_allow_html=True)
    st.caption("Sitenizdeki oran sağdaki asgari orandan yüksekse değer vardır. Handikap ve toplamda sitenizin çizgisine en yakın "
               "satıra bakın; çizgi farklıysa aşağıdaki 🧮 bölümünden kendi çizginizi kontrol edin."
               + ("" if a["real"] else " The Odds API anahtarı girilirse gerçek oranlar ve değer de gösterilir."))
    with st.expander("Neden? — faktörler"):
        for f in a["factors"]:
            st.markdown(f"- **{f['Faktör']}** ({f['Taraf']}): {html.escape(f['Etki'])}")
    for s_, T in (("home", H), ("away", A)):
        pl = a["players"].get(s_) or []
        if not pl:
            continue
        with st.expander(f"👤 {T['name']} oyuncu tahminleri"):
            st.dataframe(pd.DataFrame([{"Oyuncu": p["name"], "Poz": p["pos"], "Dk": f"{p['min']:.0f}",
                                        **{elg.SNAME[k]: f"{p['st'][k]['mu']:.1f}" + (" ▲" if p['st'][k].get('opp', 1) > 1.03 else
                                                                                      " ▼" if p['st'][k].get('opp', 1) < 0.97 else "")
                                           for k in ("PTS", "REB", "AST", "3PM", "PRA")},
                                        "Sezon sayı": f"{p['st']['PTS']['season']:.1f}"} for p in pl[:10]]),
                         hide_index=True, width="stretch")
            st.caption("Tahmin: sezon %55 + son 10 maç %30 + son 5 maç %15, oyun süresi, tempo ve rakip zaafıyla. "
                       "▲/▼ rakibin bu pozisyona ortalamadan fazla/az yedirdiği istatistik.")
    dv = a.get("defense") or {}
    if any(dv.values()):
        with st.expander("🛡️ Rakip zaafları (pozisyona göre savunma)"):
            for s_, T in (("home", H), ("away", A)):
                tab = dv.get(s_)
                if not tab:
                    continue
                rows = "".join(f"<div class='leg'><div class='m'>{lbl}</div><div class='b'>"
                               + " · ".join(f"{nba.SNAME[k]} {(tab[p][k] - 1) * 100:+.0f}%" for k in ("PTS", "REB", "AST")) + "</div></div>"
                               for p, lbl in (("G", "Guardlara"), ("F", "Forvetlere"), ("C", "Pivotlara")))
                st.markdown(f"<div class='cp'><div class='t'><b>🛡️ {html.escape(T['name'])} savunması</b><i>{tab['n']} maç</i></div>{rows}</div>",
                            unsafe_allow_html=True)
    allp = [(s_, p) for s_ in ("home", "away") for p in (a["players"].get(s_) or [])]
    if allp:
        with st.expander("🧮 Oyuncu çizgisi kontrol et (sitenizdeki çizgi)"):
            with st.form(f"elpc{gc}", border=False):
                i = st.selectbox("Oyuncu", range(len(allp)), format_func=lambda j: f"{allp[j][1]['name']} ({(H if allp[j][0] == 'home' else A)['short']})")
                k = st.segmented_control("İstatistik", list(elg.SNAME), format_func=lambda x: elg.SNAME[x], default="PTS")
                c = st.columns(2)
                line = c[0].number_input("Çizgi", min_value=0.5, value=10.5, step=1.0)
                oo = c[1].number_input("Üst oranı", min_value=0.0, value=0.0, step=0.05)
                ou = 0.0
                ok = st.form_submit_button("Hesapla", type="primary", width="stretch")
            if ok:
                p = allp[i][1]
                r = elg.prop_check(p, k or "PTS", line, oo or None, ou or None)
                s = p["st"][k or "PTS"]
                ex = [f"Sezon {s['season']:.1f}"] + ([f"Değer {r['v_over'] * 100:+.0f}%"] if r.get("v_over") is not None else [])
                line_check_card(f"{p['name']} · {elg.SNAME[k or 'PTS']}", r["p_over"], line, s["mu"], s.get("last") or [], ex)


@guard
def el_live():
    @st.fragment(run_every=60)
    def board():
        now = datetime.now(TZ)
        gs = elg.games()  # 10 dk önbellek
        live = [g for g in gs if not g["played"] and g["date"] <= now <= g["date"] + timedelta(hours=2, minutes=30)]
        if not live:
            nxt = next((g for g in gs if g["date"] > now), None)
            st.info("Şu an canlı EuroLeague maçı yok." + (f" Sıradaki: {nxt['home']['name']} – {nxt['away']['name']}, "
                                                          f"{trdate(nxt['date'].date())} {nxt['date']:%H:%M}." if nxt else ""))
            return
        for g in live:
            st.markdown(f"<div class='cp'><div class='t'><b>{html.escape(g['home']['name'])} {g['home']['score'] or 0} – "
                        f"{g['away']['score'] or 0} {html.escape(g['away']['name'])}</b><i>{html.escape(g['status'] or 'canlı')}</i></div></div>",
                        unsafe_allow_html=True)
        st.caption("EuroLeague canlı skorları dakikada bir yenilenir (resmi kaynak ~10 dk gecikmeli olabilir). Canlı uyarılar şimdilik "
                   "yalnız futbol ve NBA için.")
    board()


def el_day(day, unit):
    """EuroLeague günü: her maç için favori, adil oran, asgari oran; gerçek oran varsa değer."""
    evs = _el_events(day)
    if not evs:
        st.info("Bu tarihte başlamamış EuroLeague maçı yok. Maçlar genelde Salı–Cuma oynanır; Yarın/Öbür gün'e bakın.")
        return
    st.markdown(f"<div class='cp'><div class='t'><b>🇪🇺 {trdate(day)}</b><i>{len(evs)} EuroLeague maçı</i></div>"
                "<div class='ds'>Sağdaki sayı asgari orandır: sitenizdeki oran bundan yüksekse değer vardır.</div></div>",
                unsafe_allow_html=True)
    with st.spinner("Maçlar analiz ediliyor…"):
        res = [(e, c_el_analysis(int(e["id"]), odds_key)) for e in evs]
    vals = []
    for e, a in res:
        if not a:
            continue
        g = a["g"]
        fav = "1" if a["p_home"] >= 0.5 else "2"
        tot = [r for r in a["recs"] if r["kod"][0] == "TOT" and abs(r["kod"][2] - a["fair_tot"]) < 1.01]
        st.markdown(f"<div class='cp'><div class='t'><b>{g['date']:%H:%M} · {html.escape(g['home']['short'])} – "
                    f"{html.escape(g['away']['short'])}</b><i>skor ~{a['exp'][0]:.0f}–{a['exp'][1]:.0f}</i></div>"
                    + el_rec_cards(a, lambda r, f=fav: r["kod"] == ("ML", "home" if f == "1" else "away"))
                    + f"<div class='pills'><span class='pill'>Adil handikap {html.escape(g['home']['short'])} {-a['fair_sp']:+.1f}</span>"
                      f"<span class='pill'>Adil toplam {a['fair_tot']:.1f}</span></div></div>", unsafe_allow_html=True)
        vals += [dict(r, Maç=f"{g['home']['short']} – {g['away']['short']}") for r in a["recs"] if r.get("Değer") and r["Değer"] >= 0.05]
    if vals:
        st.markdown("#### ⭐ Gerçek orana göre değerli seçimler")
        for r in sorted(vals, key=lambda r: -r["Değer"])[:6]:
            st.markdown(f"<div class='cp' style='padding-bottom:8px'><div class='leg'><div class='m'>{html.escape(r['Maç'])}</div>"
                        f"<div class='b'>{html.escape(r['Bahis'])}</div><div class='d'>{pct(r['Olasılık'])} · değer {r['Değer'] * 100:+.0f}% · "
                        f"{html.escape(r['Site'] or '')} · tutar {tl(kelly(r['Olasılık'], r['Oran']))}</div><div class='o'>{r['Oran']:.2f}</div></div></div>",
                        unsafe_allow_html=True)
    elif not odds_key:
        st.caption("Gerçek oranlarla değer hesabı için yan menüye The Odds API anahtarı girin; anahtarsız adil ve asgari oranlar gösterilir.")


# ================================================================ sekmeler
if nav == NAV[0]:
    day_tab()
elif nav == NAV[1]:
    if EL:
        el_pre()
    elif sport.startswith("⚽"):
        soccer_pre()
    else:
        nba_pre()
elif nav == NAV[2]:
    if EL:
        el_live()
    elif sport.startswith("⚽"):
        soccer_live_tab()
    else:
        nba_live_tab()
elif nav == NAV[3]:
    book_tab()
elif (st.segmented_control("Diğer", ["🔬 Model testi", "ℹ️ Nasıl çalışır"], default="🔬 Model testi", key="more",
                            label_visibility="collapsed") or "🔬 Model testi").startswith("🔬"):
    test_tab()
else:
    st.markdown("""
**Veri:** ESPN'in herkese açık verisi (ücretsiz, anahtarsız, güncel sezon): fikstür, canlı istatistik, ilk 11, puan durumu,
DraftKings ve bet365 oranları, NBA sakatlık listesi ve oyuncu maç kayıtları. İsteğe bağlı **The Odds API** anahtarı
(ücretsiz, ayda 500 kredi) ile daha çok sitenin oranı ve gerçek NBA oyuncu çizgileri eklenir.

**Futbol maç önü:** Sezon attığı/yediği gol (puan tablosu) → son 5 maç formu → aralarındaki maçlar → motivasyon
(şampiyonluk, Avrupa, düşme hattı, hedefsizlik) → eleme turu → dinlenme süresi → ilk 11 değişikliği → hava durumu.
Sonra oranlardan (marj silinerek) piyasanın gol beklentisi çıkarılır ve "Oranlara güven" ayarıyla harmanlanır.
Her bahis için olasılık × en iyi oran − 1 = **değer**; yıldızlar değere ve güvene göre verilir. Asya gol çizgileri (2.25, 3.0 …)
yarım kazanç / yarım kayıp / iade kurallarıyla hesaplanır ve sonuçlandırılır; kuponlara alınmaz, tekli olarak deftere eklenebilir.
Pinnacle varsa ekrandaki olasılıklar da değer hesabıyla aynıdır (%75 Pinnacle + %25 model); "Oranlara güven" ayarı modelin kendi içindeki harmanı belirler.

**Futbol canlı:** Son ~10 dakikadaki isabetli şut, şut, blok, korner ve ortalardan baskı endeksi. Uyarılar: gol baskısı,
korner beklentisi, kırmızı kart, kazanamayan favori, düşük tempo (alt), golsüz ama pozisyon çok, son dakika, kart riski,
bet365 canlı oranında değer.

**NBA:** Takım sayı ortalamaları + sakatlıklar + arka arkaya maç, piyasa handikabı/toplamıyla harmanlanır.
Oyuncu çizgileri: son 10/5 maç ve sezon ortalaması; maç temposu, eksik takım arkadaşının bıraktığı pay,
fark açılma riski, iç/dış saha farkı.

**⚽ Oyuncu bahisleri:** şut · isabetli şut · gol (yalnız üst). Oyuncunun sezon ve son maç şut sayıları 90 dakikaya çevrilir,
az veride mevki ortalamasına çekilir; beklenen süre (ilk 11 / oyundan çıkma alışkanlığı), takımın bu maçtaki beklenen şut ve gol
sayısı (rakip savunması dahil) katılır. Oran kaynakta yok: sitedeki oran asgari orandan yüksekse değerlidir.

Canlıda (yalnız takım bazlı): tempo (üst/alt), seriler, maçın kopması.

**İşaretler:** ⭐ en değerli bahisler (4-5 yıldız) · 🔥 son saatlerde oranı belirgin düşen maç (büyük para girişi) ·
≈ tahmini oran. **Tutar:** kasanıza göre kesirli Kelly (kenar çubuğu), en fazla kasanın %3'ü.
**CLV:** önerilen oranın kapanış oranına göre farkı; uzun vadede pozitif CLV en güvenilir başarı ölçüsüdür.

**Günün önerileri (profesyonel kurallar):** Ana öneri **tekli bahislerdir**: yalnız gerçek oranlı ve değeri en az %5 olan
seçimler, kasanıza göre Kelly tutarıyla. Kombineler en fazla 2-3 maçtır ve beklenen değeri pozitif olmak zorundadır.
Tahmini oranlı istatistik kuponları, yarı pazarları ve 10 maçlık sistemler ayrı "🎲 Eğlence" bölümündedir; uzun vadede
kaybettirmesi beklenir. "Geçmiş sonuçlar" görünümü önerileri ✅ ❌ olarak değerlendirir, kâr/zarar ve CLV gösterir.

**Model:** Lig maçlarında (Avrupa kupaları hariç) ligin bütün sezon sonuçlarından rakip gücüne göre düzeltilmiş, son maçlara
daha çok ağırlık veren bir güç modeli kurulur (her ligin kendi ev avantajıyla). Üstüne xG, eksik oyuncular, form,
motivasyon, dinlenme, hava ve hakem eklenir. Korner/kart/şut beklentileri ve ilk yarı gol payı da sezon boyu veriden gelir.
The Odds API anahtarı varsa **Pinnacle**'ın marjsız oranları "gerçek olasılık" referansı olarak %75 ağırlıkla kullanılır;
değer bu referansa karşı aranır.

**📒 Defterim (kalıcı kayıt için):** github.com → profil → Settings → Developer settings → Personal access tokens →
Tokens (classic) → Generate new token (classic). Yalnız **gist** kutusunu işaretleyin, süreyi "No expiration" seçin.
Oluşan anahtarı Streamlit'te Secrets'a `GITHUB_TOKEN = "ghp_..."` olarak ekleyin. Defter hesabınızda gizli bir gist olarak tutulur.

**Tutarlılık:** Her maç için gol dağılımı ilk/ikinci yarı ve ev/deplasman olarak modellenir. İki seçimin birlikte tutma
olasılığı, bağımsız olsalardı beklenenden belirgin düşükse seçimler birbirine terstir (ör. "3.5 Alt" ile "iki yarı da 1.5 Üst").
Kuponlar öncelik sırasıyla kurulur (tekli → kombine → istatistik → oyuncu → sistem); bir maç için seçilen yöne ters seçim
sonraki kuponlara alınmaz. Maç önü tablosunda "Senaryo" sütunu her bahsin maçın model senaryosuyla uyumunu gösterir.

**Profesyonel etkenler:** fikstür yoğunluğu (son 10 günde 3+ maç), derbi etkisi (daha az gol, daha çok kart, daha az
öngörülebilirlik), sezon başı belirsizliği ve Avrupa kupalarında piyasaya daha çok güvenme, her ligin gerçek beraberlik
eğilimine göre düşük skor düzeltmesi, maç içinde dakikaya göre değişen gol hızı (son 15 dakika en gollü).

**Canlı xG:** ESPN'in dakika dakika anlatımındaki her şutun yerinden (penaltı, altı pas, ceza sahası ortası, kenarı,
ceza sahası dışı, kafa, hızlı hücum) xG hesaplanır; net pozisyonlar ayrıca sayılır. Anlatım yoksa şut sayılarından kaba
tahmin kullanılır; kaynak ekranda yazar.

**Elo (ClubElo):** Avrupa'daki tüm takımların günlük güç puanı. Farklı liglerden takımları aynı ölçekte kıyasladığı için
özellikle Avrupa kupalarında ağırlığı daha yüksektir (lig maçında %25, kupada %45).

**Asgari oran:** Bir bahsin değerli olması için sitenizde görmeniz gereken en düşük oran (model olasılığına göre en az %2 avantaj).
Uygulamadaki oranlar yabancı sitelerden gelir; sitenizdeki oran asgari oranın altındaysa o bahsin değeri yoktur.

**🎲 100.000 simülasyon:** Her maç, gol beklentisine belirsizlik payı eklenerek 100.000 kez oynatılır (ilk ve ikinci yarı ayrı).
Tüm olasılıklar ve yarı pazarları bu simülasyondan gelir; maç sayfasında dağılım ve en olası skorlar görünür.

**🔬 Test:** Model geçmiş sezonlarda, geleceği görmeden haftalık yeniden kurularak sınanır ve Pinnacle'ın kapanış oranlarıyla
karşılaştırılır. "Test sonuçlarına göre ayarla" açıkken her ligin oranlara güven ağırlığı ve belirsizlik payı testten gelir;
testte değer bulamayan liglerden 💎 öneri çıkmaz.

**Korner uyarıları** yalnız korner üreten bir maç durumu varsa verilir: rakip 10 kişi kaldıysa, maç önü favorisi geride ya
da berabereyse ve oyunu domine ediyorsa, son 20 dakikada geride olan takım yükleniyorsa, berabere skorda tek yönlü baskı
varsa. Uyarı takıma özel 15 dk ve maç sonu korner beklentisini verir.

**Dürüst sınırlar:** Hiçbir model sonucu garanti etmez; değer ancak çok sayıda bahiste ortaya çıkar. Piyasa genelde
çok isabetlidir; model ondan çok ayrışıyorsa çoğu zaman piyasa haklıdır. ESPN futbolda sakatlık listesi vermez.
Kendinize bütçe koyun, kaybı kovalamayın.
""")
