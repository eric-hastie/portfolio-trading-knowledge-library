#!/usr/bin/env python3
# value_area.py — TPO (time-price-opportunity) market-profile value area.
# Computes POC / VAH / VAL from intraday OHLC, no volume needed (works on cash
# indices). 30-min TPO = the lead trader's Dalton/Steidlmayer method; standard
# 70% value area.
#
# Use:  from value_area import session_value_areas
#       session_value_areas("DAX")  -> {"prior": {...}, "developing": {...}}
import sys
from datetime import datetime, timedelta
try:
    import yfinance as yf, pandas as pd, numpy as np
except ImportError:
    sys.exit("need yfinance/pandas/numpy")

TK = {"ES": "ES=F", "NQ": "NQ=F", "DAX": "^GDAXI", "FTSE": "^FTSE", "CAC": "^FCHI"}
# RTH window per market (exchange local tz, HH:MM start/end) + min tick for binning
SESS = {
    "ES":  ("America/New_York", "09:30", "16:00", 1.0),
    "NQ":  ("America/New_York", "09:30", "16:00", 5.0),
    "DAX": ("Europe/Berlin",    "09:00", "17:30", 5.0),
    "FTSE":("Europe/London",    "08:00", "16:30", 1.0),
    "CAC": ("Europe/Paris",     "09:00", "17:30", 1.0),
}

def _tpo(bars, tick, va_pct=0.70):
    if len(bars) < 3:
        return None
    lo = np.floor(bars["Low"].min() / tick) * tick
    hi = np.ceil(bars["High"].max() / tick) * tick
    rng = hi - lo
    if rng <= 0:
        return None
    tick = max(tick, round(rng / 60))             # keep ~<=60 bins for a clean profile
    bins = np.arange(lo, hi + tick, tick)
    counts = np.zeros(len(bins))
    for _, b in bars.iterrows():                  # each 30m bar = one TPO across [L,H]
        m = (bins >= b["Low"] - 1e-9) & (bins <= b["High"] + 1e-9)
        counts[m] += 1
    poc_i = int(np.argmax(counts)); poc = float(bins[poc_i])
    target = counts.sum() * va_pct
    lo_i = hi_i = poc_i; acc = counts[poc_i]
    while acc < target and (lo_i > 0 or hi_i < len(bins) - 1):
        up = counts[hi_i + 1] if hi_i + 1 < len(bins) else -1
        dn = counts[lo_i - 1] if lo_i - 1 >= 0 else -1
        if up >= dn and hi_i + 1 < len(bins): hi_i += 1; acc += counts[hi_i]
        elif lo_i - 1 >= 0: lo_i -= 1; acc += counts[lo_i]
        else: break
    return dict(POC=round(poc, 1), VAH=round(float(bins[hi_i]), 1),
                VAL=round(float(bins[lo_i]), 1), high=round(float(bars["High"].max()), 1),
                low=round(float(bars["Low"].min()), 1), n_tpo=int(counts.sum()))

def session_value_areas(market, interval="30m", lookback="1mo"):
    tz, start, end, tick = SESS[market]
    df = yf.download(TK[market], period=lookback, interval=interval,
                     auto_adjust=False, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["High", "Low"])
    if df.empty:
        return {"prior": None, "developing": None, "error": "no intraday data"}
    idx = df.index
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    idx = idx.tz_convert(tz)
    df = df.copy()
    df["d"] = idx.date
    df["t"] = idx.time
    s = pd.to_datetime(start).time(); e = pd.to_datetime(end).time()
    rth = df[(df["t"] >= s) & (df["t"] <= e)]
    days = sorted(rth["d"].unique())
    out = {"prior": None, "developing": None}
    if len(days) >= 1:
        out["developing"] = _tpo(rth[rth["d"] == days[-1]], tick)
    if len(days) >= 2:
        out["prior"] = _tpo(rth[rth["d"] == days[-2]], tick)
        out["prior_date"] = str(days[-2]); out["developing_date"] = str(days[-1])
    return out

def _tz_rth(market, interval, lookback):
    """Download intraday, tz-convert to exchange tz, slice to RTH window, tag day/time."""
    tz, start, end, _ = SESS[market]
    df = yf.download(TK[market], period=lookback, interval=interval,
                     auto_adjust=False, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["High", "Low", "Open", "Close"])
    if df.empty:
        return None, None, None
    idx = df.index
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    idx = idx.tz_convert(tz)
    df = df.copy(); df["d"] = idx.date; df["t"] = idx.time
    s = pd.to_datetime(start).time(); e = pd.to_datetime(end).time()
    return df[(df["t"] >= s) & (df["t"] <= e)], s, e

def rth_metrics(market, interval="5m", lookback="5d"):
    """RTH-accurate gap (RTH open vs prior RTH close) + Initial Balance (first 60 min).
    For ES/NQ futures this fixes the Globex-open gap; for DAX/FTSE cash it adds IB."""
    rth, s, e = _tz_rth(market, interval, lookback)
    if rth is None or rth.empty:
        return None
    days = sorted(rth["d"].unique())
    if not days:
        return None
    today = rth[rth["d"] == days[-1]]
    prior = rth[rth["d"] == days[-2]] if len(days) >= 2 else None
    rth_open = float(today["Open"].iloc[0]) if len(today) else None
    prior_close = float(prior["Close"].iloc[-1]) if (prior is not None and len(prior)) else None
    ib_end = (datetime.combine(days[-1], s) + timedelta(minutes=60)).time()
    ib = today[today["t"] < ib_end]
    ib_high = float(ib["High"].max()) if len(ib) else None
    ib_low = float(ib["Low"].min()) if len(ib) else None
    last_t = today["t"].iloc[-1] if len(today) else None
    ib_complete = bool(last_t is not None and last_t >= ib_end)
    last = float(today["Close"].iloc[-1]) if len(today) else None
    dh = float(today["High"].max()) if len(today) else None
    dl = float(today["Low"].min()) if len(today) else None
    gap = (rth_open - prior_close) if (rth_open is not None and prior_close is not None) else None
    gap_filled = None
    if gap is not None and dh is not None:
        gap_filled = (dl <= prior_close) if gap >= 0 else (dh >= prior_close)
    return dict(rth_open=rth_open, prior_rth_close=prior_close, gap=gap, gap_filled=gap_filled,
                ib_high=ib_high, ib_low=ib_low, ib_complete=ib_complete,
                last=last, day_high=dh, day_low=dl, session_date=str(days[-1]),
                bars_today=len(today))

def market_state(market, cursor=None, interval="5m", lookback="10d"):
    """Point-in-time state from intraday bars — unified snapshot + IB + value areas.
    cursor=None -> latest (live). cursor (tz-aware) -> REPLAY: only bars <= cursor are
    used (no look-ahead), so it reproduces exactly what was knowable at that moment.
    Returns (snap_dict, va_dict) or None."""
    rth, s_t, _ = _tz_rth(market, interval, lookback)
    if rth is None or rth.empty:
        return None
    if cursor is not None:
        rth = rth[rth.index.tz_convert("UTC") <= cursor]
        if rth.empty:
            return None
    days = sorted(rth["d"].unique())
    if not days:
        return None
    today = rth[rth["d"] == days[-1]]
    prior = rth[rth["d"] == days[-2]] if len(days) >= 2 else None
    if today.empty:
        return None
    rth_open = float(today["Open"].iloc[0])
    prior_close = float(prior["Close"].iloc[-1]) if (prior is not None and len(prior)) else None
    last = float(today["Close"].iloc[-1])
    hi = float(today["High"].max()); lo = float(today["Low"].min())
    ib_end = (datetime.combine(days[-1], s_t) + timedelta(minutes=60)).time()
    ib = today[today["t"] < ib_end]
    ib_high = float(ib["High"].max()) if len(ib) else None
    ib_low = float(ib["Low"].min()) if len(ib) else None
    ib_complete = bool(today["t"].iloc[-1] >= ib_end)
    base = prior_close if prior_close is not None else rth_open
    gap = rth_open - base; up = gap >= 0
    gap_filled = ((lo <= base) if up else (hi >= base)) if prior_close is not None else False
    snap = dict(name=market, prior_close=base, open=rth_open, last=last, hi=hi, lo=lo,
                gap=gap, gap_pct=100*gap/base, move_off_open=last-rth_open,
                move_pct=100*(last-rth_open)/rth_open, gap_up=up, gap_filled=gap_filled,
                gap_basis=("replay" if cursor is not None else "RTH"),
                ib_high=ib_high, ib_low=ib_low, ib_complete=ib_complete,
                session_date=str(days[-1]))
    tick = SESS[market][3]
    va = {"prior": _tpo(prior, tick) if (prior is not None and len(prior) >= 3) else None,
          "developing": _tpo(today, tick) if len(today) >= 3 else None}
    return snap, va

if __name__ == "__main__":
    mk = sys.argv[1:] or ["DAX", "FTSE", "NQ", "ES"]
    for m in mk:
        r = rth_metrics(m)
        if r:
            print(f"[{m}] RTH gap {r['gap']:+.1f} (open {r['rth_open']:.1f} vs prior_close {r['prior_rth_close']:.1f}), "
                  f"IB {r['ib_low']:.0f}-{r['ib_high']:.0f} {'complete' if r['ib_complete'] else 'forming'}, "
                  f"last {r['last']:.1f}")
        va = session_value_areas(m)
        print(f"\n=== {m} ===")
        for k in ("prior", "developing"):
            v = va.get(k)
            dt = va.get(f"{k}_date", "")
            if v:
                print(f"  {k:11} {dt}  VAH {v['VAH']:>9} | POC {v['POC']:>9} | VAL {v['VAL']:>9} "
                      f"(H {v['high']} L {v['low']}, {v['n_tpo']} TPOs)")
            else:
                print(f"  {k:11} (none — {va.get('error','session not started / too few bars')})")
