# Decisions

This file records every decision that changes results, with its date and reason. A decision is never
edited in place: to change one, add a new entry that supersedes it.

## Open-decision defaults (spec v1.1 §22) — accepted 2026-12-25

The user's instruction was "go with the defaults".

| ID | Decision | Consequence |
|---|---|---|
| D-1 | **Data window** = the MCP history window. The CLI's first session is `2021-12-27`; the evaluation starts on `2022-11-01`. No pre-2022 vendor data | A short history: about four years. Gate 3 checks whether the warm-up before the start is long enough (EMA200 + 20-session slope = 220 sessions) |
| D-2 | **Periods** = §11.1 partitions (development 2022-11-01→2024-06-30, validation 2024-07-01→2025-06-30, out-of-sample 2025-07-01→latest). Walk-forward: train 24 months, test 6, step 6 | The out-of-sample partition is used once, after the hypothesis and parameters are frozen |
| D-3 | **Sector source**: none approved. Strict mode is blocked by the `sector_classification` gate. Exploratory runs skip the 25% sector cap and say so in the warnings | Pick a point-in-time sector source before running strict mode |
| D-4 | **Membership**: transcribed by hand into `data/reference/templates/membership.csv` from official constituent lists and reconstitution notices. Coverage is reported per session. Strict mode needs 100% of evaluation sessions fully reconstructed and verified | Until then, all runs are exploratory |
| D-5 | **Bhavcopy**: the manual official bhavcopy wins over MCP data on the same instrument-session. Differences are recorded in `mismatches`. Strict mode expects bhavcopy coverage | MCP alone is accepted only in exploratory mode |

## Engine decisions (implementation, 2026-12-25)

1. **Prices**: trades fill at raw (unadjusted) prices. Indicators are computed on back-adjusted series, so a
   split never looks like a crash. Adjustment factors are applied only from the ex-date onward. This avoids
   look-ahead and is tested.
2. **Split or bonus while a position is held**: `qty = floor(qty / factor)`. Any fractional share is paid out as
   cash at that day's close. Stops and the highest close are multiplied by the factor.
3. **Demerger while held**: the parent position is kept and the spun-off value is credited as cash:
   `qty × close × (1 − factor)`. This is conservative because the new shares are not tracked.
4. **Dividends** are credited as cash on the ex-date. They are not reinvested.
5. **Same-bar entry and stop**: if the entry bar's low reaches the stop, the trade exits on that bar
   (`stop_same_bar`) and an exception is recorded. This is the conservative reading of an ambiguous bar.
6. **Locked bar** (high == low): no fill on that bar. With `order_expiry_sessions: 1`, the order expires.
7. **Sizing** uses the previous session's closing NAV, because today's NAV is unknown at the open.
8. **Risk-free rate** is 6.5% a year, roughly the 91-day T-bill rate over the window. It is used for
   Sharpe and Sortino only.
9. **Membership is mandatory** even in exploratory mode. Without it the universe is undefined, so
   `build_market_data` refuses to run.
10. **instrument_id** is the ISIN when the symbol can be mapped through EQUITY_L, the symbol changes or the
    bhavcopy. Otherwise it is `NSE:<symbol>`, and gate 9 fails.
11. **Unknown corporate actions** (NCRPS, demergers, rights) are flagged `review` and are not applied until an
    entry in `config/corporate_action_overrides.yaml` resolves them. Gate 8 fails while any remain.
12. **OOS seal (2026-12-25, user choice).** `backtest` and `walkforward` end the day before `out_of_sample`
    starts. `--final-oos` unlocks it; the registry records the unlock (mode `…+oos`), and a second unlock for
    the same experiment and run kind is refused unless `--repeat-oos` is passed. A separate flag is used
    instead of `--force`, which already means "allow during market hours".
13. **Walk-forward windows are independent runs (2026-12-25, user choice).** Each test window starts flat with
    the initial capital; positions open at its end are marked to market, not closed. Partial windows are
    reported but excluded from the consistency counts.
14. **Partitions are slices of one continuous run.** Returns are measured from the prior close; trades are
    attributed by exit date.

## Contamination note

The momentum backtest earlier on 2026-12-25 (`D:\Algo\backtester`) used assumed rules on the same MCP data
window. That run looked at results over the whole window. EDGE-001's parameters were fixed by the spec
before it, not tuned on it. Still, the window cannot be called untouched. Treat the out-of-sample partition
(2025-07-01→) as the only clean evidence, and use it once.
