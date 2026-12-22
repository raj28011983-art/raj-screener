"""
RAJ Screener: optional DhanHQ market data (in place of Yahoo Finance).

How it works
- Put your Dhan Client ID and Access Token in  dhan_credentials.txt  next to this file:
      client_id=1000000001
      access_token=eyJ0eXAiOi...
  (see "DHAN SE DATA KAISE JODEIN.txt"). Nothing is hardcoded; the token is never printed
  or shown in the app.
- If the file is missing, the token has expired, the Data API is not active, or a symbol
  cannot be found, the app quietly uses Yahoo Finance for those symbols.
- Dhan has 1/5/15/25/60 minute and daily candles. 30 min is built from 15 min candles.
  Weekly/monthly are built from daily candles by the screener (as before).
- Symbols are mapped to Dhan security IDs with Dhan's public instrument list
  (api-scrip-master.csv), saved once a day as dhan_instruments.csv.

Screening aid only, not investment advice.
"""
import os
import time
from datetime import datetime, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CRED_FILE = os.path.join(HERE, "dhan_credentials.txt")
MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
MASTER_FILE = os.path.join(HERE, "dhan_instruments.csv")
API = "https://api.dhan.co/v2"

INTRADAY_MIN = {"1m": 1, "5m": 5, "15m": 15, "30m": 15, "1h": 60, "60m": 60}  # 30m: resampled from 15m
INTRADAY_DAYS_PER_CALL = 89          # Dhan: max 90 days per intraday request
INTRADAY_MAX_YEARS = 5               # Dhan keeps ~5 years of intraday candles
MIN_GAP_SEC = 0.35                   # gentle on Dhan's rate limit
DEFAULT_MAX_CALLS = 600              # bigger jobs (e.g. 2 years of 1h for 500 stocks) use Yahoo
AUTH_ERRORS = {"DH-901", "DH-902", "DH-903", "806", "807", "808", "809", "810"}
RETRY_ERRORS = {"DH-904", "805"}

# Yahoo ticker -> Dhan index symbol, with fallback security IDs (used if the list lookup fails)
INDEX_MAP = {"^NSEI": ("NIFTY", "13"), "^NSEBANK": ("BANKNIFTY", "25"),
             "NIFTY_FIN_SERVICE.NS": ("FINNIFTY", "27"), "NIFTY_MID_SELECT.NS": ("MIDCPNIFTY", "442"),
             "^NSMIDCP": ("NIFTYNXT50", "38"), "^CRSLDX": ("NIFTY 500", None)}

# What the last download used. The app shows this ("Data: Dhan" / "Data: Yahoo").
LAST = {"source": "Yahoo", "dhan": 0, "yahoo": 0, "cache": 0, "note": ""}
_state = {"disabled_reason": None, "last_call": 0.0}
_master = {"df": None}


# ---------------------------------------------------------------------------
# credentials
# ---------------------------------------------------------------------------
def read_credentials(path=CRED_FILE):
    """From dhan_credentials.txt, else from Streamlit Secrets (online app). None if neither is filled."""
    c = _file_credentials(path) or _secret_credentials()
    if c and _state["disabled_reason"] and _state.get("bad_token") not in (None, c["access_token"]):
        reset()                                      # a new token was put in: try Dhan again
    return c


def _secret_credentials():
    """Streamlit Secrets lines:  dhan_client_id = "..."  and  dhan_access_token = "..."  """
    try:
        import streamlit as st
        cid = str(st.secrets.get("dhan_client_id", "") or "").strip()
        tok = str(st.secrets.get("dhan_access_token", "") or "").strip()
    except Exception:                                # no secrets file / not running in Streamlit
        return None
    if not cid or not tok or "yahan" in tok.lower():
        return None
    return {"client_id": cid, "access_token": tok, "max_calls": DEFAULT_MAX_CALLS, "use": True}


def _file_credentials(path):
    """{'client_id', 'access_token', 'max_calls', 'use'} or None. Accepts key=value lines,
    or just two lines (client id, then token). Lines starting with # are ignored."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
    except Exception:
        return None
    kv, bare = {}, []
    for l in lines:
        if "=" in l or ":" in l:
            sep = "=" if "=" in l else ":"
            k, v = l.split(sep, 1)
            kv[k.strip().lower().replace(" ", "_").replace("-", "_")] = v.strip().strip('"').strip("'")
        else:
            bare.append(l)
    cid = kv.get("client_id") or kv.get("clientid") or (bare[0] if len(bare) >= 2 else "")
    tok = kv.get("access_token") or kv.get("token") or (bare[1] if len(bare) >= 2 else "")
    if not cid or not tok or "xxxx" in tok.lower() or "yahan" in tok.lower():
        return None
    try:
        max_calls = int(kv.get("max_calls", DEFAULT_MAX_CALLS))
    except ValueError:
        max_calls = DEFAULT_MAX_CALLS
    use = kv.get("use", "yes").lower() not in ("no", "off", "0", "false", "nahi")
    return {"client_id": cid, "access_token": tok, "max_calls": max_calls, "use": use}


TEMPLATE = """# RAJ Screener - Dhan data (optional). Guide: "DHAN SE DATA KAISE JODEIN.txt"
# Neeche 'yahan...' hata kar apna Client ID aur Access Token paste karein, file save karein.
# Ye file kisi ko mat bhejein (WhatsApp / email par bhi nahi).
client_id=yahan_client_id
access_token=yahan_access_token
# Dhan band karna ho to: use=no
use=yes
"""


def ensure_template(path=CRED_FILE):
    """Create an empty dhan_credentials.txt (placeholders) the first time, so it is easy to fill."""
    if not os.path.exists(path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(TEMPLATE)
        except Exception:
            pass


def status():
    """(ready, text) for the UI. Never contains the token."""
    ensure_template()
    c = read_credentials()
    if c is None:
        return False, "dhan_credentials.txt khaali hai (online app mein: Secrets) — Yahoo data use ho raha hai"
    if not c["use"]:
        return False, "dhan_credentials.txt me use=no hai — Yahoo data use ho raha hai"
    if _state["disabled_reason"]:
        return False, _state["disabled_reason"]
    return True, f"Dhan connected (client ID …{c['client_id'][-4:]})"


def reset():
    """Try Dhan again (after you update the token)."""
    _state["disabled_reason"] = None


# ---------------------------------------------------------------------------
# instrument list (symbol -> security id)
# ---------------------------------------------------------------------------
def _download_master(timeout=30):
    import requests
    r = requests.get(MASTER_URL, timeout=timeout)
    r.raise_for_status()
    from io import StringIO
    df = pd.read_csv(StringIO(r.text), low_memory=False, dtype=str)
    return df


def _slim(df):
    """Keep NSE equity + index rows: Symbol, SecurityId, Kind, Series, Name."""
    need = {"SEM_EXM_EXCH_ID", "SEM_SMST_SECURITY_ID", "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL"}
    if not need.issubset(df.columns):
        raise ValueError("Dhan instrument list format changed")
    d = df[df["SEM_EXM_EXCH_ID"].astype(str).str.upper().eq("NSE")
           & df["SEM_INSTRUMENT_NAME"].astype(str).str.upper().isin(["EQUITY", "INDEX"])].copy()
    if "SEM_SEGMENT" in d:
        d = d[d["SEM_SEGMENT"].astype(str).str.upper().isin(["E", "I"])]
    out = pd.DataFrame({
        "Symbol": d["SEM_TRADING_SYMBOL"].astype(str).str.upper().str.strip(),
        "SecurityId": d["SEM_SMST_SECURITY_ID"].astype(str).str.strip(),
        "Kind": d["SEM_INSTRUMENT_NAME"].astype(str).str.upper(),
        "Series": d["SEM_SERIES"].astype(str).str.upper() if "SEM_SERIES" in d else "",
        "Name": d["SM_SYMBOL_NAME"].astype(str).str.upper() if "SM_SYMBOL_NAME" in d else "",
    })
    return out


def load_master(refresh_hours=20):
    """Saved list (refreshed from Dhan about once a day). None if never downloaded and offline."""
    if _master["df"] is not None:
        return _master["df"]
    fresh = os.path.exists(MASTER_FILE) and (time.time() - os.path.getmtime(MASTER_FILE)) < refresh_hours * 3600
    df = None
    if not fresh:
        try:
            df = _slim(_download_master())
            df.to_csv(MASTER_FILE, index=False)
        except Exception:
            df = None
    if df is None and os.path.exists(MASTER_FILE):
        try:
            df = pd.read_csv(MASTER_FILE, dtype=str).fillna("")
        except Exception:
            df = None
    _master["df"] = df
    return df


def security_for(ticker, master=None):
    """Yahoo-style ticker ('RELIANCE.NS', '^NSEI') -> (security_id, segment, instrument) or None."""
    master = load_master() if master is None else master
    if ticker in INDEX_MAP:
        name, fallback = INDEX_MAP[ticker]
        sid = None
        if master is not None:
            m = master[(master["Kind"] == "INDEX") & ((master["Symbol"] == name) | (master["Name"] == name))]
            if len(m):
                sid = m["SecurityId"].iat[0]
        sid = sid or fallback
        return (sid, "IDX_I", "INDEX") if sid else None
    if ticker.startswith("^") or master is None:
        return None
    sym = ticker.upper().replace(".NS", "").strip()
    m = master[(master["Kind"] == "EQUITY") & (master["Symbol"] == sym)]
    if len(m) > 1 and (m["Series"] == "EQ").any():
        m = m[m["Series"] == "EQ"]
    if not len(m):
        return None
    return (m["SecurityId"].iat[0], "NSE_EQ", "EQUITY")


# ---------------------------------------------------------------------------
# API calls
# ---------------------------------------------------------------------------
class DhanAuthError(Exception):
    pass


def _post(endpoint, payload, cred, session=None, tries=4):
    import requests
    s = session or requests
    headers = {"access-token": cred["access_token"], "client-id": cred["client_id"],
               "Content-Type": "application/json", "Accept": "application/json"}
    for attempt in range(tries):
        gap = MIN_GAP_SEC - (time.time() - _state["last_call"])
        if gap > 0:
            time.sleep(gap)
        _state["last_call"] = time.time()
        try:
            r = s.post(API + endpoint, json=payload, headers=headers, timeout=20)
        except Exception as e:                      # network problem
            if attempt == tries - 1:
                raise RuntimeError(f"Dhan network error: {type(e).__name__}")
            time.sleep(1.5 * (attempt + 1))
            continue
        try:
            js = r.json()
        except Exception:
            js = {}
        code = str((js or {}).get("errorCode", "")) if isinstance(js, dict) else ""
        if 200 <= r.status_code < 300 and not code:
            return js
        if r.status_code in (401, 403) or code in AUTH_ERRORS:
            raise DhanAuthError(code or str(r.status_code))
        if r.status_code == 429 or r.status_code >= 500 or code in RETRY_ERRORS:
            time.sleep(2 ** (attempt + 1))
            continue
        return None                                  # e.g. bad request / no data for this symbol
    return None


def _to_frame(js, intraday):
    if not isinstance(js, dict) or not js.get("timestamp"):
        return None
    n = len(js["timestamp"])
    vol = js.get("volume") or [0] * n
    df = pd.DataFrame({"Open": js["open"], "High": js["high"], "Low": js["low"],
                       "Close": js["close"], "Volume": vol[:n]})
    ts = pd.to_datetime(pd.Series(js["timestamp"], dtype="float64"), unit="s", utc=True)
    ist = ts.dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    if intraday:
        mins = ist.dt.hour * 60 + ist.dt.minute
        if ((mins < 9 * 60) | (mins > 15 * 60 + 30)).mean() > 0.5:   # already IST-based epoch
            ist = ts.dt.tz_localize(None)
        df.index = pd.DatetimeIndex(ist.values)
    else:
        df.index = pd.DatetimeIndex(ist.dt.normalize().values)
    df.index.name = "Datetime" if intraday else "Date"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df[["Open", "High", "Low", "Close", "Volume"]].astype(float).dropna()


def _period_start(period, now):
    if period == "max":
        return datetime(2000, 1, 1)
    for suf, mult in (("mo", 31), ("y", 365), ("d", 1)):
        if period.endswith(suf):
            return now - timedelta(days=int(float(period[:-len(suf)]) * mult))
    return now - timedelta(days=365)


def _chunks(start, end):
    out, a = [], start
    while a < end:
        b = min(a + timedelta(days=INTRADAY_DAYS_PER_CALL), end)
        out.append((a, b))
        a = b
    return out


def fetch_one(ticker, period, interval, cred, master=None, session=None, now=None):
    """One symbol from Dhan -> DataFrame (IST, no timezone) or None."""
    sec = security_for(ticker, master)
    if sec is None:
        return None
    sid, seg, inst = sec
    now = now or datetime.now()
    start = _period_start(period, now)
    if interval == "1d":
        js = _post("/charts/historical", {"securityId": sid, "exchangeSegment": seg, "instrument": inst,
                                          "expiryCode": 0, "oi": False,
                                          "fromDate": start.strftime("%Y-%m-%d"),
                                          "toDate": (now + timedelta(days=1)).strftime("%Y-%m-%d")},
                   cred, session)
        return _to_frame(js, intraday=False)
    mins = INTRADAY_MIN[interval]
    start = max(start, now - timedelta(days=365 * INTRADAY_MAX_YEARS))
    parts = []
    for a, b in _chunks(start, now + timedelta(days=1)):
        js = _post("/charts/intraday", {"securityId": sid, "exchangeSegment": seg, "instrument": inst,
                                        "interval": str(mins), "oi": False,
                                        "fromDate": a.strftime("%Y-%m-%d 09:00:00"),
                                        "toDate": b.strftime("%Y-%m-%d 15:59:00")}, cred, session)
        f = _to_frame(js, intraday=True)
        if f is not None and len(f):
            parts.append(f)
    if not parts:
        return None
    df = pd.concat(parts)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    if interval == "30m":                         # 15m -> 30m candles from 9:15
        df = df.resample("30min", origin="start_day", offset="15min", label="left").agg(
            {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna()
    return df


def calls_needed(n_tickers, period, interval, now=None):
    if interval == "1d":
        return n_tickers
    now = now or datetime.now()
    start = max(_period_start(period, now), now - timedelta(days=365 * INTRADAY_MAX_YEARS))
    return n_tickers * max(1, len(_chunks(start, now + timedelta(days=1))))


def supported(interval):
    return interval == "1d" or interval in INTRADAY_MIN


def fetch(tickers, period, interval, progress=None, session=None):
    """Try Dhan for these tickers. Returns ({ticker: df}, note). Tickers missing from the
    result should be fetched from Yahoo by the caller."""
    cred = read_credentials()
    if cred is None or not cred["use"]:
        return {}, "Dhan file nahi"
    if _state["disabled_reason"]:
        return {}, _state["disabled_reason"]
    if not supported(interval):
        return {}, f"Dhan par {interval} candles nahi"
    calls = calls_needed(len(tickers), period, interval)
    if calls > cred["max_calls"]:
        return {}, (f"bahut bada download ({calls} Dhan requests) — speed ke liye Yahoo use kiya "
                    f"(dhan_credentials.txt me max_calls badha sakte hain)")
    master = load_master()
    if master is None:
        return {}, "Dhan instrument list download nahi hui"
    out, t0 = {}, time.time()
    for i, t in enumerate(tickers):
        try:
            df = fetch_one(t, period, interval, cred, master, session)
        except DhanAuthError as e:
            code = str(e)
            if code in ("DH-902",):
                msg = "Dhan Data API active nahi (subscription check karein) — Yahoo use ho raha hai"
            else:
                msg = "Dhan token galat / expire ho gaya (naya token daalein) — Yahoo use ho raha hai"
            _state["disabled_reason"], _state["bad_token"] = msg, cred["access_token"]
            return out, msg
        except Exception:
            df = None
        if df is not None and len(df):
            out[t] = df
        if progress and (i % 5 == 4 or i == len(tickers) - 1):
            done = i + 1
            el = time.time() - t0
            progress(done, len(tickers), el / done * (len(tickers) - done))
    return out, ""
