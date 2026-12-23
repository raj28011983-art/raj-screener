#!/usr/bin/env python3
"""
RAJ Screener: NSE short-term (swing) stock screener: Nifty 500, Nifty 50 or the whole NSE cash market.

Finds stocks in an uptrend that are breaking out on strong volume, ranks them by
momentum / relative strength, and suggests an ATR-based stop-loss, a target and a
position size. Writes a ranked Excel file each run. Optional simple backtest.

    pip install yfinance pandas numpy openpyxl
    python nse_screener.py                 # screen today, write Excel
    python nse_screener.py --backtest      # also backtest the rules (slower)
    python nse_screener.py --capital 500000 --risk 1.5

DISCLAIMER: a screening aid for research only, not investment advice. Data from
Yahoo Finance can be delayed or wrong. Check every chart and do your own analysis.
"""

import argparse
import math
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

# =============================================================================
# SETTINGS: change these to tune the screener
# =============================================================================
CONFIG = {
    # --- Universe ---
    "UNIVERSE": "nifty500",            # nifty500, allnse (whole NSE cash market), nifty50
    "UNIVERSE_URL": "https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
    "TICKERS_FILE": "tickers.txt",     # fallback: one NSE symbol per line (e.g. RELIANCE)
    "BENCHMARK": "^CRSLDX",            # Nifty 500 index on Yahoo; "^NSEI" = Nifty 50
    "BENCHMARK_INTRADAY": "^NSEI",     # intraday index data (Nifty 500 intraday is patchy)
    "TIMEFRAME": "D",                  # 15m, 30m, 1h, D (daily), W (weekly), M (monthly)
    # Yahoo limits: 15m/30m data only goes back ~60 days, 1h ~730 days.
    "HISTORY":          {"15m": "59d", "30m": "59d", "1h": "729d", "D": "2y", "W": "5y", "M": "max"},
    "BACKTEST_HISTORY": {"15m": "59d", "30m": "59d", "1h": "729d", "D": "5y", "W": "max", "M": "max"},
    # Indicator periods below are in bars of the chosen timeframe (20 weekly bars =
    # 20 weeks). Monthly charts have few bars, so monthly uses shorter periods:
    "TIMEFRAME_OVERRIDES": {
        "M": {"PRICE_ABOVE_SMA": 20, "FAST_SMA": 10, "SLOW_SMA": 20, "BREAKOUT_DAYS": 12},
    },

    # --- Trend filters ---
    "PRICE_ABOVE_SMA": 50,             # close > 50-DMA
    "FAST_SMA": 20,                    # 20-DMA ...
    "SLOW_SMA": 50,                    # ... above 50-DMA

    # --- Momentum filter ---
    "RSI_PERIOD": 14,
    "RSI_MIN": 40,
    "RSI_MAX": 60,

    # --- Dow Theory ---
    # Swing high/low = highest high / lowest low with DOW_PIVOT_BARS lower/higher candles on
    # each side. Dow buy = a higher low has formed AND price closes above the last swing high.
    "DOW_PIVOT_BARS": 3,
    "REQUIRE_DOW_BUY": False,          # True = a stock must also have a Dow buy to be a signal

    # --- VWAP and order flow (entry is planned from these) ---
    # VWAP: intraday = today's session VWAP; daily/weekly/monthly = VWAP of the last VWAP_BARS candles.
    # Order flow: free data has no tick-by-tick trades, so it is ESTIMATED from each candle:
    # volume x where the close sits in the candle's range (close near high = buyers in control).
    "VWAP_BARS": 20,
    "OF_BARS": 10,                     # order flow summed over the last 10 candles
    "OF_MIN_PCT": 10,                  # order flow >= +10% of volume = "Buying"
    "OF_STRONG_PCT": 25,               # >= +25% and above VWAP = strong: buy at market
    "ENTRY_PULLBACK_ATR": 0.5,         # else wait for a pullback: entry = max(VWAP, close - 0.5 ATR)
    "ENTRY_VALID_BARS": 3,             # a limit / buy-stop entry is valid for 3 candles
    "ENTRY_MODE": "vwap",              # "vwap" = planned VWAP/order-flow entry, "close" = buy at signal close
    "REQUIRE_VWAP": False,             # True = signal also needs close above VWAP
    "REQUIRE_FLOW": False,             # True = signal also needs buying order flow

    # --- Volume / breakout ---
    "VOL_AVG_DAYS": 20,
    "VOL_MULT": 1.5,                   # today's volume >= 1.5x 20-day average
    "BREAKOUT_DAYS": 20,               # close above highest high of previous 20 bars

    # --- Liquidity ---
    "MIN_TURNOVER_CR": 5.0,            # avg DAILY turnover, in crore rupees (all timeframes)
    "MIN_PRICE": 20.0,                 # skip penny stocks

    # --- Risk management ---
    "ATR_PERIOD": 14,
    "ATR_STOP_MULT": 2.0,              # stop = entry - 2 x ATR (use 1.5 for tighter)
    "TARGET_R": 2.0,                   # target = entry + 2 x risk
    "CAPITAL": 1_000_000,              # trading capital in rupees
    "RISK_PCT": 1.0,                   # risk per trade, % of capital (1-2 is typical)
    "MAX_POSITION_PCT": 20.0,          # cap any one position at this % of capital

    # --- Ranking weights (percentile ranks, summed) ---
    "RANK_WEIGHTS": {"ret_1m": 0.2, "ret_3m": 0.3, "ret_6m": 0.2, "rs_3m": 0.3},

    # --- Backtest ---
    "BT_MAX_HOLD_DAYS": 15,            # exit after this many bars if no stop/target
    "TRACK_BARS": 30,                  # signal tracker: show signals from the last 30 candles
    "BT_COST_PCT": 0.25,               # round-trip cost (brokerage+STT+slippage), % of price

    # --- Output ---
    "OUTPUT_DIR": "output",
    "WATCHLIST_SIZE": 30,              # how many near-misses to list
    "MIN_CRITERIA": 5,                 # show a stock only if it meets at least this many of the 8 criteria
    # important criteria that must ALWAYS pass (on top of the minimum count)
    # M (2026-12-17): any 5 of the 8 is enough, so nothing is compulsory by default
    "MUST_PASS": [],
}

# The 8 criteria counted for "Criteria met": (column, test, short name)
CRITERIA = [
    ("Trend", lambda v: bool(v), "Trend"),
    ("RSI ok", lambda v: bool(v), "RSI"),
    ("Volume ok", lambda v: bool(v), "Volume"),
    ("Breakout", lambda v: bool(v), "Breakout"),
    ("Liquid", lambda v: bool(v), "Liquidity"),
    ("Dow Buy", lambda v: v == "YES", "Dow buy"),
    ("Above VWAP", lambda v: bool(v), "VWAP"),
    ("Order flow", lambda v: v == "Buying", "Order flow"),
]
N_CRITERIA = len(CRITERIA)


def add_criteria(res):
    """Adds 'Criteria met' (how many of the 8 pass) and 'Missing' (which ones fail)."""
    if res is None or res.empty:
        return res
    res = res.copy()
    ok = pd.DataFrame({name: res[col].map(test) if col in res.columns else False
                       for col, test, name in CRITERIA}, index=res.index)
    res["Criteria met"] = ok.sum(axis=1).astype(int)
    res["Missing"] = ok.apply(lambda r: ", ".join(k for k, v in r.items() if not v) or "-", axis=1)
    return res


CRITERIA_NAMES = [name for _, _, name in CRITERIA]


def must_pass(cfg):
    """Important criteria that must always pass (MUST_PASS + any Require ticks)."""
    must = [n for n in cfg.get("MUST_PASS", []) if n in CRITERIA_NAMES]
    for key, name in (("REQUIRE_DOW_BUY", "Dow buy"), ("REQUIRE_VWAP", "VWAP"), ("REQUIRE_FLOW", "Order flow")):
        if cfg.get(key) and name not in must:
            must.append(name)
    return must


def min_criteria_mask(res, cfg):
    """Rows that pass every important (must-pass) criterion AND meet at least MIN_CRITERIA of the 8."""
    m = res["Criteria met"] >= int(cfg.get("MIN_CRITERIA", 5))
    must = set(must_pass(cfg))
    for col, test, name in CRITERIA:
        if name in must:
            m &= res[col].map(test).astype(bool) if col in res.columns else False
    if cfg.get("REQUIRE_DOW_BUY"):
        m &= res["Dow Buy"] == "YES"
    if cfg.get("REQUIRE_VWAP"):
        m &= res["Above VWAP"].astype(bool)
    if cfg.get("REQUIRE_FLOW"):
        m &= res["Order flow"] == "Buying"
    return m

# Columns that describe the trade, shown first and side by side
SIGNAL_COLS = ["Symbol", "Criteria met", "Missing", "All criteria", "Entry", "Entry type", "VWAP", "Order flow %", "Order flow", "Stop-loss", "Target", "Hold approx", "Dow Buy", "Risk/share", "Reward/share",
               "Reward:Risk", "Stop %", "Target %", "Qty", "Position (Rs)"]
# Entry blue, Stop-loss red, Target green (dark text/header, light fill)
LEVEL_COLOURS = {"Entry": ("1F4E9C", "DDEBF7"), "Stop-loss": ("C00000", "FCE4E4"),
                 "Target": ("2E7D32", "E2EFDA")}

DISCLAIMER = ("Screening aid only, not investment advice. Data from Yahoo Finance may be "
              "delayed or wrong. Verify charts, news and results dates before trading.")

# SEBI note: added to every downloaded / shared Excel (not on screen)
SEBI_NOTE_HI = ("Yeh investment ya trading salah nahi hai. Entry, Target aur Stop-loss sirf educational purpose "
                "ke liye hain (SEBI rules ke anusaar). Apne SEBI-registered advisor se salah lein.")
SEBI_NOTE_EN = ("Not investment or trading advice. Entry, Target and Stop-loss are shared for educational purposes "
                "only (as per SEBI rules). Please consult your SEBI-registered adviser before investing.")
SEBI_NOTE = SEBI_NOTE_HI + " / " + SEBI_NOTE_EN


# =============================================================================
# Data
# =============================================================================
# Stock lists. "allnse" = every EQ-series stock on the NSE cash market (~2,000+);
# the liquidity filter then drops the thinly traded ones.
UNIVERSES = {
    "nifty500": {"name": "Nifty 500", "path": "content/indices/ind_nifty500list.csv",
                 "cache": "tickers.txt"},
    "allnse": {"name": "All NSE stocks (cash market)", "path": "content/equities/EQUITY_L.csv",
               "cache": "tickers_all_nse.txt"},
    "nifty50": {"name": "Nifty 50", "path": "content/indices/ind_nifty50list.csv",
                "cache": "tickers_nifty50.txt"},
}
NSE_HOSTS = ["https://archives.nseindia.com/", "https://nsearchives.nseindia.com/"]


NAMES_FILE = "nse_names.csv"     # symbol -> company name, for the search box
BUNDLED_LIST = "nse_equity_list.csv"   # copy of NSE's full equity list shipped with the app


def _save_names(df):
    """Remember company names from any NSE list we download (merged with earlier ones)."""
    try:
        col = next((c for c in df.columns if "COMPANY" in c), None)
        if not col:
            return
        new = dict(zip(df["SYMBOL"].astype(str).str.strip(), df[col].astype(str).str.strip()))
        names = load_names()
        names.update(new)
        here = os.path.dirname(os.path.abspath(__file__))
        pd.DataFrame(sorted(names.items()), columns=["Symbol", "Name"]).to_csv(
            os.path.join(here, NAMES_FILE), index=False)
    except Exception:
        pass


def load_names():
    """{symbol: company name} from nse_names.csv, plus bare symbols from any saved list."""
    here = os.path.dirname(os.path.abspath(__file__))
    names = {}
    for fname in (BUNDLED_LIST,):
        f = os.path.join(here, fname)
        if os.path.exists(f):
            try:
                df = pd.read_csv(f, dtype=str).fillna("")
                names.update(dict(zip(df["Symbol"].str.strip(), df["Name"].str.strip())))
            except Exception:
                pass
    for u in list(UNIVERSES.values()):
        f = os.path.join(here, u["cache"])
        if os.path.exists(f):
            with open(f) as fh:
                for l in fh:
                    sym = l.strip().upper()
                    if sym and not sym.startswith("#") and not names.get(sym):
                        names[sym] = ""
    f = os.path.join(here, NAMES_FILE)
    if os.path.exists(f):
        try:
            df = pd.read_csv(f, dtype=str).fillna("")
            names.update(dict(zip(df["Symbol"], df["Name"])))
        except Exception:
            pass
    return names


def refresh_names(timeout=8):
    """Fetch NSE's latest full equity list (all cash-market stocks) to update names and the
    'all NSE' list. Returns the number of stocks, or 0 if NSE could not be reached."""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        syms = _download_nse_list(UNIVERSES["allnse"]["path"], timeout=timeout)
        with open(os.path.join(here, UNIVERSES["allnse"]["cache"]), "w") as f:
            f.write("\n".join(syms) + "\n")
        return len(syms)
    except Exception:
        return 0


def resolve_symbol(text, names=None):
    """Typed text -> NSE symbol. Exact symbol first, then a company-name match
    ('tata consultancy' -> TCS), else the text itself as a symbol (tried on Yahoo anyway)."""
    t = text.split(" - ")[0].strip().upper()
    names = names if names is not None else load_names()
    if t.replace(" ", "") in names:
        return t.replace(" ", "")
    q = text.strip().lower()
    hits = [s for s, n in names.items() if n and q in n.lower()]
    if hits:
        return sorted(hits, key=lambda s: len(names[s]))[0]
    return t.replace(" ", "")


def analyse_stock(symbol, cfg, timeframe=None, data=None):
    """Full check of ONE stock (any NSE symbol, in a list or not): returns
    (row dict like the scan table, indicator DataFrame, list of its past signals)."""
    tf = parse_tf(timeframe or cfg.get("TIMEFRAME", "D"))
    cfg = config_for(cfg, tf)
    sym = symbol.strip().upper().replace(".NS", "")
    t = f"{sym}.NS"
    bench_t = cfg["BENCHMARK_INTRADAY"] if tf in INTRADAY else cfg["BENCHMARK"]
    if data is None:
        data = fetch_data([t, bench_t], cfg["HISTORY"][tf], INTRADAY.get(tf, "1d"))
    data = {k: resample(v, tf) for k, v in data.items()}
    bench = data.pop(bench_t, None)
    if t not in data:
        raise ValueError(f"No price data for {sym}. Check the NSE symbol (e.g. RELIANCE, TCS, HDFCBANK).")
    bench_close = bench["Close"] if bench is not None else None
    trades = []
    res = screen({t: data[t]}, cfg, bench_close, trades)
    if res.empty:
        raise ValueError(f"{sym}: not enough price history on this timeframe.")
    d = add_indicators(data[t], cfg, bench_close)
    return res.iloc[0].to_dict(), d, trades


def _download_nse_list(rel_path, timeout=20):
    import io
    import urllib.request
    err = None
    for host in NSE_HOSTS:
        try:
            req = urllib.request.Request(host + rel_path, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                df = pd.read_csv(io.StringIO(r.read().decode("utf-8")))
            df.columns = [c.strip().upper() for c in df.columns]
            if "SERIES" in df.columns:          # equity list: keep normal (EQ/BE) shares only
                df = df[df["SERIES"].astype(str).str.strip().isin(["EQ", "BE"])]
            _save_names(df)
            return df["SYMBOL"].dropna().astype(str).str.strip().tolist()
        except Exception as e:
            err = e
    raise RuntimeError(err)


def load_universe(cfg, tickers_file=None, log=print):
    """Symbols of the chosen universe from NSE (cached to a file), else from the cache
    file, else tickers.txt. Returns Yahoo tickers (.NS)."""
    here = os.path.dirname(os.path.abspath(__file__))
    u = UNIVERSES.get(cfg.get("UNIVERSE", "nifty500"), UNIVERSES["nifty500"])
    path = tickers_file or os.path.join(here, u["cache"])
    symbols = []
    if not tickers_file:
        try:
            symbols = _download_nse_list(u["path"])
            with open(path, "w") as f:            # cache it so later runs work offline
                f.write("\n".join(symbols) + "\n")
            log(f"Universe: {len(symbols)} {u['name']} symbols from NSE")
        except Exception as e:
            log(f"Could not download the {u['name']} list from NSE ({e}); using the saved list.")
            bundled = os.path.join(here, BUNDLED_LIST)
            if not os.path.exists(path) and u is UNIVERSES["allnse"] and os.path.exists(bundled):
                b = pd.read_csv(bundled, dtype=str)
                symbols = b[b["Series"].isin(["EQ", "BE"])]["Symbol"].str.strip().tolist()
                log(f"Using the built-in list of {len(symbols)} NSE stocks instead.")
            elif not os.path.exists(path):
                path = os.path.join(here, cfg["TICKERS_FILE"])
                log(f"No saved {u['name']} list yet, so using {os.path.basename(path)} instead.")
    if not symbols:
        if not os.path.exists(path):
            sys.exit(f"No ticker list. Create {path} with one NSE symbol per line.")
        with open(path) as f:
            symbols = [l.strip().upper() for l in f if l.strip() and not l.startswith("#")]
        log(f"Universe: {len(symbols)} symbols from {os.path.basename(path)}")
    return [s if s.endswith(".NS") or s.startswith("^") else f"{s}.NS" for s in symbols]


CACHE_TTL_MIN = {"1d": 30}            # minutes a downloaded price file stays fresh (intraday: 5)
_PERIOD_DAYS = {"y": 365, "d": 1, "mo": 31}


def _period_days(period):
    if period == "max":
        return 10 ** 6
    for suf, mult in (("mo", 31), ("y", 365), ("d", 1)):
        if period.endswith(suf):
            return int(float(period[:-len(suf)]) * mult)
    return 10 ** 6


def _cache_dir():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "cache")
    os.makedirs(d, exist_ok=True)
    return d


def _cache_file(t, interval):
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in t)
    return os.path.join(_cache_dir(), f"{interval}__{safe}.pkl")


def _cache_get(t, period, interval):
    """Cached prices if fresh and long enough; sliced to the requested period."""
    f = _cache_file(t, interval)
    try:
        if not os.path.exists(f):
            return None
        age_min = (datetime.now().timestamp() - os.path.getmtime(f)) / 60
        if age_min > CACHE_TTL_MIN.get(interval, 5):
            return None
        obj = pd.read_pickle(f)
        if obj["days"] < _period_days(period):
            return None
        df = obj["df"]
        days = _period_days(period)
        if days < 10 ** 6 and len(df):
            df = df[df.index >= df.index[-1] - pd.Timedelta(days=days)]
        return df
    except Exception:
        return None


def _cache_put(t, period, interval, df):
    try:
        pd.to_pickle({"df": df, "days": _period_days(period)}, _cache_file(t, interval))
    except Exception:
        pass


def clear_cache():
    import shutil
    shutil.rmtree(_cache_dir(), ignore_errors=True)


def fetch_data(tickers, period, interval="1d", progress=None, use_cache=True):
    """Download OHLCV. Returns {ticker: DataFrame[Open,High,Low,Close,Volume]}.
    Prices are kept on disk for a short time (30 min daily, 5 min intraday), so Backtest,
    Optimize and Search right after a scan don't download again.
    progress(done, total, seconds_left) is called after each batch."""
    import time as _time
    out, todo = {}, []
    for t in tickers:
        df = _cache_get(t, period, interval) if use_cache else None
        if df is not None:
            if len(df) > 60:
                out[t] = df
        else:
            todo.append(t)
    if out:
        print(f"  {len(out)} of {len(tickers)} from today's saved prices")
    n_cache, n_dhan, note = len(out), 0, ""
    if todo and DATA_SOURCE != "yahoo":         # Dhan first (if dhan_credentials.txt is set up)
        try:
            import dhan_data
            got, note = dhan_data.fetch(todo, period, interval, progress=progress)
        except Exception as e:
            got, note = {}, f"Dhan error ({type(e).__name__}) — Yahoo use kiya"
        for t, df in got.items():
            _cache_put(t, period, interval, df)
            if len(df) > 60:
                out[t] = df
        n_dhan = len(got)
        todo = [t for t in todo if t not in got]
        if got:
            print(f"  {n_dhan} from Dhan")
    if todo:
        import yfinance as yf
    batch, t0, total = 100, _time.time(), len(todo)
    for i in range(0, total, batch):
        chunk = todo[i:i + batch]
        print(f"  downloading {i + 1}-{i + len(chunk)} of {total}...")
        raw = yf.download(chunk, period=period, interval=interval, auto_adjust=True,
                          group_by="ticker", threads=True, progress=False)
        for t in chunk:
            try:
                df = raw[t] if len(chunk) > 1 else raw
                if isinstance(df.columns, pd.MultiIndex):
                    df = df.droplevel(0, axis=1) if t in df.columns.get_level_values(0) else df.droplevel(1, axis=1)
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
                if interval != "1d" and df.index.tz is not None:   # intraday: IST, no tz
                    df.index = df.index.tz_convert("Asia/Kolkata").tz_localize(None)
                if len(df):
                    _cache_put(t, period, interval, df)
                if len(df) > 60:
                    out[t] = df
            except Exception:
                pass
        if progress:
            done = min(i + batch, total)
            el = _time.time() - t0
            progress(done, total, el / done * (total - done) if done else None)
    _note_source(n_cache, n_dhan, len(todo), note)
    return out


DATA_SOURCE = "auto"      # "auto" = Dhan if dhan_credentials.txt works, else Yahoo; "yahoo" = always Yahoo


def _note_source(n_cache, n_dhan, n_yahoo, note):
    """Remember which source the last download used (shown in the app)."""
    try:
        import dhan_data
        L = dhan_data.LAST
    except Exception:
        return
    if n_dhan or n_yahoo:
        src = "Dhan" if n_dhan and not n_yahoo else ("Dhan + Yahoo" if n_dhan else "Yahoo")
    else:
        src = L.get("source", "Yahoo")            # everything from saved prices
    if DATA_SOURCE == "yahoo" and not note:
        note = "Yahoo chuna gaya hai (sidebar)"
    L.update(source=src, dhan=n_dhan, yahoo=n_yahoo, cache=n_cache, note=note)


def source_label():
    """Short text like 'Dhan' or 'Yahoo (Dhan token expire...)' for captions."""
    try:
        import dhan_data
        L = dhan_data.LAST
    except Exception:
        return "Yahoo"
    txt = L["source"]
    if L.get("note") and "Dhan" not in txt.split()[0]:
        txt += f" ({L['note']})"
    elif L.get("yahoo") and L.get("dhan"):
        txt += f" (Dhan {L['dhan']}, Yahoo {L['yahoo']})"
    return txt


TIMEFRAMES = ["15m", "30m", "1h", "D", "W", "M"]
TF_NAMES = {"15m": "15 min", "30m": "30 min", "1h": "1 hour",
            "D": "Daily", "W": "Weekly", "M": "Monthly"}
TF_SLUG = {"15m": "15min", "30m": "30min", "1h": "1hour", "D": "daily", "W": "weekly", "M": "monthly"}
INTRADAY = {"15m": "15m", "30m": "30m", "1h": "1h"}       # timeframe -> Yahoo interval
BARS_PER_DAY = {"15m": 25, "30m": 13, "1h": 7}            # NSE 9:15-15:30
# Momentum lookbacks in bars (short, mid, long) and their labels
RET_BARS = {"15m": (25, 125, 500), "30m": (13, 65, 260), "1h": (7, 35, 147),
            "D": (21, 63, 126), "W": (4, 13, 26), "M": (1, 3, 6)}
RET_LABELS = {"15m": ("1D", "1W", "1M"), "30m": ("1D", "1W", "1M"), "1h": ("1D", "1W", "1M"),
              "D": ("1M", "3M", "6M"), "W": ("1M", "3M", "6M"), "M": ("1M", "3M", "6M")}
DAYS_PER_BAR = {"D": 1, "W": 5, "M": 21}


def parse_tf(tf):
    """Accept '15m', '15min', 'daily', 'D', '1 hour' etc. Returns a key of TIMEFRAMES."""
    t = str(tf).lower().replace(" ", "")
    for k in ("15", "30"):
        if t.startswith(k):
            return f"{k}m"
    if t in ("1h", "1hour", "60m", "hourly", "h"):
        return "1h"
    if t[:1] in ("d", "w", "m"):
        return t[0].upper()
    raise ValueError(f"Unknown timeframe {tf}")


def ret_cols(tf):
    """Column names for the momentum returns and relative strength on this timeframe."""
    a, b, c = RET_LABELS[tf]
    return [f"{a} %", f"{b} %", f"{c} %", f"RS vs index {b}"]


def resample(df, tf):
    """Daily OHLCV -> weekly (week ending Friday) or monthly candles.
    The last candle is the current, unfinished week/month."""
    if tf == "D" or tf in INTRADAY:
        return df
    rule = "W-FRI" if tf == "W" else "ME"
    out = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min",
                                 "Close": "last", "Volume": "sum"}).dropna()
    return out


def config_for(cfg, tf):
    """Copy of cfg with the timeframe set and its overrides applied."""
    c = dict(cfg)
    c["TIMEFRAME"] = tf
    c.update(cfg.get("TIMEFRAME_OVERRIDES", {}).get(tf, {}))
    return c


# =============================================================================
# Indicators
# =============================================================================
def rsi(close, n):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def atr(df, n):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def dow_theory(df, n):
    """Dow Theory swings. A swing is only known n candles after it happens, so it is
    recorded on that later candle (no look-ahead). Returns last/previous swing high and low."""
    h, l = df["High"], df["Low"]
    win = 2 * n + 1
    ph = h.where(h == h.rolling(win, center=True).max()).shift(n)   # confirmed swing highs
    pl = l.where(l == l.rolling(win, center=True).min()).shift(n)   # confirmed swing lows
    out = pd.DataFrame(index=df.index)
    out["swing_high"] = ph.ffill()
    out["prev_swing_high"] = ph.dropna().shift(1).reindex(df.index).ffill()
    out["swing_low"] = pl.ffill()
    out["prev_swing_low"] = pl.dropna().shift(1).reindex(df.index).ffill()
    return out


def add_indicators(df, cfg, bench_close=None):
    """All indicators for one stock. Columns are built in a dict and joined once (much faster
    than adding ~40 columns one by one)."""
    tf = cfg.get("TIMEFRAME", "D")
    r1, r2, r3 = RET_BARS[tf]
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    x = {}
    x["sma_price"] = c.rolling(cfg["PRICE_ABOVE_SMA"]).mean()
    x["sma_fast"] = c.rolling(cfg["FAST_SMA"]).mean()
    x["sma_slow"] = c.rolling(cfg["SLOW_SMA"]).mean()
    x["rsi"] = rsi(c, cfg["RSI_PERIOD"])
    x["atr"] = atr(df, cfg["ATR_PERIOD"])
    if tf in INTRADAY:
        # intraday volume depends on time of day, so compare each bar with the same
        # time slot over the previous VOL_AVG_DAYS sessions
        slot = df.index.time
        x["vol_avg"] = v.groupby(slot).transform(
            lambda s_: s_.shift(1).rolling(cfg["VOL_AVG_DAYS"], min_periods=5).mean())
    else:
        x["vol_avg"] = v.shift(1).rolling(cfg["VOL_AVG_DAYS"]).mean()  # excludes today
    x["vol_ratio"] = v / x["vol_avg"]
    x["prior_high"] = h.shift(1).rolling(cfg["BREAKOUT_DAYS"]).max()
    if tf in INTRADAY:   # average DAILY turnover over ~20 sessions
        bpd = BARS_PER_DAY[tf]
        x["turnover_cr"] = (c * v).rolling(20 * bpd, min_periods=5 * bpd).mean() * bpd / 1e7
    else:
        x["turnover_cr"] = (c * v).rolling(max(20 // DAYS_PER_BAR[tf], 3)).mean() / 1e7 / DAYS_PER_BAR[tf]
    x["ret_1m"] = c.pct_change(r1) * 100      # short / mid / long momentum (see RET_LABELS)
    x["ret_3m"] = c.pct_change(r2) * 100
    x["ret_6m"] = c.pct_change(r3) * 100
    if bench_close is not None:
        bb = bench_close.reindex(df.index).ffill()
        x["rs_3m"] = x["ret_3m"] - bb.pct_change(r2) * 100
    else:
        x["rs_3m"] = x["ret_3m"]

    dw = dow_theory(df, cfg.get("DOW_PIVOT_BARS", 3))
    for k in dw.columns:
        x[k] = dw[k]
    hh = x["swing_high"] > x["prev_swing_high"]
    hl = x["swing_low"] > x["prev_swing_low"]
    lh = x["swing_high"] < x["prev_swing_high"]
    ll = x["swing_low"] < x["prev_swing_low"]
    x["dow_buy"] = hl & (c > x["swing_high"])          # higher low, then close above last swing high
    x["dow_trend"] = pd.Series(np.select([hh & hl, lh & ll], ["Up (HH+HL)", "Down (LH+LL)"], "Sideways"),
                               index=df.index)

    # VWAP
    tp = (h + l + c) / 3
    pv = tp * v
    if tf in INTRADAY:      # session VWAP, resets every day
        day = df.index.normalize()
        x["vwap"] = pv.groupby(day).cumsum() / v.groupby(day).cumsum().replace(0, np.nan)
    else:
        n = cfg.get("VWAP_BARS", 20)
        x["vwap"] = pv.rolling(n).sum() / v.rolling(n).sum().replace(0, np.nan)
    # order flow estimate: +1 = closed at the high (buyers), -1 = closed at the low (sellers)
    rng_ = (h - l).replace(0, np.nan)
    clv = (((c - l) - (h - c)) / rng_).fillna(0)
    m = cfg.get("OF_BARS", 10)
    x["flow_pct"] = (clv * v).rolling(m).sum() / v.rolling(m).sum().replace(0, np.nan) * 100
    x["flow_bar"] = clv * 100
    x["f_trend"] = (c > x["sma_price"]) & (x["sma_fast"] > x["sma_slow"])
    x["f_volume"] = x["vol_ratio"] >= cfg["VOL_MULT"]
    x["f_breakout"] = c > x["prior_high"]
    x["f_liquid"] = (x["turnover_cr"] >= cfg["MIN_TURNOVER_CR"]) & (c >= cfg["MIN_PRICE"])
    for k in ("f_vwap", "f_flow", "entry", "entry_type", "f_rsi", "signal"):   # filled by apply_rules
        x[k] = False
    out = pd.concat([df, pd.DataFrame(x, index=df.index)], axis=1)
    return apply_rules(out, cfg)


def apply_rules(df, cfg):
    """The parts that depend on tunable settings: RSI band, VWAP / order-flow requirements,
    entry plan, final signal. Cheap, so the optimizer can re-run it for each setting."""
    c = df["Close"]
    df["f_vwap"] = c > df["vwap"]
    df["f_flow"] = df["flow_pct"] >= cfg.get("OF_MIN_PCT", 10)
    if cfg.get("ENTRY_MODE", "vwap") == "close":      # simple: buy at the signal candle's close
        df["entry"] = c
        df["entry_type"] = "market"
    else:                                             # planned entry from VWAP + order flow
        strong = df["f_vwap"] & (df["flow_pct"] >= cfg.get("OF_STRONG_PCT", 25))
        pull = np.maximum(df["vwap"], c - cfg.get("ENTRY_PULLBACK_ATR", 0.5) * df["atr"])
        df["entry"] = np.where(~df["f_vwap"], df["vwap"], np.where(strong, c, pull))
        df["entry_type"] = np.select([~df["f_vwap"], strong], ["stop", "market"], "limit")
    df["f_rsi"] = df["rsi"].between(cfg["RSI_MIN"], cfg["RSI_MAX"])
    df["signal"] = df[["f_trend", "f_rsi", "f_volume", "f_breakout", "f_liquid"]].all(axis=1)
    if cfg.get("REQUIRE_DOW_BUY"):
        df["signal"] &= df["dow_buy"]
    if cfg.get("REQUIRE_VWAP"):
        df["signal"] &= df["f_vwap"]
    if cfg.get("REQUIRE_FLOW"):
        df["signal"] &= df["f_flow"]
    return df


ENTRY_TYPE_TEXT = {"market": "Buy now (strong buying above VWAP)",
                   "limit": "Limit: buy on dip to VWAP zone",
                   "stop": "Buy only above VWAP (buy-stop)"}


ENTRY_SHORT = {"market": "Buy now", "limit": "Dip to VWAP zone", "stop": "Above VWAP"}


def flow_label(pct, cfg):
    if pd.isna(pct):
        return "-"
    return "Buying" if pct >= cfg.get("OF_MIN_PCT", 10) else "Selling" if pct <= -cfg.get("OF_MIN_PCT", 10) else "Neutral"


def fill_entry(h, l, o, c, i, entry, etype, valid):
    """Did the planned entry fill after signal bar i? Returns (fill bar, fill price), or
    (None, 'not filled') / (None, 'waiting') if it didn't / can't be known yet."""
    if etype == "market":
        return i, c[i]
    n = len(c)
    for j in range(i + 1, min(i + 1 + valid, n)):
        if etype == "limit" and l[j] <= entry:
            return j, min(o[j], entry)
        if etype == "stop" and h[j] >= entry:
            return j, max(o[j], entry)
    return (None, "waiting") if i + valid >= n else (None, "not filled")


# =============================================================================
# Screen
# =============================================================================
def position_plan(close, atr_val, cfg):
    stop = close - cfg["ATR_STOP_MULT"] * atr_val
    risk_ps = close - stop
    if risk_ps <= 0 or math.isnan(risk_ps):
        return stop, np.nan, 0, 0.0
    qty_risk = cfg["CAPITAL"] * cfg["RISK_PCT"] / 100 / risk_ps
    qty_cap = cfg["CAPITAL"] * cfg["MAX_POSITION_PCT"] / 100 / close
    qty = int(max(0, math.floor(min(qty_risk, qty_cap))))
    target = close + cfg["TARGET_R"] * risk_ps
    return stop, target, qty, qty * close


HOLD_UNIT = {"15m": "candles", "30m": "candles", "1h": "candles", "D": "days", "W": "weeks", "M": "months"}


def follow_trade(h, l, o, c, start, stop, target, max_bars):
    """Walk forward from bar `start` until stop or target is touched (stop checked first,
    to be safe), or max_bars pass. Returns (status, exit bar, exit price)."""
    n = len(c)
    for j in range(start, min(start + max_bars, n)):
        if l[j] <= stop:
            return "Stop-loss hit", j, min(o[j], stop) if j > start else stop
        if h[j] >= target:
            return "Target hit", j, max(o[j], target) if j > start else target
    if start + max_bars <= n:
        j = start + max_bars - 1
        return "Time exit (no hit)", j, c[j]
    return "Open", n - 1, c[-1]


def track_signals(sym, d, cfg):
    """Every past signal of one stock (entry = signal candle's close, levels as on the
    cards) and what happened next. One trade at a time."""
    tf = cfg.get("TIMEFRAME", "D")
    d = d.dropna(subset=["sma_slow", "atr", "prior_high"])
    if d.empty:
        return []
    h, l, o, c = (d[k].values for k in ("High", "Low", "Open", "Close"))
    sig, a, idx, dow = d["signal"].values, d["atr"].values, d.index, d["dow_buy"].values
    ent, ety = d["entry"].values, d["entry_type"].values
    out, i, n = [], 0, len(d)
    while i < n:
        if not sig[i]:
            i += 1
            continue
        entry = ent[i]
        stop = entry - cfg["ATR_STOP_MULT"] * a[i]
        target = entry + cfg["TARGET_R"] * (entry - stop)
        fb, fpx = fill_entry(h, l, o, c, i, entry, ety[i], cfg.get("ENTRY_VALID_BARS", 3))
        if fb is None:
            status = "Entry not filled" if fpx == "not filled" else "Waiting for entry"
            j, px, entry_px = min(i + cfg.get("ENTRY_VALID_BARS", 3), n - 1), c[min(i + cfg.get("ENTRY_VALID_BARS", 3), n - 1)], entry
        elif fb == n - 1:
            status, j, px, entry_px = ("Open (new today)" if fb == i else "Open"), fb, c[fb], fpx
        else:
            entry_px = fpx
            status, j, px = follow_trade(h, l, o, c, fb + 1, stop, target, cfg["BT_MAX_HOLD_DAYS"])
        done = not (status.startswith("Open") or status.startswith("Waiting"))
        out.append({
            "Symbol": sym, "Signal date": fmt_time(idx[i], tf), "Entry": round(entry, 2),
            "Stop-loss": round(stop, 2), "Target": round(target, 2), "Status": status,
            "Exit date": fmt_time(idx[j], tf) if done else "-",
            "Entry type": ENTRY_SHORT.get(ety[i], ety[i]),
            "Filled at": round(entry_px, 2) if fb is not None else np.nan,
            "Exit / now price": round(px, 2), "Candles held": j - i,
            "P&L %": round((px / entry_px - 1) * 100, 2) if fb is not None else 0.0,
            "Dow Buy": "YES" if dow[i] else "no", "_bars_ago": n - 1 - i,
        })
        i = j + 1
    return out


def hold_estimate(trades, cfg):
    """Typical candles from signal to target, from every past signal that hit its target.
    Falls back to a rough guess (target distance in ATRs, squared) if there are too few."""
    tf = cfg.get("TIMEFRAME", "D")
    hits = [t["Candles held"] for t in trades if t["Status"] == "Target hit"]
    if len(hits) >= 10:
        est, basis = int(round(float(np.median(hits)))), f"median of {len(hits)} past target hits"
    else:
        k = cfg["ATR_STOP_MULT"] * cfg["TARGET_R"]
        est, basis = int(round(k * k / 2)), "rough estimate (few past signals)"
    est = max(1, min(est, cfg["BT_MAX_HOLD_DAYS"]))
    return est, f"~{est} {HOLD_UNIT[tf]} (max {cfg['BT_MAX_HOLD_DAYS']})", basis


def fmt_time(ts, tf):
    return ts.strftime("%Y-%m-%d %H:%M") if tf in INTRADAY else ts.date()


def screen(data, cfg, bench_close, trades=None):
    """Screen the last candle of every stock. If a list is passed as `trades`, every past
    signal and its outcome is appended to it (for the signal tracker / hold estimate)."""
    rows = []
    tf = cfg.get("TIMEFRAME", "D")
    rc = ret_cols(tf)
    for t, df in data.items():
        d = add_indicators(df, cfg, bench_close)
        if trades is not None:
            trades.extend(track_signals(t.replace(".NS", ""), d, cfg))
        last = d.iloc[-1]
        if pd.isna(last["sma_slow"]):
            continue
        entry = last["entry"] if pd.notna(last["entry"]) else last["Close"]
        stop, target, qty, value = position_plan(entry, last["atr"], cfg)
        rows.append({
            "Symbol": t.replace(".NS", ""),
            "Timeframe": TF_NAMES[cfg.get("TIMEFRAME", "D")],
            "Date": fmt_time(d.index[-1], tf),
            "Close": round(last["Close"], 2),
            "Signal": bool(last["signal"]),
            "Filters passed": sum(bool(last[k]) for k in ("f_trend", "f_rsi", "f_volume", "f_breakout", "f_liquid")),
            "Trend": bool(last["f_trend"]), "RSI ok": bool(last["f_rsi"]),
            "Volume ok": bool(last["f_volume"]), "Breakout": bool(last["f_breakout"]),
            "Liquid": bool(last["f_liquid"]),
            "Dow Buy": "YES" if last["dow_buy"] else "no",
            "Dow trend": last["dow_trend"],
            "Last swing high": round(last["swing_high"], 2) if pd.notna(last["swing_high"]) else np.nan,
            "Last swing low": round(last["swing_low"], 2) if pd.notna(last["swing_low"]) else np.nan,
            "RSI": round(last["rsi"], 1),
            "Vol x avg": round(last["vol_ratio"], 2),
            "Prior high": round(last["prior_high"], 2),
            "% from prior high": round((last["Close"] / last["prior_high"] - 1) * 100, 2),
            "50-DMA": round(last["sma_slow"], 2),
            "ATR": round(last["atr"], 2),
            "ATR %": round(last["atr"] / last["Close"] * 100, 2),
            "Turnover (Cr)": round(last["turnover_cr"], 1),
            rc[0]: round(last["ret_1m"], 1), rc[1]: round(last["ret_3m"], 1),
            rc[2]: round(last["ret_6m"], 1), rc[3]: round(last["rs_3m"], 1),
            "Entry": round(entry, 2),
            "Entry type": ENTRY_TYPE_TEXT.get(last["entry_type"], "-"),
            "VWAP": round(last["vwap"], 2) if pd.notna(last["vwap"]) else np.nan,
            "% from VWAP": round((last["Close"] / last["vwap"] - 1) * 100, 2) if pd.notna(last["vwap"]) else np.nan,
            "Above VWAP": bool(last["f_vwap"]),
            "Order flow %": round(last["flow_pct"], 1) if pd.notna(last["flow_pct"]) else np.nan,
            "Order flow": flow_label(last["flow_pct"], cfg),
            "Stop-loss": round(stop, 2), "Target": round(target, 2),
            "Risk/share": round(entry - stop, 2),
            "Reward/share": round(target - entry, 2),
            "Reward:Risk": f"1 : {cfg['TARGET_R']:g}",
            "Stop %": round((stop / entry - 1) * 100, 1),
            "Target %": round((target / entry - 1) * 100, 1),
            "Qty": qty, "Position (Rs)": round(value, 0),
            "_ret_1m": last["ret_1m"], "_ret_3m": last["ret_3m"],
            "_ret_6m": last["ret_6m"], "_rs_3m": last["rs_3m"],
        })
    res = pd.DataFrame(rows)
    if res.empty:
        return res
    # momentum score: weighted percentile ranks across the whole universe (0-100)
    score = 0
    for k, w in cfg["RANK_WEIGHTS"].items():
        score = score + res[f"_{k}"].rank(pct=True).fillna(0) * w
    res["Score"] = (score / sum(cfg["RANK_WEIGHTS"].values()) * 100).round(1)
    res = res.drop(columns=[c for c in res.columns if c.startswith("_")])
    if trades is not None:
        _, txt, basis = hold_estimate(trades, cfg)
        res.insert(res.columns.get_loc("Qty"), "Hold approx", txt)
        res.attrs["hold_basis"] = basis
    # all criteria = passes all 5 filters AND has a Dow Theory buy
    res.insert(1, "All criteria", np.where(res["Signal"] & (res["Dow Buy"] == "YES") & res["Above VWAP"]
                                           & (res["Order flow"] == "Buying"), "YES", "no"))
    res = add_criteria(res)
    res.insert(1, "Criteria met", res.pop("Criteria met"))
    res.insert(2, "Missing", res.pop("Missing"))
    res = res.sort_values(["Criteria met", "Signal", "Score"], ascending=False)
    return res.reset_index(drop=True)


# =============================================================================
# Backtest
# =============================================================================
def sim_arrays(d):
    """The numpy arrays the trade simulator needs (taken once per stock / rule set)."""
    return {"o": d["Open"].values, "h": d["High"].values, "l": d["Low"].values, "c": d["Close"].values,
            "sig": d["signal"].values, "a": d["atr"].values, "ent": d["entry"].values,
            "ety": d["entry_type"].values, "idx": d.index}


def _sim_core(A, cfg, cost):
    """Fast trade loop. Returns (list of tuples, n_signals, n_unfilled). Tuple:
    (signal bar, fill bar, exit bar, entry, exit price, reason, stop, target, risk, pnl fraction)."""
    o, h, l, c = A["o"], A["h"], A["l"], A["c"]
    a, ent, ety = A["a"], A["ent"], A["ety"]
    valid, hold = cfg.get("ENTRY_VALID_BARS", 3), cfg["BT_MAX_HOLD_DAYS"]
    stop_m, tgt_r = cfg["ATR_STOP_MULT"], cfg["TARGET_R"]
    out, n_signals, n_unfilled, free_from, n = [], 0, 0, 0, len(c)
    for i in np.flatnonzero(A["sig"]):
        if i < free_from or i >= n - 1:
            continue
        stop = ent[i] - stop_m * a[i]
        target = ent[i] + tgt_r * (ent[i] - stop)
        fb, entry = fill_entry(h, l, o, c, i, ent[i], ety[i], valid)
        n_signals += 1
        if fb is None:
            n_unfilled += entry == "not filled"
            free_from = i + valid
            continue
        if fb + 1 >= n:                     # filled on the last candle: nothing to manage yet
            break
        e = fb + 1                          # manage the trade from the candle after the fill
        risk = entry - stop
        if risk <= 0:
            free_from = e
            continue
        exit_px, reason, j = None, None, e
        for j in range(e, min(e + hold, n)):
            if o[j] <= stop and j > e:      # gap down through stop
                exit_px, reason = o[j], "stop (gap)"
            elif l[j] <= stop:              # stop checked before target (conservative)
                exit_px, reason = stop, "stop"
            elif o[j] >= target and j > e:
                exit_px, reason = o[j], "target (gap)"
            elif h[j] >= target:
                exit_px, reason = target, "target"
            if exit_px is not None:
                break
        if exit_px is None:
            exit_px, reason = c[j], "time"
        out.append((i, fb, j, entry, exit_px, reason, stop, target, risk, (exit_px / entry - 1) - cost))
        free_from = j + 1
    return out, n_signals, n_unfilled


def simulate(sym, d, cfg, cost=None, arrays=None):
    """Backtest one stock whose indicators + rules are already in d (from add_indicators /
    apply_rules). Returns (trades, n_signals, n_unfilled)."""
    tf = cfg.get("TIMEFRAME", "D")
    cost = cfg["BT_COST_PCT"] / 100 if cost is None else cost
    A = arrays or sim_arrays(d)
    core, n_signals, n_unfilled = _sim_core(A, cfg, cost)
    idx, ety = A["idx"], A["ety"]
    trades = []
    for i, fb, j, entry, exit_px, reason, stop, target, risk, pnl in core:
        trades.append({
            "Symbol": sym, "Signal date": fmt_time(idx[i], tf),
            "Entry date": fmt_time(idx[fb], tf), "Exit date": fmt_time(idx[j], tf),
            "Entry": round(entry, 2), "Exit": round(exit_px, 2),
            "Entry type": ENTRY_SHORT.get(ety[i], ety[i]),
            "Stop-loss": round(stop, 2), "Target": round(target, 2),
            "Result": ("Target hit" if reason.startswith("target") else
                       "Stop-loss hit" if reason.startswith("stop") else "Time exit"),
            "Exit reason": reason, "Bars held": j - (fb + 1) + 1,
            "Return %": round(pnl * 100, 2),
            "R": round(pnl * entry / risk, 2) if risk > 0 else np.nan,
            "_t": idx[fb],
        })
    return trades, n_signals, n_unfilled


def backtest(data, cfg, bench_close):
    """Enter at the planned entry (VWAP / order-flow plan, or the close), if it fills within
    ENTRY_VALID_BARS; exit at stop / target / max hold. One open trade per stock at a time.
    Results in R multiples (risk units)."""
    trades, n_signals, n_unfilled = [], 0, 0
    for t, df in data.items():
        d = add_indicators(df, cfg, bench_close).dropna(subset=["sma_slow", "atr", "prior_high"])
        tr_, ns, nu = simulate(t.replace(".NS", ""), d, cfg)
        trades += tr_
        n_signals += ns
        n_unfilled += nu
    for tr_ in trades:
        tr_.pop("_t", None)
    tr = pd.DataFrame(trades)
    if tr.empty:
        return tr, pd.DataFrame([("Trades", 0), ("Signals", n_signals), ("Entry not filled", n_unfilled)],
                                columns=["Metric", "Value"])
    wins, losses = tr[tr["Return %"] > 0], tr[tr["Return %"] <= 0]
    pf = wins["Return %"].sum() / abs(losses["Return %"].sum()) if len(losses) else np.inf
    tr = tr.sort_values("Exit date", kind="stable").reset_index(drop=True)
    cum_r = tr["R"].cumsum()
    max_dd = float((cum_r - cum_r.cummax()).min())
    summary = [
        ("Trades", len(tr)),
        ("Signals", n_signals),
        ("Entry not filled", n_unfilled),
        ("Target hits", int((tr["Result"] == "Target hit").sum())),
        ("Stop-loss hits", int((tr["Result"] == "Stop-loss hit").sum())),
        ("Time exits", int((tr["Result"] == "Time exit").sum())),
        ("Total R", round(float(cum_r.iloc[-1]), 1)),
        (f"Total return % (risking {cfg['RISK_PCT']:g}% per trade, no compounding)",
         round(float(cum_r.iloc[-1]) * cfg["RISK_PCT"], 1)),
        ("Max drawdown (R)", round(max_dd, 1)),
        ("Win rate %", round(len(wins) / len(tr) * 100, 1)),
        ("Avg return per trade %", round(tr["Return %"].mean(), 2)),
        ("Avg win %", round(wins["Return %"].mean(), 2) if len(wins) else 0),
        ("Avg loss %", round(losses["Return %"].mean(), 2) if len(losses) else 0),
        ("Expectancy (avg R)", round(tr["R"].mean(), 2)),
        ("Profit factor", round(pf, 2)),
        ("Avg bars held", round(tr["Bars held"].mean(), 1)),
        ("Exits at target %", round(tr["Exit reason"].str.startswith("target").mean() * 100, 1)),
        ("Exits at stop %", round(tr["Exit reason"].str.startswith("stop").mean() * 100, 1)),
        ("Exits on time %", round((tr["Exit reason"] == "time").mean() * 100, 1)),
        ("First signal", str(tr["Signal date"].min())),
        ("Last signal", str(tr["Signal date"].max())),
        ("Timeframe", TF_NAMES[cfg.get("TIMEFRAME", "D")]),
        ("Max hold (bars)", cfg["BT_MAX_HOLD_DAYS"]),
        ("Round-trip cost assumed %", cfg["BT_COST_PCT"]),
        ("Caveat", "Uses today's Nifty 500 members (survivorship bias); no portfolio limits; "
                   "past results do not predict future returns."),
    ]
    tr["Year"] = pd.to_datetime(tr["Entry date"].astype(str)).dt.year
    by_year = tr.groupby("Year").agg(Trades=("R", "size"),
                                     WinRate=("Return %", lambda s: round((s > 0).mean() * 100, 1)),
                                     AvgReturn=("Return %", "mean"), AvgR=("R", "mean")).round(2)
    for y, r in by_year.iterrows():
        summary.append((f"{y}: trades / win% / avg R", f"{int(r.Trades)} / {r.WinRate} / {r.AvgR}"))
    return tr.drop(columns="Year"), pd.DataFrame(summary, columns=["Metric", "Value"])


# =============================================================================
# Optimizer: try many settings on the same data, with a train / test split
# =============================================================================
OPT_GRID = {
    "ATR_STOP_MULT": [1.5, 2.0, 2.5],
    "TARGET_R": [2.0, 3.0],            # risk:reward always 1:2 or 1:3 (M's rule)
    "BT_MAX_HOLD_DAYS": [10, 20],
    "RSI": [(40, 60), (50, 70), (45, 75)],
    "ENTRY_MODE": ["vwap", "close"],
    "REQUIRE": ["none", "vwap+flow"],
}

# "70/30 setup": highest target-hit rate, but risk:reward stays 1:2 or 1:3 (never loosened)
OPT_GRID_7030 = dict(OPT_GRID, ATR_STOP_MULT=[1.0, 1.5, 2.0, 2.5, 3.0], TARGET_R=[2.0, 3.0],
                     BT_MAX_HOLD_DAYS=[10, 20, 30])


def _metrics(trs, risk_pct):
    if not trs:
        return {"Trades": 0, "Target hit %": np.nan, "Stop hit %": np.nan, "Win %": np.nan, "Avg R": np.nan,
                "Total return %": np.nan, "Max DD (R)": np.nan}
    t = pd.DataFrame(trs).sort_values("_t")
    cum = t["R"].cumsum()
    return {"Trades": len(t),
            "Target hit %": round((t["Result"] == "Target hit").mean() * 100, 1),
            "Stop hit %": round((t["Result"] == "Stop-loss hit").mean() * 100, 1),
            "Win %": round((t["Return %"] > 0).mean() * 100, 1),
            "Avg R": round(t["R"].mean(), 2), "Total return %": round(cum.iloc[-1] * risk_pct, 1),
            "Max DD (R)": round(float((cum - cum.cummax()).min()), 1)}


def _fast_metrics(tt, rr, kind, win, risk_pct):
    """Same numbers as _metrics, from arrays (trades in time order of the fill)."""
    if len(rr) == 0:
        return {"Trades": 0, "Target hit %": np.nan, "Stop hit %": np.nan, "Win %": np.nan, "Avg R": np.nan,
                "Total return %": np.nan, "Max DD (R)": np.nan}
    o = np.argsort(tt, kind="stable")
    cum = np.cumsum(rr[o])
    return {"Trades": int(len(rr)),
            "Target hit %": round(float((kind == "T").mean() * 100), 1),
            "Stop hit %": round(float((kind == "S").mean() * 100), 1),
            "Win %": round(float(win.mean() * 100), 1),
            "Avg R": round(float(rr.mean()), 2), "Total return %": round(float(cum[-1] * risk_pct), 1),
            "Max DD (R)": round(float((cum - np.maximum.accumulate(cum)).min()), 1)}


def optimize(data, cfg, bench_close, grid=None, train_frac=0.7, min_trades=30, log=print, progress=None,
             mode="best"):
    """Backtest every combination in the grid on the same data. Settings are ranked on the
    first 70% of the time (train) and judged on the last 30% (test), which they never saw.
    mode "best": rank by train avg R. mode "7030": risk:reward 1:2 / 1:3 only; among settings
    that make money in train, rank by train target-hit rate (aiming for ~70%).
    Returns (table, index of the recommended row or None, split date)."""
    import itertools
    grid = grid or (OPT_GRID_7030 if mode == "7030" else OPT_GRID)
    base = {}
    for t, df in data.items():
        d = add_indicators(df, cfg, bench_close).dropna(subset=["sma_slow", "atr", "prior_high"])
        if len(d) > 5:
            base[t.replace(".NS", "")] = d
    if not base:
        raise RuntimeError("Not enough price history to optimize.")
    t0 = min(d.index[0] for d in base.values())
    t1 = max(d.index[-1] for d in base.values())
    split = t0 + (t1 - t0) * train_frac
    rule_sets = list(itertools.product(grid["RSI"], grid["ENTRY_MODE"], grid["REQUIRE"]))
    sim_sets = list(itertools.product(grid["ATR_STOP_MULT"], grid["TARGET_R"], grid["BT_MAX_HOLD_DAYS"]))
    total, done, rows = len(rule_sets) * len(sim_sets) + 1, 0, []

    split64 = np.datetime64(split)

    def run_one(c, label, arrs):
        cost = c["BT_COST_PCT"] / 100
        t_list, res_list, r_list, w_list = [], [], [], []
        for A in arrs.values():
            core = _sim_core(A, c, cost)[0]
            idx = A["tidx"]
            for i, fb, j, entry, exit_px, reason, stop, target, risk, pnl in core:
                t_list.append(idx[fb])
                r_list.append(round(pnl * entry / risk, 2))
                w_list.append(round(pnl * 100, 2) > 0)
                res_list.append("T" if reason.startswith("target") else "S" if reason.startswith("stop") else "X")
        tt = np.array(t_list, dtype="datetime64[ns]")
        rr = np.array(r_list, dtype=float)
        kind = np.array(res_list)
        win = np.array(w_list, dtype=bool)
        row = {"Setting": label, "Stop (x ATR)": c["ATR_STOP_MULT"], "Target (R)": c["TARGET_R"],
               "Max hold": c["BT_MAX_HOLD_DAYS"], "RSI": f"{c['RSI_MIN']}-{c['RSI_MAX']}",
               "Entry": "VWAP plan" if c.get("ENTRY_MODE", "vwap") == "vwap" else "Signal close",
               "Needs VWAP+flow": "Yes" if c.get("REQUIRE_VWAP") and c.get("REQUIRE_FLOW") else "No"}
        for name, m in (("Train", tt < split64), ("Test", tt >= split64)):
            row.update({f"{name} {k}": v for k, v in
                        _fast_metrics(tt[m], rr[m], kind[m], win[m], c["RISK_PCT"]).items()})
        return row

    def arrays_now():
        out = {}
        for sym, d in base.items():
            A = sim_arrays(d)
            A["tidx"] = d.index.values
            out[sym] = A
        return out

    # current settings first, for comparison
    for sym, d in base.items():
        apply_rules(d, cfg)
    rows.append(run_one(cfg, "Current", arrays_now()))
    done += 1
    for rsi_band, emode, req in rule_sets:
        c2 = dict(cfg, RSI_MIN=rsi_band[0], RSI_MAX=rsi_band[1], ENTRY_MODE=emode,
                  REQUIRE_VWAP=req != "none", REQUIRE_FLOW=req != "none")
        for d in base.values():
            apply_rules(d, c2)
        arrs = arrays_now()
        for stop_m, tgt, hold in sim_sets:
            c3 = dict(c2, ATR_STOP_MULT=stop_m, TARGET_R=tgt, BT_MAX_HOLD_DAYS=hold)
            rows.append(run_one(c3, "Option", arrs))
            done += 1
            if progress:
                progress(done / total)
    for d in base.values():          # leave the data as the user's settings had it
        apply_rules(d, cfg)
    res = pd.DataFrame(rows)
    res["Enough trades"] = np.where(res["Train Trades"] >= min_trades, "Yes", "No (<%d)" % min_trades)
    cur = res.iloc[[0]]
    opts = res.iloc[1:].copy()
    opts["_ok"] = opts["Train Trades"] >= min_trades
    if mode == "7030":
        opts["_ok"] &= opts["Train Avg R"] > 0
        opts = opts.sort_values(["_ok", "Train Target hit %", "Train Avg R"], ascending=[False, False, False])
    else:
        opts = opts.sort_values(["_ok", "Train Avg R", "Train Trades"], ascending=[False, False, False])
    res = pd.concat([cur, opts.drop(columns="_ok")]).reset_index(drop=True)
    min_test = max(10, min_trades // 3)
    ok = ((res.index > 0) & (res["Train Trades"] >= min_trades) & (res["Train Avg R"] > 0)
          & (res["Test Trades"] >= min_test) & (res["Test Avg R"] > 0))
    good = res.index[ok]
    best = int(good[0]) if len(good) else None
    if best is not None:
        res.loc[best, "Setting"] = "⭐ Recommended"
    return res, best, split


def setting_from_row(row):
    """Config changes for one optimizer row (to apply it)."""
    lo, hi = (int(x) for x in str(row["RSI"]).split("-"))
    need = row["Needs VWAP+flow"] == "Yes"
    return {"ATR_STOP_MULT": float(row["Stop (x ATR)"]), "TARGET_R": float(row["Target (R)"]),
            "BT_MAX_HOLD_DAYS": int(row["Max hold"]), "RSI_MIN": lo, "RSI_MAX": hi,
            "ENTRY_MODE": "vwap" if row["Entry"] == "VWAP plan" else "close",
            "REQUIRE_VWAP": need, "REQUIRE_FLOW": need}


def load_data(cfg, tickers_file=None, log=print, timeframe=None, period=None, progress=None):
    """Download + resample price data for the universe. Returns (cfg, data, bench_close)."""
    tf = parse_tf(timeframe or cfg.get("TIMEFRAME", "D"))
    cfg = config_for(cfg, tf)
    tickers = load_universe(cfg, tickers_file, log=log)
    period = period or cfg["BACKTEST_HISTORY"][tf]
    bench_t = cfg["BENCHMARK_INTRADAY"] if tf in INTRADAY else cfg["BENCHMARK"]
    log(f"{TF_NAMES[tf]}: downloading {period} of price data for {len(tickers)} stocks...")
    data = fetch_data(tickers + [bench_t], period, INTRADAY.get(tf, "1d"), progress=progress)
    data = {t: resample(df, tf) for t, df in data.items()}
    bench = data.pop(bench_t, None)
    if not data:
        raise RuntimeError("No price data downloaded. Check your internet connection.")
    log(f"Got data for {len(data)} stocks.")
    return cfg, data, (bench["Close"] if bench is not None else None)


# =============================================================================
# Excel output
# =============================================================================
TRACK_COLS = ["Symbol", "Signal date", "Status", "Entry", "Entry type", "Filled at", "Stop-loss", "Target", "Exit date",
              "Exit / now price", "Candles held", "P&L %", "Dow Buy"]
STATUS_COLOURS = {"Entry not filled": ("595959", "EDEDED"), "Waiting": ("595959", "EDEDED"),"Target hit": ("2E7D32", "C6EFCE"), "Stop-loss hit": ("C00000", "FFC7CE"),
                  "Open": ("1F4E9C", "DDEBF7"), "Time exit": ("7F6000", "FFEB9C")}


def recent_trades(trades, cfg):
    """Signals from the last TRACK_BARS candles, newest first."""
    tr = pd.DataFrame(trades)
    if tr.empty:
        return pd.DataFrame(columns=TRACK_COLS)
    tr = tr[tr["_bars_ago"] < cfg["TRACK_BARS"]].sort_values(["_bars_ago", "Symbol"])
    tr = tr[TRACK_COLS].reset_index(drop=True)
    for col in ("Signal date", "Exit date"):
        tr[col] = tr[col].astype(str)
    return tr


def swing_ideas(signals, n=25):
    """Rows for the shared report: best first, with a short note."""
    if signals is None or signals.empty:
        return pd.DataFrame()
    ideas = signals.sort_values([c for c in ("Criteria met", "Score") if c in signals.columns],
                                ascending=False, kind="stable").head(n)
    return ideas.assign(Side="BUY", Note=ideas["Hold approx"].map(lambda h: f"Hold {h}" if str(h).startswith("~") else f"Hold ~{h}")
                        if "Hold approx" in ideas.columns else "")


def share_pdf(ideas, title, subtitle, extra_note="", layout=None):
    """Same 'Trade Ideas' report as the Excel first sheet, as an A4 PDF (easy to send on WhatsApp).
    layout: other columns than Entry / Stop-loss / Target, as [(header, width mm, align, row -> text, bold colour or None)],
    widths adding up to 177 ('#' takes the first 9)."""
    from fpdf import FPDF
    fdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.set_margins(12, 12, 12)
    try:
        pdf.add_font("RS", "", os.path.join(fdir, "DejaVuSans.ttf"))
        pdf.add_font("RS", "B", os.path.join(fdir, "DejaVuSans-Bold.ttf"))
        fam, rs = "RS", "₹"
    except Exception:                       # fonts folder missing: plain font, no ₹ sign
        fam, rs = "Helvetica", "Rs "
    navy, gold = (11, 31, 58), (201, 162, 39)
    W = 186
    pdf.add_page()
    # header band
    pdf.set_fill_color(*navy)
    pdf.rect(0, 0, 210, 36, "F")
    pdf.set_fill_color(*gold)
    pdf.rect(0, 36, 210, 1.5, "F")
    pdf.set_xy(12, 7)
    pdf.set_font(fam, "B", 22)
    pdf.set_text_color(*gold)
    pdf.cell(W, 10, "RAJ  SCREENER")
    pdf.set_xy(12, 18)
    pdf.set_font(fam, "B", 12)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(W, 7, title)
    pdf.set_xy(12, 26)
    pdf.set_font(fam, "", 9)
    pdf.set_text_color(221, 227, 236)
    pdf.cell(W, 6, subtitle)
    pdf.set_y(44)
    # table
    cols = [("#", 9, "C"), ("Stock", 45, "L"), ("Side", 18, "C"), (f"Entry ({rs.strip()})", 30, "R"),
            (f"Stop-loss ({rs.strip()})", 30, "R"), (f"Target ({rs.strip()})", 30, "R"), ("R : R", 24, "C")]
    if layout:
        cols = [cols[0]] + [c[:3] for c in layout]

    def head():
        pdf.set_font(fam, "B", 9)
        pdf.set_fill_color(*navy)
        pdf.set_text_color(255, 255, 255)
        pdf.set_draw_color(208, 215, 222)
        for name, w, al in cols:
            pdf.cell(w, 9, name, border=1, align="C", fill=True)
        pdf.ln()
    head()
    level_col = {3: (31, 78, 156), 4: (192, 0, 0), 5: (46, 125, 50)}
    if layout:
        level_col = {i: c[4] for i, c in enumerate(layout, 1) if c[4]}
    if ideas is None or ideas.empty:
        pdf.set_font(fam, "", 10)
        pdf.set_text_color(89, 89, 89)
        pdf.cell(W, 10, "No trade setup in this scan.", border=1, align="C")
        pdf.ln()
    else:
        for n, (_, x) in enumerate(ideas.iterrows(), 1):
            if pdf.get_y() > 262:
                pdf.add_page()
                head()
            side = str(x.get("Side", "BUY"))
            if layout:
                vals = [str(n)] + [c[3](x) for c in layout]
            else:
                e, sl, tg = float(x["Entry"]), float(x["Stop-loss"]), float(x["Target"])
                rr = abs(tg - e) / abs(e - sl) if e != sl else 0
                vals = [str(n), str(x["Symbol"]), side, f"{e:,.2f}", f"{sl:,.2f}", f"{tg:,.2f}", f"1 : {rr:.1f}"]
            note = str(x.get("Note", "") or "")
            shade = (244, 246, 250) if n % 2 == 0 else (255, 255, 255)
            pdf.set_fill_color(*shade)
            for i, ((_, w, al), v) in enumerate(zip(cols, vals)):
                if i in level_col:
                    pdf.set_font(fam, "B", 10)
                    pdf.set_text_color(*level_col[i])
                elif i == 2 and not layout:
                    pdf.set_font(fam, "B", 9)
                    pdf.set_text_color(*((0, 97, 0) if side != "SELL" else (156, 0, 6)))
                else:
                    pdf.set_font(fam, "B" if i == 1 else "", 10 if i == 1 else 9)
                    pdf.set_text_color(17, 17, 17)
                pdf.cell(w, 8, v, border="LTR" if note else 1, align=al, fill=True)
            pdf.ln()
            if note:
                pdf.set_font(fam, "", 7.5)
                pdf.set_text_color(100, 100, 100)
                pdf.cell(cols[0][1], 5, "", border="LBR", fill=True)
                pdf.cell(W - cols[0][1], 5, note, border="LBR", fill=True)
                pdf.ln()
    # disclaimer
    pdf.ln(8)
    if pdf.get_y() > 225:
        pdf.add_page()
    pdf.set_fill_color(*navy)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(fam, "B", 10)
    pdf.cell(W, 8, "  DISCLAIMER", fill=True)
    pdf.ln()
    body = (SEBI_NOTE_HI + "\n\n" + SEBI_NOTE_EN + "\n\n"
            "RAJ Screener is a rule-based screening tool. Prices may be delayed or wrong; past results do not "
            "guarantee future returns. Trading in equities and derivatives involves risk of loss."
            + (" " + extra_note if extra_note else ""))
    pdf.set_fill_color(255, 249, 230)
    pdf.set_draw_color(*gold)
    pdf.set_line_width(0.6)
    pdf.set_text_color(51, 51, 51)
    pdf.set_font(fam, "B", 9.5)
    y0 = pdf.get_y()
    pdf.multi_cell(W, 5, "\n" + SEBI_NOTE_HI, fill=True, padding=(0, 4), align="L",
                   new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(fam, "", 8.5)
    pdf.multi_cell(W, 4.6, "\n" + body.split("\n\n", 1)[1] + "\n ", fill=True, padding=(0, 4), align="L",
                   new_x="LMARGIN", new_y="NEXT")
    pdf.rect(12, y0, W, pdf.get_y() - y0)
    pdf.set_line_width(0.2)
    pdf.ln(4)
    pdf.set_font(fam, "", 7.5)
    pdf.set_text_color(128, 128, 128)
    pdf.cell(W, 5, f"Generated by RAJ Screener · {datetime.now():%d %b %Y, %I:%M %p}", align="R")
    return bytes(pdf.output())


def add_share_sheet(book, ideas, title, subtitle, extra_note=""):
    """First sheet of every downloaded Excel: a clean, printable 'Trade Ideas' page to send to others,
    navy/gold RAJ header, one row per stock (Entry / Stop-loss / Target) and a formal SEBI disclaimer."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    navy, gold, grey = "0B1F3A", "C9A227", "D0D7DE"
    ws = book.create_sheet("Trade Ideas", 0)
    book.active = 0
    ws.sheet_view.showGridLines = False
    widths = [5, 18, 9, 15, 15, 15, 15, 40]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w
    last = chr(64 + len(widths))
    fill = lambda c: PatternFill("solid", fgColor=c)
    thin = Side(style="thin", color=grey)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells(f"A1:{last}1")
    ws["A1"] = "RAJ  SCREENER"
    ws["A1"].font = Font(bold=True, size=20, color=gold)
    ws.row_dimensions[1].height = 34
    ws.merge_cells(f"A2:{last}2")
    ws["A2"] = title
    ws["A2"].font = Font(bold=True, size=12, color="FFFFFF")
    ws.merge_cells(f"A3:{last}3")
    ws["A3"] = subtitle
    ws["A3"].font = Font(italic=True, size=10, color="DDE3EC")
    for r in (1, 2, 3):
        ws[f"A{r}"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        for c in range(1, len(widths) + 1):
            ws.cell(r, c).fill = fill(navy)
    for c in range(1, len(widths) + 1):                      # thin gold line under the header
        ws.cell(4, c).fill = fill(gold)
    ws.row_dimensions[4].height = 4

    heads = ["#", "Stock", "Side", "Entry (₹)", "Stop-loss (₹)", "Target (₹)", "Risk : Reward", "Note"]
    hr = 6
    for c, h in enumerate(heads, 1):
        cell = ws.cell(hr, c, h)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill(navy)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = box
    ws.row_dimensions[hr].height = 22
    level_font = {4: "1F4E9C", 5: "C00000", 6: "2E7D32"}
    r = hr
    if ideas is None or ideas.empty:
        r += 1
        ws.merge_cells(f"A{r}:{last}{r}")
        ws[f"A{r}"] = "No trade setup in this scan."
        ws[f"A{r}"].alignment = Alignment(horizontal="center")
        ws[f"A{r}"].font = Font(italic=True, color="595959")
    else:
        for n, (_, x) in enumerate(ideas.iterrows(), 1):
            r += 1
            e, sl, tg = float(x["Entry"]), float(x["Stop-loss"]), float(x["Target"])
            rr = abs(tg - e) / abs(e - sl) if e != sl else 0
            vals = [n, x["Symbol"], x.get("Side", "BUY"), e, sl, tg, f"1 : {rr:.1f}", x.get("Note", "")]
            for c, v in enumerate(vals, 1):
                cell = ws.cell(r, c, v)
                cell.border = box
                cell.fill = fill("F4F6FA" if n % 2 == 0 else "FFFFFF")
                cell.alignment = Alignment(horizontal="left" if c in (2, 8) else "center", vertical="center",
                                           wrap_text=c == 8)
                if c in level_font:
                    cell.font = Font(bold=True, size=12, color=level_font[c])
                    cell.number_format = '#,##0.00'
                elif c == 2:
                    cell.font = Font(bold=True, color="111111")
                elif c == 3:
                    cell.font = Font(bold=True, color="006100" if v != "SELL" else "9C0006")
            ws.row_dimensions[r].height = 20

    r += 2
    ws.merge_cells(f"A{r}:{last}{r}")
    ws[f"A{r}"] = "DISCLAIMER"
    ws[f"A{r}"].font = Font(bold=True, color="FFFFFF")
    ws[f"A{r}"].alignment = Alignment(indent=1, vertical="center")
    for c in range(1, len(widths) + 1):
        ws.cell(r, c).fill = fill(navy)
    body = (SEBI_NOTE_HI + "\n\n" + SEBI_NOTE_EN + "\n\n"
            "RAJ Screener is a rule-based screening tool. Prices may be delayed or wrong; past results do not "
            "guarantee future returns. Trading in equities and derivatives involves risk of loss."
            + (" " + extra_note if extra_note else ""))
    r += 1
    ws.merge_cells(f"A{r}:{last}{r + 5}")
    ws[f"A{r}"] = body
    ws[f"A{r}"].font = Font(size=10, color="333333")
    ws[f"A{r}"].alignment = Alignment(wrap_text=True, vertical="top", indent=1)
    gs = Side(style="medium", color=gold)
    for rr_ in range(r, r + 6):
        for c in range(1, len(widths) + 1):
            ws.cell(rr_, c).fill = fill("FFF9E6")
            ws.cell(rr_, c).border = Border(left=gs if c == 1 else None, right=gs if c == len(widths) else None,
                                            top=gs if rr_ == r else None, bottom=gs if rr_ == r + 5 else None)
        ws.row_dimensions[rr_].height = 18
    r += 7
    ws.merge_cells(f"A{r}:{last}{r}")
    ws[f"A{r}"] = f"Generated by RAJ Screener · {datetime.now():%d %b %Y, %I:%M %p}"
    ws[f"A{r}"].font = Font(italic=True, size=9, color="808080")
    ws[f"A{r}"].alignment = Alignment(horizontal="right")
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    return ws


def write_excel(path, results, cfg, bt=None, tracker=None):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    min_n = int(cfg.get("MIN_CRITERIA", 5))
    if not results.empty and "Criteria met" not in results.columns:
        results = add_criteria(results)
    if results.empty:
        signals = near = results
    else:
        keep = min_criteria_mask(results, cfg)
        signals = results[keep]
        near = results[~keep & (results["Criteria met"] >= min_n - 1)].sort_values("Criteria met", ascending=False, kind="stable")
    near = near.head(cfg["WATCHLIST_SIZE"])
    rc = ret_cols(cfg.get("TIMEFRAME", "D"))
    sig_cols = SIGNAL_COLS + ["Score", "RSI", "Vol x avg", "% from prior high", "ATR %",
                              "Turnover (Cr)", "Dow trend", "Last swing high", "Last swing low"] + rc + ["Date"]
    near_cols = ["Symbol", "Criteria met", "Missing", "All criteria", "Entry", "Entry type", "VWAP", "Order flow %", "Order flow", "Stop-loss", "Target", "Hold approx", "Dow Buy", "Reward:Risk", "Score", "Filters passed",
                 "Trend", "RSI ok", "Volume ok", "Breakout", "Liquid", "RSI", "Vol x avg",
                 "% from prior high", "Turnover (Cr)", rc[1]]

    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        sheets = {}
        ideas = swing_ideas(signals)
        tf_label = TF_NAMES.get(cfg.get("TIMEFRAME", "D"), "")
        add_share_sheet(xw.book, ideas, f"Swing trade ideas · {tf_label} candles",
                        f"Stocks passing at least {min_n} of {N_CRITERIA} screener criteria · "
                        f"{datetime.now():%d %b %Y}")
        (signals[sig_cols] if not signals.empty else pd.DataFrame(columns=sig_cols)).to_excel(
            xw, sheet_name="Signals", index=False, startrow=2)
        sheets["Signals"] = (f"Only stocks meeting at least {min_n} of {N_CRITERIA} criteria (trend, RSI, volume, breakout, "
                             "liquidity, Dow buy, above VWAP, buying order flow), and always passing the important ones: "
                             f"{', '.join(must_pass(cfg)) or 'none'}. 'Missing' = criteria not met. "
                             "Green rows = ALL criteria match (5 filters + Dow buy + above VWAP + buying order flow). "
                             "Entry is planned from VWAP and order flow (order flow is estimated from candles). ") + f"{TF_NAMES[cfg.get('TIMEFRAME', 'D')]} results ({len(signals)}) - most criteria first, then momentum score. {DISCLAIMER}"
        (near[near_cols] if not near.empty else pd.DataFrame(columns=near_cols)).to_excel(
            xw, sheet_name="Watchlist", index=False, startrow=2)
        sheets["Watchlist"] = f"Near misses: not a trade yet (one criteria short, or an important criteria missing). Watch them."
        if tracker is not None:
            tracker.to_excel(xw, sheet_name="Signal tracker", index=False, startrow=2)
            sheets["Signal tracker"] = (f"Signals from the last {cfg['TRACK_BARS']} candles: did they hit the target, "
                                        f"the stop-loss, or are they still open? Entry = signal candle's close.")
        results.to_excel(xw, sheet_name="All stocks", index=False, startrow=2)
        sheets["All stocks"] = "Every stock screened, with all metrics."
        if bt is not None:
            bt[1].to_excel(xw, sheet_name="Backtest summary", index=False, startrow=2)
            sheets["Backtest summary"] = "Simple backtest of the same rules. Not a guarantee of future results."
            bt[0].to_excel(xw, sheet_name="Backtest trades", index=False, startrow=2)
            sheets["Backtest trades"] = "Each simulated trade."
        settings = pd.DataFrame([(k, str(v)) for k, v in cfg.items()], columns=["Setting", "Value"])
        settings.to_excel(xw, sheet_name="Settings", index=False, startrow=2)
        sheets["Settings"] = "Thresholds used for this run (edit CONFIG at the top of the script)."

        head_fill = PatternFill("solid", fgColor="1F3864")
        for name, note in sheets.items():
            ws = xw.sheets[name]
            ws["A1"] = f"RAJ Screener | {note}"
            ws["A1"].font = Font(italic=True, color="595959")
            ws["A2"] = "⚠️ " + SEBI_NOTE
            ws["A2"].font = Font(bold=True, color="C00000")
            for cell in ws[3]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = head_fill
                cell.alignment = Alignment(horizontal="center", wrap_text=True)
            ws.freeze_panes = "B4"
            for i, col in enumerate(ws.iter_cols(min_row=3, max_row=min(ws.max_row, 200)), 1):
                width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
                ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 9), 45)
            ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width, 14)
        # colour the trade levels: Entry blue, Stop-loss red, Target green
        for name in [n for n in ("Signals", "Watchlist", "Signal tracker") if n in xw.sheets]:
            ws = xw.sheets[name]
            heads = {c.value: c.column for c in ws[3]}
            for col, (dark, light) in LEVEL_COLOURS.items():
                if col not in heads:
                    continue
                ci = heads[col]
                ws.cell(3, ci).fill = PatternFill("solid", fgColor=dark)
                ws.column_dimensions[get_column_letter(ci)].width = 13
                for r in range(4, ws.max_row + 1):
                    cell = ws.cell(r, ci)
                    cell.fill = PatternFill("solid", fgColor=light)
                    cell.font = Font(bold=True, size=12, color=dark)
                    cell.number_format = '"₹"#,##0.00'
        if "Signal tracker" in xw.sheets:
            ws = xw.sheets["Signal tracker"]
            sc = [c.value for c in ws[3]].index("Status") + 1
            for r in range(4, ws.max_row + 1):
                cell = ws.cell(r, sc)
                for key, (dark, light) in STATUS_COLOURS.items():
                    if str(cell.value).startswith(key):
                        cell.fill = PatternFill("solid", fgColor=light)
                        cell.font = Font(bold=True, color=dark)
            ws.column_dimensions[get_column_letter(sc)].width = 20
        for name in ("Signals", "Watchlist"):
            ws = xw.sheets[name]
            heads = {c.value: c.column for c in ws[3]}
            if "Dow Buy" in heads:
                for r in range(4, ws.max_row + 1):
                    cell = ws.cell(r, heads["Dow Buy"])
                    if cell.value == "YES":
                        cell.fill = PatternFill("solid", fgColor="FFD966")
                        cell.font = Font(bold=True)
        # all-criteria matches: whole row green (trade-level and Dow cells keep their colours)
        for name in ("Signals", "All stocks"):
            ws = xw.sheets[name]
            heads = {c.value: c.column for c in ws[3]}
            if "All criteria" not in heads:
                continue
            keep = {heads[k] for k in list(LEVEL_COLOURS) + ["Dow Buy"] if k in heads}
            ac = heads["All criteria"]
            for r in range(4, ws.max_row + 1):
                if ws.cell(r, ac).value != "YES":
                    continue
                for cell in ws[r]:
                    if cell.column not in keep:
                        cell.fill = PatternFill("solid", fgColor="C6EFCE")
                ws.cell(r, ac).font = Font(bold=True, color="006100")
            ws.cell(3, ac).fill = PatternFill("solid", fgColor="00B050")


# =============================================================================
# Main
# =============================================================================
def run_scan(cfg, tickers_file=None, do_backtest=False, log=print, timeframe=None, progress=None):
    """Download data, screen, optionally backtest, write Excel.
    Returns (results, bt, path, tracker)."""
    tf = parse_tf(timeframe or cfg.get("TIMEFRAME", "D"))
    cfg = config_for(cfg, tf)
    tickers = load_universe(cfg, tickers_file, log=log)
    period = (cfg["BACKTEST_HISTORY"] if do_backtest else cfg["HISTORY"])[tf]
    bench_t = cfg["BENCHMARK_INTRADAY"] if tf in INTRADAY else cfg["BENCHMARK"]
    log(f"{TF_NAMES[tf]} scan: downloading {period} of price data for {len(tickers)} stocks...")
    data = fetch_data(tickers + [bench_t], period, INTRADAY.get(tf, "1d"), progress=progress)
    data = {t: resample(df, tf) for t, df in data.items()}
    bench = data.pop(bench_t, None)
    bench_close = bench["Close"] if bench is not None else None
    if bench is None:
        log("Benchmark not available; relative strength uses raw returns.")
    log(f"Got data for {len(data)} stocks. Screening...")
    if not data:
        raise RuntimeError("No price data downloaded. Check your internet connection.")

    trades = []
    results = screen(data, cfg, bench_close, trades)
    tracker = recent_trades(trades, cfg)
    bt = None
    if do_backtest:
        log("Running backtest...")
        bt = backtest(data, cfg, bench_close)

    out_dir = cfg["OUTPUT_DIR"]
    if not os.path.isabs(out_dir):
        out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), out_dir)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"RAJ_screen_{TF_SLUG[tf]}_{datetime.now():%Y-%m-%d}.xlsx")
    write_excel(path, results, cfg, bt, tracker)
    return results, bt, path, tracker


def main():
    p = argparse.ArgumentParser(description="RAJ Screener: NSE swing stock screener")
    p.add_argument("--backtest", action="store_true", help="also backtest the rules")
    p.add_argument("--capital", type=float, help="trading capital in rupees")
    p.add_argument("--risk", type=float, help="risk per trade, %% of capital")
    p.add_argument("--atr-mult", type=float, help="stop distance in ATRs (e.g. 1.5 or 2)")
    p.add_argument("--timeframe", choices=["15m", "30m", "1h", "daily", "weekly", "monthly"], default="daily",
                   help="candle timeframe to scan")
    p.add_argument("--universe", choices=list(UNIVERSES), default="nifty500",
                   help="nifty500, allnse (whole NSE cash market) or nifty50")
    p.add_argument("--vwap", action="store_true", help="signals must also close above VWAP")
    p.add_argument("--flow", action="store_true", help="signals must also have buying order flow")
    p.add_argument("--dow", action="store_true", help="signals must also have a Dow Theory buy")
    p.add_argument("--tickers", help="file of NSE symbols to use instead of Nifty 500")
    p.add_argument("--out", help="output folder")
    p.add_argument("--min-criteria", type=int, default=None,
                   help=f"show only stocks meeting at least this many of the {N_CRITERIA} criteria (default 5)")
    args = p.parse_args()

    cfg = dict(CONFIG)
    if args.capital: cfg["CAPITAL"] = args.capital
    if args.risk: cfg["RISK_PCT"] = args.risk
    if args.atr_mult: cfg["ATR_STOP_MULT"] = args.atr_mult
    if args.out: cfg["OUTPUT_DIR"] = args.out
    if args.min_criteria: cfg["MIN_CRITERIA"] = max(1, min(N_CRITERIA, args.min_criteria))
    if args.dow: cfg["REQUIRE_DOW_BUY"] = True
    if args.vwap: cfg["REQUIRE_VWAP"] = True
    if args.flow: cfg["REQUIRE_FLOW"] = True
    cfg["UNIVERSE"] = args.universe

    results, bt, path, tracker = run_scan(cfg, args.tickers, args.backtest, timeframe=args.timeframe)

    picks = results[min_criteria_mask(results, cfg)] if not results.empty else results
    n_sig = len(picks)
    print(f"\n{n_sig} {args.timeframe} stocks meet at least {cfg['MIN_CRITERIA']} of {N_CRITERIA} criteria. Top picks:")
    if n_sig:
        print(picks[["Symbol", "Criteria met", "Entry", "Stop-loss", "Target", "Hold approx", "Dow Buy", "Qty"]]
              .head(15).to_string(index=False))
    if not tracker.empty:
        print(f"\nLast {cfg['TRACK_BARS']} candles: " + ", ".join(
            f"{k}: {v}" for k, v in tracker["Status"].value_counts().items()))
    if bt is not None:
        print("\nBacktest:")
        print(bt[1].head(11).to_string(index=False))
    print(f"\nRAJ Screener | saved: {path}\n{DISCLAIMER}\n{SEBI_NOTE}")


if __name__ == "__main__":
    main()
