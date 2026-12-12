# Hosted Stock Scanner Suite

Follow the root AGENTS.md and the shared feed validation rules. The hosted UI must expose only one Run scan button, a common verified universe, one scan state, live deduplicated listing cards and setup/stage filters. Do not make HIVE a separate tab, button, setting or separate data retrieval job. Preserve chart references and CSV/JSON exports. Historical standalone packages may remain compatible, but they are not hosted modes.

A scan is accepted only when every eligible listing is accounted for, partial coverage is explicit, qualifying setups arrive before scan completion, invalidated or extended entries are not represented as fresh pending setups, and a new run resets old cards. Verify mobile and desktop layout and direct chart links. Distinguish heuristic recognition from historical evidence; do not claim profitable outcomes without verified replay. Test the unified request and duplicate-run guard, feed failures, all pattern families and major listing coverage. Release only after applicable checks pass and verify the deployed commit.

Test compact CSV and clipboard exports, including filters, duplicates, empty results, interruption and spreadsheet injection protection. Completed and deliberately stopped scans may export eligible results. Stopped scans must be labelled partial and persisted for restoration; never imply full coverage.


## Signal candle OHLCV evidence
Display and export Open, High, Low, Close and total Volume of each setup's actual completed signal candle, with date, timeframe, currency, relative volume, lower wick and closing position. Use verified daily candles from the same provider as the signal, aggregate weekly/monthly/quarterly periods consistently with the detector, and report missing volume as unavailable rather than zero or a partial total. The OHLCV CSV contains one row per qualifying setup, respects export scope and preserves the original compact three-column CSV. Old saved scans lacking these fields remain restorable and show unavailable evidence until rescanned. No change to trading thresholds, universe or provider request count.
