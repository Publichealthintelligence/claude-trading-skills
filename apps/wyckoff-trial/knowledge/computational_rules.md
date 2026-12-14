# Traceability and screening specification
Every number except source risk ratio 3 is experimental, not a documented threshold. Use complete calendar periods, positive OHLCV, chronological range anchor, no interpolation.
| Rule | Source | Implementation | Test/evidence |
| W03,W05 | 5,13–14 | median prior five volumes/spreads, ratios | test_spring, test_no_spring |
| W06,W07 | 6–9 | 12-period candidate range, separated touches, 35% width cap, prior five closes change >3%; hypothesis only | synthetic base |
| W08 | 7–9 | sweep/reclaim then higher low near support with lower spread and volume; ratio <=.8, touch distance .12 range | test_spring |
| W09 | 7–9 | close above resistance with volume >=1.25 and spread >=1.2 median; test with lower spread/volume | test_no_spring |
| W13 | 16–17 | explicitly incomplete; no full qualification | test_spring asserts false |
| W14 | 18–19 | supplied count x box x reversal added to low, midpoint, count line | test_count |
| E01 | engineering | confirmation close freezes entry, spring or test low freezes stop; upper zone entry + .25 initial risk; subsequent highs outside zone expire; stop touch invalidates; age 5 completed periods | expiry and daily invalidation tests |
| E02 | engineering | original Stock Groups and old OHLCV MarketStore; completed calendar session aggregation, no missing volume treated as zero | test_month_partial, test_missing, test_daily_duplicate |
W01, W02, W10, W11, W12, W15 are contextual knowledge; full automated market timing, relative strength, PS/SC/ST, stride, higher high/low tests, P&F phase detection, distribution analysis, exits and full risk are still unimplemented. The research candidate must never masquerade as full Wyckoff buy. A confirmed setup can be within or approaching entry, then expire or invalidate. New range requires entirely post-terminal base observations. A missing signal is not evidence of absence if provider/period is unavailable.
