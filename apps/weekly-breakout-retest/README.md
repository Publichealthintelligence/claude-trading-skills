# Weekly Breakout Retest

A separate local dashboard and GitHub Actions scanner for the pattern illustrated by Rubrik. The embedded Stock Groups snapshot is shared with the original app and was compared with the current sheet. It contains 2,189 listings. There is no ticker filter in a normal dashboard scan. RBRK is a reference test and is not special cased in the rules.

The scanner reads the bundled ticker list, fetches daily OHLC and volume from Yahoo Finance with Stock Analysis as fallback, and groups completed sessions by exchange week. It reports matches, rejection evidence, price floor exclusions, provider attempts and data coverage. Ranking favours recency, volume ratio and lower wick proportion. A match is a weekly setup, with no claim that a daily entry remains available.

## Windows

Clone or download this branch from GitHub. Keep both app folders together. From the repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r apps/weekly-reversal/requirements.txt
.\.venv\Scripts\python.exe apps/weekly-breakout-retest/run.py --open-browser
```

Open http://127.0.0.1:8766 and click **Run scan**. The embedded template loads automatically. Open **Scanner settings** to edit the prefilled lookbacks, closing thresholds and volume requirements. Settings are saved in this browser. **Restore defaults** restores the tested reference settings. The JSON report records the settings used. The defaults were checked against RBRK and are not a historical optimisation. For a small live check:

```powershell
.\.venv\Scripts\python.exe apps/weekly-breakout-retest/run.py --cli --symbols RBRK --as-of 2026-12-06
```

On GitHub, open the **Weekly Breakout Retest** workflow. Download its CSV and JSON artifact from the completed run. Market feeds can rate limit or omit listings. Coverage is recorded in each report.

## Pattern

Rule defaults are in `retest.py`. Up to three completed weeks are checked for rejection. The earlier impulse is searched 6 to 26 weeks back against six prior weeks of resistance. The advance must be at least 20%, its subsequent pullback at least 12%, and the four weekly closes in the consolidation must fit within 12%. The earliest qualifying origin in the search window wins so a later continuation breakout does not replace the original impulse. Retest support is an already confirmed swing low in the consolidation or the old breakout resistance if the base returned to it.

The rejection must undercut or touch that support by no more than 4%, close above support and the previous weekly high, have a lower wick of at least 55% of its range and close in the top 15%. Its volume per session must be at least 1.04 times the median of the prior ten completed weeks. The optional gap switch requires a weekly fair value gap near the original breakout. The scanner reports that gap separately from the support retested.

The saved report records every listing. Classifications with missing or stale data need complete usable sessions before they can be interpreted as pattern failures.
