"""
RAJ Screener: F&O intraday module.

Scans NSE F&O stocks and indices on 5 / 15 minute candles for intraday BUY (long) and
SELL (short) setups using session VWAP, an order-flow estimate, RSI, EMA 9/21 and the
opening range. Gives Entry, Stop-loss, Target, lots and an ATM option idea.

DATA LIMITS (free Yahoo data): prices are the cash-market underlying, used as a proxy for
futures (futures trade at a small premium/discount). No option-chain prices, no real order flow (it is
estimated from candles). OI is separate (oi.py): confirmation only, not used in signals or backtest. Index volume is often missing on Yahoo; then
VWAP falls back to a time-weighted average. Intraday data is delayed and only ~60 days back.

Screening aid only, not investment advice.
"""
import math
import os

import numpy as np
import pandas as pd

import nse_screener as scr

FNO_CONFIG = {
    "INTERVAL": "15m",               # 5m or 15m
    "HISTORY": "59d",                # Yahoo keeps ~60 days of 5/15 min data
    "ORB_MINUTES": 15,               # opening range = first 15 minutes (9:15-9:30)
    "EMA_FAST": 9, "EMA_SLOW": 21,
    "RSI_PERIOD": 14,
    "RSI_BUY_MIN": 55, "RSI_BUY_MAX": 75,     # longs: momentum but not overbought
    "RSI_SELL_MIN": 25, "RSI_SELL_MAX": 45,   # shorts: mirror
    "OF_BARS": 6,                    # order flow over the last 6 candles
    "OF_MIN_PCT": 10,                # >= +10% buying / <= -10% selling
    "OF_STRONG_PCT": 25,             # strong flow: enter at market
    "ATR_PERIOD": 14,
    "ENTRY_PULLBACK_ATR": 0.3,       # else limit on a pullback toward VWAP
    "ENTRY_VALID_BARS": 3,
    "ATR_STOP_MULT": 1.5,
    "TARGET_R": 2.0,
    "CAPITAL": 500_000,
    "RISK_PCT": 1.0,
    "NO_NEW_TRADES_AFTER": "14:30",  # no fresh entries late in the day
    "SQUARE_OFF": "15:15",           # exit everything by 3:15 PM
    "MIN_PASS": 5,                   # conditions needed for a signal (of 5)
    "COST_PCT": 0.05,                # intraday futures round-trip cost, % of price
}

INDEX_YAHOO = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "FINNIFTY": "NIFTY_FIN_SERVICE.NS",
               "MIDCPNIFTY": "NIFTY_MID_SELECT.NS", "NIFTYNXT50": "^NSMIDCP"}
INDEX_STRIKE_STEP = {"NIFTY": 50, "BANKNIFTY": 100, "FINNIFTY": 50, "MIDCPNIFTY": 25, "NIFTYNXT50": 100}
LOTS_FILE = "fno_lots.csv"
NSE_LOTS_PATH = "content/fo/fo_mktlots.csv"
DISCLAIMER = ("F&O intraday: prices are the underlying (futures proxy), delayed; order flow is ESTIMATED from "
              "candles; option prices and OI are not used in the signals. Lot sizes from NSE list, check before trading. Not advice.")


# ---------------------------------------------------------------------------
# F&O list + lot sizes
# ---------------------------------------------------------------------------
def refresh_lots(timeout=8):
    """Download NSE's current F&O lot-size list into fno_lots.csv. Returns count or 0."""
    import io
    import urllib.request
    here = os.path.dirname(os.path.abspath(__file__))
    for host in scr.NSE_HOSTS:
        try:
            req = urllib.request.Request(host + NSE_LOTS_PATH, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = pd.read_csv(io.StringIO(r.read().decode("utf-8")), dtype=str)
            d.columns = [c.strip().upper() for c in d.columns]
            d = d.apply(lambda c: c.str.strip())
            months = [c for c in d.columns if c not in ("UNDERLYING", "SYMBOL") and c]

            def lot(row):
                for m in months:
                    v = row.get(m)
                    if isinstance(v, str) and v.replace(".", "").isdigit():
                        return int(float(v))
                return None
            d["Lot"] = d.apply(lot, axis=1)
            d = d[d["SYMBOL"].notna() & ~d["SYMBOL"].str.upper().eq("SYMBOL")].dropna(subset=["Lot"])
            out = d[["SYMBOL", "UNDERLYING", "Lot"]].rename(columns={"SYMBOL": "Symbol", "UNDERLYING": "Name"})
            out["Lot"] = out["Lot"].astype(int)
            if len(out) > 50:
                out.to_csv(os.path.join(here, LOTS_FILE), index=False)
                return len(out)
        except Exception:
            pass
    return 0


def load_lots():
    """DataFrame Symbol, Name, Lot, Yahoo, Kind (Index/Stock)."""
    here = os.path.dirname(os.path.abspath(__file__))
    d = pd.read_csv(os.path.join(here, LOTS_FILE), dtype={"Symbol": str, "Name": str})
    d["Symbol"] = d["Symbol"].str.strip()
    d["Kind"] = np.where(d["Symbol"].isin(list(INDEX_YAHOO)), "Index", "Stock")
    d = d[(d["Kind"] == "Stock") | d["Symbol"].isin(list(INDEX_YAHOO))]
    d["Yahoo"] = [INDEX_YAHOO.get(s, f"{s}.NS") for s in d["Symbol"]]
    return d.reset_index(drop=True)


def strike_step(symbol, price):
    if symbol in INDEX_STRIKE_STEP:
        return INDEX_STRIKE_STEP[symbol]
    for lim, step in ((100, 1), (250, 2.5), (500, 5), (1000, 10), (2500, 20), (5000, 50)):
        if price < lim:
            return step
    return 100


# ---------------------------------------------------------------------------
# Indicators
# ---------------------------------------------------------------------------
def _hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def add_intraday(df, cfg):
    """Session VWAP, order flow estimate, RSI, EMAs, ATR, opening range and BUY/SELL signals."""
    df = df.copy()
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"].fillna(0)
    day = df.index.normalize()
    mins = df.index.hour * 60 + df.index.minute
    df["day"] = day
    df["mins"] = mins
    tp = (h + l + c) / 3
    vol_ok = v.groupby(day).transform("sum") > 0
    w = v.where(vol_ok, 1.0)                     # no volume (indices on Yahoo): time-weighted
    df["vwap"] = (tp * w).groupby(day).cumsum() / w.groupby(day).cumsum()
    df["vwap_is_twap"] = ~vol_ok
    rng = (h - l).replace(0, np.nan)
    clv = (((c - l) - (h - c)) / rng).fillna(0)
    n = cfg["OF_BARS"]
    df["flow_pct"] = (clv * w).rolling(n).sum() / w.rolling(n).sum() * 100
    df["ema_f"] = c.ewm(span=cfg["EMA_FAST"], adjust=False).mean()
    df["ema_s"] = c.ewm(span=cfg["EMA_SLOW"], adjust=False).mean()
    df["rsi"] = scr.rsi(c, cfg["RSI_PERIOD"])
    df["atr"] = scr.atr(df, cfg["ATR_PERIOD"])
    orb_end = 9 * 60 + 15 + cfg["ORB_MINUTES"]
    in_orb = mins < orb_end
    df["or_high"] = h.where(in_orb).groupby(day).transform("max")
    df["or_low"] = l.where(in_orb).groupby(day).transform("min")
    after_orb = mins >= orb_end
    # conditions
    df["b_vwap"], df["s_vwap"] = c > df["vwap"], c < df["vwap"]
    df["b_ema"], df["s_ema"] = df["ema_f"] > df["ema_s"], df["ema_f"] < df["ema_s"]
    df["b_rsi"] = df["rsi"].between(cfg["RSI_BUY_MIN"], cfg["RSI_BUY_MAX"])
    df["s_rsi"] = df["rsi"].between(cfg["RSI_SELL_MIN"], cfg["RSI_SELL_MAX"])
    df["b_flow"], df["s_flow"] = df["flow_pct"] >= cfg["OF_MIN_PCT"], df["flow_pct"] <= -cfg["OF_MIN_PCT"]
    df["b_orb"] = after_orb & (c > df["or_high"])
    df["s_orb"] = after_orb & (c < df["or_low"])
    df["b_pass"] = df[["b_vwap", "b_ema", "b_rsi", "b_flow", "b_orb"]].sum(axis=1)
    df["s_pass"] = df[["s_vwap", "s_ema", "s_rsi", "s_flow", "s_orb"]].sum(axis=1)
    can_enter = after_orb & (mins <= _hm(cfg["NO_NEW_TRADES_AFTER"]))
    df["buy"] = can_enter & (df["b_pass"] >= cfg["MIN_PASS"]) & (df["b_pass"] > df["s_pass"])
    df["sell"] = can_enter & (df["s_pass"] >= cfg["MIN_PASS"]) & (df["s_pass"] > df["b_pass"])
    return df


def plan(side, close, vwap, atr_v, flow, cfg):
    """Entry / stop / target for one side. Returns (entry, type, stop, target)."""
    k = 1 if side == "BUY" else -1
    if k * flow >= cfg["OF_STRONG_PCT"]:
        entry, et = close, "Market (strong flow)"
    else:
        cand = close - k * cfg["ENTRY_PULLBACK_ATR"] * atr_v
        entry = max(vwap, cand) if k == 1 else min(vwap, cand)
        et = "Limit on pullback to VWAP zone"
    stop = entry - k * cfg["ATR_STOP_MULT"] * atr_v
    target = entry + k * cfg["TARGET_R"] * abs(entry - stop)
    return entry, et, stop, target


def lots_for(entry, stop, lot, cfg):
    risk_lot = abs(entry - stop) * lot
    if not lot or risk_lot <= 0 or math.isnan(risk_lot):
        return 0, 0.0
    n = int(cfg["CAPITAL"] * cfg["RISK_PCT"] / 100 // risk_lot)
    return n, n * risk_lot


def follow(d, i, side, entry, stop, target, cfg):
    """Fill the entry (within ENTRY_VALID_BARS, same day) and manage to stop / target /
    square-off. Returns dict with status, fill/exit times and prices."""
    k = 1 if side == "BUY" else -1
    o, h, l, c = (d[x].values for x in ("Open", "High", "Low", "Close"))
    days, mins, idx = d["day"].values, d["mins"].values, d.index
    n, sq = len(d), _hm(cfg["SQUARE_OFF"])
    fb = None
    if entry == c[i]:
        fb, fpx = i, c[i]
    else:
        for j in range(i + 1, min(i + 1 + cfg["ENTRY_VALID_BARS"], n)):
            if days[j] != days[i] or mins[j] >= sq:
                break
            if (k == 1 and l[j] <= entry) or (k == -1 and h[j] >= entry):
                fb, fpx = j, (min(o[j], entry) if k == 1 else max(o[j], entry))
                break
    if fb is None:
        last_day = days[i] == days[-1]
        waiting = last_day and i + cfg["ENTRY_VALID_BARS"] >= n - 1
        return {"Status": "Waiting for entry" if waiting else "Entry not filled", "fb": None, "j": i,
                "Fill": np.nan, "Exit": np.nan}
    for j in range(fb + 1, n):
        if days[j] != days[fb]:
            return {"Status": "Square-off 3:15", "fb": fb, "j": j - 1, "Fill": fpx, "Exit": c[j - 1]}
        if mins[j] >= sq:
            return {"Status": "Square-off 3:15", "fb": fb, "j": j, "Fill": fpx, "Exit": o[j]}
        if (k == 1 and l[j] <= stop) or (k == -1 and h[j] >= stop):
            return {"Status": "Stop-loss hit", "fb": fb, "j": j, "Fill": fpx, "Exit": stop}
        if (k == 1 and h[j] >= target) or (k == -1 and l[j] <= target):
            return {"Status": "Target hit", "fb": fb, "j": j, "Fill": fpx, "Exit": target}
    return {"Status": "Open", "fb": fb, "j": n - 1, "Fill": fpx, "Exit": c[-1]}


# ---------------------------------------------------------------------------
# Scan + backtest
# ---------------------------------------------------------------------------
def scan(data, lots_df, cfg, with_history=True):
    """data: {yahoo ticker: OHLCV}. Returns (latest table, today's signals, all past trades)."""
    meta = lots_df.set_index("Yahoo")
    rows, trades = [], []
    for t, df in data.items():
        if t not in meta.index or len(df) < 40:
            continue
        m = meta.loc[t]
        sym, lot = m["Symbol"], int(m["Lot"])
        d = add_intraday(df, cfg)
        # every signal (one trade at a time per stock, per day)
        if with_history:
            i, n = 0, len(d)
            while i < n:
                side = "BUY" if d["buy"].iat[i] else "SELL" if d["sell"].iat[i] else None
                if side is None or any(math.isnan(x) for x in (d["atr"].iat[i], d["vwap"].iat[i])):
                    i += 1
                    continue
                e, et, sl, tg = plan(side, d["Close"].iat[i], d["vwap"].iat[i], d["atr"].iat[i],
                                     d["flow_pct"].iat[i], cfg)
                f = follow(d, i, side, e, sl, tg, cfg)
                k = 1 if side == "BUY" else -1
                pnl = k * (f["Exit"] / f["Fill"] - 1) * 100 - cfg["COST_PCT"] if f["fb"] is not None else np.nan
                risk = abs(e - sl)
                trades.append({
                    "Symbol": sym, "Side": side, "Signal time": d.index[i].strftime("%Y-%m-%d %H:%M"),
                    "Entry": round(e, 2), "Entry type": et, "Stop-loss": round(sl, 2), "Target": round(tg, 2),
                    "Status": f["Status"], "Filled at": round(f["Fill"], 2) if f["fb"] is not None else np.nan,
                    "Exit time": d.index[f["j"]].strftime("%H:%M") if f["fb"] is not None
                    and f["Status"] != "Open" else "-",
                    "Exit / now": round(f["Exit"], 2) if f["fb"] is not None else round(d["Close"].iat[f["j"]], 2),
                    "P&L %": round(pnl, 2) if f["fb"] is not None else np.nan,
                    "R": round(k * (f["Exit"] - f["Fill"]) / risk, 2) if f["fb"] is not None and risk > 0 else np.nan,
                    "Lot": lot, "_day": d["day"].iat[i],
                })
                i = max(f["j"], i) + 1
        last = d.iloc[-1]
        side = ("BUY" if last["b_pass"] > last["s_pass"] else "SELL" if last["s_pass"] > last["b_pass"]
                else "-")
        passed = int(max(last["b_pass"], last["s_pass"]))
        ps = side if side != "-" else "BUY"
        e, et, sl, tg = plan(ps, last["Close"], last["vwap"], last["atr"],
                             last["flow_pct"] if pd.notna(last["flow_pct"]) else 0, cfg)
        nl, rk = lots_for(e, sl, lot, cfg)
        step = strike_step(sym, last["Close"])
        atm = round(round(last["Close"] / step) * step, 2)
        p = "b" if ps == "BUY" else "s"
        prev = d.loc[d["day"] < last["day"], "Close"]
        day_chg = (last["Close"] / prev.iat[-1] - 1) * 100 if len(prev) else np.nan
        rows.append({
            "Symbol": sym, "Kind": m["Kind"], "Signal": bool(last["buy"] or last["sell"]),
            "Side": side, "Conditions passed": f"{passed}/5", "_passed": passed,
            "Entry": round(e, 2), "Entry type": et, "Stop-loss": round(sl, 2), "Target": round(tg, 2),
            "Lot size": lot, "Lots": nl, "Risk (Rs)": round(rk, 0),
            "Option idea": f"{sym} {atm:g} {'CE' if ps == 'BUY' else 'PE'} (ATM, check premium)",
            "Price": round(last["Close"], 2), "Day %": round(day_chg, 2), "VWAP": round(last["vwap"], 2),
            "VWAP type": "TWAP (no volume)" if last["vwap_is_twap"] else "VWAP",
            "Order flow %": round(last["flow_pct"], 1) if pd.notna(last["flow_pct"]) else np.nan,
            "RSI": round(last["rsi"], 1), "EMA 9>21": bool(last["ema_f"] > last["ema_s"]),
            "OR high": round(last["or_high"], 2), "OR low": round(last["or_low"], 2),
            "VWAP ok": bool(last[f"{p}_vwap"]), "EMA ok": bool(last[f"{p}_ema"]), "RSI ok": bool(last[f"{p}_rsi"]),
            "Flow ok": bool(last[f"{p}_flow"]), "ORB ok": bool(last[f"{p}_orb"]),
            "Time": d.index[-1].strftime("%d %b %H:%M"),
        })
    res = pd.DataFrame(rows)
    if not res.empty:
        res = res.sort_values(["Signal", "_passed"], ascending=False).drop(columns="_passed").reset_index(drop=True)
    tr = pd.DataFrame(trades)
    return res, tr


def summarize(tr, cfg):
    """Backtest summary from the trade list (filled trades only)."""
    if tr is None or tr.empty:
        return {}
    f = tr[tr["Filled at"].notna() & ~tr["Status"].isin(["Open"])]
    out = {"Signals": len(tr), "Entry not filled": int((tr["Status"] == "Entry not filled").sum()),
           "Trades": len(f)}
    if len(f):
        out.update({
            "Win rate %": round((f["P&L %"] > 0).mean() * 100, 1),
            "Avg R": round(f["R"].mean(), 2), "Total R": round(f["R"].sum(), 1),
            f"Total return % (risk {cfg['RISK_PCT']:g}%/trade)": round(f["R"].sum() * cfg["RISK_PCT"], 1),
            "Target hit": int((f["Status"] == "Target hit").sum()),
            "Stop-loss hit": int((f["Status"] == "Stop-loss hit").sum()),
            "Square-off 3:15": int((f["Status"] == "Square-off 3:15").sum()),
            "BUY trades": int((f["Side"] == "BUY").sum()), "SELL trades": int((f["Side"] == "SELL").sum()),
            "Days": int(f["_day"].nunique()),
        })
    return out


def run(cfg, symbols=None, log=print, fetch=None, progress=None):
    """Download intraday data for the F&O list (or given symbols) and scan."""
    lots = load_lots()
    if symbols:
        lots = lots[lots["Symbol"].isin(symbols)]
    fetch = fetch or scr.fetch_data
    log(f"Downloading {cfg['INTERVAL']} data for {len(lots)} F&O symbols ({cfg['HISTORY']})...")
    try:
        data = fetch(list(lots["Yahoo"]), cfg["HISTORY"], cfg["INTERVAL"], progress=progress)
    except TypeError:          # a fetch function without progress support
        data = fetch(list(lots["Yahoo"]), cfg["HISTORY"], cfg["INTERVAL"])
    log(f"Got data for {len(data)}. Scanning...")
    if not data:
        raise RuntimeError("No intraday data downloaded. Check your internet connection.")
    return scan(data, lots, cfg)


def analyse_intraday(symbol, cfg, interval="15m", fetch=None, capital=None, risk_pct=None):
    """Intraday view of ONE stock (any NSE stock, F&O or not) for the Search box.
    Returns dict: row (latest levels), d (indicator frame), trades (all past intraday signals),
    today (today's signals), summary (backtest), lot (F&O lot or None), qty, risk."""
    c = dict(cfg, INTERVAL=interval)
    if capital is not None:
        c["CAPITAL"] = capital
    if risk_pct is not None:
        c["RISK_PCT"] = risk_pct
    symbol = symbol.upper().replace(".NS", "").strip()
    lots = load_lots()
    hit = lots[lots["Symbol"] == symbol]
    lot = int(hit["Lot"].iat[0]) if len(hit) else None
    kind = hit["Kind"].iat[0] if len(hit) else "Stock"
    yahoo = INDEX_YAHOO.get(symbol, f"{symbol}.NS")
    fetch = fetch or scr.fetch_data
    data = fetch([yahoo], c["HISTORY"], interval)
    df = data.get(yahoo) if data else None
    if df is None or len(df) < 40:
        raise RuntimeError(f"No {interval} intraday data for {symbol} (Yahoo keeps about 60 days; Dhan more). "
                           "Market closed / new listing / check internet.")
    meta = pd.DataFrame([{"Symbol": symbol, "Name": symbol, "Lot": 1, "Kind": kind, "Yahoo": yahoo}])
    res, tr = scan({yahoo: df}, meta, c)            # lot 1 => 'Lots' = cash quantity
    row = res.iloc[0].to_dict()
    qty, risk = int(row.pop("Lots")), float(row.pop("Risk (Rs)"))
    row.pop("Lot size", None)
    cap = int(c["CAPITAL"] // row["Entry"]) if row["Entry"] > 0 else 0
    capped = qty > cap                              # risk-based qty needs more money than the capital
    if capped:
        qty, risk = cap, round(cap * abs(row["Entry"] - row["Stop-loss"]), 0)
    if lot is None:
        row.pop("Option idea", None)
    else:
        row["Lots (F&O)"], row["Risk F&O (Rs)"] = lots_for(row["Entry"], row["Stop-loss"], lot, c)
    d = add_intraday(df, c)
    last_day = d["day"].iat[-1]
    today = tr[tr["_day"] == last_day] if not tr.empty else tr
    return {"row": row, "d": d, "trades": tr, "today": today, "summary": summarize(tr, c),
            "lot": lot, "qty": qty, "risk": risk, "capped": capped, "cfg": c, "day": last_day}
