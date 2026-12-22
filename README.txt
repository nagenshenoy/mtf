MTF NET FLOW DASHBOARD
======================

Folder layout
  mtf_dashboard.html   the dashboard (reads out/ and data/)
  mtf_netflow.py       builds the CSVs
  out/                 mtf_net_flow_weekly.csv, mtf_net_flow_monthly.csv
  data/                mtf_daily.csv (daily history) + cached download

Open it
  Windows : double-click start_dashboard.bat
  Mac/Linux: ./start_dashboard.sh
  Both serve this folder at http://localhost:8000 and open the dashboard.
  (Browsers block a page opened by double-click from reading the CSVs next to it.
   If you open mtf_dashboard.html directly, use the "Choose Claude folder" button it shows.)

Refresh the data
  Windows : double-click update_data.bat   (or: python mtf_netflow.py --refresh)
  Then reload the dashboard.

Tabs
  Net flow                  the original chart (daily / weekly / monthly / yearly)
  Turnover & holding period implied holding period and fresh / liquidated rates (% of book per trading day)
  NSE / BSE share           book split by exchange, BSE share of book and of new leverage
  Book drawdown             book vs running peak, drawdown %, and a table of the largest falls (click a row)
  Seasonality               average daily net flow by weekday, month and day of month (versus the overall average),
                            with a year-by-month heatmap; faded bars are within statistical noise
  Records & flushes         flush chart and events (net unwinds above a chosen % of the book), plus records,
                            streaks and book milestones; click a row to jump to it
  Data health               freshness, gaps, missing days, jumps, restatements and file-consistency checks
  The chart tabs share the same scrolling and zoom controls described below.

Data note
  From trade date 1 Oct 2025 the exchanges' daily MTF files use a revised reporting format. Reported
  fresh/liquidated amounts roughly halve and the books step in one day, so gross turnover figures
  are not comparable across that date. The charts mark it with a dashed amber line.

Dashboard controls
  Daily / Weekly / Monthly / Yearly   time view
  Bars on screen                      6m, 1y, 2y, 3y, All (days, weeks or years in other views); - / + to zoom
  Scrolling                           drag the chart, mouse wheel, arrow keys, the overview strip, or the buttons at its ends
  Click a bar                         drill down (year -> months, month or week -> days)
  Bars show                           net flow, % of start-of-period book, or fresh vs liquidated
  Line                                total MTF book, cumulative net flow, or none

Data source: NSE/BSE daily MTF disclosures compiled by mtf.trading (CC BY-SA 4.0).
