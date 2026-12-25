# Changelog

## 0.1.0 — 2026-12-25 (unreleased)

- First build to spec v1.1 with the §22 defaults (see DECISIONS.md).
- Data layer: NSE MCP client, manual imports, normalisation, corporate actions, membership, 12 quality gates.
- Engine: EDGE-001A and EDGE-001B, event loop, execution and cost model, portfolio sizing and risk.
- Analytics and reporting; experiment registry.
- Step 10b: sealed out-of-sample partition (`--final-oos`, once per experiment and run kind), per-partition
  metrics in every backtest, `walkforward` command with independent test windows.
- Mobile-friendly HTML reports: viewport meta, horizontally scrolling tables, light/dark colours.
- 97 tests.
- Bugs that tests caught before any real run:
  - four `DataFrame.isin` attribute/column confusions (symbol map, UDiFF bhavcopy parser, sector lookup);
  - `dataset_version` reading the wrong manifest key.
