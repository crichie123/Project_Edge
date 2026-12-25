# Implementation plan (spec v1.1 §21)

Status as of 2026-12-25. "Done" means code and tests exist and pass (`uv run pytest`: 97 passed;
`ruff check`: clean). It does not mean the step has been run on real data.

| Step | Scope | Status |
|---|---|---|
| 1 | Repository, `pyproject.toml`, uv, ruff, pytest, config files, pydantic validation (locked keys) | Done |
| 2 | NSE MCP client: sequential, 1.5 s throttle, 30/60/120/240 s backoff, cache and resume, manifest, `force_gc` refused | Done (tested with a fake transport). Live `mcp-check` not yet recorded |
| 3 | Manual imports: bhavcopy (full and UDiFF), EQUITY_L, membership, TRI, price index, symbol changes, holidays, sectors | Done |
| 4 | Normalisation: equity-series filter, bhavcopy precedence and mismatches, symbol→ISIN, corporate-action parsing and reconciliation, overrides | Done |
| 5 | Data-quality gates 1–12, strict/exploratory, `data validate`, HTML quality report | Done |
| 6 | Indicators: SMA-seeded EMA, Wilder ATR, segment breaks on missing sessions, adjusted series | Done |
| 7 | EDGE-001 signals, ranking, liquidity filter, regime filter (B) | Done |
| 8 | Execution: next-open entry, gap rules, stops (gap and intraday), trailing stop, time exit, locked bars, costs and slippage | Done |
| 9 | Portfolio: sizing (risk, allocation, cash, liquidity), aggregate-risk cap, sector cap (only when sectors are known), corporate actions while held | Done |
| 10 | Analytics: metrics, TRI benchmark, CSV/JSON/HTML outputs, charts, registry | Done |
| 10b | **Per-partition metrics and the walk-forward runner** (D-2) | Done. `backtest` ends before the sealed out-of-sample partition and writes `partitions.csv`; `walkforward` runs one independent backtest per test window. `--final-oos` unlocks OOS once per experiment and run kind |
| 11 | Tests: unit, property (Hypothesis), integration, data quality, CLI end-to-end | Done (97) |
| 12 | Documentation and final report | Done (this file, README, DECISIONS, docs/) |

## Before the first strict run

1. Run `data mcp-check`, then `data acquire` outside market hours, and record the call counts.
2. Transcribe point-in-time membership for 2022-11 onward (D-4) and import it.
3. Import EQUITY_L, the symbol changes, the holidays, the TRI and the price-index history.
4. Import daily bhavcopies for the window (D-5).
5. Choose a sector source (D-3), or record a decision to waive the sector cap in strict mode.
6. Verify every rate in `config/costs.yaml` against its circular and set `verified: true`.
7. Resolve every corporate action marked `review` through the overrides file.
8. Run `data validate --strict` until it exits 0. Then run EDGE-001A, then EDGE-001B.
