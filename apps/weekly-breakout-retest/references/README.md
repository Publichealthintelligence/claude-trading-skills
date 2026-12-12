# Owner strategy reference: GTLB wide weekly base

![Owner annotated GTLB weekly chart](GTLB-wide-base.jpg)

Source: owner-supplied TradingView screenshot received 12 December 2026 (UK time). Cropped and compressed to retain the chart and green support annotation without phone chrome. The chart shows a broad rounded base with a falling or flat left side and rising support on the right. The displayed price and exact candle dates are not verified as a historical signal. The image is a qualitative reference, not a positive historical OHLC fixture.

## Independent detector

The second scanner evaluates 52, 78, 104 and 156 completed weekly bars before the current weekly candle, using six chronological segments. A segment's support is the median of its lowest third of weekly lows. The trough must be in an interior segment, with the initial floor at least 8% above the trough and the last floor at least 12% above it. The final three segment floors must rise. Recent eight-week support must hold within 2% of the previous eight-week low. The latest price must hold the rising base.

Weekly EMA 13, monthly EMA 6 and calendar-quarter EMA 3 must rise and the latest completed closes must be above those averages and the comparison close. The oldest truncated period and unfinished monthly/quarterly periods are omitted. Exchange session dates establish period completion, not subsequent prices. Missing history is a distinct failure.

The latest weekly bar cannot be a decisive bearish candle near its low. A bullish retest requires a low within 5% of local support, limited penetration (3%), close above support, close position at least 60%, and either a lower wick at least 25% of range or bullish body at least 40% of range. A close above the previous six-week high is a separate confirmed breakout. Other qualified structures are watchlist only. Only bullish retests have a proposed trigger. Relative volume supports ranking; no volume hard gate is imposed on this new detector. Existing retest and HIVE algorithms are not altered.

These are provisional mathematical approximations, not calibrated profitability claims. Synthetic unit tests cover shape, negative cases and partial periods. Real historical replay of the annotated GTLB dates and out-of-sample performance validation remain required before claiming efficacy. The exact source candle dates cannot be recovered reliably from the screenshot alone.
