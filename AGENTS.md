# Stock Scanner Suite engineering instructions

Owner directive, 12 December 2026: independently improve the stock screening experience end to end. The hosted application must have one scan button and one consolidated live results feed, not a separate HIVE mode. No fixed three-candle HIVE sequence is required. Existing standalone modules may be retained for regression and package compatibility, but must not be presented as competing hosted scanner modes.

## Data integrity and universe
- Evaluate every eligible listing once per scan using the shared verified OHLCV store and exchange-specific completed sessions. Do not turn missing data into a negative signal; report gaps, rate limits, retries and coverage. Never fabricate candles, volume, results or deployment status.
- Preserve existing stock groups and listing identity (exchange plus code). Audit major US and international listings, explicitly include NVIDIA, Meta, Microsoft, Apple, Amazon, Tesla and both Alphabet classes. The 12 December 2026 top 100 SPY holdings audit used https://www.slickcharts.com/sp500 and identified missing GOOG, BRK.B, INTC, LIN and TMUS; append verified omissions, never replace the original universe. Do not claim full index membership or global coverage based on this limited audit.
- Keep cache, credentials and private market data out of GitHub. Avoid unnecessary paid Railway services. Existing approved chart originals remain binary assets with exact locators and hashes.

## Recognition
- Support rejection and demand recovery, consolidation breakout/retest, imbalance retest, confirmed swing break/retest, rising moving average support, and prolonged rounded/horizontal accumulation should qualify independently.
- Evaluate all relevant recent support candidates; a failed or invalidated newer candidate must not mask an earlier actionable one. Use completed data only, causal swing confirmation, prior support, evidence of demand, fixed trigger, invalidation, limited entry distance and clearly distinguish pending, crossed and watchlist setups. Do not manufacture matches, loosen thresholds to force a count or imply a quality score predicts returns.
- Research source principles: https://chartschool.stockcharts.com/table-of-contents/market-analysis/wyckoff-analysis-articles/the-wyckoff-method-a-tutorial and https://www.wyckoffanalytics.com/wyckoff-method/ (support sweep, recovery and reduced supply); https://www.chartmill.com/documentation/technical-analysis/chart-patterns/531-Volatility-Contraction-Pattern-VCP-How-to-Spot-and-Trade-It (contraction and supply). Translate into independently testable OHLCV rules, not claims of reproducing the full methods.
- User references are qualitative until exact signal dates and verified historical OHLCV are established. Maintain asset register; replay positives, negatives and held-out examples without future leakage. Report sample sizes, costs and limitations.

## UX and release
- One start action, one run ID, immediate deduplicated qualifying cards, category and stage filters, quality evidence, source/chart links and complete final CSV/JSON. Mobile readable, no hidden failures, no duplicate downloads merely to compare strategies. Separate watchlists from actionable entries.
- Update this file and affected local AGENTS.md, README and tests whenever requirements or decisions change. Follow owner-authorized investigation, implementation, regression checks, PR, merge safeguards, Railway deployment and production verification. Report actual completion and any blockers; never bypass required checks.
- Always provide the current scanner URL: https://scanner-dashboard-production-c4a05e48.up.railway.app/

Compact eligible exports must preserve exchange listing identity, selected scope and ordering, consolidate setup families, and use server completion time. Retain complete evidence exports.

AMR is an independent macro accumulation, breakdown, W recovery, bullish displacement and rejection family. Use causal completed candles and 26–156 week candidate bases where verified history permits. APPN annotated reference is qualitative until exact historical signal dates are verified. Preserve fixed triggers and reject crossed or invalidated entries.


## Signal candle OHLCV evidence
Display and export Open, High, Low, Close and total Volume of each setup's actual completed signal candle, with date, timeframe, currency, relative volume, lower wick and closing position. Use verified daily candles from the same provider as the signal, aggregate weekly/monthly/quarterly periods consistently with the detector, and report missing volume as unavailable rather than zero or a partial total. The OHLCV CSV contains one row per qualifying setup, respects export scope and preserves the original compact three-column CSV. Old saved scans lacking these fields remain restorable and show unavailable evidence until rescanned. No change to trading thresholds, universe or provider request count.
