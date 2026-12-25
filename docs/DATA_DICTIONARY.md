# Data dictionary

All dates are NSE trading dates (IST). Prices are in INR. Every processed table is rebuilt from `data/raw/` by
`data build`.

## data/processed/bars.parquet
| Column | Meaning |
|---|---|
| instrument_id | The ISIN when it can be mapped, otherwise `NSE:<symbol>` (gate 9 fails on those) |
| symbol | NSE symbol as traded that day |
| trade_date | Session date |
| open, high, low, close | Raw, unadjusted prices |
| volume | Shares traded |
| traded_value | INR traded value |
| series | Equity series only (EQ, BE, BZ, …); others go to `rejected` |
| source_id | `nse_mcp` or `nse_bhavcopy` (bhavcopy wins over MCP on the same instrument and session, D-5) |

## Other processed tables
| Table | Contents |
|---|---|
| rejected | Non-equity rows: symbol, series, trade_date, source_id |
| mismatches | Instrument-sessions where the MCP and bhavcopy values disagree |
| actions | Parsed corporate actions: symbol, instrument_id, ex_date, kind (split_bonus / dividend / demerger), factor, dividend, status (accepted / review / skipped), reason |
| action_flags | Symbols whose MCP corporate-action response carried an error or warning |
| index_price | Price index (regime filter): date, close, source |
| tri | Benchmark Total Return Index: date, close |
| membership | Point-in-time index membership (see the template below) |
| sectors | isin, symbol, sector, as_of, source (D-3) |
| dataset.json | version (hash of the raw inputs + parser version + overrides), build time, counts, session range, holidays |

## Manual templates (data/reference/templates/)
| File | Columns |
|---|---|
| membership.csv | index_name, isin, symbol, effective_from, effective_to (exclusive; blank = still a member), announcement_date, source, verification_status (`verified` / `unverified`) |
| symbol_changes.csv | old_symbol, new_symbol, change_date, source |
| holidays.csv | date, description |
| sectors.csv | isin, symbol, sector, as_of, source |

## Run outputs (outputs/experiments/<id>/<run_id>/)
| File | Contents |
|---|---|
| trade_ledger.csv | One row per closed trade: entry/exit date and price, qty, exit_reason, sessions_held, gross_pnl, costs, slippage, dividends, net_pnl, initial_stop, adjust_factor |
| daily_portfolio.csv | NAV, cash, exposure and open positions per session |
| orders.csv | Every order with its status (filled, rejected_gap_up, rejected_stop_infeasible, expired_locked_bar, …) |
| rejected_signals.csv | Every candidate and its decision (order, rejected_no_slot, rejected_not_in_universe, rejected_regime_filter, …) |
| cost_breakdown.csv | Cost components per fill |
| exceptions.csv | Ambiguous or unusual events (same-bar entry and stop, locked bars, …) |
| open_positions.csv, unrealized_pnl.csv | Positions still open at the end, marked to market |
| monthly_returns.csv, annual_returns.csv | Period returns |
| summary.json | Run metadata (config hash, dataset version, commit, mode), metrics, benchmark, gates, warnings |
| experiment_summary.html, data_quality.html, charts | Human-readable report |

Exit reasons: `stop_gap`, `stop_intraday`, `stop_same_bar`, `time_exit`.
