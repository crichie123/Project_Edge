# Validation

## Data-quality gates (`data validate`)

| # | Gate | What fails it |
|---|---|---|
| 1 | checksums_and_schema | A raw file is missing or its SHA-256 differs from the manifest |
| 2 | duplicate_keys | Duplicate instrument-session rows |
| 3 | date_coverage | Fewer warm-up sessions before `evaluation_start` than EMA200 + slope needs |
| 4 | missing_market_sessions | A weekday with no data that is not a listed holiday (needs the holiday list) |
| 5 | ohlc_consistency | low ≤ open/close ≤ high is violated, or a price is ≤ 0 |
| 6 | volume_and_traded_value | Missing or negative volume or traded value |
| 7 | membership_coverage | Not every evaluation session is fully reconstructed and verified (D-4) |
| 7 | instrument_session_coverage | Fewer than 99% of member-sessions have a bar; gaps are classified |
| 8 | corporate_actions | Actions marked `review`, or MCP error/warning flags |
| 9 | symbol_to_isin | Symbols that could not be mapped to an ISIN |
| 10 | benchmark_tri / regime_index | Less than 99% coverage of evaluation sessions (the regime index also needs warm-up) |
| 11 | indicator_warmup | Informational: instruments that cannot signal yet |
| 0 | sector_classification | No approved sector source (D-3) |
| 12 | report | The gate table plus `data_quality.html` |

"not_available" means the input has not been imported. That blocks strict mode the same way a failure does.

- `data validate --strict` exits 3 when any required gate fails.
- `backtest` without `--exploratory` refuses to run in the same case.
- Exploratory outputs carry a warning that lists the failing gates.

## Tests

Run with `uv run pytest`. All 88 pass as of 2026-12-25.

- **unit**: indicators (EMA, Wilder ATR, segments, no look-ahead across splits) and metrics.
- **property (Hypothesis)**: the trailing stop never decreases; sized quantity is ≥ 0 and within cash.
- **execution and portfolio**: stop fills, costs by date window, every sizing constraint and the risk caps.
- **data quality**: corporate-action classification and reconciliation, overrides, the symbol→ISIN map, bhavcopy
  precedence, membership, manifest tampering, and the MCP client (throttle, backoff, cache and resume,
  refusals).
- **integration**: event-loop scenarios (gaps, locked bars, same-bar stop, time exit, trailing stop, ranking,
  splits and dividends while held, cash and NAV consistency, regime filter).
- **CLI end-to-end**: import → build → validate (strict exits 3) → backtest refused, then exploratory → report.
