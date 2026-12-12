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
