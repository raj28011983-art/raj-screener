"""RAJ Screener: F&O intraday page of the dashboard (opened with the ⚡ F&O Intraday button)."""
import io
import os
from datetime import datetime

import pandas as pd
import streamlit as st

import fno
import nse_screener as scr
import oi_page
import theme

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "output")
SIDE_CSS = {"BUY": "background-color:#C6EFCE;color:#006100;font-weight:800",
            "SELL": "background-color:#FFC7CE;color:#9C0006;font-weight:800"}
STATUS_CSS = {"Target hit": "background-color:#C6EFCE;color:#2E7D32;font-weight:700",
              "Stop-loss hit": "background-color:#FFC7CE;color:#C00000;font-weight:700",
              "Open": "background-color:#DDEBF7;color:#1F4E9C;font-weight:700",
              "Square-off": "background-color:#FFEB9C;color:#7F6000;font-weight:700",
              "Entry not filled": "background-color:#EDEDED;color:#595959",
              "Waiting": "background-color:#EDEDED;color:#595959"}


def _status_css(v):
    return theme.paint(next((c for k, c in STATUS_CSS.items() if str(v).startswith(k)), ""))


@st.cache_data(ttl=24 * 3600, show_spinner="Loading the NSE F&O list...")
def _lots():
    fno.refresh_lots()          # latest lot sizes from NSE once a day; built-in copy otherwise
    return fno.load_lots()


def _card(r, title_note=""):
    buy = r["Side"] != "SELL"
    col, bg, word = ("#006100", "#E8F7EC", "BUY / LONG") if buy else ("#9C0006", "#FDECEE", "SELL / SHORT")

    def box(label, value, fg, b):
        # one full-width row per level, so the price is never cut off on small laptops
        return (f'<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;'
                f'gap:0 8px;background:{b};border-radius:8px;padding:5px 10px;margin-bottom:5px">'
                f'<div style="font-size:13px;color:{fg};font-weight:700">{label}</div>'
                f'<div style="font-size:21px;color:{fg};font-weight:800;white-space:nowrap">₹{value:,.2f}</div></div>')
    return (
        f'<div style="border:3px solid {col};border-radius:12px;padding:12px;margin-bottom:12px;background:{bg}">'
        f'<div style="display:flex;flex-wrap:wrap;gap:4px 8px;justify-content:space-between;align-items:center;margin-bottom:8px">'
        f'<span style="font-size:20px;font-weight:800;color:#111">{r["Symbol"]}</span>'
        f'<span style="background:{col};color:#fff;border-radius:6px;padding:3px 10px;font-weight:800;white-space:nowrap">{word}</span></div>'
        '<div>'
        + box("ENTRY", r["Entry"], "#1F4E9C", "#DDEBF7")
        + box("STOP-LOSS", r["Stop-loss"], "#C00000", "#FCE4E4")
        + box("TARGET", r["Target"], "#2E7D32", "#E2EFDA")
        + '</div>'
        f'<div style="margin-top:8px;font-size:14px;color:#333">{r["Entry type"]} · Lot <b>{int(r["Lot size"])}</b> · '
        f'<b>{int(r["Lots"])}</b> lot(s) · risk ₹{r["Risk (Rs)"]:,.0f}</div>'
        f'<div style="font-size:14px;color:#333">📍 {r["VWAP type"]} ₹{r["VWAP"]:,.2f} · Order flow '
        f'<b>{r["Order flow %"]:+.0f}%</b> · RSI {r["RSI"]:.0f} · {r["Conditions passed"]} conditions {title_note}</div>'
        f'<div style="font-size:14px;color:#333">🎯 Option idea: <b>{r["Option idea"]}</b></div>'
        + oi_page.card_note(r) +
        '<div style="font-size:13px;color:#7F6000;font-weight:700">⏰ Exit by 3:15 PM (intraday)</div></div>')


PICK = "fpick_"


def _cards(df, note="", pick=False):
    for i in range(0, len(df), 3):
        cols = st.columns(3)
        for c, (_, r) in zip(cols, df.iloc[i:i + 3].iterrows()):
            c.markdown(theme.paint(_card(r, note)), unsafe_allow_html=True)
            if pick:            # M picks setups one by one for the client PDF
                c.checkbox("📄 Select for PDF", key=PICK + str(r["Symbol"]))


def _set_picks(keys, value):
    for k in keys:
        st.session_state[k] = value


def _excel(res, tr, summ):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        res.to_excel(xw, sheet_name="F&O scan", index=False)
        if tr is not None and not tr.empty:
            tr.drop(columns="_day").to_excel(xw, sheet_name="F&O trades", index=False)
        pd.DataFrame(list(summ.items()), columns=["Metric", "Value"]).to_excel(xw, sheet_name="Backtest summary",
                                                                                index=False)
        # first sheet: clean 'Trade Ideas' page with the SEBI disclaimer, ready to send
        scr.add_share_sheet(xw.book, *_report(res))
    return buf.getvalue()


def _report(res):
    """(ideas, title, subtitle, note) for the shared Excel sheet / PDF."""
    sig = res[res["Signal"]] if "Signal" in res.columns else res.iloc[0:0]
    if not sig.empty:
        sig = sig.assign(Note=sig["Option idea"].map(lambda o: f"Intraday · exit by 3:15 PM · option idea: {o}")
                         if "Option idea" in sig.columns else "Intraday · exit by 3:15 PM")
    title = "F&O intraday ideas" + (f" · data till {res['Time'].iloc[0]}" if "Time" in res.columns and len(res) else "")
    return (sig, title, f"Symbols passing all 5 intraday conditions · {datetime.now():%d %b %Y, %I:%M %p}",
            fno.DISCLAIMER)


def _backtest_view(tr, summ, interval):
    st.subheader(f"🧪 F&O intraday backtest ({interval} candles, last ~{summ.get('Days', '-')} trading days)")
    if not summ or not summ.get("Trades"):
        st.info("No filled trades in the data.")
        return
    ret_key = next((k for k in summ if k.startswith("Total return")), None)
    a = st.columns(4)
    a[0].metric("Trades", summ["Trades"])
    a[1].metric("Win rate", f"{summ['Win rate %']}%")
    a[2].metric("Avg R per trade", summ["Avg R"])
    a[3].metric("Total return", f"{summ[ret_key]}%", help=ret_key)
    b = st.columns(5)
    b[0].metric("🟢 Target hit", summ["Target hit"])
    b[1].metric("🔴 Stop-loss hit", summ["Stop-loss hit"])
    b[2].metric("🟡 Square-off 3:15", summ["Square-off 3:15"])
    b[3].metric("⚪ Entry not filled", summ["Entry not filled"])
    b[4].metric("BUY / SELL trades", f"{summ['BUY trades']} / {summ['SELL trades']}")
    f = tr[tr["Filled at"].notna() & (tr["Status"] != "Open")].sort_values("Signal time")
    st.line_chart(f.assign(**{"Cumulative R": f["R"].cumsum()}).set_index("Signal time")["Cumulative R"], height=250)
    st.caption("Same rules on past intraday candles: entry must fill within 3 candles the same day, exit at "
               "stop-loss, target or 3:15 PM, 0.05% cost per trade. Uses the underlying price (not futures / "
               "option prices). Past results do not predict future returns.")


def render(cfg_defaults):
    st.warning("⚡ **F&O Intraday** · " + fno.DISCLAIMER)
    cfg = dict(cfg_defaults)
    lots = _lots()
    c1, c2, c3, c4 = st.columns([1.2, 2.2, 1.1, 1.1])
    cfg["INTERVAL"] = c1.radio("Candle", ["5m", "15m"], index=1, horizontal=True)
    uni = c2.radio("Scan", ["Indices (Nifty, BankNifty...)", f"All F&O ({len(lots)})", "Pick symbols"],
                   horizontal=True)
    picked = None
    if uni.startswith("Indices"):
        picked = list(fno.INDEX_YAHOO)
    elif uni == "Pick symbols":
        picked = c2.multiselect("Symbols", list(lots["Symbol"]), ["NIFTY", "BANKNIFTY", "RELIANCE"])
    cfg["CAPITAL"] = c3.number_input("Capital (₹)", 10_000, 100_000_000, int(cfg["CAPITAL"]), step=50_000)
    cfg["RISK_PCT"] = c4.number_input("Risk / trade %", 0.25, 5.0, float(cfg["RISK_PCT"]), 0.25)
    with st.expander("F&O settings"):
        s1, s2, s3 = st.columns(3)
        cfg["ATR_STOP_MULT"] = s1.slider("Stop-loss (x ATR)", 0.5, 3.0, float(cfg["ATR_STOP_MULT"]), 0.25)
        cfg["TARGET_R"] = s1.slider("Target (x risk)", 2.0, 4.0, max(2.0, float(cfg["TARGET_R"])), 0.5)
        cfg["MIN_PASS"] = 5      # M's rule: a setup must meet at least 5 conditions (= all 5 here)
        s2.markdown("**Conditions needed: 5 of 5** (fixed: kam se kam 5)")
        cfg["OF_MIN_PCT"] = s2.slider("Order flow threshold (%)", 0, 50, int(cfg["OF_MIN_PCT"]), 5)
        cfg["ORB_MINUTES"] = s3.select_slider("Opening range (minutes)", [15, 30, 45, 60], int(cfg["ORB_MINUTES"]))
        cfg["NO_NEW_TRADES_AFTER"] = s3.select_slider("No new trades after", ["13:30", "14:00", "14:30", "15:00"],
                                                      cfg["NO_NEW_TRADES_AFTER"])
        st.caption("5 conditions: BUY = price above VWAP, EMA 9 above 21, RSI 55-75, buying order flow, "
                   "above the opening-range high. SELL = the mirror (below VWAP, EMA 9 below 21, RSI 25-45, "
                   "selling flow, below the opening-range low).")
    b1, b2 = st.columns(2)
    go = b1.button("⚡ Scan F&O now", type="primary", width="stretch")
    go_bt = b2.button("🧪 F&O Backtest (last ~60 days)", width="stretch")
    if go or go_bt:
        with st.status("Scanning F&O intraday...", expanded=True) as status:
            try:
                bar = st.progress(0.0, text="Downloading intraday prices...")

                def _p(done, total, left):
                    bar.progress(done / total if total else 1.0,
                                 text=f"Downloading intraday prices: {done}/{total}"
                                      + (f" · about {left:.0f}s left" if left and done < total else ""))
                res, tr = fno.run(cfg, picked, log=st.write, progress=_p)
                summ = fno.summarize(tr, cfg)
                os.makedirs(OUT_DIR, exist_ok=True)
                xl = _excel(res, tr, summ)
                with open(os.path.join(OUT_DIR, f"RAJ_fno_{cfg['INTERVAL']}_{datetime.now():%Y-%m-%d_%H%M}.xlsx"),
                          "wb") as fh:
                    fh.write(xl)
                st.session_state.fno = {"res": res, "tr": tr, "summ": summ, "xl": xl, "show_bt": bool(go_bt),
                                        "cfg": cfg, "when": datetime.now().strftime("%d %b %Y, %I:%M %p"),
                                        "source": scr.source_label()}
                status.update(label="F&O scan finished", state="complete", expanded=False)
            except Exception as e:
                status.update(label="F&O scan failed", state="error", expanded=True)
                st.error(str(e))
    oi_page.render(lots)
    out = st.session_state.get("fno")
    if not out:
        st.info("Press **⚡ Scan F&O now**. Run it during market hours (9:30 AM to 2:30 PM) for live setups.")
        return
    res, tr, summ = out["res"], out["tr"], out["summ"]
    if res.empty:
        st.info("No data.")
        return
    today = tr[tr["_day"] == tr["_day"].max()] if not tr.empty else tr
    k = st.columns(5)
    k[0].metric("🟢 BUY now", int((res["Signal"] & (res["Side"] == "BUY")).sum()))
    k[1].metric("🔴 SELL now", int((res["Signal"] & (res["Side"] == "SELL")).sum()))
    k[2].metric("Today's signals", len(today))
    k[3].metric("Today: target / stop", f"{int((today['Status'] == 'Target hit').sum()) if len(today) else 0} / "
                                        f"{int((today['Status'] == 'Stop-loss hit').sum()) if len(today) else 0}")
    k[4].metric("Data up to", res["Time"].iloc[0])
    st.caption(f"📡 Data source: **{out.get('source', 'Yahoo')}** · scanned {out.get('when', '')}")
    d1, d2, d3, _ = st.columns([1, 1, 1.2, 0.8])
    d1.download_button("⬇️ Download F&O Excel", out["xl"], file_name=f"RAJ_fno_{datetime.now():%Y-%m-%d}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    try:
        if out.get("pdf") is None:
            out["pdf"] = scr.share_pdf(*_report(res))
        d2.download_button("📄 Download PDF (to send)", out["pdf"], file_name=f"RAJ_fno_{datetime.now():%Y-%m-%d_%H%M}.pdf",
                           mime="application/pdf")
    except Exception as e:
        d2.caption(f"PDF not available: {e}")
    sig_syms = [str(x) for x in res.loc[res["Signal"], "Symbol"]]
    sel = [x for x in sig_syms if st.session_state.get(PICK + x)]
    try:
        if sel:
            d3.download_button(f"📄 PDF of {len(sel)} selected",
                               scr.share_pdf(*_report(res[res["Symbol"].astype(str).isin(sel)])), type="primary",
                               file_name=f"RAJ_fno_selected_{datetime.now():%Y-%m-%d_%H%M}.pdf",
                               mime="application/pdf", help="Sirf tick kiye hue: " + ", ".join(sel))
        else:
            d3.button("📄 PDF of selected (0)", disabled=True, key="fpick_none",
                      help="Neeche har setup card par '📄 Select for PDF' tick karo, phir yahan se PDF lo.")
            d3.caption("☑️ Card par tick karo → sirf wahi PDF mein")
    except Exception as e:
        d3.caption(f"PDF not available: {e}")
    if out["show_bt"]:
        with st.container(border=True):
            _backtest_view(tr, summ, out["cfg"]["INTERVAL"])
    sig = res[res["Signal"]]
    st.subheader("⚡ Intraday setups right now")
    if sig.empty:
        st.info("Abhi koi symbol 5/5 conditions pass nahi karta, isliye koi setup nahi dikhaya. "
                "Agle candle par dobara Scan karo.")
        near = res[res["Side"] != "-"].head(6)
        if not near.empty:
            with st.expander("👀 Sirf dekhne ke liye: closest ones (signal NAHI hai, trade mat lo)"):
                _cards(near, "(not yet a signal)")
    else:
        keys = [PICK + str(x) for x in sig["Symbol"]]
        p1, p2, p3 = st.columns([1, 1, 4])
        p1.button("☑️ Select all", key="fpick_all", on_click=_set_picks, args=(keys, True), width="stretch")
        p2.button("✖ Clear", key="fpick_clear", on_click=_set_picks, args=(keys, False), width="stretch")
        p3.caption(f"📄 Client ko bhejne ke liye: card ke neeche **Select for PDF** tick karo, phir upar "
                   f"**PDF of selected** dabao. Abhi selected: **{len(sel)}**")
        _cards(sig, pick=True)
    t1, t2, t3 = st.tabs([f"🎯 Today's signals ({len(today)})", "📋 All F&O symbols", "📜 All past trades"])
    with t1:
        if today.empty:
            st.write("No signals today yet.")
        else:
            v = today.drop(columns="_day").iloc[::-1]
            st.dataframe(v.style.map(theme.cell(lambda s: SIDE_CSS.get(s, "")), subset=["Side"]).map(_status_css, subset=["Status"])
                         .format(precision=2, na_rep="-"), hide_index=True, width="stretch")
    with t2:
        st.dataframe(res.style.map(theme.cell(lambda s: SIDE_CSS.get(s, "")), subset=["Side"]).format(precision=2, na_rep="-"),
                     hide_index=True, width="stretch")
    with t3:
        if not tr.empty:
            st.dataframe(tr.drop(columns="_day").iloc[::-1].style.map(theme.cell(lambda s: SIDE_CSS.get(s, "")), subset=["Side"])
                         .map(_status_css, subset=["Status"]).format(precision=2, na_rep="-"),
                         hide_index=True, width="stretch", height=400)
