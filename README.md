# PROJECT EDGE

A reproducible, event-driven backtester for long-only NSE equity swing strategies. It is built to
`D:\Algo\PROJECT_EDGE_Implementation_Spec_v1.1.md`; the first strategy is **EDGE-001** (trend breakout).

> **Research tool only.** It places no orders and never connects to a broker, OpenAlgo or the live trading
> engine. Results count as evidence only in **strict** mode, on a dataset that passes every required
> data-quality gate. Exploratory runs are labelled as exploratory everywhere they appear.

## Quick start

```bash
uv sync                                   # Python >= 3.11
uv run pytest                             # unit, property, integration and data-quality tests
uv run project-edge config validate

# 1. Official data (see docs/DATA_ACQUISITION.md)
uv run project-edge data mcp-check        # 2 network calls: tools/list + cache status
uv run project-edge data import --source nse_indices_membership data/reference/templates/membership.csv
uv run project-edge data import --source nse_equity_list path/to/EQUITY_L.csv
uv run project-edge data acquire --source nse_mcp --dry-run
uv run project-edge data acquire --source nse_mcp          # sequential, throttled, resumable

# 2. Build and check
uv run project-edge data build
uv run project-edge data status
uv run project-edge data validate --strict                 # exit 3 if any required gate fails

# 3. Backtest
uv run project-edge backtest --experiment EDGE-001A        # refuses (exit 3) unless gates pass
uv run project-edge backtest --experiment EDGE-001A --exploratory
uv run project-edge backtest --experiment EDGE-001A --cost-multiplier 2 --slippage-bps 20   # stress run
uv run project-edge walkforward --experiment EDGE-001A --exploratory   # one backtest per 6-month test window
uv run project-edge report --experiment EDGE-001A
```

The out-of-sample partition (2025-07-01 onward) is **sealed**: `backtest` and `walkforward` stop at 2025-06-30.
Pass `--final-oos` to include it. That is allowed once per experiment and run kind; the registry records it,
and a second unlock is refused unless you also pass `--repeat-oos`.

`scripts/run.py` runs the same CLI without the installed entry point. Exit codes: `0` ok, `1` error, `3` strict
data-quality gates failed.

Acquisition and backtests refuse to start during NSE market hours (Mon–Fri 09:00–15:35 IST) unless you pass
`--force`. This keeps CPU and network free for the live trading engine on the same machine.

## Layout

| Path | Contents |
|---|---|
| `config/project.yaml` | Locked research configuration (spec §1.2). EDGE-001 experiments may override only `strategy.regime_filter` |
| `config/experiments/` | `edge_001a.yaml` (base) and `edge_001b.yaml` (regime-filter ablation) |
| `config/costs.yaml` | Date-effective statutory and broker cost tables. **All rates are currently unverified** |
| `config/data_sources.yaml` | NSE MCP endpoint, throttle and backoff settings; the list of manual sources |
| `config/corporate_action_overrides.yaml` | Reviewed manual decisions for actions the parser could not classify |
| `src/project_edge/` | `data/`, `indicators/`, `strategies/`, `execution/`, `portfolio/`, `engine/`, `analytics/`, `cli.py` |
| `data/raw/` | Immutable raw files (MCP responses, imported manual files); checksums in `data/manifests/raw_files.jsonl` |
| `data/processed/` | Parquet tables rebuilt from raw by `data build`; the version is a hash of the raw inputs |
| `data/reference/templates/` | Hand-filled CSV templates: membership, symbol changes, holidays, sectors |
| `outputs/experiments/<id>/<run_id>/` | One folder per run, never overwritten |
| `EXPERIMENT_REGISTRY.md` | One row appended per run |
| `docs/` | Data dictionary, acquisition, methodology, execution and cost models, validation, limitations |

## Status (2026-12-25)

The engine, data layer and tests are built. The full CLI path (import → build → gates → backtest → report)
is tested on a synthetic dataset.

**No real research result exists yet.** Strict mode stays blocked until these inputs are in place:

- point-in-time membership (D-4)
- TRI history
- the holiday list
- a sector source (D-3)
- verified cost rates

Per-partition metrics (`partitions.csv`) and walk-forward reporting (`walk_forward.html`) are built (step 10b).
