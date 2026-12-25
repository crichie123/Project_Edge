# Limitations

- **Short history (D-1).** The MCP window starts at the end of 2021, so the evaluation covers about four years
  and one market regime family. Two to three years of results are not enough to separate skill from regime.
  The server keeps only five years on a rolling basis. Sessions from late 2021 will disappear from the server
  during 2027 unless they are already cached locally.
- **Window contamination.** An earlier exploratory momentum backtest used the same window (DECISIONS.md).
  Only the out-of-sample partition is clean evidence.
- **Hand-made membership.** Point-in-time membership is transcribed by hand. A mistake there means survivorship
  or eligibility bias.
- **No sector cap** until a point-in-time sector source is chosen (D-3).
- **Unverified costs.** All cost rates are approximations, and slippage is a flat number of basis points with no
  market-impact model.
- **Daily bars only.** The order of events inside a bar is unknown, so ambiguous bars are resolved
  conservatively (same-bar stop).
- **Corporate-action simplifications:**
  - fractional shares are paid out as cash;
  - demerged shares are not tracked (their value is credited as cash);
  - dividends are not reinvested, and tax is ignored.
- **Single benchmark.** The Nifty LargeMidcap 250 TRI is the only benchmark.
- **Few walk-forward windows.** While OOS is sealed there is one complete 6-month test window (plus one
  partial window). Even with OOS unlocked there are only about four, which is too few to judge consistency.
- **No live trading.** The tool never trades, and results do not show that live performance will match.
