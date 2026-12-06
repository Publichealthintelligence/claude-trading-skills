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
