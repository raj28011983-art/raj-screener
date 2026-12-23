"""RAJ Screener: open interest section of the F&O Intraday page."""
import altair as alt
import pandas as pd
import streamlit as st

import oi
import theme

CALL, PUT, INK = "#eb6834", "#2a78d6", "#8A8F98"
BUILD_CSS = {"BUY": "background-color:#C6EFCE;color:#006100;font-weight:700",
             "SELL": "background-color:#FFC7CE;color:#9C0006;font-weight:700"}
FAIL_CHAIN = ("**Kya karein:** apne PC par ho to internet check karke 1 minute baad dobara dabao. Online (Streamlit) "
              "link par ho to NSE aksar block karta hai: app ke Settings > Secrets mein Dhan ki details daalo "
              "(tarika HOSTING.md mein). Baaki F&O page normal chalega.")
FAIL_BUILDUP = ("**Kya karein:** buildup sirf NSE se aata hai (Dhan se nahi), isliye online link par shayad na chale. "
                "Apne PC wale RAJ Screener par try karo.")


@st.cache_data(ttl=60, show_spinner=False)
def _chain(symbol, yahoo, expiry):
    return oi.fetch_chain(symbol, yahoo, expiry)


@st.cache_data(ttl=60, show_spinner=False)
def _oi_change():
    return oi.fetch_oi_change()


def _build_css(v):
    return theme.paint(BUILD_CSS.get(oi.BUILDUP.get(v, ("-",))[0], ""))


def _short(v):
    for size, unit in ((1e7, " Cr"), (1e5, " L"), (1e3, "K")):
        if abs(v) >= size:
            return f"{v / size:,.1f}{unit}"
    return f"{v:,.0f}"


def _level(v):
    return f"{v:,.0f}" if v else "-"


def _chart(ch, a, col, title):
    i = int((ch["df"]["strike"] - a["spot"]).abs().values.argmin())
    d = ch["df"].iloc[max(0, i - 10):i + 11]
    long = pd.concat([pd.DataFrame({"Strike": d["strike"], "Side": s, "OI": d[f"{p}_{col}"]})
                      for s, p in (("Call", "ce"), ("Put", "pe"))])
    long["Strike"] = long["Strike"].map(lambda v: f"{v:g}")
    order = [f"{v:g}" for v in d["strike"]]
    bars = alt.Chart(long).mark_bar(cornerRadiusEnd=3).encode(
        x=alt.X("Strike:N", sort=order, title=None, axis=alt.Axis(labelAngle=-60, labelOverlap=True)),
        xOffset=alt.XOffset("Side:N", scale=alt.Scale(paddingInner=0.1)),
        y=alt.Y("OI:Q", title=None, axis=alt.Axis(format="~s", tickCount=5, gridOpacity=0.4)),
        color=alt.Color("Side:N", scale=alt.Scale(domain=["Call", "Put"], range=[CALL, PUT]),
                        legend=alt.Legend(orient="top", title=None)),
        tooltip=["Strike", "Side", alt.Tooltip("OI:Q", format=",.0f", title=title)])
    near = alt.Chart(pd.DataFrame({"Strike": [f"{ch['df']['strike'].iat[i]:g}"], "t": ["Price yahan"]}))
    rule = near.mark_rule(color=INK, strokeDash=[4, 4]).encode(x=alt.X("Strike:N", sort=order))
    text = near.mark_text(color=INK, dy=-6, fontSize=12).encode(x=alt.X("Strike:N", sort=order),
                                                                y=alt.value(0), text="t:N")
    return (bars + rule + text).properties(height=270, title=title)


def _chain_view(ch):
    a = oi.analyse(ch)
    m = st.columns(4)
    m[0].metric(f"{ch['symbol']} price", f"{a['spot']:,.2f}")
    m[1].metric("PCR (Put / Call OI)", f"{a['pcr']:.2f}" if pd.notna(a["pcr"]) else "-",
                help="1.2 se upar: put writers zyada (bullish side). 0.8 se neeche: call writers zyada (bearish side).")
    m[2].metric("OI support", _level(a["support"]), help="Price ke neeche sabse zyada Put OI wali strike")
    m[3].metric("OI resistance", _level(a["resistance"]), help="Price ke upar sabse zyada Call OI wali strike")
    icon = {"Bullish": "🟢", "Bearish": "🔴"}.get(a["bias"], "⚪")
    st.markdown(f"{icon} **OI bias: {a['bias']}** · Max pain **{_level(a['max_pain'])}** · Aaj sabse zyada naya OI: "
                f"Call **{_level(a['ce_writing'])}**, Put **{_level(a['pe_writing'])}** · OI change: "
                f"Call **{_short(a['ce_chg'])}**, Put **{_short(a['pe_chg'])}**")
    if a["sideways"]:
        st.warning("⛔ **Sideways ka khatra:** OI support aur resistance bahut paas hain (price ke 0.5% ke andar). "
                   "Aise time trade se bachna behtar ho sakta hai.")
    c1, c2 = st.columns(2)
    c1.altair_chart(_chart(ch, a, "oi", "Open interest by strike"), width="stretch")
    c2.altair_chart(_chart(ch, a, "chg", "OI change today by strike"), width="stretch")
    with st.expander("📋 Strike-wise table"):
        st.dataframe(oi.strike_table(ch, a).style.map(_build_css, subset=["Call buildup"]).map(
            theme.cell(lambda v: BUILD_CSS.get({"BUY": "SELL", "SELL": "BUY"}.get(oi.BUILDUP.get(v, ("-",))[0]), "")),
            subset=["Put buildup"]).format(precision=2, thousands=","), hide_index=True, width="stretch")
        st.caption("Rang underlying ke hisaab se hai: hara = price ke liye bullish, laal = bearish "
                   "(isliye Put mein long buildup laal hai).")
    st.caption(f"📡 OI source: **{ch['source']}** · expiry {ch['expiry']:%d %b %Y} · data time {ch['time'] or '-'}. "
               "OI change pichle din ke close se hai. Support / resistance sirf OI ka andaza hai, pakka level nahi.")


def _chain_tab(lots):
    c1, c2, c3 = st.columns([1.4, 1.4, 1], vertical_alignment="bottom")
    symbol = c1.selectbox("Symbol", list(lots["Symbol"]), key="oi_symbol",
                          index=int((lots["Symbol"] == "NIFTY").values.argmax()))
    chains = st.session_state.setdefault("oi_chains", {})
    known, failed = chains.get(symbol), False
    expiry = c2.selectbox("Expiry", known["expiries"], format_func=lambda d: f"{d:%d %b %Y}",
                          key=f"oi_expiry_{symbol}") if known else None
    if not known:
        c2.caption("Expiry: sabse nazdeek wali (load ke baad badal sakte ho)")
    if c3.button("📊 OI load / refresh", type="primary", width="stretch") or (known and expiry != known["expiry"]):
        with st.spinner(f"{symbol} ka option chain aa raha hai..."):
            try:
                yahoo = lots.loc[lots["Symbol"] == symbol, "Yahoo"].iat[0]
                chains[symbol] = _chain(symbol, yahoo, expiry)
            except oi.OIError as e:
                st.error(f"{e}\n\n{FAIL_CHAIN}")
                failed = True
                if known:
                    st.caption(f"Neeche purana data hai ({known['time']}).")
            else:
                if not known:
                    st.rerun()          # now the expiry list is known
    if chains.get(symbol):
        _chain_view(chains[symbol])
    elif not failed:
        st.info("👆 **OI load / refresh** dabao, tab OI dikhega.")


def _buildup_tab():
    out = st.session_state.get("fno")
    if not out:
        st.info("Pehle upar **⚡ Scan F&O now** chalao (All F&O chuno), phir yahan buildup dekho.")
        return
    if st.button("🔥 Buildup load / refresh", type="primary"):
        try:
            df, when = _oi_change()
            st.session_state.oi_change = {"df": df, "time": when}
        except oi.OIError as e:
            st.error(f"{e}\n\n{FAIL_BUILDUP}")
    got = st.session_state.get("oi_change")
    if not got:
        return
    d = oi.add_buildup(out["res"], got["df"])
    if d.empty:
        st.info("Scan kiye hue symbols NSE ki OI list mein nahi mile. **All F&O** scan karke dekho.")
        return
    cols = st.columns(4)
    names = [n for n in oi.BUILDUP if oi.BUILDUP[n][0] != "-"]
    for c, n in zip(cols, names):
        c.metric(n, int((d["Buildup"] == n).sum()), help=oi.BUILDUP[n][1])
    pick = st.segmented_control("Dikhao", ["Sab"] + names, default="Sab", key="oi_build_pick") or "Sab"
    v = d if pick == "Sab" else d[d["Buildup"] == pick]
    st.dataframe(v.style.map(_build_css, subset=["Buildup"]).map(theme.cell(lambda s: BUILD_CSS.get(s, "")), subset=["Supports"])
                 .format({"Price": "{:,.2f}", "Day %": "{:+.2f}", "OI change %": "{:+.2f}"}, na_rep="-"),
                 hide_index=True, width="stretch", height=380)
    st.caption(f"OI time: {got['time'] or '-'} (NSE, futures + options milakar) · price scan ke time ka: "
               f"{out.get('when', '')}. Dono ka time alag ho to dobara scan aur refresh karo.")


def card_note(r):
    """OI line for one setup card, from whatever OI is already loaded ('' if none)."""
    sym, lines = str(r["Symbol"]), []
    got = st.session_state.get("oi_change")
    if got and pd.notna(r.get("Day %")):
        hit = got["df"][got["df"]["Symbol"] == sym]
        if len(hit):
            ch = float(hit["OI change %"].iat[0])
            b = oi.buildup(r["Day %"], ch, oi.PRICE_FLAT_PCT, oi.OI_FLAT_PCT)
            side = oi.BUILDUP[b][0]
            lines.append(("✅" if side == r["Side"] else "⚪" if side == "-" else "⚠️", f"{b} (OI {ch:+.1f}%)"))
    chain = st.session_state.get("oi_chains", {}).get(sym)
    if chain:
        lines += [("✅" if ok else "⚠️", t) for ok, t in oi.trade_check(r, oi.analyse(chain))]
    return "".join(f'<div style="font-size:14px;color:#333">{i} {t}</div>' for i, t in lines)


BOX_CSS = """<style>
.st-key-oi_box {border:3px solid #F5B301 !important; border-radius:14px; background:var(--card); padding:0 14px 14px;
                overflow:hidden; box-shadow:0 4px 14px rgba(245,179,1,.25);}
.oi-head {background:linear-gradient(100deg,#0F1F3D,#1F4E9C); margin:0 -14px 4px; padding:12px 18px;
          border-bottom:3px solid #F5B301;}
.oi-head b {color:#F5B301; font-size:22px; font-weight:800;}
.oi-head span {color:#fff; font-size:14px; display:block;}
</style>"""


def render(lots):
    with st.container(border=True, key="oi_box"):
        st.markdown(BOX_CSS + '<div class="oi-head"><b>📊 Open Interest (OI)</b>'
                    '<span>PCR · OI support / resistance · max pain · long / short buildup</span></div>',
                    unsafe_allow_html=True)
        t1, t2 = st.tabs(["📊 Option chain", "🔥 Buildup (sab F&O)"])
        with t1:
            _chain_tab(lots)
        with t2:
            _buildup_tab()
        st.caption("OI sirf confirmation ke liye hai. Entry, stop-loss, target aur 5/5 rule isse nahi badalte, aur "
                   "backtest mein OI shamil nahi hai. Educational tool, investment advice nahi.")
