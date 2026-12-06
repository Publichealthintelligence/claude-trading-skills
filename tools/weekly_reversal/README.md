# Weekly bullish rejection scanner

Reads ticker and group columns from Stock Groups, deduplicates the universe, and screens completed weekly and daily price candles. Runs independently of the existing Stockbee screener. Yahoo Finance through yfinance requires no market data API key. Google authentication is needed only for reading a private Sheet directly.

## Run from Windows PowerShell

From the repository root, install the dependencies:

```powershell
py -3 -m pip install -r .\tools\weekly_reversal\requirements.txt
```

Export the Stock Groups tab as CSV and run:

```powershell
py -3 .\tools\weekly_reversal\scan.py --universe-csv .\stock-groups.csv --output reports\weekly-reversal
```

For a direct read, enable the Google Sheets API in a Google Cloud project and share the sheet with a dedicated Google service account as a Viewer. Use the service account JSON stored outside the repository:

```powershell
py -3 .\tools\weekly_reversal\scan.py --sheet-id YOUR_SHEET_ID --google-credentials C:\private\sheet-reader.json --output reports\weekly-reversal
```

The first three columns must be Stock Name, Ticker, and Group. Exchange-qualified symbols such as TSX:HIVE or HIVE.TO identify non-US listings. Supported calendars are US equities, Toronto, London, and Australia. Unknown exchange prefixes and unsupported preferred share spellings are listed as data gaps. Bare symbols are treated as US only. Use an explicit exchange when a ticker is ambiguous.

The Markdown report contains the top ten candidates and the weekly rejections awaiting daily evidence. The JSON contains all decisions and data gaps. Exit code 2 means no names were evaluated. A shortened diagnostic run can use `--limit 10`. Use `--offset 10 --limit 10` for the next slice of the sorted ticker list. The scanner stops initiating requests after an explicit Yahoo rate limit, writes a partial report, and returns exit code 3. Empty or stale provider data is never counted as a negative signal.

The offline option `--ohlc-json candles.json` expects a JSON object keyed by Yahoo symbol. Each entry contains `calendar`, `currency`, and `bars`. Each bar has `date` (YYYY-MM-DD), `open`, `high`, `low`, and `close`. Use calendar codes XNYS, XTSE, XLON or XASX. Use `--as-of YYYY-MM-DD` with saved data for replay as of end of day UTC.

## Pattern and historical rules

The weekly detector checks a support test with recovery, a sweep and reclaim, a two-week recovery, and a Tempus AI style selloff, rebound and pause. It uses established lows over prior weeks and a tolerance of half the median weekly range. The HIVE daily sequence requires two red bars with the second opening below the first close, followed by a green recovery. Full gaps are labelled separately. Alternative daily evidence includes a sweep, a lower wick rejection and a higher low pause. Stress Candle A remains a monthly reference.

The scanner aggregates daily OHLC against the relevant trading calendar and waits until the final session of the weekly rather than calendar interval has closed, plus 30 minutes. A missing session breaks the usable weekly history. The trigger is the recent setup range high; a later session trading above it makes the alert stale. The stock price floor defaults to USD 5 (or a currency-specific equivalent setting documented in the report, not FX converted).

Historical examples use the same ticker and family and up to five years of available data. The breakout must occur during the next five sessions after the weekly report. Open gaps through the trigger enter at the open. The weekly low is the stop. Exit at a 2R target, the stop, or the tenth session's close. An ambiguous bar that hits both stop and target is scored at the stop. A round trip costs 0.20%. The baseline uses daily setups on weekly pullbacks with no weekly rejection. Fewer than 20 triggered examples in either group gives limited evidence. Historical results are descriptive, and signals may overlap.

## Schedule in GitHub Actions

The workflow validates on pull requests. The scheduled scan runs Sunday at 09:17 UK time from the default branch once configured. It can also be started with Run workflow from the Actions tab.

This repository is public. The workflow only uploads an encrypted artifact and keeps the sheet data and plaintext report out of the repository and public logs.

1. Enable the Google Sheets API and share the sheet with a dedicated service account as Viewer.
2. Add repository Actions secrets `WEEKLY_SCAN_SHEET_ID` and `WEEKLY_SCAN_GOOGLE_ACCOUNT_JSON`.
3. Run `age-keygen -o weekly-report-key.txt` on your computer. Keep that private key locally. Set Actions variable `WEEKLY_SCAN_AGE_RECIPIENT` to the public `age1...` recipient.
4. Set Actions variable `WEEKLY_SCAN_ENABLED` to `true`.
5. Download the artifact from the run, extract the GitHub ZIP, then run `age -d -i weekly-report-key.txt -o weekly-reversal.tar.gz weekly-reversal.tar.gz.age` and extract the resulting archive.

Yahoo can limit requests, especially from hosted runners. Start with a local diagnostic run. Large universes may be only partly available in one run; review the coverage in every report.
