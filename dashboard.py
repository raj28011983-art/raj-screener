"""
Dashboard for the NSE swing screener.

    pip install yfinance pandas numpy openpyxl streamlit
    streamlit run dashboard.py

Opens in your browser. Press "Scan now" to screen the Nifty 500.
Screening aid only, not investment advice.
"""

import glob
import os
import time
from datetime import datetime

import pandas as pd
import streamlit as st

import nse_screener as scr
import theme

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, scr.CONFIG["OUTPUT_DIR"])

APP_NAME = "RAJ Screener"
st.set_page_config(page_title=f"{APP_NAME} | NSE stock screener", page_icon="📈", layout="wide")

# Look: clean fonts, navy/gold brand colours, tidy metrics. Phones: less padding, cards stack.
st.markdown("<style>" + theme.css_vars() + """
html, body, [class*="css"], .stMarkdown, .stButton button, input, label {
  font-family: "Segoe UI", "Inter", "Roboto", "Helvetica Neue", Arial, sans-serif !important;
}
/* keep the page below Streamlit's top bar so the RAJ Screener name is never cut */
.block-container {padding-top: 3.4rem !important; padding-bottom: 3rem !important;}
header[data-testid="stHeader"] {background: rgba(255,255,255,0.0) !important; height: 2.8rem;}
[data-testid="stAppDeployButton"], [data-testid="stStatusWidget"] {display: none !important;}
.raj-header {background: linear-gradient(100deg, #0B1F3A 0%, #17376B 55%, #1F4E9C 100%);
  border-radius: 16px; padding: 20px 26px; margin: 0 0 16px 0; color: #fff; overflow: visible;
  box-shadow: 0 6px 18px rgba(11,31,58,0.18); border-bottom: 4px solid #F5B700;
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;}
.raj-brand {font-size: 36px; font-weight: 800; letter-spacing: 0.5px; line-height: 1.3;
  color: #FFFFFF; white-space: nowrap; -webkit-font-smoothing: antialiased; padding-top: 2px;}
.raj-brand span {color: #F5B700;}
.raj-brand .raj-logo {display: inline-block; background: #F5B700; color: #0B1F3A; border-radius: 10px;
  padding: 0 10px; margin-right: 10px; font-size: 26px; vertical-align: 4px; line-height: 1.5;}
.raj-sub {font-size: 13px; color: #C9D6EA; margin-top: 4px;}
.raj-tag {background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.25);
  border-radius: 20px; padding: 4px 12px; font-size: 12px; color: #E8EEF8;}
div[data-testid="stMetric"] {background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 8px 12px;}
div[data-testid="stMetricValue"] {font-weight: 800; color: var(--ink);}
div[data-testid="stMetricValue"] > div {font-size: 1.65rem !important; overflow: visible !important;
  white-space: normal !important;}
div[data-testid="stMetricLabel"] > div, div[data-testid="stMetricLabel"] p {white-space: normal !important;
  overflow: visible !important; text-overflow: clip !important;}
h2, h3 {color: var(--ink) !important; font-weight: 750 !important;}
.stButton button, .stDownloadButton button, div[data-testid="stPopover"] button {border-radius: 10px;
  min-height: 2.7rem; transition: all .15s ease;}
.stButton button[kind="primary"] {background: var(--btn); border-color: var(--btn); font-weight: 700; color: #fff;}
.stButton button[kind="primary"]:hover {background: var(--btn-hover); border-color: var(--accent); color: #fff;}
.stButton button[kind="secondary"] {border: 1px solid var(--line); color: var(--ink); font-weight: 600;}
.stButton button[kind="secondary"]:hover {border-color: var(--btn); color: var(--ink); background: var(--soft);}
.raj-help {background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 6px 22px;}
.raj-help h3 {margin-top: 14px;}
div[data-testid="stPopover"] button {font-weight: 700;}
div[data-testid="stDataFrame"] {border: 1px solid var(--line); border-radius: 10px;}
div[data-testid="stExpander"] details {border-radius: 10px;}
div[data-testid="stMetricLabel"] p {color: var(--muted) !important; font-weight: 600;}
@media (max-width: 1400px) {
  .raj-brand {font-size: 32px;}
}
@media (max-width: 640px) {
  .raj-brand {font-size: 26px; white-space: normal;}
  .raj-brand .raj-logo {font-size: 20px;}
  .block-container {padding: 3.6rem 0.5rem 2rem 0.5rem !important;}
  h1 {font-size: 1.5rem !important;}
  h3 {font-size: 1.15rem !important;}
  div[style*="font-size:22px"] {font-size: 17px !important;}
  div[style*="display:flex;gap:8px"] {gap: 4px !important;}
  .raj-sub {font-size: 12px;}
  .stButton button, .stDownloadButton button {min-height: 3rem; font-size: 16px;}
  div[data-testid="stMetricValue"] > div {font-size: 1.2rem !important;}
  /* phone: page buttons and number tiles two in a row, download buttons full width, room for the footer */
  .raj-header {padding: 14px 16px; margin-bottom: 8px; border-radius: 12px;}
  .raj-sub {display: none;}
  .st-key-raj_nav [data-testid="stHorizontalBlock"],
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] > [data-testid="stVerticalBlock"] >
    [data-testid="stElementContainer"] > [data-testid="stMetric"]) {gap: 8px !important;}
  .st-key-raj_nav [data-testid="stColumn"],
  [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"] >
    [data-testid="stMetric"]) {min-width: calc(50% - 8px) !important; flex: 1 1 calc(50% - 8px) !important;
    width: auto !important;}
  .st-key-raj_nav button {font-size: 14px !important; padding: 4px 6px;}
  [data-testid="stElementContainer"]:has(> .stDownloadButton), .stDownloadButton, .stDownloadButton button {width: 100% !important;}
  div[data-testid="stMetric"] {padding: 6px 10px;}
  .raj-footer {font-size: 10.5px; line-height: 1.35;}
  .block-container {padding-bottom: 5rem !important;}
}
.raj-footer {position: fixed; left: 0; right: 0; bottom: 0; z-index: 99; text-align: center;
  background: var(--soft); border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; padding: 4px 8px;}
</style>
<div class="raj-footer">RAJ Screener is an educational screening aid, not investment advice.
 Data may be delayed or wrong. Do your own research before trading.</div>""", unsafe_allow_html=True)

# Optional password(s). password.txt (one password per line, e.g. one per client) and/or, on a cloud host,
# Streamlit secrets:  passwords = ["client1pass", "client2pass"]
def _passwords():
    out = set()
    f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "password.txt")
    if os.path.exists(f):
        out |= {ln.strip() for ln in open(f, encoding="utf-8", errors="ignore") if ln.strip()}
    try:
        sec = st.secrets.get("passwords", []) or []
        if isinstance(sec, str):
            sec = sec.split(",")
        out |= {str(x).strip() for x in sec if str(x).strip()}
        if st.secrets.get("password"):
            out.add(str(st.secrets["password"]).strip())
    except Exception:          # no secrets file: fine
        pass
    return out


_pws = _passwords()
if _pws and not st.session_state.get("ok"):
    st.markdown(f'<div class="raj-header"><div><div class="raj-brand"><span class="raj-logo">R</span>RAJ <span>Screener</span></div>'
                '<div class="raj-sub">NSE swing trading screener</div></div></div>', unsafe_allow_html=True)
    entered = st.text_input("Password", type="password")
    if entered and entered.strip() in _pws:
        st.session_state.ok = True
        st.rerun()
    elif entered:
        st.error("Wrong password")
    st.stop()

# ---------------------------------------------------------------------------
# Header + mode buttons: Swing screener or F&O intraday (separate page)
# ---------------------------------------------------------------------------
st.markdown(
    '<div class="raj-header"><div><div class="raj-brand"><span class="raj-logo">R</span>RAJ <span>Screener</span></div>'
    '<div class="raj-sub">NSE screener · Swing: trend + breakout + volume · VWAP &amp; order flow · '
    'Dow Theory · F&amp;O intraday · Fundamental (BSE + NSE)</div></div>'
    f'<div class="raj-tag">{datetime.now():%d %b %Y} · v24.12-FUND3</div></div>', unsafe_allow_html=True)
if "mode" not in st.session_state:
    st.session_state.mode = "swing"
NAV = [("swing", "📈 Swing Screener"), ("fno", "⚡ F&O Intraday"), ("fund", "💎 Fundamental"),
       ("help", "❓ How to use")]
_nav_cols = st.container(key="raj_nav").columns(5)
for col_, (key_, label_) in zip(_nav_cols, NAV):
    if col_.button(label_, width="stretch", type="primary" if st.session_state.mode == key_ else "secondary"):
        st.session_state.mode = key_
        st.rerun()


def data_source_widget(col):
    """📡 which price data is used (Dhan or Yahoo), with a switch. Never shows the token."""
    import dhan_data
    want = st.session_state.get("data_src", "auto")
    scr.DATA_SOURCE = want
    ready, text = dhan_data.status()
    use_dhan = ready and want == "auto"
    label = "📡 Data: Dhan ✅" if use_dhan else "📡 Data: Yahoo"
    with col.popover(label, width="stretch"):
        choice = st.radio("Price data kahan se?", ["Dhan (agar connected) — warna Yahoo", "Hamesha Yahoo"],
                          index=0 if want == "auto" else 1, key="data_src_radio")
        new = "auto" if choice.startswith("Dhan") else "yahoo"
        if new != want:
            st.session_state.data_src = new
            st.rerun()
        (st.success if ready else st.info)(text)
        L = dhan_data.LAST
        if L.get("dhan") or L.get("yahoo"):
            st.caption(f"Last download: {scr.source_label()}")
        if dhan_data._state["disabled_reason"] and st.button("🔄 Dhan dobara try karo (naya token daala hai)"):
            dhan_data.reset()
            scr.clear_cache()
            st.rerun()
        st.caption("Dhan jodne ke liye: app folder mein **dhan_credentials.txt** mein Client ID aur "
                   "Access Token daalo (guide: *DHAN SE DATA KAISE JODEIN.txt*). Online (Streamlit) app mein ye "
                   "**Settings > Secrets** mein jaata hai: `dhan_client_id` aur `dhan_access_token`. Token har 24 ghante mein "
                   "naya banana padta hai. Dhan fail ho to app apne aap Yahoo use karta hai.")


data_source_widget(_nav_cols[4])
if st.session_state.mode == "help":
    st.markdown("""
<div class="raj-help">

### 📈 Swing Screener (2 se 15 din ke trade)
1. **Left side (sidebar)** mein *Trading style* chuno: **Conservative** (kam risk), **Balanced** (normal) ya **Aggressive** (zyada risk).
2. Upar **Timeframe** chuno (swing ke liye **Daily** sabse achha).
3. **🔍 Scan now** dabao. 1-3 minute mein result aata hai.
4. Sabse upar **cards** mein har stock ka 🔵 **Entry**, 🔴 **Stop-loss**, 🟢 **Target**, kitne share (Qty) aur kitne din hold karna hai, likha hota hai.
5. Screener sirf wahi stocks dikhata hai jo **kam se kam 5 criteria** (8 mein se) pass karein, (koi bhi 5). Agar koi criteria compulsory chahiye to sidebar ke **🔒 Compulsory criteria** box mein daal do. Sidebar mein **✅ Minimum criteria to pass** se number badlo (8 = saare). Har card par likha hai kitne criteria mile aur kaun se missing hain.
6. **Hare card / hari line** = saare 8 criteria match (sabse strong).
7. Kisi bhi stock ko check karna ho to **🔎 Search any stock** box mein naam likho.

### 🧪 Backtest & Optimize (strategy pichle data par check karna)
- **🧪 Backtest**: aaj ke rules pichle saalon par chala ke dikhata hai, kitne target aur kitne stop-loss hue.
- **🔬 Optimize**: 200+ settings try karke sabse achhi batata hai. **✅ Apply** se lag jaati hai.
- **🎯 70/30 setup**: 1:2 / 1:3 risk-reward mein sabse zyada target-hit wali settings.
- Daily candle + 5-10 saal history rakho, tabhi result bharosemand hota hai.

### ⚡ F&O Intraday (usi din ka trade)
- Market time (9:30 se 2:30) mein **⚡ Scan F&O now** dabao. BUY (hara) / SELL (laal) card, lot, ATM CE/PE idea, aur **3:15 PM tak exit**.
- **📊 Open Interest (OI)** box kholo: PCR, OI support / resistance, max pain aur long / short buildup. Ye sirf confirmation hai; card par ✅ (saath) ya ⚠️ (khilaf) dikhta hai.

### 💎 Fundamental (BSE + NSE cash, lambe samay ke liye)
- **💎 Fundamental** button > **Fundamental scan** dabao. Achhi company (ROE / ROCE 15%+, kam debt, badhti sales aur profit, asli cash) **aur** sasta daam (fair value se kam) dhoondhta hai.
- **⭐ Best combo** = quality ke saare 6 check pass + margin of safety + sector se sasta. Aise stock kam hi milte hain.
- Fair value ek formula ka andaza hai, target price nahi. Annual report khud dekho.

### 📱 Mobile / WhatsApp
- Rang phone ke **Light / Dark mode** ke hisaab se apne aap badalte hain. Raat ko phone ka Dark mode on karo.
- Folder mein **"Share RAJ Screener on Mobile (WhatsApp link).bat"** chalao, link WhatsApp par bhejo.

### ⚠️ Dhyan rakhein
- Data Yahoo Finance se aata hai (thoda delayed), ya **Dhan** se agar aapne `dhan_credentials.txt` bhari hai (upar **📡 Data** button dekho). Dhan fail ho to Yahoo apne aap. Order flow candle se andaza hai.
- Ye sirf screening tool hai, **investment advice nahi**. Trade se pehle chart aur news khud dekhein.

</div>""", unsafe_allow_html=True)
    st.stop()
if st.session_state.mode == "fno":
    import fno
    import fno_page
    fno_page.render(fno.FNO_CONFIG)
    st.stop()
if st.session_state.mode == "fund":
    import fund_page
    fund_page.render()
    st.stop()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def progress_cb(label="Downloading prices"):
    """A progress bar with time left, for fetch_data(progress=...)."""
    bar = st.progress(0.0, text=f"{label}...")

    def cb(done, total, left):
        txt = f"{label}: {done}/{total}"
        if left is not None and done < total:
            txt += f" · about {left:.0f}s left" if left < 90 else f" · about {left / 60:.0f} min left"
        bar.progress(done / total if total else 1.0, text=txt)
    return cb


def latest_excel(tf):
    files = sorted(glob.glob(os.path.join(OUT_DIR, f"*_screen_{scr.TF_SLUG[tf]}_*.xlsx")), key=os.path.getmtime)
    return files[-1] if files else None


def load_previous(path):
    """Reload the last saved scan so the page isn't empty on open."""
    try:
        xl = pd.ExcelFile(path)
        res = pd.read_excel(xl, "All stocks", header=2)
        bt, tracker = None, None
        if "Signal tracker" in xl.sheet_names:
            tracker = pd.read_excel(xl, "Signal tracker", header=2)
        if "Backtest summary" in xl.sheet_names:
            bt = (pd.read_excel(xl, "Backtest trades", header=2),
                  pd.read_excel(xl, "Backtest summary", header=2))
        return add_levels(res), bt, tracker
    except Exception:
        return None, None, None


def money(x):
    return f"₹{x:,.0f}"


def add_levels(res):
    """Older saved scans have no Entry / reward columns: work them out."""
    if res is None or res.empty:
        return res
    res = res.copy()
    for col in ("Dow Buy", "Dow trend", "Last swing high", "Last swing low", "Hold approx",
                "Entry type", "Order flow"):
        if col not in res.columns:
            res[col] = "-"       # scan saved before this was added: press Scan now
    for col in ("VWAP", "Order flow %", "% from VWAP"):
        if col not in res.columns:
            res[col] = float("nan")
    if "Above VWAP" not in res.columns:
        res["Above VWAP"] = False
    if "Entry" in res.columns:
        return res
    res["Entry"] = res["Close"]
    res["Reward/share"] = (res["Target"] - res["Close"]).round(2)
    rr = (res["Reward/share"] / res["Risk/share"]).round(1)
    res["Reward:Risk"] = "1 : " + rr.astype(str).str.replace(r"\.0$", "", regex=True)
    res["Stop %"] = ((res["Stop-loss"] / res["Close"] - 1) * 100).round(1)
    res["Target %"] = ((res["Target"] / res["Close"] - 1) * 100).round(1)
    return res


LEVEL_CSS = {"Entry": "background-color:#DDEBF7;color:#1F4E9C;font-weight:700",
             "Stop-loss": "background-color:#FCE4E4;color:#C00000;font-weight:700",
             "Target": "background-color:#E2EFDA;color:#2E7D32;font-weight:700"}


def styled(df):
    """Colour Entry blue, Stop-loss red, Target green in a table."""
    st_ = df.style
    if "All criteria" in df.columns:   # all-criteria matches: whole row green
        st_ = st_.apply(theme.cell(lambda r: ["background-color:#C6EFCE" if r["All criteria"] == "YES" else ""] * len(r)),
                        axis=1)
        st_ = st_.map(theme.cell(lambda v: "background-color:#00B050;color:white;font-weight:800" if v == "YES" else ""),
                      subset=["All criteria"])
    if "Order flow" in df.columns:
        st_ = st_.map(theme.cell(lambda v: "color:#2E7D32;font-weight:700" if v == "Buying" else
                                 "color:#C00000;font-weight:700" if v == "Selling" else ""), subset=["Order flow"])
    for col, css in LEVEL_CSS.items():
        if col in df.columns:
            st_ = st_.map(theme.cell(lambda _v, c=css: c), subset=[col])
    if "Dow Buy" in df.columns:
        st_ = st_.map(theme.cell(lambda v: "background-color:#FFD966;font-weight:700" if v == "YES" else ""),
                      subset=["Dow Buy"])
    fm = {c: "₹{:,.2f}" for c in ("Entry", "Stop-loss", "Target", "Close", "Risk/share", "Reward/share",
                                   "VWAP", "Filled at") if c in df.columns}
    if "Order flow %" in df.columns:
        fm["Order flow %"] = "{:+.0f}%"
    return st_.format(fm, na_rep="-")


ENTRY_SUB = {scr.ENTRY_TYPE_TEXT["market"]: "buy now",
             scr.ENTRY_TYPE_TEXT["limit"]: "buy on dip (limit)",
             scr.ENTRY_TYPE_TEXT["stop"]: "buy above (buy-stop)"}


def flow_line(row):
    vw, of = row.get("VWAP"), row.get("Order flow %")
    if not isinstance(vw, (int, float)) or pd.isna(vw):
        return ""
    col = {"Buying": "#2E7D32", "Selling": "#C00000"}.get(row.get("Order flow"), "#555")
    above = "above" if row.get("Above VWAP") else "below"
    oft = f'{of:+.0f}% ({row.get("Order flow")})' if isinstance(of, (int, float)) and pd.notna(of) else "-"
    return (f'<div style="margin-top:6px;font-size:14px;color:#333">📍 VWAP <b>₹{vw:,.2f}</b> (price {above}) · '
            f'Order flow <b style="color:{col}">{oft}</b></div>'
            f'<div style="font-size:12px;color:#666">{row.get("Entry type", "")}</div>')


def criteria_line(row):
    n = row.get("Criteria met")
    if not isinstance(n, (int, float)) or pd.isna(n):
        return ""
    miss = row.get("Missing", "-")
    if miss and miss != "-":
        miss = ", ".join(("🔒" + m) if m in _must else m for m in str(miss).split(", "))
    col = "#2E7D32" if n >= scr.N_CRITERIA else "#1F4E9C"
    return (f'<div style="margin-top:6px;font-size:14px;color:#333">✅ <b style="color:{col}">'
            f'{int(n)}/{scr.N_CRITERIA} criteria met</b>'
            + (f' · <span style="color:#C00000">missing: {miss}</span>' if miss and miss != "-" else "")
            + '</div>')


def trade_card(row):
    """One big card: stock name, then Entry / Stop-loss / Target side by side."""
    def box(label, value, sub, fg, bg):
        # one full-width row per level (label left, big price right): never cut off, even on small laptops
        return (f'<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;'
                f'gap:0 8px;background:{bg};border-radius:8px;padding:5px 10px;margin-bottom:5px">'
                f'<div style="line-height:1.2"><div style="font-size:13px;color:{fg};font-weight:700">{label}</div>'
                f'<div style="font-size:11px;color:{fg}">{sub}</div></div>'
                f'<div style="font-size:21px;color:{fg};font-weight:800;white-space:nowrap">₹{value:,.2f}</div></div>')
    sc = row.get("Score")
    score_txt = f"Score {sc:.0f} · " if isinstance(sc, (int, float)) and pd.notna(sc) else ""
    stop_pct = (row["Stop-loss"] / row["Entry"] - 1) * 100
    tgt_pct = (row["Target"] / row["Entry"] - 1) * 100
    return (
        (f'<div style="border:3px solid #00B050;border-radius:12px;padding:12px;margin-bottom:12px;background:#F0FFF4">'
         '<div style="background:#00B050;color:white;font-weight:800;font-size:15px;border-radius:6px;'
         'padding:4px 10px;margin-bottom:8px;text-align:center">✅ ALL CRITERIA MATCH</div>'
         if row.get("All criteria") == "YES" else
         '<div style="border:1px solid #d0d7de;border-radius:12px;padding:12px;margin-bottom:12px;background:#fff">')
        +
        f'<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 8px;'
        f'margin-bottom:8px">'
        f'<span style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-width:0">'
        f'<span style="font-size:20px;font-weight:800;color:#111;overflow-wrap:anywhere">{row["Symbol"]}</span>'
        + ('<span style="background:#FFD966;border-radius:6px;padding:2px 6px;font-size:12px;'
           'font-weight:700;color:#5c4400;white-space:nowrap">DOW BUY ✓</span>' if row.get("Dow Buy") == "YES" else "")
        + '</span>'
        f'<span style="font-size:12px;color:#555;white-space:nowrap">{score_txt}RSI {row["RSI"]:.0f}</span></div>'
        '<div>'
        + box("ENTRY", row["Entry"], ENTRY_SUB.get(str(row.get("Entry type", "")), "buy near"), "#1F4E9C", "#DDEBF7")
        + box("STOP-LOSS", row["Stop-loss"], f"{stop_pct:.1f}%", "#C00000", "#FCE4E4")
        + box("TARGET", row["Target"], f"+{tgt_pct:.1f}%", "#2E7D32", "#E2EFDA")
        + '</div>'
        + flow_line(row) + criteria_line(row) +
        f'<div style="margin-top:8px;font-size:15px;color:#333">⏳ Hold <b>{row.get("Hold approx", "-")}</b></div>'
        f'<div style="margin-top:4px;font-size:14px;color:#333">Qty <b>{int(row["Qty"])}</b> · '
        f'Risk <b>₹{row["Risk/share"]:,.2f}</b>/share · Reward <b>₹{row["Reward/share"]:,.2f}</b>/share · '
        f'R:R <b>{row["Reward:Risk"]}</b></div></div>')


def show_cards(df, n_cols=3, pick_prefix=None):
    for i in range(0, len(df), n_cols):
        cols = st.columns(n_cols)
        for c, (_, row) in zip(cols, df.iloc[i:i + n_cols].iterrows()):
            c.markdown(theme.paint(trade_card(row)), unsafe_allow_html=True)
            if pick_prefix:     # M picks stocks one by one for the client PDF
                c.checkbox("📄 Select for PDF", key=f"{pick_prefix}{row['Symbol']}")


def _set_picks(keys, value):
    for k in keys:
        st.session_state[k] = value


# ---------------------------------------------------------------------------
# Sidebar: settings
# ---------------------------------------------------------------------------
st.sidebar.markdown("### ⚙️ Settings")
cfg = dict(scr.CONFIG)
PRESETS = {
    "🛡️ Conservative": {"RISK_PCT": 0.5, "ATR_STOP_MULT": 2.5, "TARGET_R": 2.0, "VOL_MULT": 1.8,
                        "REQUIRE_VWAP": True, "REQUIRE_FLOW": True},
    "⚖️ Balanced": {},
    "🚀 Aggressive": {"RISK_PCT": 1.5, "ATR_STOP_MULT": 1.5, "TARGET_R": 3.0, "VOL_MULT": 1.3},
}
style = st.sidebar.segmented_control(
    "Trading style", list(PRESETS), default="⚖️ Balanced",
    help="One click sets risk, stop-loss, target and how strict the filters are. "
         "Conservative = less risk, fewer but stronger signals. Aggressive = more risk, bigger targets.")
cfg.update(PRESETS.get(style or "⚖️ Balanced", {}))
cfg.update(st.session_state.get("applied", {}))      # settings applied from the optimizer

UNIVERSE_CHOICES = {"Nifty 500": "nifty500",
                    "Nifty Cash: all NSE stocks (~2,000, slower)": "allnse",
                    "Nifty 50": "nifty50",
                    "My list (tickers.txt)": "mylist"}
universe = st.sidebar.radio("Which stocks to scan", list(UNIVERSE_CHOICES),
                            help="Lists are downloaded from NSE and saved. 'Nifty Cash' = every normal (EQ) "
                                 "share traded on the NSE cash market; the turnover filter drops illiquid ones. "
                                 "It downloads ~4x more data, so a scan takes several minutes.")
cfg["UNIVERSE"] = UNIVERSE_CHOICES[universe] if UNIVERSE_CHOICES[universe] != "mylist" else "nifty500"

cfg["CAPITAL"] = st.sidebar.number_input("💰 My trading capital (₹)", 10_000, 100_000_000, int(cfg["CAPITAL"]),
                                         step=50_000)
cfg["RISK_PCT"] = st.sidebar.slider("Max loss per trade (% of capital)", 0.25, 3.0, float(cfg["RISK_PCT"]), 0.25,
                                    help="If the stop-loss is hit you lose this much. 1% of ₹10 lakh = ₹10,000.")
cfg["MIN_CRITERIA"] = st.sidebar.slider(
    f"✅ Minimum criteria to pass (of {scr.N_CRITERIA})", 1, scr.N_CRITERIA, int(cfg.get("MIN_CRITERIA", 5)),
    help="Results show ONLY stocks that meet at least this many criteria. The 8 criteria: trend up, RSI in range, "
         "volume, breakout, liquidity (turnover), Dow buy, price above VWAP, buying order flow. "
         f"{scr.N_CRITERIA} = all criteria must match. Lower it if no stock shows up. Works instantly, no new scan needed.")
cfg["MUST_PASS"] = st.sidebar.multiselect(
    "🔒 Compulsory criteria (optional, default none)", scr.CRITERIA_NAMES,
    default=[n for n in cfg.get("MUST_PASS", []) if n in scr.CRITERIA_NAMES],
    help="A stock is shown only if it passes EVERY criteria in this box, and also meets the minimum count above. "
         "Default: empty, so ANY 5 of the 8 criteria is enough. Add a criteria here only if you want it to be "
         "compulsory for every result.")
_must = scr.must_pass(cfg)
if len(_must) > cfg["MIN_CRITERIA"]:
    st.sidebar.caption(f"ℹ️ {len(_must)} important criteria are compulsory, so every result will have at least "
                       f"{len(_must)}/{scr.N_CRITERIA}.")
with st.sidebar.expander("🎯 Stop-loss, target & holding"):
    cfg["ATR_STOP_MULT"] = st.slider("Stop-loss distance (x ATR)", 1.0, 3.0, float(cfg["ATR_STOP_MULT"]), 0.25,
                                     help="ATR = a stock's normal daily move. 2 x ATR gives room for normal noise.")
    cfg["TARGET_R"] = st.slider("Target (x risk) · R:R 1:2 to 1:4", 2.0, 4.0, float(cfg["TARGET_R"]), 0.5,
                                help="2 = target is twice the stop-loss distance (risk:reward 1:2).")
    cfg["BT_MAX_HOLD_DAYS"] = st.slider("Max hold (candles), then exit", 5, 40, int(cfg["BT_MAX_HOLD_DAYS"]), 1)
if st.session_state.get("applied"):
    st.sidebar.success("Optimizer settings applied.")
    if st.sidebar.button("↩ Back to default settings"):
        st.session_state.applied = {}
        st.rerun()

with st.sidebar.expander("🔧 Filters (advanced)"):
    cfg["RSI_MIN"], cfg["RSI_MAX"] = st.slider("RSI range", 30, 90, (cfg["RSI_MIN"], cfg["RSI_MAX"]))
    cfg["VOL_MULT"] = st.slider("Volume vs 20-day avg (x)", 1.0, 4.0, float(cfg["VOL_MULT"]), 0.1)
    cfg["BREAKOUT_DAYS"] = st.slider("Breakout above N-bar high", 5, 60, cfg["BREAKOUT_DAYS"], 5)
    cfg["DOW_PIVOT_BARS"] = st.slider("Dow swing size (candles each side)", 2, 10, cfg["DOW_PIVOT_BARS"])
    cfg["MIN_TURNOVER_CR"] = st.number_input("Min daily turnover (₹ Cr)", 0.0, 500.0, float(cfg["MIN_TURNOVER_CR"]), 1.0)

min_n = int(cfg["MIN_CRITERIA"])
only_all = min_n >= scr.N_CRITERIA
with st.sidebar.expander("📍 VWAP & order flow (advanced)"):
    st.caption("Entry is planned from these. Order flow is an ESTIMATE from candles (where each candle "
               "closes in its range x volume): free data has no real tick-by-tick order flow.")
    cfg["OF_MIN_PCT"] = st.slider("Order flow 'Buying' above (%)", 0, 50, int(cfg["OF_MIN_PCT"]), 5)
    cfg["OF_STRONG_PCT"] = st.slider("Strong buying: buy now above (%)", 10, 80, int(cfg["OF_STRONG_PCT"]), 5)
    cfg["ENTRY_PULLBACK_ATR"] = st.slider("Dip entry: below close (x ATR)", 0.0, 2.0,
                                          float(cfg["ENTRY_PULLBACK_ATR"]), 0.25)
    cfg["REQUIRE_VWAP"] = st.checkbox("Signal must be above VWAP", value=cfg["REQUIRE_VWAP"])
    cfg["REQUIRE_FLOW"] = st.checkbox("Signal must have buying order flow", value=cfg["REQUIRE_FLOW"])
    cfg["ENTRY_MODE"] = "vwap" if st.radio(
        "Entry", ["VWAP / order-flow plan", "Signal close"], horizontal=True,
        index=0 if cfg.get("ENTRY_MODE", "vwap") == "vwap" else 1) == "VWAP / order-flow plan" else "close"
cfg["REQUIRE_DOW_BUY"] = st.sidebar.checkbox(
    "Only Dow buy signals", value=cfg["REQUIRE_DOW_BUY"],
    help="Dow Theory buy: price made a higher low and then closed above its last swing high. "
         "Tick this to keep only stocks that also have a Dow buy. Press Scan now after changing.")
_must = scr.must_pass(cfg)      # again, now that the Require ticks are read
BT_PERIODS = {"1 year": "1y", "2 years": "2y", "5 years": "5y", "10 years": "10y", "All available": "max"}
with st.sidebar.expander("🧪 Backtest settings"):
    bt_period = st.selectbox("Backtest history (daily / weekly)", list(BT_PERIODS), index=2,
                             help="How far back Backtest / Optimize test. Intraday is limited by Yahoo "
                                  "(15/30 min ~60 days, 1 hour ~2 years); monthly uses all data.")
    if st.button("🗑️ Clear saved prices", help="Prices are saved for 30 minutes so Backtest / Optimize / Search "
                                               "don't download again. Clear to force fresh data."):
        scr.clear_cache()
        st.toast("Saved prices cleared")
with st.sidebar.expander("📱 Mobile par chalao"):
    _ml = os.path.join(HERE, "mobile_link.txt")
    if os.path.exists(_ml):
        _parts = (open(_ml, encoding="utf-8").read().splitlines() + ["", ""])[:2]
        st.markdown("Phone ke camera se scan karo, ya link WhatsApp par bhejo:")
        try:
            import segno
            st.markdown(segno.make(_parts[0], error="m").svg_inline(scale=5, border=2, dark="#0B1F3A"),
                        unsafe_allow_html=True)
        except ImportError:
            pass
        st.code(_parts[0], language=None)
        if _parts[1]:
            st.caption(f"Password: {_parts[1]}")
        st.caption("Computer ON aur black windows khuli rakho. Koi app install nahi karni, link Chrome mein khulta hai.")
    else:
        st.caption("Computer par RAJ-Screener folder mein **Share RAJ Screener on Mobile (WhatsApp link).bat** "
                   "chalao. Link aur QR code yahan aa jayega. Phone par zip mat kholo, sirf link kholo.")
st.sidebar.caption(scr.DISCLAIMER)

# ---------------------------------------------------------------------------
# Header + Scan button
# ---------------------------------------------------------------------------
left, mid, right = st.columns([2.2, 2.2, 1])
left.caption("Daily and above: run after 3:30 PM IST. Intraday: run during market hours. "
             "Screening aid only, not investment advice.")
tf_name = mid.radio("Timeframe", [scr.TF_NAMES[t] for t in scr.TIMEFRAMES], index=3, horizontal=True,
                    help="Candle size used for every indicator (e.g. 50-DMA = 50 candles). The last candle "
                         "may still be forming. Yahoo keeps only ~60 days of 15/30 min data and ~2 years "
                         "of 1 hour data. Monthly uses shorter moving averages (see script).")
tf = scr.parse_tf(tf_name)
right.write("")
scan = right.button("🔍 Scan now", type="primary", width="stretch")
with right.popover("🧪 Backtest & Optimize", width="stretch"):
    st.caption("Test the strategy on past data (uses the timeframe on the left; Daily is best).")
    run_bt = st.button("🧪 Backtest", width="stretch",
                       help="Test today's exact rules (filters, entry, stop-loss, target) on past data.")
    run_opt = st.button("🔬 Optimize (find best settings)", width="stretch",
                        help="Try 200+ combinations of stop-loss, target, max hold, RSI band, entry type and "
                             "VWAP/order-flow rules on past data, and rank them.")
    run_7030 = st.button("🎯 70/30 setup (1:2 / 1:3)", width="stretch",
                         help="Settings with the highest target-hit rate while keeping risk:reward 1:2 or 1:3.")
mid.caption("Backtest and Optimize use the timeframe above. **Daily** is best for swing "
            "(15/30 min only has ~60 days of data, so very few trades).")
cfg = scr.config_for(cfg, tf)
cfg["BACKTEST_HISTORY"] = dict(cfg["BACKTEST_HISTORY"])
if tf in ("D", "W"):
    cfg["BACKTEST_HISTORY"][tf] = BT_PERIODS[bt_period]
if tf in scr.CONFIG.get("TIMEFRAME_OVERRIDES", {}):
    # keep the user's breakout slider unless it's still the daily default
    if cfg["BREAKOUT_DAYS"] == scr.CONFIG["BREAKOUT_DAYS"]:
        cfg["BREAKOUT_DAYS"] = scr.CONFIG["TIMEFRAME_OVERRIDES"][tf].get("BREAKOUT_DAYS", cfg["BREAKOUT_DAYS"])

if "scans" not in st.session_state:
    st.session_state.scans = {}
if tf not in st.session_state.scans:
    path = latest_excel(tf)
    r, b, trk = load_previous(path) if path else (None, None, None)
    when = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d %b %Y, %I:%M %p") if path else None
    st.session_state.scans[tf] = {"results": r, "bt": b, "path": path, "when": when, "tracker": trk}

if scan or run_bt:
    t0 = time.time()
    do_bt = bool(run_bt)
    with st.status("Backtesting (scan + past trades)..." if do_bt else "Scanning...", expanded=True) as status:
        try:
            tfile = os.path.join(HERE, cfg["TICKERS_FILE"]) if universe.startswith("My list") else None
            res, bt, path, trk = scr.run_scan(cfg, tfile, do_bt, log=st.write, timeframe=tf, progress=progress_cb())
            st.session_state.scans[tf] = {"results": res, "bt": bt, "path": path, "tracker": trk,
                                          "when": datetime.now().strftime("%d %b %Y, %I:%M %p"),
                                          "source": scr.source_label()}
            status.update(label=f"{'Backtest' if do_bt else 'Scan'} finished in {time.time() - t0:.0f}s",
                          state="complete", expanded=False)
            if do_bt:
                st.success("Backtest done. Results are shown just below.")
        except Exception as e:
            status.update(label="Scan failed", state="error", expanded=True)
            st.error(f"{e}")

# ---------------------------------------------------------------------------
# Optimizer: find better settings, judged on data they were not chosen on
# ---------------------------------------------------------------------------
if run_opt or run_7030:
    omode = "7030" if run_7030 else "best"
    with st.status("Optimizing: downloading data and testing settings...", expanded=True) as status:
        try:
            tfile = os.path.join(HERE, cfg["TICKERS_FILE"]) if universe.startswith("My list") else None
            c_, data_, bench_ = scr.load_data(cfg, tfile, log=st.write, timeframe=tf, progress=progress_cb())
            bar = st.progress(0.0, "Testing settings...")
            t_opt = time.time()

            def _opt_prog(f):
                el = time.time() - t_opt
                left = el / f * (1 - f) if f > 0 else 0
                bar.progress(min(f, 1.0), text=f"Testing settings: {f * 100:.0f}% · about {left:.0f}s left")
            ores, obest, osplit = scr.optimize(data_, c_, bench_, progress=_opt_prog, mode=omode)
            st.session_state.opt = {"res": ores, "best": obest, "split": osplit, "tf": tf, "mode": omode}
            status.update(label="Optimization finished", state="complete", expanded=False)
        except Exception as e:
            status.update(label="Optimization failed", state="error", expanded=True)
            st.error(str(e))

opt = st.session_state.get("opt")
if opt and opt["tf"] == tf:
    with st.container(border=True):
        ores, obest = opt["res"], opt["best"]
        is7030 = opt.get("mode") == "7030"
        st.subheader(f"🎯 70/30 setup ({tf_name}): highest target-hit rate at risk:reward 1:2 / 1:3" if is7030 else
                     f"🔬 Optimizer: best settings for {tf_name}")
        if is7030:
            st.info("Risk:reward is kept at **1:2 or 1:3** (never smaller). Among settings that make money, the "
                    "ones with the **highest target-hit %** come first. Note: at 1:2 a strategy only needs ~34% "
                    "target hits to break even, and at 1:3 ~25%, so 70% at 1:2+ is very rare.")
            bt_ = ores.loc[obest] if obest is not None else None
            if bt_ is None or bt_["Test Target hit %"] < 65:
                best_hit = ores.loc[1:, "Test Target hit %"].max()
                st.warning(f"**70% target hits at 1:2 or better was NOT reached** on this data "
                           f"(best test target-hit rate: {best_hit}%). Below are the most honest options: "
                           "highest hit rate that still made money. R:R was not loosened to chase 70%.")
        st.caption(f"Each setting was ranked on the data **before {opt['split']:%d %b %Y}** (train) and then checked "
                   f"on the data **after** it (test), which it never saw. Trust the **Test** columns. "
                   "⭐ Recommended = best train result that also stays positive in the test period with enough "
                   "trades. Row 0 = your current settings.")
        if obest is None and is7030:
            st.warning("No 1:2 / 1:3 setting stayed profitable in the test period with enough trades, so nothing "
                       "is recommended. Try Daily candles, a bigger universe or longer history.")
        elif obest is None:
            st.warning("No setting stayed profitable in the test period with enough trades. The rules may not "
                       "work on this timeframe/universe: try Daily, a bigger universe, or a longer backtest history. "
                       "Applying a setting anyway is likely to be overfitting.")
        if int(ores["Train Trades"].max()) < 30:
            st.warning("Fewer than 30 trades in every setting: results are mostly luck. Use Daily candles and "
                       "5-10 years of history (sidebar) for a reliable test.")
        if obest is not None:
            b = ores.loc[obest]
            o1, o2, o3, o4 = st.columns(4)
            o1.metric("⭐ Test target hit / stop hit", f"{b['Test Target hit %']}% / {b['Test Stop hit %']}%")
            o2.metric("⭐ Test avg R", b["Test Avg R"],
                      delta=None if pd.isna(ores.loc[0, "Test Avg R"]) else
                      round(b["Test Avg R"] - ores.loc[0, "Test Avg R"], 2), help="Delta = vs your current settings")
            o3.metric("⭐ Test trades", int(b["Test Trades"]))
            o4.metric("⭐ Test return", f"{b['Test Total return %']}%")
            st.markdown(f"**⭐ Recommended:** stop **{b['Stop (x ATR)']} x ATR**, target **{b['Target (R)']}R**, "
                        f"max hold **{b['Max hold']}** candles, RSI **{b['RSI']}**, entry **{b['Entry']}**, "
                        f"VWAP+flow required: **{b['Needs VWAP+flow']}**")
        show = ores.head(25)
        st.dataframe(show.style.apply(theme.cell(lambda r_: ["background-color:#C6EFCE;font-weight:700"
                                                  if str(r_["Setting"]).startswith("⭐") else
                                                  "background-color:#EEF2F8" if r_.name == 0 else ""] * len(r_)),
                                      axis=1).format(precision=2, na_rep="-"),
                     width="stretch", height=380)
        a1, a2, a3 = st.columns([1.2, 2, 1])
        if obest is not None and a1.button("✅ Apply recommended", type="primary", width="stretch"):
            st.session_state.applied = scr.setting_from_row(ores.loc[obest])
            st.session_state.opt = None
            st.rerun()
        pick_row = a2.selectbox("Or pick a row to apply", list(show.index[1:]), index=None,
                                placeholder="row number from the table")
        if pick_row is not None and a3.button("Apply row", width="stretch"):
            st.session_state.applied = scr.setting_from_row(ores.loc[pick_row])
            st.session_state.opt = None
            st.rerun()
        st.caption("After applying, press **🧪 Backtest** to see the full result, then **Scan now** for today's "
                   "signals with the new settings. Sidebar > '↩ Back to default settings' undoes it.")
        if st.button("✖ Hide optimizer"):
            st.session_state.opt = None
            st.rerun()

# ---------------------------------------------------------------------------
# Search any stock (works for any NSE symbol, with or without a scan)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=24 * 3600, show_spinner="Loading the NSE stock list...")
def stock_names():
    scr.refresh_names()          # latest list from NSE (once a day); built-in copy if NSE is blocked
    return scr.load_names()


def stock_options():
    return [f"{s} - {n}" if n else s for s, n in sorted(stock_names().items())]


FILTER_LABELS = [("Trend", "Trend up (above 50-DMA, 20>50)"), ("RSI ok", f"RSI {cfg['RSI_MIN']}-{cfg['RSI_MAX']}"),
                 ("Volume ok", f"Volume ≥ {cfg['VOL_MULT']}x avg"), ("Breakout", f"Breakout above {cfg['BREAKOUT_DAYS']}-candle high"),
                 ("Liquid", f"Turnover ≥ ₹{cfg['MIN_TURNOVER_CR']:g} Cr")]


INTRA_CHECKS = [("VWAP ok", "Price vs VWAP"), ("EMA ok", "EMA 9 vs 21"), ("RSI ok", "RSI momentum"),
                ("Flow ok", "Order flow"), ("ORB ok", "Opening-range breakout")]
INTRA_STATUS = {"Target hit": "background-color:#C6EFCE;color:#2E7D32;font-weight:700",
                "Stop-loss hit": "background-color:#FFC7CE;color:#C00000;font-weight:700",
                "Open": "background-color:#DDEBF7;color:#1F4E9C;font-weight:700",
                "Waiting": "background-color:#DDEBF7;color:#1F4E9C;font-weight:700",
                "Square-off": "background-color:#FFEB9C;color:#7F6000;font-weight:700"}


def ist_now():
    from datetime import timedelta, timezone
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).replace(tzinfo=None)


def load_intraday(sym, iv, refresh=False):
    """Intraday analysis for the searched stock, kept in session for 5 minutes. Errors are not kept."""
    import fno
    key = (sym, iv)
    cache = st.session_state.setdefault("intra", {})
    hit = cache.get(key)
    if refresh or hit is None or time.time() - hit.get("_t", 0) > 300:
        with st.spinner(f"Loading {iv} intraday candles for {sym}..."):
            try:
                hit = fno.analyse_intraday(sym, fno.FNO_CONFIG, iv, capital=cfg["CAPITAL"], risk_pct=cfg["RISK_PCT"])
                hit["_t"] = time.time()
                hit["source"] = scr.source_label()
                cache[key] = hit
            except Exception as e:
                cache.pop(key, None)
                return {"error": str(e) or type(e).__name__}
    return hit


def intraday_summary(o, iv):
    if "error" in o:
        return f"⚡ **Intraday ({iv})**: data nahi mila, **⚡ Intraday** tab dekho."
    r = o["row"]
    if r["Signal"]:
        sig = "🟢 **BUY signal**" if r["Side"] == "BUY" else "🔴 **SELL signal**"
    else:
        sig = f"⚪ no signal ({r['Conditions passed']})"
    return f"⚡ **Intraday ({iv})**: {sig} · Entry ₹{r['Entry']:,.2f} · SL ₹{r['Stop-loss']:,.2f} · Target ₹{r['Target']:,.2f} → **⚡ Intraday** tab kholo"


def intraday_section(sym):
    """⚡ Intraday view of the searched stock: VWAP, order flow, BUY/SELL, levels, chart, today's signals."""
    h1, h2, h3 = st.columns([3, 2, 1])
    h1.markdown(f"#### ⚡ Intraday · {sym}")
    iv = h2.segmented_control("Candle", ["5m", "15m"], default="15m", key="intra_iv",
                              label_visibility="collapsed") or "15m"
    h3.write("")
    refresh = h3.button("🔄 Refresh", key="intra_refresh", width="stretch")
    o = load_intraday(sym, iv, refresh)
    if "error" in o:
        st.warning(f"⚠️ {sym} ka {iv} intraday data nahi mila. Wajah: {o['error']}  \n"
                   "Internet check karo, thodi der baad 🔄 Refresh dabao. Bahut naye ya kam trade hone wale "
                   "stocks ka intraday data Yahoo par nahi hota. (Data: " + scr.source_label() + ")")
        return
    now = ist_now()
    last_ts = o["d"].index[-1]
    if last_ts.date() < now.date() or now.hour * 60 + now.minute > 15 * 60 + 30 or now.weekday() >= 5:
        st.info(f"🕒 Market abhi band hai. Ye **last session ({last_ts:%d %b %Y})** ka intraday data hai. "
                "Live levels market time (9:15-3:30) mein 🔄 Refresh karke dekho.")
    r, ic = o["row"], o["cfg"]
    side, signal = r["Side"], bool(r["Signal"])
    k = -1 if side == "SELL" else 1
    if signal:
        head, fg, bg = (f"🟢 INTRADAY BUY SIGNAL" if side == "BUY" else "🔴 INTRADAY SELL SIGNAL"), \
            ("#2E7D32" if side == "BUY" else "#C00000"), ("#E2EFDA" if side == "BUY" else "#FCE4E4")
    else:
        lean = {"BUY": "leaning BUY", "SELL": "leaning SELL"}.get(side, "no direction")
        head, fg, bg = f"⚪ No intraday signal now ({lean})", "#555", "#F2F2F2"
    sub = ("All 5 conditions pass." if signal else
           f"Passes {r['Conditions passed']} conditions, signal needs 5/5. Levels below are only 'if you trade now'.")

    def box(label, value, note, c1, c2):
        return (f'<div style="flex:1;background:{c2};border-radius:8px;padding:8px 6px;text-align:center">'
                f'<div style="font-size:13px;color:{c1};font-weight:600">{label}</div>'
                f'<div style="font-size:22px;color:{c1};font-weight:800;line-height:1.3">₹{value:,.2f}</div>'
                f'<div style="font-size:12px;color:{c1}">{note}</div></div>')
    e, sl, tg = r["Entry"], r["Stop-loss"], r["Target"]
    act = "BUY" if k == 1 else "SELL (short)"
    flow = r["Order flow %"]
    flow_txt = f"{flow:+.0f}%" if pd.notna(flow) else "-"
    flow_col = "#2E7D32" if pd.notna(flow) and flow >= ic["OF_MIN_PCT"] else \
        "#C00000" if pd.notna(flow) and flow <= -ic["OF_MIN_PCT"] else "#555"
    vw_note = " (TWAP, no volume)" if r["VWAP type"] != "VWAP" else ""
    pos = "above" if r["Price"] > r["VWAP"] else "below"
    lots_txt = ""
    if o["lot"]:
        nl = r.get("Lots (F&O)", 0)
        one = abs(e - sl) * o["lot"]
        lots_txt = (f' · F&O lot {o["lot"]}: <b>{nl} lot(s)</b> (risk ₹{r.get("Risk F&O (Rs)", 0):,.0f})' if nl else
                    f' · F&O lot {o["lot"]}: 1 lot risk ₹{one:,.0f} is more than your max loss, skip F&O')
        lots_txt += f' · option idea: {r.get("Option idea", "")}' 
    cap_txt = " (capital limit)" if o["capped"] else ""
    card = (
        f'<div style="border:2px solid {fg};border-radius:12px;padding:12px;background:#fff">'
        f'<div style="background:{bg};color:{fg};font-weight:800;font-size:16px;border-radius:6px;'
        f'padding:5px 10px;margin-bottom:6px;text-align:center">{head}</div>'
        f'<div style="font-size:13px;color:#555;margin-bottom:8px">{sub} · last candle {r["Time"]} ({iv})</div>'
        '<div style="display:flex;gap:8px">'
        + box(f"ENTRY ({act})", e, r["Entry type"], "#1F4E9C", "#DDEBF7")
        + box("STOP-LOSS", sl, f"{(sl / e - 1) * 100:+.2f}%", "#C00000", "#FCE4E4")
        + box("TARGET", tg, f"{(tg / e - 1) * 100:+.2f}% (1:{ic['TARGET_R']:g})", "#2E7D32", "#E2EFDA")
        + '</div>'
        f'<div style="margin-top:8px;font-size:14px;color:#333">📍 Today VWAP <b>₹{r["VWAP"]:,.2f}</b>{vw_note} '
        f'(price ₹{r["Price"]:,.2f} {pos}) · Order flow <b style="color:{flow_col}">{flow_txt}</b> (estimate) · '
        f'RSI {r["RSI"]:.0f}</div>'
        f'<div style="margin-top:4px;font-size:14px;color:#333">Qty <b>{o["qty"]:,}</b>{cap_txt} · '
        f'Risk <b>₹{o["risk"]:,.0f}</b>{lots_txt}</div>'
        f'<div style="margin-top:6px;font-size:14px;font-weight:700;color:#7F6000">⏰ Exit by 3:15 PM · '
        f'no new trade after {ic["NO_NEW_TRADES_AFTER"].replace("14:30", "2:30 PM")}</div></div>')
    cl, cr = st.columns([1, 1])
    cl.markdown(theme.paint(card), unsafe_allow_html=True)
    p = "b" if k == 1 else "s"
    chips = "".join(
        f'<div style="padding:6px 10px;margin:4px 0;border-radius:8px;font-weight:600;'
        f'background:{"#E2EFDA" if r[c] else "#FCE4E4"};color:{"#2E7D32" if r[c] else "#C00000"}">'
        f'{"✔" if r[c] else "✘"} {label} ({"BUY" if k == 1 else "SELL"} side)</div>' for c, label in INTRA_CHECKS)
    chips += (f'<div style="font-size:13px;color:#555;margin-top:6px">Opening range (9:15-9:30) '
              f'₹{r["OR low"]:,.2f} - ₹{r["OR high"]:,.2f}</div>')
    cr.markdown(theme.paint(chips), unsafe_allow_html=True)
    d = o["d"]
    td = d[d["day"] == o["day"]]
    st.line_chart(pd.DataFrame({"Close": td["Close"], "VWAP": td["vwap"], "Entry": e, "Stop-loss": sl,
                                "Target": tg}), height=280)
    summ = o["summary"]
    if len(o["today"]):
        t = o["today"].drop(columns=["_day", "Symbol", "Lot"], errors="ignore")
        st.caption(f"Today's intraday signals of {sym}: hit target or stop-loss?")
        st.dataframe(t.style.map(theme.cell(lambda v: next((c for kk, c in INTRA_STATUS.items() if str(v).startswith(kk)), "")),
                                 subset=["Status"]), hide_index=True, width="stretch")
    else:
        st.caption(f"No full (5/5) intraday signal for {sym} today so far.")
    if summ.get("Trades"):
        st.caption(f"Last ~60 days on {iv} for {sym}: {summ['Trades']} trades · win {summ.get('Win rate %', 0)}% · "
                   f"Total {summ.get('Total R', 0):+}R · Target {summ.get('Target hit', 0)} / "
                   f"Stop {summ.get('Stop-loss hit', 0)} / 3:15 exit {summ.get('Square-off 3:15', 0)}")
    st.caption(f"📡 Data source: **{o.get('source', 'Yahoo')}**. Yahoo intraday is delayed (~15 min if market open); "
               "order flow is an ESTIMATE from candles. Not advice.")


with st.expander("🔎 Search any stock (type name or NSE symbol)", expanded=True):
    sc1, sc2 = st.columns([4, 1])
    opts = stock_options()
    pick = sc1.selectbox(f"Stock ({len(opts):,} NSE stocks)", opts, index=None, accept_new_options=True,
                         placeholder="e.g. RELIANCE, TCS, HDFCBANK, Tata Motors...")
    sc2.write("")
    go = sc2.button("Check", type="primary", width="stretch")
    if go and pick:
        sym = scr.resolve_symbol(pick, stock_names())
        with st.spinner(f"Checking {sym} on {tf_name} candles..."):
            try:
                st.session_state.search = {"tf": tf, "sym": sym, "out": scr.analyse_stock(sym, cfg, tf)}
            except Exception as e:
                st.session_state.search = None
                st.error(str(e))
    srch = st.session_state.get("search")
    if srch and srch["tf"] == tf:
        row, d, s_trades = srch["out"]
        _n = int(row.get("Criteria met", 0))
        _ok = bool(scr.min_criteria_mask(pd.DataFrame([row]), cfg).iloc[0]) if "Criteria met" in row else False
        verdict = (f"**{_n}/{scr.N_CRITERIA} criteria met** "
                   + (f"(✅ passes your minimum of {min_n})" if _ok else f"(❌ below your minimum of {min_n}; "
                      "screener results mein nahi aayega)")
                   + (f" · missing: {row.get('Missing')}" if row.get("Missing", "-") != "-" else "") + "  \n")
        verdict += ("✅✅ **ALL CRITERIA MATCH** (5 filters + Dow buy + VWAP + order flow)" if row.get("All criteria") == "YES" else
                   "✅ **BUY SIGNAL today** (passes all 5 filters, but no Dow buy)" if row["Signal"] else
                   f"❌ **No signal today**: passes {int(row['Filters passed'])} of 5 filters. "
                   "Levels below are only 'if you bought now'.")
        st.markdown(f"### {row['Symbol']} · ₹{row['Close']:,.2f} · {row['Dow trend']}  \n{verdict}")
        _iv = st.session_state.get("intra_iv") or "15m"
        st.markdown(intraday_summary(load_intraday(row["Symbol"], _iv), _iv))
        tab_daily, tab_intra = st.tabs([f"📅 Daily / swing ({tf_name})", "⚡ Intraday (5m / 15m)"])
        with tab_intra:
            intraday_section(row["Symbol"])
        _dtab = tab_daily.__enter__()
        cl, cr = st.columns([1, 1])
        cl.markdown(theme.paint(trade_card(row)), unsafe_allow_html=True)
        chips = "".join(
            f'<div style="padding:6px 10px;margin:4px 0;border-radius:8px;font-weight:600;'
            f'background:{"#E2EFDA" if row[k] else "#FCE4E4"};color:{"#2E7D32" if row[k] else "#C00000"}">'
            f'{"✔" if row[k] else "✘"} {label}</div>' for k, label in FILTER_LABELS)
        dow_ok = row.get("Dow Buy") == "YES"
        swh = row.get("Last swing high")
        swing_txt = f" (swing high ₹{swh:,.2f})" if isinstance(swh, (int, float)) and pd.notna(swh) else ""
        chips += (f'<div style="padding:6px 10px;margin:4px 0;border-radius:8px;font-weight:600;'
                  f'background:{"#FFD966" if dow_ok else "#EEEEEE"};color:#333">'
                  f'{"✔ Dow buy" if dow_ok else "✘ No Dow buy"} {swing_txt}</div>')
        for ok, txt in ((row.get("Above VWAP"), f"Price above VWAP (₹{row.get('VWAP', float('nan')):,.2f})"),
                        (row.get("Order flow") == "Buying",
                         f"Order flow buying ({row.get('Order flow %', float('nan')):+.0f}%, estimate)")):
            chips += (f'<div style="padding:6px 10px;margin:4px 0;border-radius:8px;font-weight:600;'
                      f'background:{"#E2EFDA" if ok else "#FCE4E4"};color:{"#2E7D32" if ok else "#C00000"}">'
                      f'{"✔" if ok else "✘"} {txt}</div>')
        cr.markdown(theme.paint(chips + f'<div style="font-size:13px;color:#555;margin-top:6px">RSI {row["RSI"]} · '
                    f'Volume {row["Vol x avg"]}x avg · {row["% from prior high"]:+.1f}% from prior high</div>'),
                    unsafe_allow_html=True)
        dd = d.tail(150)
        st.line_chart(pd.DataFrame({"Close": dd["Close"], "VWAP": dd["vwap"], "20-DMA": dd["sma_fast"], "50-DMA": dd["sma_slow"],
                                    "Stop-loss": row["Stop-loss"], "Target": row["Target"]}), height=300)
        if s_trades:
            past = pd.DataFrame(s_trades).drop(columns="_bars_ago").tail(10).iloc[::-1]
            for col in ("Signal date", "Exit date"):
                past[col] = past[col].astype(str)
            st.caption(f"Past signals of {row['Symbol']} (last 10): did they hit target or stop-loss?")
            st.dataframe(past.style.map(theme.cell(lambda v: next((c for k, c in {
                "Target hit": "background-color:#C6EFCE;color:#2E7D32;font-weight:700",
                "Stop-loss hit": "background-color:#FFC7CE;color:#C00000;font-weight:700",
                "Open": "background-color:#DDEBF7;color:#1F4E9C;font-weight:700",
                "Time exit": "background-color:#FFEB9C;color:#7F6000;font-weight:700"}.items()
                if str(v).startswith(k)), "")), subset=["Status"]), hide_index=True, width="stretch")
        else:
            st.caption(f"{row['Symbol']} had no full signal in this data period.")
        tab_daily.__exit__(None, None, None)

cur = st.session_state.scans[tf]
res, bt, tracker = add_levels(cur["results"]), cur["bt"], cur.get("tracker")
if res is None or res.empty:
    st.info(f"No {tf_name.lower()} scan yet. Press **Scan now** to screen the market.")
    st.stop()

if "All criteria" not in res.columns:     # scans saved before this column existed
    res.insert(1, "All criteria", ["YES" if sg and dw == "YES" and av and of == "Buying" else "no"
                                   for sg, dw, av, of in zip(res["Signal"], res["Dow Buy"], res["Above VWAP"],
                                                             res["Order flow"])])
if "Criteria met" not in res.columns:     # scans saved before the criteria count existed
    res = scr.add_criteria(res)
all_match = res[res["All criteria"] == "YES"]
_keep = scr.min_criteria_mask(res, cfg)
signals = res[_keep].sort_values(["Criteria met", "Score"], ascending=False, kind="stable")
watch = (res[~_keep & (res["Criteria met"] >= min_n - 1)]
         .sort_values(["Criteria met", "Score"], ascending=False).head(cfg["WATCHLIST_SIZE"]))

# ---------------------------------------------------------------------------
# KPIs + download
# ---------------------------------------------------------------------------
k0, k1, k2, k3, k4, k5 = st.columns(6)
k0.metric("✅ ALL match", len(all_match), help="5 filters + Dow buy + above VWAP + buying order flow")
k1.metric(f"≥ {min_n}/{scr.N_CRITERIA} criteria", len(signals),
          help=f"Stocks meeting at least {min_n} of the {scr.N_CRITERIA} criteria (sidebar setting)")
k2.metric("Watchlist", len(watch), help="Not a trade yet: one criteria short, or an important (🔒) criteria missing")
k3.metric("Scanned", len(res), help="Stocks scanned")
k4.metric("Risk / trade", money(cfg["CAPITAL"] * cfg["RISK_PCT"] / 100), help="Capital at risk per trade")
_w = cur["when"] or "-"
k5.metric("Last scan", _w.split(", ")[-1] if ", " in _w else _w, help=_w)
if cur.get("source"):
    st.caption(f"📡 Data source for this scan: **{cur['source']}**")

_d1, _d2, _d3, _ = st.columns([1, 1, 1.2, 0.8])
if cur["path"] and os.path.exists(cur["path"]):
    with open(cur["path"], "rb") as f:
        _d1.download_button(f"⬇️ Download {tf_name} Excel", f.read(), file_name=os.path.basename(cur["path"]),
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
@st.cache_data(show_spinner=False, max_entries=8)
def _share_pdf(ideas, title, subtitle):
    return scr.share_pdf(ideas, title, subtitle)


try:      # same 'Trade Ideas' report as a PDF with the SEBI disclaimer, easy to send on WhatsApp
    _pdf = _share_pdf(scr.swing_ideas(signals), f"Swing trade ideas · {tf_name} candles",
                         f"Stocks passing at least {min_n} of {scr.N_CRITERIA} screener criteria · "
                         f"{datetime.now():%d %b %Y}")
    _d2.download_button("📄 Download PDF (to send)", _pdf,
                        file_name=f"RAJ_swing_{scr.TF_SLUG[tf]}_{datetime.now():%Y-%m-%d}.pdf", mime="application/pdf")
except Exception as _e:
    _d2.caption(f"PDF not available: {_e}")

# PDF of only the stocks M ticks on the cards (one by one, his own choice) to send to a client
N_CARDS = 12
_pick = f"pick_{tf}_"
_card_syms = list(signals["Symbol"].head(N_CARDS))
_more_key = f"pickmore_{tf}"
_sel_syms = [s for s in _card_syms if st.session_state.get(_pick + s)] + \
            [s for s in st.session_state.get(_more_key, []) if s in set(signals["Symbol"]) and s not in _card_syms]
try:
    if _sel_syms:
        _sel_pdf = _share_pdf(scr.swing_ideas(signals[signals["Symbol"].isin(_sel_syms)], n=len(_sel_syms)),
                              f"Swing trade ideas · {tf_name} candles",
                              f"Selected stocks · {datetime.now():%d %b %Y}")
        _d3.download_button(f"📄 PDF of {len(_sel_syms)} selected", _sel_pdf, type="primary",
                            file_name=f"RAJ_swing_selected_{scr.TF_SLUG[tf]}_{datetime.now():%Y-%m-%d_%H%M}.pdf",
                            mime="application/pdf", help="Sirf tick kiye hue stocks: " + ", ".join(_sel_syms))
    else:
        _d3.button("📄 PDF of selected (0)", disabled=True, key=f"pick_none_{tf}",
                   help="Neeche har card par '📄 Select for PDF' tick karo, phir yahan se PDF lo.")
        _d3.caption("☑️ Card par tick karo → sirf wahi stocks PDF mein")
except Exception as _e:
    _d3.caption(f"PDF not available: {_e}")

def show_backtest(bt):
    """Backtest results, shown right at the top of the page."""
    summ = dict(zip(bt[1]["Metric"].astype(str), bt[1]["Value"]))
    def g(k, default="-"):
        return summ.get(k, default)
    st.subheader(f"🧪 Backtest: {tf_name}, today's rules on past data")
    b1, b2, b3, b4 = st.columns(4)
    b1.metric("Trades", g("Trades"))
    b2.metric("Win rate", f"{g('Win rate %')}%")
    b3.metric("Avg R per trade", g("Expectancy (avg R)"))
    ret_key = next((k for k in summ if k.startswith("Total return %")), None)
    b4.metric("Total return", f"{summ[ret_key]}%" if ret_key else "-",
              help=ret_key or "")
    b5, b6, b7, b8 = st.columns(4)
    b5.metric("🟢 Target hit", g("Target hits"))
    b6.metric("🔴 Stop-loss hit", g("Stop-loss hits"))
    b7.metric("🟡 Time exit", g("Time exits"))
    b8.metric("⚪ Entry not filled", g("Entry not filled"))
    st.caption(f"Total R {g('Total R')} · Profit factor {g('Profit factor')} · Max drawdown {g('Max drawdown (R)')} R "
               f"· Avg hold {g('Avg bars held')} candles · {g('First signal')} to {g('Last signal')}. "
               "Entry = the planned entry (only if price reached it), same stop-loss and "
               "target as the cards, 0.25% cost per trade. Optimistic: uses today's index members. "
               "Past results do not predict future returns.")
    ntr = pd.to_numeric(pd.Series([g("Trades", 0)]), errors="coerce").fillna(0).iloc[0]
    if ntr < 30:
        st.warning(f"Only {int(ntr)} trades: too few to judge the strategy (aim for 30+). "
                   + ("Intraday data only goes back ~60 days. " if tf in scr.INTRADAY else "")
                   + "Use **Daily** candles, a bigger universe and 5-10 years of history, or try **🔬 Optimize**.")
    trades = bt[0].copy()
    if not trades.empty:
        trades = trades.sort_values("Exit date")
        trades["Cumulative R"] = trades["R"].cumsum()
        st.line_chart(trades.set_index("Exit date")["Cumulative R"], height=280)
        c1, c2 = st.columns([1, 2])
        c1.dataframe(bt[1].astype(str), hide_index=True, width="stretch", height=360)
        for col in ("Signal date", "Entry date", "Exit date"):
            trades[col] = trades[col].astype(str)
        sty = trades.style
        if "Result" in trades.columns:
            sty = sty.map(theme.cell(lambda v: {'Target hit': 'background-color:#C6EFCE;color:#2E7D32;font-weight:700', 'Stop-loss hit': 'background-color:#FFC7CE;color:#C00000;font-weight:700', 'Time exit': 'background-color:#FFEB9C;color:#7F6000;font-weight:700'}.get(v, '')), subset=["Result"])
        c2.dataframe(sty, hide_index=True, width="stretch", height=360)
        import io
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            pd.DataFrame([["⚠️ " + scr.SEBI_NOTE_HI], [scr.SEBI_NOTE_EN]], columns=["Disclaimer"]).to_excel(
                xw, sheet_name="Disclaimer", index=False)
            xw.sheets["Disclaimer"].column_dimensions["A"].width = 120
            bt[1].to_excel(xw, sheet_name="Backtest summary", index=False)
            trades.to_excel(xw, sheet_name="Backtest trades", index=False)
        st.download_button("⬇️ Download backtest Excel", buf.getvalue(),
                           file_name=f"RAJ_backtest_{scr.TF_SLUG[tf]}_{datetime.now():%Y-%m-%d}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    else:
        st.dataframe(bt[1].astype(str), hide_index=True, width="stretch")


if bt is not None:
    with st.container(border=True):
        show_backtest(bt)
        if st.button("✖ Hide backtest results"):
            st.session_state.scans[tf]["bt"] = None
            st.rerun()

# ---------------------------------------------------------------------------
# Trade plan cards: Entry / Stop-loss / Target right at the top
# ---------------------------------------------------------------------------
st.subheader(f"🎯 Trade plan: stocks meeting at least {min_n} of {scr.N_CRITERIA} criteria")
if signals.empty:
    best = int(res["Criteria met"].max()) if len(res) else 0
    st.warning(f"Is scan mein koi bhi stock **{min_n} ya zyada criteria** aur saare 🔒 important criteria "
               f"({', '.join(_must) or 'none'}) ek saath pass nahi karta (sabse zyada {best}/{scr.N_CRITERIA}). "
               f"Sidebar mein **'✅ Minimum criteria to pass'** kam karo, ya **🔒 Important criteria** box se "
               f"koi hata do, ya 'Nifty Cash' jaisi badi list scan karo."
               + (" 'Only Dow buy' / 'must be above VWAP' / 'must have buying order flow' ticks bhi "
                  "results kam karte hain." if cfg.get("REQUIRE_DOW_BUY") or cfg.get("REQUIRE_VWAP")
                  or cfg.get("REQUIRE_FLOW") else ""))
else:
    st.caption("Entry = planned from VWAP + order flow: strong buying above VWAP = buy now; above VWAP = "
               "wait for a dip to the VWAP zone (limit); below VWAP = buy only when it crosses above VWAP. "
               "Order flow is estimated from candles (no tick data). ")
    st.caption(" Stop-loss = exit if price falls here. "
               "Target = book profit here. Hold = typical time past signals took to reach the target; "
               "if neither stop nor target is hit by the max, exit anyway. "
               "Qty is sized so the stop loses your risk-per-trade amount.")
    st.caption(f"Only stocks meeting **at least {min_n} of {scr.N_CRITERIA}** criteria are shown, most criteria "
               f"first" + (f", and every one passes the 🔒 compulsory criteria: **{', '.join(_must)}**" if _must else "") + ". "
               f"**{len(all_match)}** match ALL {scr.N_CRITERIA} (green cards). Each card says which "
               f"criteria are missing. Change the number in the sidebar: '✅ Minimum criteria to pass'.")
    _keys = [_pick + s for s in _card_syms]
    _p1, _p2, _p3 = st.columns([1, 1, 4])
    _p1.button("☑️ Select all", key=f"pick_all_{tf}", on_click=_set_picks, args=(_keys, True), width="stretch")
    _p2.button("✖ Clear", key=f"pick_clear_{tf}", on_click=lambda: (_set_picks(_keys, False),
                                                                   st.session_state.update({_more_key: []})),
               width="stretch")
    _p3.caption(f"📄 Client ko bhejne ke liye: card ke neeche **Select for PDF** tick karo, phir upar "
                f"**PDF of selected** dabao. Abhi selected: **{len(_sel_syms)}**")
    if len(signals) > N_CARDS:
        _p3.multiselect("➕ Card ke bahar wale stocks bhi PDF mein jodo", list(signals["Symbol"].iloc[N_CARDS:]),
                        key=_more_key)
    show_cards(signals.head(N_CARDS), pick_prefix=_pick)
    if len(signals) > 12:
        st.caption(f"Showing the top 12 of {len(signals)}. All of them are in the table below.")

# ---------------------------------------------------------------------------
# Signal tracker summary: did recent signals hit target or stop-loss?
# ---------------------------------------------------------------------------
if tracker is not None and not tracker.empty:
    st.subheader(f"📊 Last {cfg['TRACK_BARS']} candles: target hit or stop-loss hit?")
    stt = tracker["Status"].astype(str)
    t1, t2, t3, t4 = st.columns(4)
    t1.metric("🟢 Target hit", int(stt.eq("Target hit").sum()))
    t2.metric("🔴 Stop-loss hit", int(stt.eq("Stop-loss hit").sum()))
    t3.metric("🔵 Still open", int(stt.str.startswith("Open").sum()))
    t4.metric("🟡 No hit, time over", int(stt.str.startswith("Time exit").sum()))
    st.caption("Full list with dates is in the **Signal tracker** tab below.")

# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------
rc = scr.ret_cols(tf)
sig_cols = scr.SIGNAL_COLS + ["Score", "RSI", "Vol x avg", "% from prior high", "ATR %",
                              "Turnover (Cr)", "Dow trend", "Last swing high", "Last swing low"] + rc + ["Date"]
watch_cols = ["Symbol", "Criteria met", "Missing", "Entry", "Entry type", "VWAP", "Order flow %", "Order flow", "Stop-loss", "Target", "Dow Buy", "Reward:Risk", "Score", "Filters passed", "Trend",
              "RSI ok", "Volume ok", "Breakout", "Liquid", "RSI", "Vol x avg", "% from prior high",
              "Turnover (Cr)", rc[1]]
colfmt = {
    "Symbol": st.column_config.Column(pinned=True),        # stays visible while swiping on a phone
    "Criteria met": st.column_config.NumberColumn("Criteria met", format=f"%d/{scr.N_CRITERIA}"),
    "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f"),
    "Position (Rs)": st.column_config.NumberColumn(format="₹%d"),
    "Stop %": st.column_config.NumberColumn(format="%.1f%%"),
    "Target %": st.column_config.NumberColumn(format="+%.1f%%"),
}

n_trk = 0 if tracker is None else len(tracker)
tabs = st.tabs([f"✅ {tf_name} signals ({len(signals)})", f"🎯 Signal tracker ({n_trk})",
                f"👀 Watchlist ({len(watch)})", "📋 All stocks", "📊 Chart"])
STATUS_CSS = {"Entry not filled": "background-color:#EDEDED;color:#595959",
              "Waiting": "background-color:#EDEDED;color:#595959","Target hit": "background-color:#C6EFCE;color:#2E7D32;font-weight:700",
              "Stop-loss hit": "background-color:#FFC7CE;color:#C00000;font-weight:700",
              "Open": "background-color:#DDEBF7;color:#1F4E9C;font-weight:700",
              "Time exit": "background-color:#FFEB9C;color:#7F6000;font-weight:700"}


def status_css(v):
    return theme.paint(next((css for k, css in STATUS_CSS.items() if str(v).startswith(k)), ""))

with tabs[0]:
    if signals.empty:
        st.write(f"No stock meets at least {min_n} of {scr.N_CRITERIA} criteria. Lower the number in the sidebar.")
    else:
        st.caption("Most criteria first, then momentum score. 'Missing' = criteria not met. Click a column header to sort. "
                   "Qty is sized so hitting the stop loses your risk-per-trade amount.")
        st.dataframe(styled(signals[sig_cols]), hide_index=True, width="stretch", column_config=colfmt)

with tabs[1]:
    if tracker is None or tracker.empty:
        st.write("No signals in the recent candles (or this scan was saved before the tracker existed: "
                 "press Scan now).")
    else:
        st.caption(f"Every signal from the last {cfg['TRACK_BARS']} candles. Entry = the planned VWAP / order-flow "
                   f"entry; 'Entry not filled' = price never came to it within {cfg['ENTRY_VALID_BARS']} candles. "
                   f"After that, whichever came first: stop-loss or target. If neither in "
                   f"{cfg['BT_MAX_HOLD_DAYS']} candles: 'Time exit'. Open = still running (price now shown).")
        trk = tracker.copy()
        for col in ("Signal date", "Exit date"):
            trk[col] = trk[col].astype(str).str.replace(" 00:00:00", "", regex=False)
        kinds = ["Target hit", "Stop-loss hit", "Open", "Time exit", "Entry not filled", "Waiting"]
        pick = st.multiselect("Show", kinds, kinds)
        trk = trk[trk["Status"].astype(str).apply(lambda v: any(v.startswith(p) for p in pick))]
        sty = styled(trk).map(status_css, subset=["Status"]).format(
            {"Exit / now price": "₹{:,.2f}", "P&L %": "{:+.2f}%"}, na_rep="-")
        st.dataframe(sty, hide_index=True, width="stretch")

with tabs[2]:
    st.caption("Not a trade yet: one criteria short, or a 🔒 important criteria is missing. Just watch them.")
    st.dataframe(styled(watch[watch_cols]), hide_index=True, width="stretch", column_config=colfmt)

with tabs[3]:
    q = st.text_input("Search symbol", "").upper()
    view = res[res["Symbol"].str.contains(q, na=False)] if q else res
    view = (view.assign(_a=view["All criteria"].eq("YES"))                 # green rows on top
            .sort_values(["_a", "Signal"], ascending=False, kind="stable").drop(columns="_a"))
    view = view[[c for c in scr.SIGNAL_COLS if c in view.columns]
                + [c for c in view.columns if c not in scr.SIGNAL_COLS]]
    st.dataframe(styled(view), hide_index=True, width="stretch", column_config=colfmt)

with tabs[4]:
    options = list(signals["Symbol"]) + list(watch["Symbol"]) or list(res["Symbol"])
    sym = st.selectbox("Stock", options)
    if sym:
        try:
            period = {"15m": "10d", "30m": "20d", "1h": "60d", "D": "1y", "W": "5y", "M": "max"}[tf]
            d = scr.fetch_data([f"{sym}.NS"], period, scr.INTRADAY.get(tf, "1d")).get(f"{sym}.NS")
            if d is None:
                st.warning("No price data for this stock.")
            else:
                d = scr.add_indicators(scr.resample(d, tf), cfg).tail(150)
                row = res[res["Symbol"] == sym].iloc[0]
                st.markdown(theme.paint(trade_card(row)), unsafe_allow_html=True)
                chart = pd.DataFrame({"Close": d["Close"], "20-DMA": d["sma_fast"],
                                      "50-DMA": d["sma_slow"], "VWAP": d["vwap"], "Stop-loss": row["Stop-loss"],
                                      "Target": row["Target"]})
                st.line_chart(chart, height=380)
                st.bar_chart(d["Volume"], height=140)
        except Exception as e:
            st.error(f"Could not load chart: {e}")
