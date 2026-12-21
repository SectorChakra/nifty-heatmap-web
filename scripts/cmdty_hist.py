#!/usr/bin/env python3
"""Daily closes behind the 15-day lines in sectors.html's price boxes.

The boxes show TradingView's live price; this keeps the same feed's completed
daily closes in cmdty_hist.json, so each box's line agrees with its number.
TradingView's scanner only exposes close[1] and close[2], so the history has to
be kept here, one point per completed daily bar. Each run compares the fetched
closes with the last two stored points:

  close[1] == last stored               nothing new (same bar as before)
  close[2] == last stored               a new bar started: append close[1]
  close[2] == second-last stored        the last close was revised: replace it
  anything else (2+ bars missed)        append close[2] and close[1]

The file only changes when a bar completes (about three times a day across the
five instruments: FX and metals roll together, Brent and USD/INR separately),
so the every-minute refresh job commits it rarely. Points listed under "seed"
were filled once on 2026-12-21 from other sources and roll off by mid-January.
Never fails the job: any error leaves the file as it was.
"""
import datetime as dt
import json
import sys

import requests

FILE = "cmdty_hist.json"
KEEP = 30                                    # the page draws the last 14 + live
URL = "https://scanner.tradingview.com/symbol"
SYMS = {"brent": "TVC:UKOIL", "gold": "OANDA:XAUUSD", "silver": "OANDA:XAGUSD",
        "jpy": "FX:USDJPY", "inr": "FX_IDC:USDINR"}
UTC = dt.timezone.utc


def r6(x):
    return None if x is None else round(float(x), 6)


def fetch(sym):
    r = requests.get(URL, params={"symbol": sym, "fields": "close[1],close[2],update_time"},
                     timeout=20)
    r.raise_for_status()
    d = r.json()
    c1, c2, t = d.get("close[1]"), d.get("close[2]"), d.get("update_time")
    if not all(isinstance(v, (int, float)) for v in (c1, c2, t)):
        raise ValueError(f"incomplete reply {d}")
    return float(c1), float(c2), int(t)


def bar_date(t):
    """Trading date of the bar that is current at update time t. FX and metals
    roll at 17:00 New York (21-22Z), Brent at 01:00 London, USD/INR at 09:00
    IST; +4h puts each of those on the right calendar day."""
    return (dt.datetime.fromtimestamp(t, UTC) + dt.timedelta(hours=4)).date()


def prev_weekday(d):
    d -= dt.timedelta(days=1)
    while d.weekday() > 4:
        d -= dt.timedelta(days=1)
    return d


def main():
    with open(FILE) as fh:
        doc = json.load(fh)
    series, current = doc.setdefault("series", {}), doc.setdefault("current", {})
    changed = []
    for k, sym in SYMS.items():
        s = series.setdefault(k, [])
        try:
            c1, c2, t = fetch(sym)
        except Exception as e:                       # noqa: BLE001
            print(f"{k}: skipped ({e})")
            continue
        now_bar = bar_date(t)
        last = r6(s[-1][1]) if s else None
        prev = r6(s[-2][1]) if len(s) > 1 else None
        was = current.get(k)                         # date of the bar that just completed
        if r6(c1) == last:
            continue
        if r6(c2) == last:
            s.append([was or prev_weekday(now_bar).isoformat(), c1])
            what = "new close"
        elif prev is not None and r6(c2) == prev:
            s[-1][1] = c1
            what = "revised last close"
        else:
            d1 = prev_weekday(now_bar)
            s.append([prev_weekday(d1).isoformat(), c2])
            s.append([d1.isoformat(), c1])
            what = "resync (2+ bars)"
        current[k] = now_bar.isoformat()
        del s[:-KEEP]
        changed.append(f"{k} {what} {c1}")
    if changed:
        doc["updated"] = dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(FILE, "w") as fh:
            json.dump(doc, fh, indent=1)
            fh.write("\n")
        print("; ".join(changed))
    else:
        print("no completed bar since last run")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                           # noqa: BLE001
        print(f"cmdty_hist: {e}", file=sys.stderr)
        sys.exit(0)
