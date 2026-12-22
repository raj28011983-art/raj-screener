"""
RAJ Screener: open interest (OI) for the F&O Intraday page.

- option chain: PCR, OI support / resistance, max pain, fresh writing per strike
- OI buildup for all F&O symbols: long buildup, short buildup, short covering, long unwinding

Source: Dhan option chain if Dhan is set up (dhan_credentials.txt or Streamlit Secrets), otherwise NSE's public website.
NSE has no official public API and may refuse requests (cloud servers and phones on some
networks); then OIError is raised and the page says so. The rest of the app does not need OI.

OI is a CONFIRMATION only. It is not one of the 5 entry conditions and is not in the backtest
(there is no free intraday OI history). Educational screening aid, not investment advice.
"""
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
NSE_SITES = ["https://www.nseindia.com", "https://www.nseindia.in"]
INDICES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}
NEAR_PCT = 10            # support / resistance: only strikes within 10% of the price
OI_FLAT_PCT = 1.0        # OI change smaller than this is "no clear buildup"
PRICE_FLAT_PCT = 0.1
PCR_BULL, PCR_BEAR = 1.2, 0.8
SIDEWAYS_PCT = 0.5       # support and resistance closer than this (% of price): sideways
DHAN_GAP_SEC = 3.1       # Dhan allows one option-chain request every 3 seconds

BUILDUP = {              # name: (side it supports, short Hinglish meaning)
    "Long buildup": ("BUY", "price upar + OI upar: naye buyers"),
    "Short covering": ("BUY", "price upar + OI neeche: sellers nikal rahe hain"),
    "Short buildup": ("SELL", "price neeche + OI upar: naye sellers"),
    "Long unwinding": ("SELL", "price neeche + OI neeche: buyers nikal rahe hain"),
    "No clear buildup": ("-", "OI ya price mein khaas badlav nahi"),
}
COLS = ["strike", "ce_oi", "ce_chg", "ce_vol", "ce_ltp", "ce_px", "ce_iv",
        "pe_oi", "pe_chg", "pe_vol", "pe_ltp", "pe_px", "pe_iv"]
_nse = {"session": None, "site": None}
_dhan = {"last": 0.0}


class OIError(Exception):
    """OI could not be downloaded. The message is safe to show to the user."""


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return v if np.isfinite(v) else 0.0


# ---------------------------------------------------------------------------
# download: NSE website
# ---------------------------------------------------------------------------
def _nse_get(path, params=None):
    """JSON from the NSE website. Opens the option-chain page first (NSE sets cookies there)."""
    import requests
    sites = [_nse["site"]] if _nse["site"] else []
    sites += [s for s in NSE_SITES if s not in sites]
    for site in sites:
        for fresh in (False, True):
            if not fresh and (_nse["session"] is None or _nse["site"] != site):
                continue
            try:
                if fresh:
                    s = requests.Session()
                    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                                      "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9",
                                      "Referer": site + "/option-chain"})
                    s.get(site + "/option-chain", timeout=8)
                else:
                    s = _nse["session"]
                r = s.get(site + "/api/" + path, params=params, timeout=10)
                js = r.json() if r.status_code == 200 else None
            except Exception:
                js = None
            if isinstance(js, dict) and js:
                _nse.update(session=s, site=site)
                return js
    _nse["session"] = None
    raise OIError("NSE se OI data nahi mila (NSE ne request roki, ya internet / NSE site ki dikkat).")


def _fmt_nse_expiry(d):
    return d.strftime("%d-%b-%Y")


def _parse_expiries(values, fmt):
    out = []
    for v in values or []:
        try:
            out.append(datetime.strptime(str(v), fmt).date())
        except ValueError:
            pass
    return sorted(set(out))


def parse_nse(js, expiry):
    """NSE option-chain-v3 JSON -> (table, spot, time text)."""
    rec = js.get("records") or {}
    want, rows, spot = _fmt_nse_expiry(expiry).lower(), [], _num(rec.get("underlyingValue"))
    for x in rec.get("data") or []:
        e = str(x.get("expiryDates") or x.get("expiryDate") or "").lower()
        if e and e != want:
            continue
        ce, pe = x.get("CE") or {}, x.get("PE") or {}
        spot = spot or _num(ce.get("underlyingValue")) or _num(pe.get("underlyingValue"))
        row = {"strike": _num(x.get("strikePrice"))}
        for p, o in (("ce", ce), ("pe", pe)):
            row.update({f"{p}_oi": _num(o.get("openInterest")), f"{p}_chg": _num(o.get("changeinOpenInterest")),
                        f"{p}_vol": _num(o.get("totalTradedVolume")), f"{p}_ltp": _num(o.get("lastPrice")),
                        f"{p}_px": _num(o.get("change")), f"{p}_iv": _num(o.get("impliedVolatility"))})
        rows.append(row)
    return pd.DataFrame(rows, columns=COLS), spot, str(rec.get("timestamp") or "")


def _nse_chain(symbol, expiry):
    info = _nse_get("option-chain-contract-info", {"symbol": symbol})
    expiries = [e for e in _parse_expiries(info.get("expiryDates"), "%d-%b-%Y") if e >= datetime.now(IST).date()]
    if not expiries:
        raise OIError(f"NSE par {symbol} ki koi option expiry nahi mili.")
    expiry = expiry if expiry in expiries else expiries[0]
    js = _nse_get("option-chain-v3", {"type": "Indices" if symbol in INDICES else "Equity",
                                      "symbol": symbol, "expiry": _fmt_nse_expiry(expiry)})
    df, spot, when = parse_nse(js, expiry)
    return {"source": "NSE", "expiries": expiries, "expiry": expiry, "df": df, "spot": spot, "time": when}


# ---------------------------------------------------------------------------
# download: Dhan
# ---------------------------------------------------------------------------
def parse_dhan(js):
    """Dhan /optionchain JSON -> (table, spot). OI change = oi - previous_oi."""
    d = js.get("data") or {}
    rows = []
    for k, x in (d.get("oc") or {}).items():
        row = {"strike": _num(k)}
        for p in ("ce", "pe"):
            o = x.get(p) or {}
            ltp, prev = _num(o.get("last_price")), _num(o.get("previous_close_price"))
            row.update({f"{p}_oi": _num(o.get("oi")),
                        f"{p}_chg": _num(o.get("oi")) - _num(o.get("previous_oi")),
                        f"{p}_vol": _num(o.get("volume")), f"{p}_ltp": ltp,
                        f"{p}_px": ltp - prev if ltp and prev else 0.0,
                        f"{p}_iv": _num(o.get("implied_volatility"))})
        rows.append(row)
    return pd.DataFrame(rows, columns=COLS), _num(d.get("last_price"))


def _dhan_chain(symbol, yahoo, expiry):
    """(chain, "") from Dhan, or (None, reason) when Dhan is not set up / does not answer."""
    try:
        import dhan_data as dd
    except ImportError:
        return None, "Dhan juda nahi hai"
    cred = dd.read_credentials()
    if not cred or not cred["use"]:
        return None, "Dhan juda nahi hai"
    if dd._state["disabled_reason"]:
        return None, dd._state["disabled_reason"].split(" — ")[0]
    try:
        sec = dd.security_for(yahoo)
        if sec is None:
            return None, "Dhan ki list mein ye symbol nahi mila"
        under = {"UnderlyingScrip": int(sec[0]), "UnderlyingSeg": sec[1]}
        js = dd._post("/optionchain/expirylist", under, cred, tries=2)
        expiries = [e for e in _parse_expiries((js or {}).get("data"), "%Y-%m-%d") if e >= datetime.now(IST).date()]
        if not expiries:
            return None, "Dhan ne expiry list nahi di"
        expiry = expiry if expiry in expiries else expiries[0]
        wait = DHAN_GAP_SEC - (time.time() - _dhan["last"])
        if wait > 0:
            time.sleep(wait)
        _dhan["last"] = time.time()
        js = dd._post("/optionchain", dict(under, Expiry=expiry.isoformat()), cred, tries=2)
        df, spot = parse_dhan(js or {})
        if df.empty or not spot:
            return None, "Dhan ne option chain nahi diya"
        return {"source": "Dhan", "expiries": expiries, "expiry": expiry, "df": df, "spot": spot,
                "time": datetime.now(IST).strftime("%d-%b-%Y %H:%M:%S")}, ""
    except dd.DhanAuthError as e:
        if str(e) in ("DH-902", "806"):
            return None, "Dhan Data API active nahi hai (subscription check karo)"
        return None, "Dhan token galat ya expire hai (naya token daalo, 24 ghante chalta hai)"
    except Exception as e:
        return None, f"Dhan se jawab nahi mila ({type(e).__name__})"


def fetch_chain(symbol, yahoo=None, expiry=None):
    """Option chain of one F&O symbol (nearest expiry by default). Raises OIError."""
    symbol = symbol.upper().strip()
    ch, why = _dhan_chain(symbol, yahoo or f"{symbol}.NS", expiry)
    if ch is None:
        try:
            ch = _nse_chain(symbol, expiry)
        except OIError as e:
            raise OIError(f"{e} {why}.") from None
    df = ch["df"]
    df = df[(df["strike"] > 0) & ((df["ce_oi"] > 0) | (df["pe_oi"] > 0))]
    if df.empty or not ch["spot"]:
        raise OIError(f"{symbol} ka option chain khaali aaya. Thodi der baad dobara try karo.")
    ch["df"] = df.sort_values("strike").reset_index(drop=True)
    ch["symbol"] = symbol
    return ch


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------
def buildup(price_chg, oi_chg, price_flat=0.0, oi_flat=0.0):
    """Classify price change against OI change."""
    if pd.isna(price_chg) or pd.isna(oi_chg) or abs(price_chg) <= price_flat or abs(oi_chg) <= oi_flat:
        return "No clear buildup"
    if price_chg > 0:
        return "Long buildup" if oi_chg > 0 else "Short covering"
    return "Short buildup" if oi_chg > 0 else "Long unwinding"


def max_pain(df):
    """Strike where option buyers would collect the least at expiry."""
    k = df["strike"].values
    pay = [(df["ce_oi"].values * np.maximum(s - k, 0)).sum() + (df["pe_oi"].values * np.maximum(k - s, 0)).sum()
           for s in k]
    return float(k[int(np.argmin(pay))])


def _top(df, col):
    d = df[df[col] > 0]
    return float(d.loc[d[col].idxmax(), "strike"]) if len(d) else None


def analyse(ch):
    """PCR, support / resistance, max pain and a simple bias from one chain."""
    df, spot = ch["df"], ch["spot"]
    ce, pe = df["ce_oi"].sum(), df["pe_oi"].sum()
    near = df[(df["strike"] - spot).abs() <= spot * NEAR_PCT / 100]
    above, below = near[near["strike"] >= spot], near[near["strike"] <= spot]
    pcr = pe / ce if ce > 0 else np.nan
    ce_chg, pe_chg = df["ce_chg"].sum(), df["pe_chg"].sum()
    # two plain votes: total PCR, and which side added more OI today
    v1 = 1 if pcr >= PCR_BULL else -1 if pcr <= PCR_BEAR else 0
    gap, size = pe_chg - ce_chg, abs(pe_chg) + abs(ce_chg)
    v2 = 0 if size == 0 or abs(gap) < 0.1 * size else 1 if gap > 0 else -1
    bias = "Bullish" if v1 + v2 > 0 else "Bearish" if v1 + v2 < 0 else "Neutral"
    sup, res = _top(below, "pe_oi"), _top(above, "ce_oi")
    sideways = bool(sup and res and res - sup <= spot * SIDEWAYS_PCT / 100)
    return {"spot": spot, "sideways": sideways, "pcr": pcr, "ce_oi": ce, "pe_oi": pe, "ce_chg": ce_chg, "pe_chg": pe_chg,
            "resistance": res, "support": sup,
            "ce_writing": _top(near, "ce_chg"), "pe_writing": _top(near, "pe_chg"),
            "max_pain": max_pain(df), "bias": bias}


def trade_check(row, a):
    """How the chain fits one setup (Side, Entry, Target). List of (ok, text); levels are not changed."""
    buy, out = row["Side"] == "BUY", []
    e, t = row["Entry"], row["Target"]
    wall = a["resistance"] if buy else a["support"]
    name = "resistance" if buy else "support"
    if wall:
        blocked = e < wall < t if buy else t < wall < e
        out.append((not blocked, f"OI {name} {wall:,.0f} target se pehle hai" if blocked
                    else f"Target ke raste mein OI {name} nahi"))
    if a["sideways"]:
        out.append((False, "Sideways: OI support aur resistance bahut paas hain"))
    if a["bias"] != "Neutral":
        ok = (a["bias"] == "Bullish") == buy
        out.append((ok, f"OI bias {a['bias']} (PCR {a['pcr']:.2f}), {'setup ke saath' if ok else 'setup ke khilaf'}"))
    return out


def strike_table(ch, a, n=10):
    """n strikes on each side of the price, with the buildup in each option."""
    df = ch["df"]
    i = int((df["strike"] - a["spot"]).abs().values.argmin())
    d = df.iloc[max(0, i - n):i + n + 1]
    return pd.DataFrame({
        "Call buildup": [buildup(p, o) for p, o in zip(d["ce_px"], d["ce_chg"])],
        "Call OI": d["ce_oi"].values, "Call OI change": d["ce_chg"].values, "Call price": d["ce_ltp"].values,
        "Strike": d["strike"].values,
        "Put price": d["pe_ltp"].values, "Put OI change": d["pe_chg"].values, "Put OI": d["pe_oi"].values,
        "Put buildup": [buildup(p, o) for p, o in zip(d["pe_px"], d["pe_chg"])]})


# ---------------------------------------------------------------------------
# OI change of all F&O symbols
# ---------------------------------------------------------------------------
def parse_spurts(js):
    """NSE 'OI spurts' JSON -> Symbol, OI, Prev OI, OI change %."""
    rows = []
    for x in js.get("data") or []:
        now, prev = _num(x.get("latestOI")), _num(x.get("prevOI"))
        if x.get("symbol") and prev > 0:
            rows.append({"Symbol": str(x["symbol"]).strip().upper(), "OI": now, "Prev OI": prev,
                         "OI change %": round((now / prev - 1) * 100, 2)})
    return pd.DataFrame(rows, columns=["Symbol", "OI", "Prev OI", "OI change %"]).drop_duplicates("Symbol")


def fetch_oi_change():
    """(table, time text) for all F&O symbols (futures + options OI together). Raises OIError."""
    js = _nse_get("live-analysis-oi-spurts-underlyings")
    d = parse_spurts(js)
    if d.empty:
        raise OIError("NSE ki OI list khaali aayi. Thodi der baad dobara try karo.")
    return d, str(js.get("timestamp") or "")


def add_buildup(res, oi_df):
    """Scan result (Symbol, Price, Day %) + OI change -> buildup table, biggest OI change first."""
    d = res[["Symbol", "Price", "Day %"]].merge(oi_df[["Symbol", "OI change %"]], on="Symbol")
    d["Buildup"] = [buildup(p, o, PRICE_FLAT_PCT, OI_FLAT_PCT) for p, o in zip(d["Day %"], d["OI change %"])]
    d["Supports"] = d["Buildup"].map(lambda b: BUILDUP[b][0])
    return d.sort_values("OI change %", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
