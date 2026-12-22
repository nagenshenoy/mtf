#!/usr/bin/env python3
"""
mtf_netflow.py - Weekly and monthly Net Flow for India's Margin Trading Facility (MTF) book.

WHAT IT DOES
  1. Downloads the daily NSE + BSE MTF series (one row per exchange per trading day:
     beginning/ending outstanding, fresh exposure, exposure liquidated).
  2. Caches it locally and merges it into data/mtf_daily.csv (re-runs only add/refresh rows).
  3. Backfills the whole history (22 Jun 2017 onward) and writes:
        out/mtf_net_flow_weekly.csv    (weeks ending Friday)
        out/mtf_net_flow_monthly.csv   (calendar months)
     for NSE, BSE and COMBINED.

DATA SOURCE
  Default: https://mtf.trading/mtf_daily_totals.json
  This is a compilation of NSE's "CM - Margin Trading Disclosure" and BSE's "Margin Trading"
  daily files. I could not verify stable public download URLs or column layouts for the raw
  exchange files, so this script reads the compiled series instead. Use --source-url or
  --source-file to point it somewhere else.
  Licence: the compiled dataset is CC BY-SA 4.0. Credit "mtf.trading, from NSE/BSE
  disclosures" if you publish the outputs. Source units are Rs lakh; outputs are Rs crore.

DEFINITIONS (per period, per exchange)
  book_end         outstanding amount financed on the last trading day of the period
  book_start       previous period's book_end (first period: that day's beginning_outstanding)
  book_change      book_end - book_start (close to net_flow; differs slightly from restatements)
  net_flow         sum(fresh exposure) - sum(exposure liquidated) over the period
  net_flow_pct_of_start   net_flow / book_start * 100
  COMBINED         sum of NSE and BSE. BSE data starts Nov 2018; before that COMBINED = NSE only.

CAVEATS
  * Net flow and book change are close but not identical: the exchange-reported book is
    outstanding funded exposure, and restatements or reporting adjustments cause small gaps.
  * Early rows (2017-18) often have blank fresh/liquidated values. `flow_coverage` is the share
    of days in the period where both were reported; blanks are treated as 0 in net_flow.
  * The exchanges' files contain reporting breaks and spikes. `outlier_flag` marks periods
    containing a one-day move of more than 20% in an exchange's book. Inspect these.
  * `is_partial` is True for the latest, not-yet-finished week/month.

USAGE
  pip install pandas requests numpy
  python mtf_netflow.py                         # fetch + build everything
  python mtf_netflow.py --start 2024-01-01      # only output periods ending on/after this date
  python mtf_netflow.py --refresh               # ignore cache and re-download
  python mtf_netflow.py --source-file my.json   # offline, same JSON layout
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

SOURCE_URL = "https://mtf.trading/mtf_daily_totals.json"
LAKH_PER_CRORE = 100.0
OUTLIER_DAY_MOVE = 0.20
DAILY_COLS = ["date", "exchange", "beginning_outstanding", "fresh_exposure",
              "exposure_liquidated", "end_outstanding", "securities_count"]
EX_ORDER = {"COMBINED": 0, "NSE": 1, "BSE": 2}


# ----------------------------------------------------------------------------- fetch
def load_source(url: str, source_file: str | None, cache_dir: Path, refresh: bool):
    if source_file:
        return json.loads(Path(source_file).read_text(encoding="utf-8"))

    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / "mtf_daily_totals.json"
    meta_path = cache_dir / "mtf_daily_totals.meta.json"
    headers = {"User-Agent": "mtf-netflow/1.0 (personal research)", "Accept": "application/json"}
    if cache.exists() and meta_path.exists() and not refresh:
        etag = json.loads(meta_path.read_text()).get("etag")
        if etag:
            headers["If-None-Match"] = etag

    last_err = None
    for attempt in range(1, 4):
        try:
            r = requests.get(url, headers=headers, timeout=120)
            if r.status_code == 304 and cache.exists():
                print("Source unchanged (HTTP 304); using cached copy.")
                return json.loads(cache.read_text(encoding="utf-8"))
            r.raise_for_status()
            data = r.json()
            cache.write_bytes(r.content)
            meta_path.write_text(json.dumps({
                "etag": r.headers.get("ETag"),
                "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "url": url}))
            print(f"Downloaded {len(r.content) / 1e6:.1f} MB from {url}")
            return data
        except (requests.RequestException, ValueError) as e:
            last_err = e
            time.sleep(2 * attempt)

    if cache.exists():
        print(f"WARNING: download failed ({last_err}); using cached copy.", file=sys.stderr)
        return json.loads(cache.read_text(encoding="utf-8"))
    sys.exit(f"Could not download {url}: {last_err}")


# ----------------------------------------------------------------------------- parse
def normalise(records) -> pd.DataFrame:
    """Raw JSON -> tidy daily frame, one row per (date, exchange)."""
    if isinstance(records, dict):
        for k in ("data", "rows", "records", "series"):
            if k in records:
                records = records[k]
                break
    df = pd.DataFrame(records)
    for need in ("date", "exchange", "end_outstanding"):
        if need not in df.columns:
            sys.exit(f"Source is missing required field '{need}'. Columns found: {list(df.columns)}")

    # BSE calls fresh exposure "exposure_taken"; NSE calls it "fresh_exposure".
    for c in ["beginning_outstanding", "fresh_exposure", "exposure_taken",
              "exposure_liquidated", "end_outstanding", "securities_count"]:
        if c not in df.columns:
            df[c] = np.nan
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["fresh_exposure"] = df["fresh_exposure"].fillna(df["exposure_taken"])

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["exchange"] = df["exchange"].astype(str).str.upper().str.strip()
    df = df.dropna(subset=["date", "end_outstanding"])
    df = (df[DAILY_COLS]
          .sort_values(["exchange", "date"])
          .drop_duplicates(["exchange", "date"], keep="last")
          .reset_index(drop=True))
    return df


def merge_with_existing(new: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Keep previously saved rows; the freshly downloaded rows win on conflicts."""
    if path.exists():
        old = pd.read_csv(path, parse_dates=["date"])
        new = pd.concat([old[DAILY_COLS], new[DAILY_COLS]], ignore_index=True)
    return (new.sort_values(["exchange", "date"])
               .drop_duplicates(["exchange", "date"], keep="last")
               .reset_index(drop=True))


def add_flags(daily: pd.DataFrame) -> pd.DataFrame:
    d = daily.sort_values(["exchange", "date"]).copy()
    move = d.groupby("exchange")["end_outstanding"].pct_change().abs()
    d["outlier_day"] = (move > OUTLIER_DAY_MOVE).fillna(False).astype(int)
    return d


# ----------------------------------------------------------------------------- aggregate
def aggregate(daily: pd.DataFrame, freq: str) -> pd.DataFrame:
    """Long table (Rs lakh) indexed by period, one block each for COMBINED, NSE, BSE."""
    rule = "W-FRI" if freq == "W" else "M"
    d = daily.copy()
    d["period"] = d["date"].dt.to_period(rule)
    d["fresh0"] = d["fresh_exposure"].fillna(0.0)
    d["liq0"] = d["exposure_liquidated"].fillna(0.0)
    d["both"] = (d["fresh_exposure"].notna() & d["exposure_liquidated"].notna()).astype(int)

    per_ex = {}
    for ex, g in d.sort_values("date").groupby("exchange"):
        a = g.groupby("period").agg(
            period_end=("date", "max"),
            trading_days=("date", "count"),
            book_end=("end_outstanding", "last"),
            first_begin=("beginning_outstanding", "first"),
            fresh=("fresh0", "sum"),
            liquidated=("liq0", "sum"),
            flow_days=("both", "sum"),
            outlier_days=("outlier_day", "sum"),
        )
        a["book_start"] = a["book_end"].shift(1)
        first = a.index[0]
        a.loc[first, "book_start"] = a.loc[first, "first_begin"]
        a["flow_coverage"] = a["flow_days"] / a["trading_days"]
        per_ex[ex] = a

    # Align every exchange on the union of periods so COMBINED never double-counts or drops a book.
    periods = sorted(set().union(*[set(a.index) for a in per_ex.values()]))
    frames = []
    for ex, a in per_ex.items():
        f = a.reindex(periods)
        inactive = f["trading_days"].isna()
        f["book_end"] = f["book_end"].ffill()
        f.loc[inactive, "book_start"] = f.loc[inactive, "book_end"]
        for c in ["fresh", "liquidated", "outlier_days", "trading_days"]:
            f[c] = f[c].fillna(0)
        f["net_flow"] = f["fresh"] - f["liquidated"]
        f["book_change"] = f["book_end"] - f["book_start"]
        f["exchange"] = ex
        frames.append(f.drop(columns=["first_begin", "flow_days"]))

    allf = pd.concat(frames)
    allf.index.name = "period"
    comb = allf.groupby(level=0).agg(
        period_end=("period_end", "max"),
        trading_days=("trading_days", "max"),
        book_start=("book_start", "sum"),
        book_end=("book_end", "sum"),
        fresh=("fresh", "sum"),
        liquidated=("liquidated", "sum"),
        net_flow=("net_flow", "sum"),
        book_change=("book_change", "sum"),
        flow_coverage=("flow_coverage", "min"),
        outlier_days=("outlier_days", "sum"),
    )
    comb["exchange"] = "COMBINED"

    active = allf[allf["trading_days"] > 0]
    out = pd.concat([comb, active])
    out.index.name = "period"
    return out


def finalize(t: pd.DataFrame, freq: str, latest: pd.Timestamp,
             start: str | None, end: str | None) -> pd.DataFrame:
    t = t.reset_index()
    if freq == "W":
        t["period_label"] = t["period"].map(lambda p: str(p.end_time.date()))  # week-ending Friday
    else:
        t["period_label"] = t["period"].astype(str)

    latest_period = latest.to_period("W-FRI" if freq == "W" else "M")

    def complete(p) -> bool:
        last_bday = pd.offsets.BDay().rollback(pd.Timestamp(p.end_time.date()))
        return latest >= last_bday

    t["is_partial"] = t["period"].map(lambda p: p == latest_period and not complete(p))

    if start:
        t = t[t["period_end"] >= pd.Timestamp(start)]
    if end:
        t = t[t["period_end"] <= pd.Timestamp(end)]

    t["ex_ord"] = t["exchange"].map(EX_ORDER)
    t = t.sort_values(["ex_ord", "period"]).drop(columns="ex_ord")
    t["cumulative_net_flow"] = t.groupby("exchange")["net_flow"].cumsum()
    t["net_flow_pct_of_start"] = np.where(t["book_start"] > 0,
                                          t["net_flow"] / t["book_start"] * 100, np.nan)
    t["outlier_flag"] = t["outlier_days"] > 0

    for c in ["book_start", "book_end", "book_change", "fresh", "liquidated",
              "net_flow", "cumulative_net_flow"]:
        t[c + "_cr"] = t[c] / LAKH_PER_CRORE

    cols = ["period_label", "period_end", "exchange", "trading_days",
            "book_start_cr", "book_end_cr", "book_change_cr",
            "fresh_cr", "liquidated_cr", "net_flow_cr",
            "net_flow_pct_of_start", "cumulative_net_flow_cr",
            "flow_coverage", "outlier_flag", "is_partial"]
    out = t[cols].rename(columns={"period_label": "period", "period_end": "last_trading_day"})
    out["last_trading_day"] = out["last_trading_day"].dt.strftime("%Y-%m-%d")
    out["trading_days"] = out["trading_days"].astype(int)
    return out.round({"book_start_cr": 2, "book_end_cr": 2, "book_change_cr": 2, "fresh_cr": 2,
                      "liquidated_cr": 2, "net_flow_cr": 2, "net_flow_pct_of_start": 3,
                      "cumulative_net_flow_cr": 2, "flow_coverage": 3})


# ----------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="Weekly and monthly MTF net-flow CSVs (NSE + BSE).")
    ap.add_argument("--source-url", default=SOURCE_URL)
    ap.add_argument("--source-file", help="Local JSON in the same layout (offline mode).")
    ap.add_argument("--start", help="Only output periods ending on/after YYYY-MM-DD.")
    ap.add_argument("--end", help="Only output periods ending on/before YYYY-MM-DD.")
    ap.add_argument("--data-dir", default="data", help="Cache + merged daily CSV (default: data).")
    ap.add_argument("--out-dir", default="out", help="Where the weekly/monthly CSVs go (default: out).")
    ap.add_argument("--refresh", action="store_true", help="Ignore cache and re-download.")
    args = ap.parse_args()

    data_dir, out_dir = Path(args.data_dir), Path(args.out_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw = load_source(args.source_url, args.source_file, data_dir, args.refresh)
    new = normalise(raw)
    daily = merge_with_existing(new, data_dir / "mtf_daily.csv")
    daily.to_csv(data_dir / "mtf_daily.csv", index=False)
    print(f"Daily rows: {len(daily):,} | {daily['date'].min().date()} -> {daily['date'].max().date()} "
          f"| exchanges: {', '.join(sorted(daily['exchange'].unique()))}")

    daily = add_flags(daily)
    latest = daily["date"].max()

    for freq, name in (("W", "weekly"), ("M", "monthly")):
        table = finalize(aggregate(daily, freq), freq, latest, args.start, args.end)
        path = out_dir / f"mtf_net_flow_{name}.csv"
        table.to_csv(path, index=False)
        c = table[table["exchange"] == "COMBINED"]
        last = c[~c["is_partial"]].tail(1)
        print(f"Wrote {path} ({len(table):,} rows)")
        if len(last):
            r = last.iloc[0]
            print(f"   latest complete {name} period {r['period']}: "
                  f"book Rs {r['book_end_cr']:,.0f} cr, net flow Rs {r['net_flow_cr']:,.0f} cr "
                  f"({r['net_flow_pct_of_start']:.2f}% of start)")

    print("\nSanity check: compare the latest COMBINED book above with the figure NSE/BSE and the press report.")
    print("Data: mtf.trading (CC BY-SA 4.0), compiled from NSE/BSE MTF disclosures.")


if __name__ == "__main__":
    main()
