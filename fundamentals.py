"""RAJ Screener: fundamental screening of BSE + NSE cash stocks.

Buffett-style quality (ROE, ROCE, low debt, growing sales and profit, real cash) plus Graham's margin of
safety (P/E and P/B against the sector, and price against a simple fair value).

1. scan() gets price, EPS, book value and market cap of every listed stock from Yahoo's screener, one sector
   at a time (so the sector is known), and works out each sector's median P/E and P/B.
2. The profitable, cheaper ones are checked in depth: 3-4 years of annual accounts per company.
   Cloud servers are often refused by Yahoo's screener, so the app ships a dated copy of the list
   (fund_universe.csv) and of the accounts (fund_accounts.csv); see build_bundle(). Prices are still fetched live.
3. evaluate() applies the rules to that raw data, so changing a rule needs no new download.
"""
import functools
import math
import os
import pickle
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "output", "cache_fund")
LAST_SCAN = os.path.join(HERE, "output", "RAJ_fund_last.pkl")
UNIVERSE_FILE = os.path.join(HERE, "fund_universe.csv")
ACCOUNTS_FILE = os.path.join(HERE, "fund_accounts.csv")
BUNDLE_DAYS = 30          # shipped accounts are used without asking Yahoo until they are this old
BUNDLE_MIN_CR = 100       # smallest company in the shipped list, Rs crore
CACHE_DAYS = 7            # annual accounts change once a year
PAGE = 250                # Yahoo's largest page
WORKERS = 4
RETRY_WAIT = 4            # seconds
MAX_REFUSED = 3           # second tries refused in a row before giving up
PRE_ROE = 10              # % (EPS / book value) needed before a company's accounts are downloaded
STALE_DAYS = 5            # no trade for this long after the newest quote: not live any more
SPLIT_DAYS = 120          # after a split / bonus Yahoo's EPS and book value can stay unadjusted for a while
MIN_PEERS = 8             # fewer companies than this: no sector median

FUND_CONFIG = {
    "ROE_MIN": 15.0, "ROCE_MIN": 15.0, "DE_MAX": 1.0,
    "GROWTH_MIN": 8.0,        # % a year, sales and profit
    "CFO_MIN": 0.8,           # operating cash flow / net profit, all years added up
    "MOS_MIN": 20.0,          # % price must be below fair value
    "GROWTH_CAP": 10.0,       # % growth used in the fair value is never more than this
    "BOND_YIELD": 7.5,        # % AAA corporate bond yield in Graham's formula
    "MIN_CHECKS": 7,
}
SECTORS = {"Basic Materials": "Metals, Chemicals, Cement", "Industrials": "Industrials", "Technology": "IT / Technology",
           "Communication Services": "Telecom / Media", "Healthcare": "Pharma / Healthcare", "Real Estate": "Real Estate",
           "Energy": "Oil, Gas, Energy", "Utilities": "Power / Utilities", "Financial Services": "Banks / Finance",
           "Consumer Defensive": "FMCG", "Consumer Cyclical": "Auto / Consumer"}
FINANCE = "Financial Services"
EXCHANGES = {"NSE": ("NSI", ".NS"), "BSE": ("BSE", ".BO")}
QUALITY = [("q_roe", "ROE"), ("q_roce", "ROCE"), ("q_de", "Debt/Equity"), ("q_sales", "Sales growth"),
           ("q_profit", "Profit growth"), ("q_cfo", "Cash flow")]
VALUE = [("v_mos", "Margin of safety"), ("v_pe", "P/E vs sector"), ("v_pb", "P/B vs sector")]
CHECKS = QUALITY + VALUE
N_CHECKS = len(CHECKS)
DISCLAIMER = ("Sirf educational screening hai, investment advice nahi. Fair value ek simple formula ka andaza hai, "
              "target price nahi. Yahoo ka data purana ya galat ho sakta hai: annual report khud dekhein.")


class FundError(Exception):
    """Message is shown to the user."""


def num(x):
    """float, or None for missing / non-numeric / infinite."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _why(e):
    s = f"{type(e).__name__}: {e}"
    if any(w in s for w in ("RateLimit", "Too Many Requests", "429", "Invalid Crumb", "401")):
        code = "429" if "429" in s or "Too Many" in s or "RateLimit" in s else "401"
        return f"Yahoo ne is server / internet ko rok diya (error {code}). 15-30 minute baad try karo"
    return s[:160]


# ---------------------------------------------------------------------------
# Step 1: every listed stock
# ---------------------------------------------------------------------------
def quote_row(q, sector, exch):
    """One stock from a Yahoo quote. Per-share numbers are dropped when the accounts aren't in rupees."""
    sym = str(q.get("symbol", ""))
    price, eps, bv = (num(q.get(k)) for k in ("regularMarketPrice", "epsTrailingTwelveMonths", "bookValue"))
    price = price or num(q.get("currentPrice"))
    eps = eps if eps is not None else num(q.get("trailingEps"))
    vol = num(q.get("averageDailyVolume3Month")) or num(q.get("averageVolume"))
    row = {"Yahoo": sym, "Symbol": sym.rsplit(".", 1)[0], "Name": q.get("longName") or q.get("shortName") or sym,
           "Exchange": exch, "Sector": sector, "Price": price, "MCap": num(q.get("marketCap")),
           "EPS": eps, "BV": bv, "Turnover": vol * price if vol and price else None, "Time": num(q.get("regularMarketTime")),
           "ROE0": eps / bv * 100 if eps is not None and bv and bv > 0 else None}
    cur = q.get("financialCurrency")
    row["FX"] = cur if cur and cur != "INR" else None
    if row["FX"]:
        row["EPS"] = row["BV"] = None
    row["Old"] = False              # True: price is from the shipped list, not live
    return with_ratios(row)


def with_ratios(row):
    """Set P/E and P/B from the row's price, EPS and book value."""
    price = row["Price"]
    row["PE"] = price / row["EPS"] if price and row["EPS"] and row["EPS"] > 0 else None
    row["PB"] = price / row["BV"] if price and row["BV"] and row["BV"] > 0 else None
    return row


@functools.lru_cache(maxsize=1)
def _bundled_universe():
    """(rows, date) of the shipped stock list; ([], None) without the file."""
    try:
        d = pd.read_csv(UNIVERSE_FILE, dtype={"Yahoo": str, "Name": str, "FX": str})
    except (OSError, ValueError):
        return [], None
    asof = datetime.strptime(d.pop("AsOf").iloc[0], "%Y-%m-%d")
    rows = d.astype(object).where(d.notna(), None).to_dict("records")
    for r in rows:
        r.update(Symbol=r["Yahoo"].rsplit(".", 1)[0], Time=None, Old=True)
        with_ratios(r)
    return rows, asof


@functools.lru_cache(maxsize=1)
def _bundled_accounts():
    """({yahoo symbol: summarise_accounts()}, date) from the shipped file."""
    try:
        d = pd.read_csv(ACCOUNTS_FILE)
    except (OSError, ValueError):
        return {}, None
    asof = datetime.strptime(d.pop("AsOf").iloc[0], "%Y-%m-%d")
    d["Year"] = pd.to_datetime(d["Year"]).dt.date
    d = d.astype(object).where(d.notna(), None)
    return {r.pop("Yahoo"): r for r in d.to_dict("records")}, asof


def _fetch_sector(exch, sector):
    """All stocks of one sector on one exchange."""
    import yfinance as yf
    Q = yf.EquityQuery
    query = Q("and", [Q("eq", ["exchange", EXCHANGES[exch][0]]), Q("eq", ["sector", sector])])
    rows, offset = [], 0
    while True:
        got = yf.screen(query, offset=offset, size=PAGE, sortField="intradaymarketcap", sortAsc=False) or {}
        quotes = got.get("quotes") or []
        rows += [quote_row(q, sector, exch) for q in quotes if q.get("quoteType", "EQUITY") == "EQUITY"]
        offset += len(quotes)
        if len(quotes) < PAGE or offset >= (got.get("total") or 0):
            return rows


def _name_key(name):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(limited|ltd|the)\b", "", str(name).lower()))


def tidy(df, exchanges, min_mcap, log=print):
    """One row per company: the live NSE listing if there is one, else BSE."""
    # Yahoo leaves out the market cap of many NSE listings (TCS, for one): take it from the BSE listing
    bse = df[(df["Exchange"] == "BSE") & df["MCap"].notna()].drop_duplicates("Symbol").set_index("Symbol")["MCap"]
    df = df.assign(MCap=pd.to_numeric(df["MCap"]).fillna(df["Symbol"].map(bse)), _n=df["Name"].map(_name_key))
    df = df[df["Exchange"].isin(exchanges) & df["Price"].notna()]
    df = df[~(df["Time"] < df["Time"].max() - STALE_DAYS * 86400)]          # suspended, or an old symbol
    unknown = df[df["MCap"].isna()]
    if len(unknown):
        log(f"⚠️ {len(unknown)} stocks ki market cap Yahoo ke paas nahi hai, wo chhod diye")
    df = df[df["MCap"] >= min_mcap].sort_values("Time", ascending=False, kind="stable")
    named = df["_n"] != ""
    df = df[~(named & df.duplicated(["Exchange", "_n"]))]                   # renamed: newest symbol only
    nse = df[df["Exchange"] == "NSE"]
    dup = (df["Exchange"] == "BSE") & (df["Symbol"].isin(nse["Symbol"]) | df["_n"].isin(set(nse["_n"]) - {""}))
    return df[~dup].drop_duplicates("Yahoo").drop(columns="_n").sort_values("MCap", ascending=False).reset_index(drop=True)


def load_universe(exchanges, min_mcap, progress=None, log=print):
    # both exchanges always: the BSE list fills gaps in the NSE one
    jobs, rows, errors = [(e, s) for e in EXCHANGES for s in SECTORS], [], []
    blocked = threading.Event()

    def one(job):
        if blocked.is_set():
            raise FundError(blocked.why)
        try:
            return _fetch_sector(*job)
        except Exception as e:
            if "rok diya" in _why(e) and not rows:      # refused from the start: don't ask 21 more times
                blocked.why = _why(e)
                blocked.set()
            raise
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(one, job): job for job in jobs}
        for i, f in enumerate(as_completed(futs), 1):
            try:
                rows += f.result()
            except Exception as e:
                errors.append((futs[f], _why(e)))
            if progress:
                progress(f"Step 1/2: stock list aa rahi hai · {len(rows):,} stocks mile", i / len(jobs))
    failed, refused = errors[:], 0       # Yahoo refuses some calls in a burst: one slower second try
    for i, (job, _) in enumerate(failed, 1):
        if progress:
            progress(f"Step 1/2: Yahoo ne kuch hisse roke, dobara maang rahe hain ({i}/{len(failed)}) · "
                     f"{len(rows):,} stocks mile", 1.0)
        time.sleep(RETRY_WAIT)
        try:
            rows += _fetch_sector(*job)
            errors, refused = [x for x in errors if x[0] != job], 0
        except Exception:
            refused += 1
            if refused == MAX_REFUSED:   # really blocked: say so now, don't keep the user waiting
                break
    asof = None
    if errors:                           # the refused parts come from the shipped list
        spare, asof = _bundled_universe()
        gaps = {job for job, _ in errors}
        rows += [r for r in spare if (r["Exchange"], r["Sector"]) in gaps]
        if spare:
            log(f"ℹ️ {errors[0][1]}. {len(errors)}/{len(jobs)} hisse app ki apni list ({asof:%d %b %Y}) se liye")
            errors = []
    uni = tidy(pd.DataFrame(rows), exchanges, min_mcap, log) if rows else pd.DataFrame()
    if uni.empty:
        raise FundError("Yahoo se stock list nahi mili. " + (errors[0][1] if errors else "Khali jawab aaya."))
    if errors:
        log("⚠️ Ye hisse nahi mile: " + ", ".join(f"{e} {SECTORS[s]}" for (e, s), _ in errors) + f" ({errors[0][1]})")
    return uni, len(errors), asof


def live_prices(cand, n, progress=None, log=print):
    """Replace the shipped list's prices of the n cheapest candidates by today's. A company whose price can't be
    fetched keeps the old one and stays marked Old."""
    import nse_screener as scr
    todo = list(cand.loc[cand["Old"].astype(bool), "Yahoo"].head(n))
    if not todo:
        return cand
    if progress:
        progress(f"Step 1/2: {len(todo):,} stocks ke aaj ke price aa rahe hain", 0.0)
    try:
        got = scr.fetch_data(todo, "6mo", progress=(lambda a, b, left: progress(
            f"Step 1/2: aaj ke price aa rahe hain · {a}/{b} stocks", a / b if b else 1.0)) if progress else None)
    except Exception as e:
        log(f"⚠️ Aaj ke price nahi mile: {_why(e)}")
        got = {}
    out = []
    for r in cand.astype(object).where(cand.notna(), None).to_dict("records"):
        h = got.get(r["Yahoo"])
        if h is not None and len(h):
            new = float(h["Close"].iloc[-1])
            r["MCap"] *= new / r["Price"]
            r.update(Price=new, Old=False)
            with_ratios(r)
        out.append(r)
    return pd.DataFrame(out)


def sector_medians(uni):
    """{sector: (median P/E, median P/B)} from profitable companies."""
    out = {}
    for s, g in uni.groupby("Sector"):
        pe, pb = g["PE"].dropna(), g["PB"].dropna()
        out[s] = (float(pe.median()) if len(pe) >= MIN_PEERS else None,
                  float(pb.median()) if len(pb) >= MIN_PEERS else None)
    return out


# ---------------------------------------------------------------------------
# Fair value
# ---------------------------------------------------------------------------
def graham_number(eps, bv):
    """Graham: P/E x P/B should not be above 22.5."""
    return math.sqrt(22.5 * eps * bv) if eps and bv and eps > 0 and bv > 0 else None


def growth_value(eps, g, cfg):
    """Graham's growth formula: EPS x (8.5 + 2g) x 4.4 / bond yield, g between 0 and GROWTH_CAP."""
    if not eps or eps <= 0:
        return None
    return eps * (8.5 + 2 * min(max(g or 0, 0), cfg["GROWTH_CAP"])) * 4.4 / cfg["BOND_YIELD"]


def fair_value(eps, bv, g, cfg):
    a, b = graham_number(eps, bv), growth_value(eps, g, cfg)
    return (a + b) / 2 if a and b else None


# ---------------------------------------------------------------------------
# Step 2: annual accounts of one company
# ---------------------------------------------------------------------------
def _line(df, *names):
    """First of these rows that has numbers, newest year first, as {year: value}."""
    if df is None or getattr(df, "empty", True):
        return {}
    for n in names:
        if n in df.index:
            row = df.loc[n]
            row = row.iloc[0] if isinstance(row, pd.DataFrame) else row
            vals = {pd.Timestamp(c).date(): num(v) for c, v in row.items()}
            vals = {k: v for k, v in vals.items() if v is not None}
            if vals:
                return dict(sorted(vals.items(), reverse=True))
    return {}


def _cagr(series):
    """Yearly growth % from oldest to newest year; None with under 3 years or a loss / zero at the start."""
    if len(series) < 3:
        return None
    ds = list(series)
    new, old, years = series[ds[0]], series[ds[-1]], (ds[0] - ds[-1]).days / 365.25
    if old <= 0:
        return None
    return ((new / old) ** (1 / years) - 1) * 100 if new > 0 else -100.0


def summarise_accounts(inc, bal, cf):
    """Ratios from the annual statements. Every ratio is None when its inputs are missing."""
    sales = _line(inc, "TotalRevenue", "OperatingRevenue")
    profit = _line(inc, "NetIncome", "NetIncomeCommonStockholders")
    ebit = _line(inc, "EBIT", "OperatingIncome")
    interest = _line(inc, "InterestExpense")
    equity = _line(bal, "StockholdersEquity", "CommonStockEquity")
    assets, cur_liab = _line(bal, "TotalAssets"), _line(bal, "CurrentLiabilities")
    debt, cfo = _line(bal, "TotalDebt"), _line(cf, "OperatingCashFlow", "CashFlowFromContinuingOperatingActivities")
    out = {"Year": None, "ROE": None, "ROCE": None, "DE": None, "SalesG": _cagr(sales), "ProfitG": _cagr(profit),
           "SalesUp": None, "ProfitUp": None, "CFOx": None, "CFOlast": None, "NI": None, "Years": len(profit),
           "DebtGuess": False}
    for s, k in ((sales, "SalesUp"), (profit, "ProfitUp")):
        v = list(s.values())
        if len(v) > 1:
            out[k] = v[0] >= v[1]
    if profit:
        out["NI"] = next(iter(profit.values()))
    both = [d for d in profit if d in equity]          # same balance-sheet date for both numbers
    if both:
        d = both[0]
        out["Year"], eq = d, equity[d]
        if eq > 0:
            out["ROE"] = profit[d] / eq * 100
            dv = debt.get(d)
            if dv is None and not debt and abs(interest.get(d, 0)) < 0.01 * abs(profit[d]):
                dv, out["DebtGuess"] = 0.0, True       # no debt line and almost no interest paid
            if dv is not None:
                out["DE"] = dv / eq
            cap = assets[d] - cur_liab[d] if d in assets and d in cur_liab else (eq + dv if dv is not None else None)
            if d in ebit and cap and cap > 0:
                out["ROCE"] = ebit[d] / cap * 100
    if cfo:
        out["CFOlast"] = next(iter(cfo.values()))
        yrs = [d for d in cfo if d in profit]
        tot = sum(profit[d] for d in yrs)
        if yrs and tot > 0:
            out["CFOx"] = sum(cfo[d] for d in yrs) / tot
    return out


def shipped_accounts(yahoo):
    """This company's accounts from fund_accounts.csv, or None. Listed on both exchanges: kept under NSE."""
    ready = _bundled_accounts()[0]
    found = ready.get(yahoo) or ready.get(yahoo[:-3] + ".NS")
    return dict(found) if found else None


def accounts(yahoo, refresh=False):
    """summarise_accounts() of one company, saved on disk for CACHE_DAYS."""
    f = os.path.join(CACHE_DIR, re.sub(r"[^A-Za-z0-9.&_-]", "_", yahoo) + ".pkl")
    try:
        if not refresh and time.time() - os.path.getmtime(f) < CACHE_DAYS * 86400:
            with open(f, "rb") as fh:
                return pickle.load(fh)
    except Exception:
        pass
    ready, asof = shipped_accounts(yahoo), _bundled_accounts()[1]
    if ready and not refresh and (datetime.now() - asof).days <= BUNDLE_DAYS:
        return ready
    try:
        out = _download_accounts(yahoo)
    except Exception:
        if ready:
            return ready
        raise
    if out["ROE"] is None and ready:
        return ready
    if out["ROE"] is not None:          # don't save an empty answer
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(f, "wb") as fh:
            pickle.dump(out, fh)
    return out


def _download_accounts(yahoo):
    import yfinance as yf
    t = yf.Ticker(yahoo)
    inc = t.get_income_stmt()
    if inc is None or inc.empty:         # also how Yahoo answers when it has had enough requests
        raise FundError("Yahoo ne khali jawab diya")
    return summarise_accounts(inc, t.get_balance_sheet(), t.get_cash_flow())


def recent_split(yahoo):
    """Text about a split / bonus (or a one-day fall that looks like one) in the last SPLIT_DAYS, or None."""
    import yfinance as yf
    if yahoo.endswith(".BO"):        # Yahoo often records the split only on the NSE listing
        found = recent_split(yahoo[:-3] + ".NS")
        if found:
            return found
    h = yf.Ticker(yahoo).history(period="6mo", auto_adjust=False)
    if h.empty:
        return None
    h = h[h.index >= h.index[-1] - pd.Timedelta(days=SPLIT_DAYS)]
    if "Stock Splits" in h.columns:
        sp = h.index[h["Stock Splits"].fillna(0) != 0]
        if len(sp):
            return f"{sp[-1]:%d %b %Y} ko split / bonus hua"
    move = h["Close"].dropna().pct_change()
    if len(move) and move.min() <= -0.4:
        return f"{move.idxmin():%d %b %Y} ko price ek din mein {-move.min() * 100:.0f}% gira (split / bonus / demerger ho sakta hai)"
    return None


def full_check(yahoo, refresh=False):
    out = {"Split": None, **accounts(yahoo, refresh), "SplitSeen": True}     # the shipped file notes known splits
    try:
        out["Split"] = recent_split(yahoo)
    except Exception:
        out["SplitSeen"] = False
    return out


def pick_candidates(uni, cfg, finance=False):
    """Profitable companies worth a full check, cheapest first. 'Best case' = price / highest fair value they
    could get, so above 1 - margin the company can't reach the margin of safety whatever its accounts say."""
    d = uni[uni["ROE0"].notna() & (uni["ROE0"] >= PRE_ROE) & uni["EPS"].notna()]
    if not finance:
        d = d[d["Sector"] != FINANCE]
    if d.empty:
        return d.assign(BestCase=[])
    best = [p / f if p and (f := fair_value(e, b, cfg["GROWTH_CAP"], cfg)) else math.inf
            for p, e, b in zip(d["Price"], d["EPS"], d["BV"])]
    return d.assign(BestCase=best).sort_values(["BestCase", "Yahoo"]).reset_index(drop=True)


def scan(exchanges=("NSE", "BSE"), min_mcap_cr=500, max_deep=200, finance=False, cfg=None, refresh=False,
         progress=None, log=print):
    """Raw data for evaluate(): {'rows': DataFrame, 'medians': dict, ...counts}."""
    cfg = {**FUND_CONFIG, **(cfg or {})}
    uni, missing, asof = load_universe(list(exchanges), min_mcap_cr * 1e7, progress, log)
    log(f"{len(uni):,} companies mili (₹{min_mcap_cr:,} Cr se badi, dono exchange wali ek hi baar)")
    cand = pick_candidates(uni, cfg, finance)
    if asof and len(cand):
        # prices moved since the list was made, so look a little past the limit before ranking again
        cand = pick_candidates(live_prices(cand, max_deep + 100, progress, log), cfg, finance)
    could = int((cand["BestCase"] <= 1 - cfg["MOS_MIN"] / 100).sum()) if len(cand) else 0
    deep = cand.head(max_deep)
    log(f"{len(cand):,} ka ROE {PRE_ROE}%+ hai. Sabse saste {len(deep)} ke 3-4 saal ke accounts check ho rahe hain")
    got, errors, t0 = {}, [], time.time()
    blocked = threading.Event()             # Yahoo refused: stop asking, keep what we have

    def one(y):
        if blocked.is_set():
            ready = shipped_accounts(y)
            return {"Split": None, **ready, "SplitSeen": False} if ready else None
        try:
            return full_check(y, refresh)
        except Exception as e:
            if "rok diya" in _why(e):
                blocked.set()
            raise
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(one, y): y for y in deep["Yahoo"]}
        for i, f in enumerate(as_completed(futs), 1):
            try:
                if (acc := f.result()) is not None:
                    got[futs[f]] = acc
            except Exception as e:
                errors.append(_why(e))
            if progress:
                left = (time.time() - t0) / i * (len(futs) - i)
                progress(f"Step 2/2: accounts check ho rahe hain · {i}/{len(futs)} companies"
                         + (f" · lagbhag {left:.0f}s baaki" if i < len(futs) else ""), i / len(futs))
    if len(deep) and not got:
        raise FundError("Company accounts nahi mile. " + (errors[0] if errors else ""))
    rows = deep[deep["Yahoo"].isin(got)].reset_index(drop=True)
    rows = pd.concat([rows, pd.DataFrame([got[y] for y in rows["Yahoo"]])], axis=1)
    out = {"rows": rows, "medians": sector_medians(uni), "universe": len(uni), "candidates": len(cand),
           "deep": len(rows), "could": could, "failed": len(deep) - len(rows), "error": errors[0] if errors else "",
           "missing_parts": missing, "list_date": asof,
           "old_prices": int(rows["Old"].astype(bool).sum()) if len(rows) else 0, "when": datetime.now(), "exchanges": list(exchanges), "min_mcap_cr": min_mcap_cr,
           "finance": finance}
    try:
        os.makedirs(os.path.dirname(LAST_SCAN), exist_ok=True)
        with open(LAST_SCAN, "wb") as fh:
            pickle.dump(out, fh)
    except OSError:
        pass
    return out


def load_last():
    try:
        with open(LAST_SCAN, "rb") as fh:
            return pickle.load(fh)
    except Exception:
        return None


def check_one(text, medians=None):
    """Raw data of one stock: 'TCS' or 'TCS.BO'. NSE is tried first."""
    import yfinance as yf
    sym = str(text).strip().upper()
    if sym.isdigit():
        raise FundError("BSE ka number code nahi chalta. Symbol likho, jaise RELIANCE ya RELIANCE.BO")
    tries = [sym] if sym.endswith((".NS", ".BO")) else [sym + ".NS", sym + ".BO"]
    why = ""
    for y in tries:
        try:
            info = dict(yf.Ticker(y).info or {})
            info["symbol"] = y
            row = quote_row(info, info.get("sector") or "-", "BSE" if y.endswith(".BO") else "NSE")
            if row["Price"]:
                row.update(full_check(y))
                return {"rows": pd.DataFrame([row]), "medians": medians or {}}
        except Exception as e:
            why = _why(e)
    raise FundError(f"{sym} ka data nahi mila. " + (why or "Symbol check karo, ya thodi der baad try karo."))


# ---------------------------------------------------------------------------
# Step 3: the rules
# ---------------------------------------------------------------------------
def _ge(x, limit):
    return None if x is None else bool(x >= limit)


def evaluate(raw, cfg):
    """One row per company: ratios, fair value, the 9 checks (True / False / None = no data), score, best combo."""
    out = []
    for r in raw["rows"].to_dict("records"):
        r = {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()}
        fin = r["Sector"] == FINANCE
        if r["Split"]:
            r["EPS"] = r["BV"] = r["PE"] = r["PB"] = None
        s_pe, s_pb = raw["medians"].get(r["Sector"], (None, None))
        g = r["ProfitG"]
        gn, gv = graham_number(r["EPS"], r["BV"]), growth_value(r["EPS"], g, cfg)
        fair = fair_value(r["EPS"], r["BV"], g, cfg)
        mos = (1 - r["Price"] / fair) * 100 if fair and r["Price"] else None

        def grows(rate, up):
            if rate is None or up is None:
                return None
            return bool(rate >= cfg["GROWTH_MIN"] and up)
        r.update({
            "SectorPE": s_pe, "SectorPB": s_pb, "Graham": gn, "GrowthValue": gv, "Fair": fair, "MoS": mos,
            "SafePrice": fair * (1 - cfg["MOS_MIN"] / 100) if fair else None, "Finance": fin,
            "q_roe": _ge(r["ROE"], cfg["ROE_MIN"]),
            # these three mean nothing for a bank / NBFC, whose business is borrowing and lending
            "q_roce": None if fin else _ge(r["ROCE"], cfg["ROCE_MIN"]),
            "q_de": None if fin or r["DE"] is None else bool(r["DE"] < cfg["DE_MAX"]),
            "q_cfo": None if fin or r["CFOx"] is None else bool(r["CFOx"] >= cfg["CFO_MIN"] and (r["CFOlast"] or 0) > 0),
            "q_sales": grows(r["SalesG"], r["SalesUp"]), "q_profit": grows(g, r["ProfitUp"]),
            "v_mos": _ge(mos, cfg["MOS_MIN"]),
            "v_pe": bool(r["PE"] < s_pe) if r["PE"] and s_pe else None,
            "v_pb": bool(r["PB"] < s_pb) if r["PB"] and s_pb else None})
        r["Quality"] = sum(r[k] is True for k, _ in QUALITY)
        r["Value"] = sum(r[k] is True for k, _ in VALUE)
        r["Score"] = r["Quality"] + r["Value"]
        r["Best"] = r["Quality"] == len(QUALITY) and r["v_mos"] is True and (r["v_pe"] is True or r["v_pb"] is True)
        warn = []
        shares = r["MCap"] / r["Price"] if r["MCap"] and r["Price"] else None
        if shares and r["NI"] and r["NI"] > 0 and r["EPS"] and r["EPS"] > 1.5 * r["NI"] / shares:
            warn.append("Pichle 12 mahine ka profit saal ke accounts se bahut zyada hai: ek baar ki kamai ho sakti hai")
        if r["Turnover"] is not None and r["Turnover"] < 5e6:
            warn.append("Roz ka trade ₹50 lakh se kam: bechna mushkil ho sakta hai")
        if r["DebtGuess"]:
            warn.append("Yahoo mein debt ki line nahi thi, byaaj lagbhag zero hai isliye debt 0 maana")
        if r["Split"]:
            warn.append(f"{r['Split']}. EPS / book value purane ho sakte hain, isliye fair value nahi nikala")
        elif not r.get("SplitSeen", True):
            warn.append("Haal ka split / bonus check nahi ho paya: price aur EPS khud mila lo")
        if r.get("Old"):
            warn.append("Aaj ka price nahi mila, ye app ki list wala purana price hai")
        if r["FX"]:
            warn.append(f"Accounts {r['FX']} mein hain, isliye fair value nahi nikala")
        if r["Year"] and (datetime.now().date() - r["Year"]).days > 550:
            warn.append(f"Accounts purane hain ({r['Year']:%b %Y})")
        r["Warnings"] = warn
        out.append(r)
    df = pd.DataFrame(out)
    if df.empty:
        return df
    for k, _ in CHECKS:          # keep plain True / False / None, not numpy booleans
        df[k] = pd.Series([r[k] for r in out], index=df.index, dtype=object)
    return df.sort_values(["Best", "Score", "MoS"], ascending=False, na_position="last", kind="stable").reset_index(drop=True)


def check_text(r, key):
    """The number behind one check, for the card."""
    def f(x, fmt):
        return "data nahi" if x is None or (isinstance(x, float) and math.isnan(x)) else fmt.format(x)
    if r["Finance"] and key in ("q_roce", "q_de", "q_cfo"):
        return "bank par lagu nahi"
    return {"q_roe": lambda: f(r["ROE"], "{:.0f}%"), "q_roce": lambda: f(r["ROCE"], "{:.0f}%"),
            "q_de": lambda: f(r["DE"], "{:.2f}"), "q_sales": lambda: f(r["SalesG"], "{:+.0f}%/saal"),
            "q_profit": lambda: f(r["ProfitG"], "{:+.0f}%/saal"), "q_cfo": lambda: f(r["CFOx"], "{:.1f}x profit"),
            "v_mos": lambda: f(r["MoS"], "{:+.0f}%"),
            "v_pe": lambda: f(r["PE"], "{:.1f}") + " / " + f(r["SectorPE"], "{:.1f}"),
            "v_pb": lambda: f(r["PB"], "{:.1f}") + " / " + f(r["SectorPB"], "{:.1f}")}[key]()


def table(df):
    """Readable columns for the table and Excel."""
    d = pd.DataFrame({"Symbol": df["Symbol"], "Company": df["Name"], "Exchange": df["Exchange"],
                      "Sector": df["Sector"].map(lambda s: SECTORS.get(s, s)),
                      "Best combo": df["Best"].map({True: "YES", False: "-"}), "Score": df["Score"],
                      "Price": df["Price"], "Fair value": df["Fair"], "Margin of safety %": df["MoS"],
                      "ROE %": df["ROE"], "ROCE %": df["ROCE"], "D/E": df["DE"], "Sales growth %": df["SalesG"],
                      "Profit growth %": df["ProfitG"], "Cash flow / profit": df["CFOx"], "P/E": df["PE"],
                      "Sector P/E": df["SectorPE"], "P/B": df["PB"], "Sector P/B": df["SectorPB"],
                      "Graham number": df["Graham"], "Growth value": df["GrowthValue"],
                      "Market cap (Cr)": pd.to_numeric(df["MCap"]) / 1e7,
                      "Dhyan dein": df["Warnings"].map("; ".join)})
    for c in d.columns[6:-1]:
        d[c] = pd.to_numeric(d[c], errors="coerce").round(2)
    return d


def build_bundle(log=print, universe=True):
    """Developer step before a release: write fund_universe.csv and fund_accounts.csv from live Yahoo data.
    Run it where Yahoo works:  python -c "import fundamentals; fundamentals.build_bundle()"
    Yahoo stops answering after a few thousand requests. Then wait and run it again with universe=False: accounts
    already in CACHE_DIR are reused, so it goes on from there."""
    today = f"{datetime.now():%Y-%m-%d}"
    if universe:
        rows = [r for e in EXCHANGES for s in SECTORS for r in _fetch_sector(e, s)]
        d = pd.DataFrame(rows)
        bse = d[(d["Exchange"] == "BSE") & d["MCap"].notna()].drop_duplicates("Symbol").set_index("Symbol")["MCap"]
        d["MCap"] = pd.to_numeric(d["MCap"]).fillna(d["Symbol"].map(bse))
        d = d[d["Price"].notna() & (d["MCap"] >= BUNDLE_MIN_CR * 1e7)
              & (d["Time"] >= d["Time"].max() - STALE_DAYS * 86400)]
        u = d.drop_duplicates("Yahoo")[["Yahoo", "Name", "Exchange", "Sector", "Price", "MCap", "EPS", "BV", "Turnover",
                                        "ROE0", "FX"]].copy()
        for c, digits in (("Price", 3), ("EPS", 3), ("BV", 3), ("ROE0", 3), ("MCap", 0), ("Turnover", 0)):
            u[c] = pd.to_numeric(u[c]).round(digits)
        u.assign(AsOf=today).to_csv(UNIVERSE_FILE, index=False)
        _bundled_universe.cache_clear()
        log(f"{len(u)} listings")
    uni = tidy(pd.DataFrame(_bundled_universe()[0]), list(EXCHANGES), 0, log)
    uni["ROE0"] = pd.to_numeric(uni["ROE0"])
    want = list(pick_candidates(uni, FUND_CONFIG, finance=True).sort_values("MCap", ascending=False)["Yahoo"])
    got, bad = {}, []
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(full_check, y): y for y in want}
        for f in as_completed(futs):
            try:
                got[futs[f]] = f.result()
            except Exception as e:
                bad.append(_why(e))
    a = pd.DataFrame([{"Yahoo": y, **got[y]} for y in want if y in got]).drop(columns="SplitSeen")
    for c in ("ROE", "ROCE", "DE", "SalesG", "ProfitG", "CFOx"):
        a[c] = pd.to_numeric(a[c]).round(3)
    a.assign(AsOf=today).to_csv(ACCOUNTS_FILE, index=False)
    log(f"accounts of {len(a)} / {len(want)} companies" + (f", first problem: {bad[0]}" if bad else ""))
