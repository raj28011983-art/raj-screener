"""RAJ Screener: 💎 Fundamental page (BSE + NSE cash): Buffett-style quality + Graham's margin of safety."""
import html
import io
from datetime import datetime

import pandas as pd
import streamlit as st

import fundamentals as fun
import nse_screener as scr
import theme

PICK = "fundpick_"
FIRST_CARDS = 12
CSS = """<style>
.fc {background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 14px; margin-bottom: 6px;}
.fc.best {border: 2px solid var(--accent);}
.fc-tag {display: inline-block; background: var(--warn-bg); color: var(--warn); border-radius: 8px; padding: 3px 10px;
  font-weight: 700; font-size: 13px; margin-bottom: 8px;}
.fc-top {display: flex; justify-content: space-between; align-items: flex-start; gap: 10px;}
.fc-sym {font-size: 20px; font-weight: 800; color: var(--ink); overflow-wrap: anywhere; line-height: 1.25;}
.fc-name {font-size: 13px; color: var(--muted); line-height: 1.35;}
.fc-score {background: var(--soft); color: var(--ink); border-radius: 10px; padding: 4px 10px; font-weight: 800;
  font-size: 17px; white-space: nowrap; text-align: center;}
.fc-score small {display: block; font-size: 11px; font-weight: 600; color: var(--muted);}
.fc-vals {display: flex; gap: 8px; margin: 12px 0 6px;}
.fc-vals > div {flex: 1; min-width: 0; background: var(--soft); border-radius: 10px; padding: 7px 10px;}
.fc-vals span {display: block; font-size: 12px; color: var(--muted);}
.fc-vals b {font-size: 18px; color: var(--ink); white-space: nowrap;}
.fc-mos {border-radius: 10px; padding: 7px 10px; font-size: 14px; font-weight: 700; margin-bottom: 10px;}
.fc-h {font-size: 12px; font-weight: 700; color: var(--muted); margin: 8px 0 4px;}
.fc-grid {display: grid; grid-template-columns: 1fr 1fr; gap: 6px;}
.fc-chk {border-radius: 8px; padding: 5px 9px; font-size: 12px; line-height: 1.3; min-width: 0;}
.fc-chk b {display: block; font-size: 14px; overflow-wrap: anywhere;}
.fc-grid .wide {grid-column: 1 / -1;}
.ok {background: var(--good-bg); color: var(--good);} .no {background: var(--bad-bg); color: var(--bad);}
.na {background: var(--none-bg); color: var(--muted);}
.fc-foot {font-size: 13px; color: var(--muted); margin-top: 10px; line-height: 1.5;}
.fc-warn {font-size: 13px; color: var(--warn); margin-top: 6px; line-height: 1.4;}
@media (max-width: 640px) {
  .st-key-fund_dl [data-testid="stHorizontalBlock"], .st-key-fund_sel [data-testid="stHorizontalBlock"] {gap: 8px;}
  .st-key-fund_dl [data-testid="stColumn"], .st-key-fund_sel [data-testid="stColumn"] {
    min-width: calc(50% - 8px) !important; flex: 1 1 calc(50% - 8px) !important;}
  .st-key-fund_dl [data-testid="stColumn"]:last-child {min-width: 100% !important;}
  .st-key-fund_sel [data-testid="stColumn"]:last-child {display: none;}
}
</style>"""


def _has(x):
    return x is not None and pd.notna(x)


def _rs(x):
    return "-" if not _has(x) else f"₹{x:,.0f}" if x >= 1000 else f"₹{x:,.2f}"


def _card(r, cfg):
    def chk(key, label):
        cls, mark = {True: ("ok", "✔"), False: ("no", "✘")}.get(r[key], ("na", "–"))
        cls += " wide" if key == "v_mos" else ""
        return f'<div class="fc-chk {cls}">{mark} {label}<b>{fun.check_text(r, key)}</b></div>'
    mos = r["MoS"]
    if not _has(mos):
        line = '<div class="fc-mos na">Fair value nahi nikala</div>'
    elif mos >= 0:
        line = (f'<div class="fc-mos {"ok" if r["v_mos"] is True else "na"}">Fair value se {mos:.0f}% sasta '
                f'(chahiye {cfg["MOS_MIN"]:.0f}%+)</div>')
    else:
        line = f'<div class="fc-mos no">Fair value se {-mos:.0f}% mehnga</div>'
    esc = lambda s: html.escape(str(s))
    cap = f'Market cap ₹{r["MCap"] / 1e7:,.0f} Cr' if _has(r["MCap"]) else "Market cap -"
    year = f' · Accounts {r["Year"]:%b %Y}' if _has(r["Year"]) else ""
    return (
        f'<div class="fc{" best" if r["Best"] else ""}">'
        + ('<div class="fc-tag">⭐ Best combo: quality + sasta daam</div>' if r["Best"] else "")
        + f'<div class="fc-top"><div><div class="fc-sym">{esc(r["Symbol"])}</div><div class="fc-name">{esc(r["Name"])}<br>'
        f'{r["Exchange"]} · {esc(fun.SECTORS.get(r["Sector"], r["Sector"]))}</div></div>'
        f'<div class="fc-score">{r["Score"]}/{fun.N_CHECKS}<small>checks</small></div></div>'
        f'<div class="fc-vals"><div><span>Price</span><b>{_rs(r["Price"])}</b></div>'
        f'<div><span>Fair value (andaza)</span><b>{_rs(r["Fair"])}</b></div></div>{line}'
        f'<div class="fc-h">QUALITY {r["Quality"]}/{len(fun.QUALITY)}</div><div class="fc-grid">'
        + "".join(chk(k, n) for k, n in fun.QUALITY) + "</div>"
        f'<div class="fc-h">DAAM {r["Value"]}/{len(fun.VALUE)}</div><div class="fc-grid">'
        + "".join(chk(k, n) for k, n in fun.VALUE) + "</div>"
        f'<div class="fc-foot">Graham number {_rs(r["Graham"])} · Growth value {_rs(r["GrowthValue"])}<br>'
        f'{cfg["MOS_MIN"]:.0f}% margin wala daam: <b>{_rs(r["SafePrice"])}</b><br>{cap}{year}</div>'
        + "".join(f'<div class="fc-warn">⚠️ {esc(w)}</div>' for w in r["Warnings"]) + "</div>")


def _set_picks(keys, value):
    for k in keys:
        st.session_state[k] = value


PDF_LAYOUT = [("Stock", 40, "L", lambda x: str(x["Symbol"]), None),
              ("Price (₹)", 26, "R", lambda x: _rs(x["Price"])[1:], None),
              ("Fair value (₹)", 30, "R", lambda x: _rs(x["Fair"])[1:] if _has(x["Fair"]) else "-", (31, 78, 156)),
              ("Margin", 21, "R", lambda x: f"{x['MoS']:+.0f}%" if _has(x["MoS"]) else "-", (46, 125, 50)),
              ("ROE", 20, "R", lambda x: f"{x['ROE']:.0f}%" if _has(x["ROE"]) else "-", None),
              ("P/E", 20, "R", lambda x: f"{x['PE']:.1f}" if _has(x["PE"]) else "-", None),
              ("Score", 20, "C", lambda x: f"{x['Score']}/{fun.N_CHECKS}", None)]
NOTE_EN = "Fair value is a rough estimate from Graham's formulas, not a price target or a buy recommendation."


def _pdf(df):
    note = [f"{n[:52]} · {e} · {fun.SECTORS.get(s, s)}" + (" · Best combo" if b else "")
            for n, e, s, b in zip(df["Name"], df["Exchange"], df["Sector"], df["Best"])]
    return scr.share_pdf(df.assign(Note=note), "Fundamental screen · BSE + NSE cash",
                         f"Business quality + margin of safety · {datetime.now():%d %b %Y}", NOTE_EN, layout=PDF_LAYOUT)


def _excel(df):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame([["⚠️ " + scr.SEBI_NOTE_HI], [scr.SEBI_NOTE_EN], [NOTE_EN]], columns=["Disclaimer"]).to_excel(
            xw, sheet_name="Disclaimer", index=False)
        xw.sheets["Disclaimer"].column_dimensions["A"].width = 120
        fun.table(df).to_excel(xw, sheet_name="Fundamental", index=False)
        ws = xw.sheets["Fundamental"]
        ws.freeze_panes = "B2"
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 34 if col[0].value in ("Company", "Dhyan dein") else 14
    return buf.getvalue()


def _rules():
    cfg = dict(fun.FUND_CONFIG)
    with st.expander("⚙️ Rules badlo (dobara scan ki zaroorat nahi)"):
        a, b, c = st.columns(3)
        cfg["ROE_MIN"] = a.slider("ROE kam se kam (%)", float(fun.PRE_ROE), 30.0, cfg["ROE_MIN"], 1.0)
        cfg["ROCE_MIN"] = a.slider("ROCE kam se kam (%)", 5.0, 30.0, cfg["ROCE_MIN"], 1.0)
        cfg["DE_MAX"] = a.slider("Debt/Equity isse kam", 0.1, 2.0, cfg["DE_MAX"], 0.1)
        cfg["GROWTH_MIN"] = b.slider("Sales aur profit growth (% har saal)", 0.0, 25.0, cfg["GROWTH_MIN"], 1.0,
                                     help="3-4 saal ki average growth, aur pichle saal se kam nahi hona chahiye.")
        cfg["CFO_MIN"] = b.slider("Operating cash flow / profit", 0.3, 1.5, cfg["CFO_MIN"], 0.1,
                                  help="0.8 = ₹100 profit par kam se kam ₹80 asli cash aaya.")
        cfg["MOS_MIN"] = b.slider("Margin of safety (%)", 0.0, 50.0, cfg["MOS_MIN"], 5.0,
                                  help="Price fair value se itna neeche hona chahiye.")
        cfg["GROWTH_CAP"] = c.slider("Fair value mein growth ki limit (%)", 0.0, 15.0, cfg["GROWTH_CAP"], 1.0)
        cfg["BOND_YIELD"] = c.slider("AAA bond yield (%)", 6.0, 10.0, cfg["BOND_YIELD"], 0.1,
                                     help="Graham formula mein lagta hai. 7.5% ek andaza hai, aaj ka rate daal sakte ho.")
        cfg["MIN_CHECKS"] = c.slider(f"Kam se kam checks ({fun.N_CHECKS} mein se)", 1, fun.N_CHECKS, cfg["MIN_CHECKS"])
    return cfg


def _how(cfg):
    with st.expander("📖 Ye screen kaise kaam karti hai"):
        st.markdown(f"""
**Quality (Buffett style), 6 check:** ROE {cfg['ROE_MIN']:.0f}%+ · ROCE {cfg['ROCE_MIN']:.0f}%+ · Debt/Equity {cfg['DE_MAX']:g} se kam ·
sales aur profit {cfg['GROWTH_MIN']:.0f}%+ har saal badhe aur pichle saal se kam na ho · operating cash flow profit ka {cfg['CFO_MIN']:g}x+

**Daam (Graham), 3 check:** price fair value se {cfg['MOS_MIN']:.0f}%+ neeche · P/E sector ke median se kam · P/B sector ke median se kam

**Fair value** = in dono ka average:
- Graham number = √(22.5 × EPS × book value)
- Growth value = EPS × (8.5 + 2 × growth) × 4.4 ÷ bond yield (growth zyada se zyada {cfg['GROWTH_CAP']:.0f}% maani hai)

**⭐ Best combo** = quality ke saare 6 check + margin of safety + P/E ya P/B mein se ek sector se sasta.

**Banks / NBFC** ke liye ROCE, Debt/Equity aur cash flow ka matlab nahi banta, isliye wo Best combo nahi ban sakte.
Data Yahoo Finance ka hai. Sector Yahoo ke hisaab se hai, 11 bade group.""")


def _scan_controls(cfg):
    a, b, c = st.columns([1.3, 1, 1])
    exch = a.segmented_control("Exchange", ["NSE + BSE", "Sirf NSE", "Sirf BSE"], default="NSE + BSE", key="fund_exch",
                               help="NSE + BSE: dono par listed company ek hi baar (NSE wali) dikhegi, saath mein "
                                    "sirf BSE wali companies bhi.") or "NSE + BSE"
    cap = b.selectbox("Company size (market cap)", [100, 500, 1000, 5000, 20000], index=1,
                      format_func=lambda v: f"₹{v:,} Cr se badi", help="Chhoti company mein risk zyada hota hai.")
    deep = c.selectbox("Kitni companies gehrai se check", [100, 200, 400, 800], index=1,
                       help="Sabse sasti companies pehle. Zyada = zyada samay, aur Yahoo rok sakta hai.")
    fin = st.checkbox("🏦 Banks / NBFC bhi shamil karo", key="fund_fin")
    names = {"NSE + BSE": ("NSE", "BSE"), "Sirf NSE": ("NSE",), "Sirf BSE": ("BSE",)}
    go = st.button("💎 Fundamental scan", type="primary", width="stretch")
    refresh = st.checkbox("Accounts naye download karo (warna 7 din purane tak chalte hain)", key="fund_refresh")
    if not go:
        return
    failed = ""
    with st.status("Fundamental scan chal raha hai...", expanded=True) as status:
        bar = st.progress(0.0, text="Shuru...")

        def prog(text, done):
            bar.progress(done, text=text)
        try:
            st.session_state.fund = fun.scan(names[exch], cap, deep, fin, cfg, refresh, prog, st.write)
            status.update(label="Fundamental scan poora hua", state="complete", expanded=False)
        except Exception as e:
            status.update(label="Fundamental scan nahi ho paya", state="error")
            failed = f"**Fundamental scan nahi ho paya.** Karan: {e}"
    if failed:              # outside the status box, which closes itself and would hide it
        st.error(failed)


def _search(cfg, medians):
    with st.expander("🔎 Ek stock check karo (NSE ya BSE)"):
        a, b = st.columns([3, 1], vertical_alignment="bottom")
        text = a.text_input("Symbol", placeholder="jaise TCS, ITC, ya BSE ke liye TCS.BO")
        if b.button("Check", key="fund_check", type="primary", width="stretch") and text.strip():
            st.session_state.pop("fund_one", None)
            with st.spinner(f"{text.strip().upper()} ke accounts aa rahe hain..."):
                try:
                    st.session_state.fund_one = fun.check_one(text)
                except Exception as e:
                    st.error(str(e))
        one = st.session_state.get("fund_one")
        if one:
            r = fun.evaluate({**one, "medians": medians}, cfg).iloc[0]
            st.markdown(_card(r, cfg), unsafe_allow_html=True)
            if not medians:
                st.caption("Sector se tulna ke liye pehle ek baar Fundamental scan chalao.")


def _downloads(shown, picked):
    c1, c2, c3 = st.container(key="fund_dl").columns(3)
    name = f"RAJ_fundamental_{datetime.now():%Y-%m-%d}"
    c1.download_button("⬇️ Excel", _excel(shown), file_name=name + ".xlsx", width="stretch",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    try:
        c2.download_button("📄 PDF (to send)", _pdf(shown.head(40)), file_name=name + ".pdf",
                           mime="application/pdf", width="stretch")
        if len(picked):
            c3.download_button(f"📄 PDF of {len(picked)} selected", _pdf(picked), file_name=name + "_selected.pdf",
                               mime="application/pdf", type="primary", width="stretch")
        else:
            c3.button("📄 PDF of selected (0)", disabled=True, key="fund_pick_none", width="stretch",
                      help="Card ke neeche '📄 Select for PDF' tick karo.")
    except Exception as e:
        c2.caption(f"PDF not available: {e}")


def _results(raw, cfg):
    df = fun.evaluate(raw, cfg)
    if df.empty:
        st.info("Is scan mein koi company nahi mili. Company size kam karke dekho.")
        return
    enough = df[df["Score"] >= cfg["MIN_CHECKS"]]
    k = st.columns(4)
    k[0].metric("⭐ Best combo", int(df["Best"].sum()))
    k[1].metric(f"{cfg['MIN_CHECKS']}+ checks pass", len(enough))
    k[2].metric("Gehrai se check", raw["deep"])
    k[3].metric("Kul companies", f"{raw['universe']:,}")
    st.caption(f"Scan: {raw['when']:%d %b %Y, %I:%M %p} · {' + '.join(raw['exchanges'])} · ₹{raw['min_mcap_cr']:,} Cr se badi · "
               "Data: Yahoo Finance")
    if raw["could"] > raw["deep"]:
        st.warning(f"{raw['could']} companies itni sasti hain ki Best combo ban sakti thin, par sirf {raw['deep']} ke accounts "
                   "check hue. **Kitni companies gehrai se check** badhakar dobara scan karo.")
    if raw["failed"]:
        st.warning(f"{raw['failed']} companies ke accounts nahi mile, wo list mein nahi hain. {raw['error']}")
    if raw.get("list_date"):
        st.info(f"Yahoo ne is server ko poori list nahi di, isliye EPS aur book value app ki apni list "
                f"({raw['list_date']:%d %b %Y}) ke hain. "
                + (f"⚠️ {raw['old_prices']} companies ka aaj ka price nahi mila, unka price bhi usi din ka hai."
                   if raw["old_prices"] else "Price aaj ke hain."))
    if raw["missing_parts"]:
        st.warning("Yahoo se kuch sector ki list nahi mili, isliye result adhoora hai. Thodi der baad dobara scan karo.")

    views = {"⭐ Best combo": df[df["Best"]], f"{cfg['MIN_CHECKS']}+ checks": enough,
             "Quality 6/6": df[df["Quality"] == len(fun.QUALITY)], "Sab": df}
    names = list(views)
    default = names[0] if len(views[names[0]]) else names[1]
    # rule-dependent label, so remember the position and not the text
    view = st.segmented_control("Dikhao", range(len(names)), default=names.index(default),
                                format_func=lambda i: f"{names[i]} ({len(views[names[i]])})", key="fund_view")
    shown = views[names[view if view is not None else names.index(default)]]
    sectors = sorted(shown["Sector"].unique())
    pick_s = st.multiselect("Sector (khali = sab)", sectors, format_func=lambda s: fun.SECTORS.get(s, s),
                            placeholder="Sab sector")
    if pick_s:
        shown = shown[shown["Sector"].isin(pick_s)]
    if shown.empty:
        st.info("Abhi koi stock in saare rules par khara nahi utarta. Achhi quality aur sasta daam ek saath kam hi milta hai. "
                f"**{names[1]}** dekho, ya upar Rules mein margin of safety kam karo.")
        return
    picked = shown[[bool(st.session_state.get(PICK + y)) for y in shown["Yahoo"]]]
    _downloads(shown, picked)
    n = st.session_state.get("fund_n", FIRST_CARDS)
    vis = shown.head(n)
    keys = [PICK + y for y in vis["Yahoo"]]
    p1, p2, _ = st.container(key="fund_sel").columns([1, 1, 3])
    p1.button("☑️ Select all", key="fund_all", on_click=_set_picks, args=(keys, True), width="stretch")
    p2.button("✖ Clear", key="fund_clear", on_click=_set_picks, args=([PICK + y for y in shown["Yahoo"]], False),
              width="stretch")
    t1, t2 = st.tabs(["🗂️ Cards", "📋 Table"])
    with t1:
        for i in range(0, len(vis), 3):
            cols = st.columns(3)
            for c, (_, r) in zip(cols, vis.iloc[i:i + 3].iterrows()):
                c.markdown(_card(r, cfg), unsafe_allow_html=True)
                c.checkbox("📄 Select for PDF", key=PICK + r["Yahoo"])
        if len(shown) > n and st.button(f"Aur dikhao ({len(shown) - n} baaki)", width="stretch"):
            st.session_state.fund_n = n + FIRST_CARDS
            st.rerun()
    with t2:
        t = fun.table(shown)
        st.dataframe(t.style.format(precision=2, thousands=",", na_rep="-"), hide_index=True, width="stretch",
                     column_config={"Symbol": st.column_config.Column(pinned=True)})


def render():
    st.markdown(CSS, unsafe_allow_html=True)
    st.subheader("💎 Fundamental: BSE + NSE cash")
    st.caption("Achhi company (Buffett style quality) + sasta daam (Graham ka margin of safety). Lambe samay ke liye, "
               "intraday ya swing ke liye nahi. " + fun.DISCLAIMER)
    cfg = _rules()
    _scan_controls(cfg)
    if "fund" not in st.session_state:
        st.session_state.fund = fun.load_last()
    raw = st.session_state.fund
    _search(cfg, raw["medians"] if raw else {})
    _how(cfg)
    if raw:
        _results(raw, cfg)
    else:
        st.info("**💎 Fundamental scan** dabao. Pehli baar kuch minute lagte hain, agli baar jaldi hota hai.")
