"""project-edge command line (spec §16). No command touches the network except `data mcp-check` and
`data acquire`. Exit codes: 0 ok, 1 error, 2 usage, 3 strict data-quality failure, 4 source blocked."""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from project_edge.config.loader import (
    ConfigError,
    config_hash,
    list_experiments,
    load_experiment,
    load_project,
    read_yaml,
    repo_root,
)

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_GATES, EXIT_BLOCKED = 0, 1, 2, 3, 4
MCP_FIRST_SESSION = "2021-12-27"


def _manifest(root: Path):
    from project_edge.data.manifest import Manifest
    return Manifest(root / "data" / "manifests" / "raw_files.jsonl", root)


def _in_market_hours(root: Path, now: datetime | None = None) -> bool:
    mh = load_project(root).market_hours
    now = now or datetime.now(ZoneInfo(mh.timezone))
    return now.weekday() in mh.weekdays and mh.start <= now.strftime("%H:%M") < mh.end


def _guard_market_hours(root: Path, force: bool) -> None:
    if _in_market_hours(root) and not force:
        raise ConfigError("inside market hours (config market_hours); heavy runs are refused. Use --force to override.")


def _git_commit(root: Path) -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout
        return sha.stdout.strip()[:12] + ("+dirty" if dirty.strip() else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown (no commit)"


def _mcp_client(root: Path):
    from project_edge.data.sources.nse_mcp import McpClient
    src = read_yaml(root / "config" / "data_sources.yaml")["nse_mcp"]
    return McpClient(url=src["url"], raw_dir=root / "data" / "raw" / "nse_mcp", manifest=_manifest(root),
                     min_interval=float(src["min_interval_seconds"]), backoff=tuple(src["backoff_seconds"]),
                     timeout=float(src["timeout_seconds"]), user_agent=src["user_agent"]), src


# ---- config --------------------------------------------------------------------------------------------
def cmd_config_validate(root: Path, args) -> int:
    load_project(root)
    for exp in list_experiments(root):
        cfg = load_experiment(root, exp)
        print(f"{exp}: ok (config hash {config_hash(cfg)[:12]}, regime_filter={cfg.strategy.regime_filter})")
    return EXIT_OK


# ---- data ----------------------------------------------------------------------------------------------
def cmd_data_mcp_check(root: Path, args) -> int:
    client, _ = _mcp_client(root)
    tools = client.list_tools()
    names = [t.get("name") for t in (tools.get("tools") or [])] if isinstance(tools, dict) else []
    print(f"tools/list: {names}")
    status = client.call_fresh("get_cache_status", date.today().isoformat())
    print(f"get_cache_status: {str(status)[:400]}")
    print(f"network calls: {client.network_calls}")
    return EXIT_OK


def _acquire_symbols(root: Path, explicit: str | None) -> list[str]:
    if explicit:
        return sorted({s.strip().upper() for s in explicit.split(",") if s.strip()})
    from project_edge.data.sources import manual
    m = manual.load_source(root, "nse_indices_membership")
    if m is None:
        raise ConfigError("no --symbols given and no membership imported; the acquisition list comes from "
                          "point-in-time membership (import nse_indices_membership first)")
    syms = set(m.symbol)
    ch = manual.load_source(root, "nse_symbol_changes")
    if ch is not None:  # history before a rename sits under the old symbol
        syms |= set(ch.loc[ch.new_symbol.isin(syms), "old_symbol"])
    return sorted(s for s in syms if s)


def cmd_data_acquire(root: Path, args) -> int:
    from project_edge.data.download import acquire
    from project_edge.data.sources.nse_mcp import McpBlocked
    if args.source != "nse_mcp":
        raise ConfigError("only --source nse_mcp is automated; manual sources use `data import`")
    _guard_market_hours(root, args.force)
    cfg = load_project(root)
    symbols = _acquire_symbols(root, args.symbols)
    indices = [cfg.regime_index]
    start, end = args.start, args.end or date.today().isoformat()
    print(f"plan: {len(symbols)} symbols + indices {indices}, {start} -> {end}, sequential, cached files skipped")
    if args.dry_run:
        print("symbols: " + ", ".join(symbols))
        return EXIT_OK
    client, src = _mcp_client(root)
    try:
        rep = acquire(client, symbols, indices, start, end, src["stock_chunk_months"], src["index_chunk_months"])
    except McpBlocked as e:
        print(f"BLOCKED: {e}  (network calls made: {client.network_calls}; finished files are kept, rerun resumes)")
        return EXIT_BLOCKED
    print(f"done: {len(rep.symbols_done)} symbols with data, {len(rep.symbols_empty)} empty {rep.symbols_empty[:20]}; "
          f"{len(rep.actions_flagged)} corporate-action flags; network calls {rep.network_calls}")
    return EXIT_OK


def cmd_data_import(root: Path, args) -> int:
    from project_edge.data.sources.manual import import_file
    dest = import_file(root, args.source, Path(args.path), _manifest(root), args.note or "")
    print(f"imported -> {dest.relative_to(root)}")
    return EXIT_OK


def cmd_data_build(root: Path, args) -> int:
    from project_edge.data.dataset import build
    ds = build(root, load_project(root))
    print(f"dataset {ds.meta['version']}: {ds.meta['bars']} bars, {ds.meta['instruments']} instruments, "
          f"{ds.meta['first_session']} -> {ds.meta['last_session']}; {len(ds.rejected)} non-equity rows rejected; "
          f"{len(ds.mismatches)} MCP/bhavcopy mismatches")
    return EXIT_OK


def cmd_data_status(root: Path, args) -> int:
    from project_edge.data.sources.manual import MANUAL_SOURCES
    entries = _manifest(root).entries()
    by_src: dict[str, int] = {}
    for e in entries:
        by_src[e.get("source_id", "?")] = by_src.get(e.get("source_id", "?"), 0) + 1
    print(f"manifest entries: {len(entries)}")
    for s in ("nse_mcp", *MANUAL_SOURCES):
        print(f"  {s:<24} {by_src.get(s, 0):>6} files" + ("" if by_src.get(s) else "   (not imported)"))
    meta = root / "data" / "processed" / "dataset.json"
    print(f"processed dataset: {meta.read_text(encoding='utf-8') if meta.exists() else 'none (run data build)'}")
    return EXIT_OK


def _gates(root: Path, cfg, ds):
    from project_edge.data.quality import run_gates
    return run_gates(ds, cfg, _manifest(root), regime_needed=cfg.strategy.regime_filter, sector_policy_decided=False)


def _print_gates(gates) -> None:
    for g in gates:
        print(f"  [{g.status:>13}] {g.number:>2} {g.name:<28} {'required' if g.required else 'optional'}  {g.detail}")


def cmd_data_validate(root: Path, args) -> int:
    from project_edge.data.dataset import load
    from project_edge.data.quality import strict_ok
    cfg = load_project(root)
    gates, _ = _gates(root, cfg, load(root))
    _print_gates(gates)
    ok = strict_ok(gates)
    print("strict: PASS" if ok else "strict: FAIL (backtests need --exploratory until the failing gates pass)")
    return EXIT_OK if ok or not args.strict else EXIT_GATES


# ---- backtest / report ------------------------------------------------------------------------------------
def _append_registry(root: Path, row: dict) -> None:
    p = root / "EXPERIMENT_REGISTRY.md"
    cols = ["run_id", "experiment_id", "mode", "dataset", "config_hash", "commit", "cost_mult", "slip_bps",
            "cagr", "max_dd", "trades", "output"]
    if not p.exists():
        p.write_text("# Experiment registry\n\nOne row per run, appended automatically. Never edit past rows.\n\n"
                     "| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n", encoding="utf-8")
    with open(p, "a", encoding="utf-8") as f:
        f.write("| " + " | ".join(str(row.get(c, "")) for c in cols) + " |\n")


def _oos_unlocked(root: Path, cfg, args, kind: str) -> bool:
    """--final-oos unlocks the sealed out-of-sample partition once per experiment and run kind; the registry is
    the record. A second unlock needs --repeat-oos."""
    if not args.final_oos:
        return False
    reg = root / "EXPERIMENT_REGISTRY.md"
    wf = kind == "walkforward"
    prior = []
    if reg.exists():
        for line in reg.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) > 2 and cells[1] == cfg.experiment_id and cells[2].endswith("+oos") \
                    and ("-wf" in cells[2]) == wf:
                prior.append(cells[0])
    if prior and not args.repeat_oos:
        raise ConfigError(f"the out-of-sample partition was already unlocked for {cfg.experiment_id} {kind} "
                          f"(run {prior[0]}); it is meant to be used once. Pass --repeat-oos to override "
                          "(recorded in the registry).")
    return True


def _prepare(root: Path, args, kind: str):
    """Shared by backtest and walkforward: gates, mode, cost model, market data, sealed run end."""
    from project_edge.data.dataset import load
    from project_edge.data.quality import strict_ok
    from project_edge.engine.market_data import build_market_data
    from project_edge.execution.costs import CostModel
    from project_edge.validation.walk_forward import run_end

    _guard_market_hours(root, args.force)
    cfg = load_experiment(root, args.experiment)
    ds = load(root)
    gates, _ = _gates(root, cfg, ds)
    ok = strict_ok(gates)
    if not ok and not args.exploratory:
        _print_gates([g for g in gates if g.blocks_strict])
        print("refused: strict data-quality gates failed. Fix the data, or rerun with --exploratory "
              "(outputs are labelled incomplete).")
        return None
    unlock = _oos_unlocked(root, cfg, args, kind)
    mult = getattr(args, "cost_multiplier", None)
    slip = getattr(args, "slippage_bps", None)
    mult = mult if mult is not None else cfg.execution.cost_multiplier
    slip = slip if slip is not None else cfg.execution.slippage_bps
    cm = CostModel.from_file(root / "config" / "costs.yaml", cfg.execution.cost_profile, mult, slip)
    md, _ = build_market_data(ds, cfg)
    end = run_end(cfg.periods, md.sessions[-1], unlock)
    return {"cfg": cfg, "ds": ds, "gates": gates, "mode": "strict" if ok else "exploratory", "cm": cm, "md": md,
            "end": end, "unlock": unlock, "mult": mult, "slip": slip}


def _common_warnings(p: dict) -> list[str]:
    w = []
    if p["mode"] == "exploratory":
        w.append("EXPLORATORY RUN — data incomplete; not valid research evidence. Failing gates: "
                 + ", ".join(f"{g.number} {g.name} ({g.status})" for g in p["gates"] if g.blocks_strict))
    if p["unlock"]:
        w.append("OUT-OF-SAMPLE UNLOCKED (--final-oos): this run includes the frozen out-of-sample partition.")
    else:
        w.append(f"Out-of-sample partition sealed: run ends {p['end']}.")
    if p["ds"].sectors is None:
        w.append("Sector cap not applied (decision D-3 open: no point-in-time sector source).")
    if not p["cm"].verified:
        w.append("Cost model contains unverified rates (config/costs.yaml).")
    return w


def _run_meta(root: Path, p: dict, run_kind: str):
    import pandas as pd
    cfg = p["cfg"]
    chash = config_hash(cfg)
    run_at = pd.Timestamp.now(tz="UTC")
    run_id = f"{run_at.strftime('%Y%m%dT%H%M%SZ')}_{chash[:8]}" + ("_wf" if run_kind == "walkforward" else "")
    mode = p["mode"] + ("-wf" if run_kind == "walkforward" else "") + ("+oos" if p["unlock"] else "")
    meta = {"experiment_id": cfg.experiment_id, "run_id": run_id, "mode": mode, "run_at": run_at.isoformat(),
            "git_commit": _git_commit(root), "config_hash": chash, "dataset": p["ds"].meta,
            "start": str(cfg.periods.evaluation_start), "end": str(p["end"]),
            "oos": "unlocked" if p["unlock"] else "sealed", "cost_profile": cfg.execution.cost_profile,
            "cost_multiplier": p["mult"], "slippage_bps": p["slip"], "cost_verified": p["cm"].verified}
    return meta, chash


def cmd_backtest(root: Path, args) -> int:
    from project_edge.analytics import benchmark, metrics, reports
    from project_edge.engine.backtester import Backtester, to_frames
    from project_edge.validation.walk_forward import partition_table

    p = _prepare(root, args, "backtest")
    if p is None:
        return EXIT_GATES
    cfg, ds, start, end = p["cfg"], p["ds"], p["cfg"].periods.evaluation_start, p["end"]
    res = Backtester(cfg, p["md"], p["cm"], start, end).run()
    frames = to_frames(res)
    ppy, rf = cfg.analytics.periods_per_year, cfg.analytics.risk_free_rate
    summ = metrics.summary(frames["daily_portfolio"], frames["trade_ledger"], frames["cost_breakdown"], rf, ppy)
    aligned, bstatus = benchmark.align(frames["daily_portfolio"], ds.tri)
    bench = benchmark.compare(aligned, ppy) if aligned is not None else {}
    parts = partition_table(frames, cfg.periods, start, end, rf, ppy)

    meta, chash = _run_meta(root, p, "backtest")
    warnings = _common_warnings(p)
    if res.open_positions:
        warnings.append(f"{len(res.open_positions)} positions still open at the end; marked to market, not closed.")
    if res.exceptions:
        warnings.append(f"{len(res.exceptions)} execution exceptions recorded (see exceptions.csv).")
    out = root / "outputs" / "experiments" / cfg.experiment_id / meta["run_id"]
    reports.write_outputs(out, frames, summ, bench, bstatus, meta, p["gates"], warnings, aligned, parts)
    _append_registry(root, {"run_id": meta["run_id"], "experiment_id": cfg.experiment_id, "mode": meta["mode"],
                            "dataset": ds.meta.get("version"), "config_hash": chash[:12], "commit": meta["git_commit"],
                            "cost_mult": p["mult"], "slip_bps": p["slip"], "cagr": f"{summ['cagr']:.4f}",
                            "max_dd": f"{summ['max_drawdown']:.4f}", "trades": summ.get("total_trades", 0),
                            "output": out.relative_to(root).as_posix()})
    print(f"{meta['mode']} run {meta['run_id']} ({start} -> {end}): CAGR {summ['cagr']:.2%}, "
          f"max DD {summ['max_drawdown']:.2%}, {summ.get('total_trades', 0)} trades -> {out.relative_to(root)}")
    return EXIT_OK


def cmd_walkforward(root: Path, args) -> int:
    from project_edge.analytics import reports
    from project_edge.validation.walk_forward import consistency, run_windows, windows

    p = _prepare(root, args, "walkforward")
    if p is None:
        return EXIT_GATES
    cfg, end = p["cfg"], p["end"]
    wins = windows(cfg.periods, end)
    if not wins:
        raise ConfigError(f"no walk-forward test window starts on or before {end} "
                          f"(first test window starts {cfg.periods.walk_forward.train_months} months after "
                          f"{cfg.periods.evaluation_start})")
    ppy, rf = cfg.analytics.periods_per_year, cfg.analytics.risk_free_rate
    table, trades, still_open = run_windows(cfg, p["md"], p["cm"], wins, rf, ppy)
    cons = consistency(table)

    meta, chash = _run_meta(root, p, "walkforward")
    wf = cfg.periods.walk_forward
    meta.update(train_months=wf.train_months, test_months=wf.test_months, step_months=wf.step_months)
    warnings = _common_warnings(p)
    partial = [int(w) for w in table.window[table.status != "complete"]] if len(table) else []
    if partial:
        warnings.append(f"Windows {partial} are partial or empty and excluded from the consistency counts.")
    if still_open:
        warnings.append(f"{len(still_open)} positions open at window ends; marked to market, not closed.")
    out = root / "outputs" / "experiments" / cfg.experiment_id / meta["run_id"]
    reports.walk_forward_outputs(out, table, trades, cons, meta, p["gates"], warnings)
    worst = cons.get("worst_window_drawdown")
    _append_registry(root, {"run_id": meta["run_id"], "experiment_id": cfg.experiment_id, "mode": meta["mode"],
                            "dataset": p["ds"].meta.get("version"), "config_hash": chash[:12],
                            "commit": meta["git_commit"], "cost_mult": p["mult"], "slip_bps": p["slip"],
                            "cagr": "", "max_dd": f"{worst:.4f}" if worst is not None else "",
                            "trades": int(table.total_trades.fillna(0).sum()) if "total_trades" in table else 0,
                            "output": out.relative_to(root).as_posix()})
    print(f"{meta['mode']} walk-forward {meta['run_id']}: {len(wins)} windows to {end}, "
          f"{cons.get('positive_windows', 0)}/{cons['complete_windows']} complete windows positive "
          f"-> {out.relative_to(root)}")
    return EXIT_OK


def cmd_report(root: Path, args) -> int:
    base = root / "outputs" / "experiments" / args.experiment
    runs = sorted(p for p in base.glob("*") if p.is_dir()) if base.exists() else []
    if args.run_id:
        runs = [p for p in runs if p.name == args.run_id]
    if not runs:
        raise ConfigError(f"no runs found for {args.experiment}" + (f" / {args.run_id}" if args.run_id else ""))
    run = runs[-1]
    print(f"run {run.name}:")
    for f in sorted(run.iterdir()):
        print(f"  {f.relative_to(root)}")
    return EXIT_OK


# ---- parser -----------------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="project-edge", description="PROJECT EDGE research backtester")
    sub = p.add_subparsers(dest="group", required=True)

    c = sub.add_parser("config").add_subparsers(dest="cmd", required=True)
    c.add_parser("validate").set_defaults(func=cmd_config_validate)

    d = sub.add_parser("data").add_subparsers(dest="cmd", required=True)
    d.add_parser("mcp-check", help="tools/list + cache status (2 network calls)").set_defaults(func=cmd_data_mcp_check)
    a = d.add_parser("acquire", help="download from the NSE MCP (sequential, resumable)")
    a.add_argument("--source", required=True)
    a.add_argument("--symbols", help="comma-separated; default: imported membership symbols")
    a.add_argument("--start", default=MCP_FIRST_SESSION)
    a.add_argument("--end")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--force", action="store_true", help="allow during market hours")
    a.set_defaults(func=cmd_data_acquire)
    i = d.add_parser("import", help="import a manually downloaded official file")
    i.add_argument("--source", required=True)
    i.add_argument("path")
    i.add_argument("--note")
    i.set_defaults(func=cmd_data_import)
    d.add_parser("build", help="normalise raw data into data/processed").set_defaults(func=cmd_data_build)
    d.add_parser("status").set_defaults(func=cmd_data_status)
    v = d.add_parser("validate", help="run the data-quality gates")
    v.add_argument("--strict", action="store_true", help="exit 3 when any required gate fails")
    v.set_defaults(func=cmd_data_validate)

    b = sub.add_parser("backtest")
    b.add_argument("--experiment", required=True)
    b.add_argument("--exploratory", action="store_true", help="run despite failing gates; outputs labelled")
    b.add_argument("--cost-multiplier", type=float)
    b.add_argument("--slippage-bps", type=float)
    b.add_argument("--force", action="store_true", help="allow during market hours")
    b.set_defaults(func=cmd_backtest)

    w = sub.add_parser("walkforward", help="independent backtest per walk-forward test window (spec §11.1)")
    w.add_argument("--experiment", required=True)
    w.add_argument("--exploratory", action="store_true", help="run despite failing gates; outputs labelled")
    w.add_argument("--force", action="store_true", help="allow during market hours")
    w.set_defaults(func=cmd_walkforward)
    for sp in (b, w):
        sp.add_argument("--final-oos", action="store_true",
                        help="unlock the sealed out-of-sample partition (once per experiment; recorded)")
        sp.add_argument("--repeat-oos", action="store_true", help="allow a second --final-oos unlock")

    r = sub.add_parser("report", help="list the outputs of the latest (or given) run")
    r.add_argument("--experiment", required=True)
    r.add_argument("--run-id")
    r.set_defaults(func=cmd_report)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = repo_root()
    try:
        return args.func(root, args)
    except (ConfigError, FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as e:  # noqa: BLE001 - surface anything else as a clear message with exit 1
        from project_edge.data.membership import MembershipError
        from project_edge.data.sources.manual import ManualImportError
        from project_edge.engine.market_data import MissingDataError
        from project_edge.execution.costs import CostError
        if isinstance(e, (ManualImportError, MembershipError, MissingDataError, CostError)):
            print(f"error: {e}", file=sys.stderr)
            return EXIT_ERROR
        raise


if __name__ == "__main__":
    sys.exit(main())
