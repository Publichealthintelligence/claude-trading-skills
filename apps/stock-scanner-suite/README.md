# Stock Scanner Suite

Both scanner tabs use the bundled Stock Groups template. Each has adjustable settings, Restore defaults, a separate scan, results and CSV/JSON downloads. The dashboard saves edits separately in the browser. The server keeps the latest report for each scanner in memory until it restarts. Results and progress on a hosted deployment are shared with visitors of that deployment; settings submitted for each run are recorded in the JSON report.

## Windows

From the root of the `stock-scanner-suite` branch:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r apps/weekly-reversal/requirements.txt
.\.venv\Scripts\python.exe apps/stock-scanner-suite/server.py
```

## Linux

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r apps/weekly-reversal/requirements.txt
.venv/bin/python apps/stock-scanner-suite/server.py
```

Open http://127.0.0.1:8767. Click the scanner tab and Run scan. No spreadsheet upload or AI service is required. Internet access is needed for fresh market data.

## Railway

Use the repo root and `Dockerfile.stock-suite`. The server uses Railway's injected PORT and public domain. Set the health check to `/health`.

## Shared verified market data

The hosted scanners share a SQLite cache keyed by exchange, ticker and source. Each snapshot retains only validated completed daily OHLCV. Yahoo requests up to 1,461 days; subsequent requests overlap 21 calendar days and reconcile corrections. A complete refresh is due every seven days; same-week snapshots are reusable for six hours. Earlier historical requests cannot replace newer snapshots. Provider requests are paced across both scans, respect HTTP 429 cooldowns and retry transient errors; one bounded recovery pass attempts unresolved listings. No missing sessions are interpolated. If older data is incomplete, the recent validated window remains available and the wide-base scanner reports insufficient history separately. The report accounts for all listings, distinguishes exclusions from data failures, and includes cache/retrieval modes. Missing volume remains distinct from missing OHLC. Strategies and the bundled universe are unchanged.

Attach one persistent Railway volume at `/data` (500 MB initial capacity) to retain snapshots across restarts. The startup wrapper creates a private cache directory and drops privileges before starting the HTTP server. Without a volume, the cache lives in temporary storage and is not durable across deployments. No additional database service or scheduled API requests are required. Market data and credentials must never be committed to GitHub.

## Live qualifying stocks

While either scan is running, its status endpoint includes the current scan ID and qualifying rows in completion order. The dashboard polls once per second, shows every qualifying listing (including wide-base watchlist structures separately labelled), provides chart and source links, and retains the cards after completion. A retry updates the same listing rather than duplicating it. Failed or unverified patterns are not published as matches. Final ranking, historical statistics and exports are calculated as before; the export retains input universe order. An interrupted scan labels the available live matches as partial. No trading conditions are changed.

## Experimental structural recognition (independent of baseline)

The second scanner includes a separate engine, enabled by default and independently switchable. It does not alter HIVE, the legacy breakout/retest thresholds or the original wide-base detector. All five families may qualify independently on the latest completed exchange week. Shorter patterns need 26 complete weeks; wide accumulation requires at least 52 prior weeks and bullish completed weekly, monthly and calendar-quarter context. Missing period boundaries cannot be reported as bullish. Weekly context requires rising EMA 13 with a close within 2% of or above it, or rising confirmed swing highs/lows with price within 5% of EMA 13. Decisive bearish candles and closes below the last confirmed swing low are excluded. Earlier levels must be confirmed before use.

* Consolidation retest: 4/8/12 week range no more than 25% high/low spread, at least two resistance touches within 4%, bullish displacement and subsequent retest.
* Imbalance retest: genuine three-week gap (third low above first high, at least 0.5% width), bullish middle displacement, subsequent return and recovery of the zone.
* Structure break retest: confirmed swing-high breakout with protected prior swing low; retest of the broken level or a confirmed later higher-low support.
* Moving average retest: rising weekly EMA 20/50/100, prior excursion at least 8% above it, subsequent rejection.
* Wide accumulation: original rounded base plus independent horizontal base (52/78/104/156 weeks with relatively stable support and bounded resistance).

For retests, the latest or immediately preceding candle must touch the support zone, with at most 3% penetration and up to 2% proximity above the zone; a valid recovery is mandatory. Single-candle alternatives use closing position, lower wick, bullish body, engulfing or sweep/reclaim geometry. The preceding week may be confirmed by a bullish close above its high. Trigger is confirmation week's high and invalidation is the rejection low (or two-week minimum). Watchlist and breakout-only results do not have an entry trigger.

The quality score is a provisional transparent heuristic, not a probability of profit: structure up to 25, higher timeframe alignment 20, retest 20, rejection 15, relative volume 10 and proximity/risk 10. Unverified volume receives no points and remains visibly missing. The status endpoint publishes every qualifying stock immediately; the final comparison includes the top 20 structural family results and all rows in the export. Multiple families can belong to one listing. Scores and thresholds are not yet calibrated on real historical examples.

Reference originals and hashes remain unchanged. The replay register maps qualitative references to possible families, without guessing historical signal dates. To validate exact dated examples or held-out samples, provide a JSON list of cases (asset_id, venue, code, signal_week, optional expected_families and forbidden_families) and a consistent daily OHLCV CSV with exchange,ticker,currency,date,open,high,low,close,volume. Run `python apps/weekly-breakout-retest/replay_structure.py cases.json candles.csv report.json`. The detector sees only data through the exact completed signal week; post-signal data is used separately for hypothetical entry and outcome evaluation. The report distinguishes missing data, untriggered watchlists, ambiguous entry/stop ordering and closed hypothetical trades. Actual historical data, annotated candle dates and independent held-out cases still need verification before performance claims are justified. Daily and monthly reference patterns and Fibonacci projections are not represented as validated weekly triggers.

### Eligible results exports
After a completed scan, choose all eligible results or current filters. Copy tickers produces unique comma-separated symbols. Download CSV contains Ticker, Stock Name and Setup Type, one row per exchange listing, with combined setup families and server completion time in the filename. Existing full evidence exports remain available. Review coverage warnings before using results.


## Signal candle OHLCV evidence
Display and export Open, High, Low, Close and total Volume of each setup's actual completed signal candle, with date, timeframe, currency, relative volume, lower wick and closing position. Use verified daily candles from the same provider as the signal, aggregate weekly/monthly/quarterly periods consistently with the detector, and report missing volume as unavailable rather than zero or a partial total. The OHLCV CSV contains one row per qualifying setup, respects export scope and preserves the original compact three-column CSV. Old saved scans lacking these fields remain restorable and show unavailable evidence until rescanned. No change to trading thresholds, universe or provider request count.


## HEI reference: accumulation, sweep and absorption (ASA v1)
Owner clarification: two independent weekly entry confirmations. Stage 1 requires a 4/6/8/12-week support range (<=25% spread, at least two separated support touches within max(2.5% of floor, 0.45 median range)), a bounded liquidity sweep below the prior floor, then a bullish body engulfing the immediately prior bearish candle (open <= bearish close, close > bearish open) and reclaim of support. Stage 2 requires a causal Stage 1 within the prior 32 completed weeks, recovery advance >=6%, resistance peak and pullback >=max(3% of peak, median weekly range), bearish body >=0.7 median range and >=45% of its candle range, near prior peak or rising EMA20 support, and next bullish close strictly above the bearish open with close position >=55% and lower wick >=20% of range. These numerical tolerances are provisional engineering defaults, not owner-validated market laws. Entry confirmation is the green close in both stages; the candle high is a separate optional continuation reference, not a required entry. Mark latest or preceding week as confirmed reclaim only within 4% of entry close and <=12% current invalidation distance; older/extended setups are watchlist only, breached stop excluded. Preserve all other detectors, shared verified OHLCV, export and single scan. Relative volume is supporting score only, not mandatory; OHLCV cannot prove actual order-flow absorption, stop hunting or institutional intent. No training or historical performance claim. Exact reference asset ID HEI-W-20261212-001, 63094 bytes, actual WebP despite .jpg filename, SHA256 2ba3e0a04167d0698ae127c1440e2d6f146155150b43cd7bbd9397e7cd691efd. Private Library /HEI-W-20261212-001.sqlite3 and /HEI-W-20261212-001-base64.txt retain original bytes. Railway service variables hold split original Base64; startup imports and verifies private BLOB in reference_assets, never expose screenshot via public routes or commit raw bytes to public repo. Current service has no persistent volume; rebuild imports from configuration on restart, no new paid resource. Exact historical HEI dates unverified; synthetic regression tests do not establish real-world recall. Future replay requires verified dated OHLCV.

ASA schematic asset locators: `apps/stock-scanner-suite/references/ASA-entry-1.svg` (ASA-SCHEMATIC-ENTRY-1) and `apps/stock-scanner-suite/references/ASA-entry-2.svg` (ASA-SCHEMATIC-ENTRY-2). Both are versioned, independently hashed and stored as database BLOBs on startup, displayed in the dashboard and explicitly marked illustrative; original owner screenshot remains private.
