# Weekly Reversal Watchlist engineering

Use the current configured Stock Groups source. Keep listing identifiers and currency explicit. Never write to the user's Google Sheet or commit credentials, accounts, private chart material or historical caches.

Use exchange sessions and completed OHLC only. Preserve prior known support, first valid daily confirmation, fixed breakout trigger and invalidation. The unified hosted scanner uses adaptive demand reversal rather than the old mandatory HIVE sequence; standalone legacy rules remain for compatibility. Test holidays, missing sessions, early crossings, gap entries and conservative exits. Treat unavailable data separately from a failed pattern. Historical simulations may enter only after the alert and must report their sample sizes separately from the chart ranking.

Prefer small changes and deterministic tests. Run the app's unittest suite, syntax checks and package smoke checks from a clean extraction. Use offline fixtures for required CI. Record live feed checks separately because providers can rate limit or revise data. Review the Windows GitHub Actions run before claiming Windows validation. A local Linux HTTP pass is not a Windows launcher pass.

Keep the dashboard bound to loopback and keep optional sheet credentials local. Build distributions with build_windows.py. Verify the staged contents against the package manifest, publish the SHA256, and record the source revision. Keep the previous archive available for rollback. Start the older copy from its own folder after stopping the new dashboard.

Follow the root AGENTS.md owner directive dated 12 December 2026. Update engineering documentation and regression tests in the same change. Do not expose a separate HIVE button in the hosted dashboard. Verify data coverage and the exact released revision before claiming completion.
