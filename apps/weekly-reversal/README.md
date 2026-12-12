# Weekly Reversal Watchlist

Screen the current Google Sheet or a fresh export of its Stock Groups tab. The app uses daily OHLC to find completed weekly rejections, then checks daily confirmation and whether the original trigger is still ahead. It starts a local dashboard and can also generate JSON or CSV from the command line. The public repository includes a ticker template with company, ticker, group, instrument type and exchange. It includes no Google Sheet ID, chart diary, account credentials or saved market data.

## Run on Windows

From this directory in PowerShell, using Python 3.11 or later:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:8765. Click **Run scan** to load the GitHub hosted `stock_groups_template.csv` automatically. If GitHub is unreachable, the app uses the copy shipped alongside it. The template is a snapshot of Stock Groups. Google Sheet edits only flow through automatically when the optional live Google Sheet connection is configured. To override the source for one scan, export the active **Stock Groups** tab as CSV and upload it. For live reads from a private sheet, enable Google Sheets API, configure Google Application Default Credentials for an account with read access, and set `WEEKLY_SHEET_ID` before starting the app. For a service account, share the sheet with the account as Viewer and set `GOOGLE_APPLICATION_CREDENTIALS` locally. Every scan reads the configured sheet again when no sheet CSV is supplied. The app does not edit the sheet.

No finance API key is required. The app tries Yahoo Finance's chart endpoint, then Stock Analysis. Provider availability and history depth can differ. The app records the source and failed attempts per listing. Rates are limited by four workers; a Yahoo HTTP 429 skips further Yahoo attempts for that run. The fallback can also rate limit requests. Saved OHLC mode uses only the supplied file and still limits the universe to the sheet. The OHLC CSV headers are:

```text
ticker,exchange,currency,date,open,high,low,close
```

Use exchange session dates in ISO format, with the sheet's listing exchange and ticker code. Prices should use a consistent split adjustment across the entire OHLC series. The live feeds can cover different lookbacks. The selected exchange week's final session is included on the selected date only after its official close. Unfinished weekly sessions are excluded.

```powershell
.\.venv\Scripts\python.exe app.py --cli --sheet-csv stock-groups.csv --candles-csv prices.csv --as-of 2026-12-06 --output report.json
```

Omit `--candles-csv` for live market data, or `--sheet-csv` to read the configured sheet. For CSV output use a `.csv` output path. Keep personal inputs outside the public repository. The output reports charts and modeled outcomes separately.

## HIVE preference in the Stock Scanner Suite

The hosted Weekly Reversal scanner defaults to HIVE-only daily confirmation. It searches for the first qualifying HIVE sequence in the original 12-session window rather than letting an earlier generic sweep or rejection consume the signal. The original weekly support and confirmation rules, HIVE geometry, gap classifications, fixed trigger, ranking and invalidation are retained. Turn off HIVE sequence only in Scanner settings to restore the original mixed-pattern behavior. The standalone scanner keeps its original mixed-pattern default. The second Weekly Breakout Retest strategy remains independent and uses its original rules.

## Audit of the 4 December 2026 run

The archived scripts were replayed with the original private OHLC cache. The replay reproduced 3,072 listings, 689 instrument exclusions, 194 unevaluable listings, 237 below their price floor, 1,952 pattern evaluations and 39 matches. The historical combined setup reproduced 577 alerts and 370 triggers, with 37.57% profitable and −1.42% average net. The simpler daily comparison reproduced 1,537 alerts and 1,105 triggers, with 27.42% profitable and −1.12% average net. That comparison does not isolate the effect of the weekly rule. These replay figures are audit evidence and are not app defaults or expected counts for a changed sheet.

| Step | Reproduced behavior and app checks |
| --- | --- |
| Universe | Reads Stock Groups A:Z or its export. Retains company, group memberships, exchange and type. Deduplicates by listing. Excludes instruments outside Stock/ADR and groups marked Investment funds and trusts, Closed End Funds or Utility Debt Securities. An unresolved exchange is reported, so an exchange code is never silently guessed. |
| Candle acquisition | Uses valid positive daily OHLC and checks exchange and currency. Missing data, stale bars, incomplete history and unverified listings have distinct outcomes. The original was pinned to 4 December and required five sessions that week. The app uses exchange calendars throughout, accepts shortened weeks, rejects missing sessions and discards the first week if coverage starts partway through it. |
| Weekly setup | Uses daily open of first session, high of week, low of week and final close. Scans up to the newest three weeks in order. Support is a previously confirmed swing low or the range floor in the preceding 16 weeks; chooses the eligible level closest to the actual rejection low. Requires a low within 94% to 104% of support, a close back above support and a high in the prior four weeks at least 8% above the rejection low. Confirmation requires a close at least 55% up the weekly candle or the next week's low holding and close exceeding the rejection week's open and close. |
| Daily setup | Starts at the day of the weekly low and looks ahead at most 12 sessions within already completed bars. The first qualifying pattern wins. Same session ties go to HIVE, sweep, rejection, then pause. HIVE uses two red candles, an opening below the first red candle close and the first rising green candle. A full gap also requires the second red candle high below the first red candle low. The other rules use the daily recovery, proximity and pause limits in `scanner.py`. Stress Candle A is excluded from the weekly rules. |
| Trigger and ranking | The green or rejection candle high is the trigger; for a pause it is the rebound high. Checks later completed highs with strict greater-than. Checks lows against weekly invalidation and a tighter daily level, preserving the original status precedence when both a crossing and a breach occur. A close at the trigger is separate. Score is percentage distance up plus 0.35 times percentage distance down to the weekly low, plus 0.75 for a generic sweep or rejection. |
| Historical model | Uses only candles through each verified completed exchange week, after a 60-bar warmup. Entry can occur on the next five sessions using the opening price for a gap over the trigger. The stop is the weekly low, profit target is twice initial risk, and the time exit is the tenth session including entry. Same-bar target/stop ambiguity resolves to the stop. Costs are 0.20% round trip. Results report setup count, triggers, profitable percentage and mean net return, with fewer than 30 triggers marked limited evidence. The daily comparison samples qualifying daily pullbacks in weeks without a qualifying weekly screen. |

Remaining interpretation limits include split adjustments across providers, survivorship in the current sheet, and unknown intraday event order. The ranking measures chart proximity and pattern type. It does not estimate expected returns.
