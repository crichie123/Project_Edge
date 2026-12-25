"""CLI on a temporary repository: synthetic MCP-shaped raw files -> build -> gates -> backtest -> report.

No network: raw files are written directly where `data acquire` would cache them.
"""

import math
import shutil
from datetime import date

import pytest

from project_edge import cli
from project_edge.data.manifest import Manifest
from tests.conftest import ROOT, business_days, write_raw

SYMBOLS = {"AAA": "INE000A01011", "BBB": "INE000B01012", "CCC": "INE000C01013"}


def _history(sym: str, base: float, days: list[date]) -> dict:
    rows, prev = [], base
    for i, d in enumerate(days):
        close = base * math.exp(0.0015 * i) * (1 + 0.04 * math.sin(i / (6 + len(sym) + base % 3)))
        rows.append({"symbol": sym, "series": "EQ", "date": d.isoformat(), "open": round(prev, 2),
                     "high": round(max(prev, close) * 1.01, 2), "low": round(min(prev, close) * 0.99, 2),
                     "close": round(close, 2), "volume": 1_000_000, "totalTradedValue": 2e9})
        prev = close
    rows.append({"symbol": sym, "series": "N1", "date": days[5].isoformat(), "open": 100, "high": 100, "low": 100,
                 "close": 100, "volume": 1, "totalTradedValue": 100})  # bond series: must be rejected
    return {"symbol": sym, "data": rows}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "config", root / "config")
    (root / "pyproject.toml").write_text("")
    manifest = Manifest(root / "data" / "manifests" / "raw_files.jsonl", root)
    days = business_days(date(2022, 1, 3), 520)
    for k, sym in enumerate(SYMBOLS):
        p = write_raw(root, "get_stock_history", f"symbol={sym}", _history(sym, 100 + 37 * k, days))
        manifest.record(p, source_id="nse_mcp")
    src = tmp_path / "in"
    src.mkdir()
    (src / "EQUITY_L.csv").write_text("SYMBOL,NAME OF COMPANY,SERIES,ISIN NUMBER\n"
                                      + "".join(f"{s},{s} Ltd,EQ,{i}\n" for s, i in SYMBOLS.items()))
    (src / "membership.csv").write_text(
        "index_name,isin,symbol,effective_from,effective_to,announcement_date,source,verification_status\n"
        + "".join(f"NIFTY LargeMidcap 250,{i},{s},2021-01-01,,,test fixture,unverified\n" for s, i in SYMBOLS.items()))
    monkeypatch.setattr(cli, "repo_root", lambda: root)
    assert cli.main(["data", "import", "--source", "nse_equity_list", str(src / "EQUITY_L.csv")]) == 0
    assert cli.main(["data", "import", "--source", "nse_indices_membership", str(src / "membership.csv")]) == 0
    return root


def test_config_validate(repo):
    assert cli.main(["config", "validate"]) == 0


def test_build_validate_backtest_report(repo, capsys):
    assert cli.main(["data", "build"]) == 0
    out = capsys.readouterr().out
    assert "3 instruments" in out and "3 non-equity rows rejected" in out

    assert cli.main(["data", "validate"]) == 0
    assert cli.main(["data", "validate", "--strict"]) == cli.EXIT_GATES   # TRI, holidays, ... not imported

    assert cli.main(["backtest", "--experiment", "EDGE-001A", "--force"]) == cli.EXIT_GATES
    capsys.readouterr()
    assert cli.main(["backtest", "--experiment", "EDGE-001A", "--exploratory", "--force"]) == 0
    line = capsys.readouterr().out
    assert line.startswith("exploratory run")

    runs = list((repo / "outputs" / "experiments" / "EDGE-001A").iterdir())
    assert len(runs) == 1
    files = {p.name for p in runs[0].iterdir()}
    assert {"trade_ledger.csv", "daily_portfolio.csv", "summary.json"} <= files
    registry = (repo / "EXPERIMENT_REGISTRY.md").read_text(encoding="utf-8")
    assert "| exploratory |" in registry and runs[0].name in registry
    assert cli.main(["report", "--experiment", "EDGE-001A"]) == 0


def test_backtest_without_build_is_a_clear_error(repo, capsys):
    assert cli.main(["backtest", "--experiment", "EDGE-001A", "--exploratory", "--force"]) == cli.EXIT_ERROR
    assert "data build" in capsys.readouterr().err


def test_import_rejects_unknown_source_and_changed_file(repo, tmp_path):
    f = tmp_path / "in" / "membership.csv"
    assert cli.main(["data", "import", "--source", "nope", str(f)]) == cli.EXIT_ERROR
    f.write_text(f.read_text() + "NIFTY LargeMidcap 250,INE000D01014,DDD,2021-01-01,,,x,unverified\n")
    assert cli.main(["data", "import", "--source", "nse_indices_membership", str(f)]) == cli.EXIT_ERROR


def test_acquire_dry_run_uses_membership(repo, capsys):
    assert cli.main(["data", "acquire", "--source", "nse_mcp", "--dry-run", "--force"]) == 0
    assert "AAA, BBB, CCC" in capsys.readouterr().out


SHORT_PERIODS = """periods:
  evaluation_start: 2022-11-01
  evaluation_end: null
  partitions:
    - {name: development, start: 2022-11-01, end: 2023-05-31}
    - {name: validation, start: 2023-06-01, end: 2023-08-31}
    - {name: out_of_sample, start: 2023-09-01, end: null}
  walk_forward: {train_months: 3, test_months: 2, step_months: 2}
"""


def _short_periods(root):
    """Shrink the D-2 periods so the synthetic history (2022-01 .. 2023-12) has a sealed OOS tail."""
    import re
    p = root / "config" / "project.yaml"
    text = p.read_text(encoding="utf-8")
    new = re.sub(r"periods:.*?walk_forward:[^\n]*\n", SHORT_PERIODS, text, count=1, flags=re.S)
    assert new != text
    p.write_text(new, encoding="utf-8")


def _summary(run_dir):
    import json
    return json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))


def _assert_mobile(page):
    """Phone-safe report: viewport meta, every table inside its own horizontal scroller, theme-aware colours."""
    text = page.read_text(encoding="utf-8")
    assert "name='viewport'" in text and "prefers-color-scheme:dark" in text
    assert text.count("<table>") == text.count("<div class='scroll'><table>") > 0


def test_backtest_is_sealed_and_reports_partitions(repo, capsys):
    _short_periods(repo)
    assert cli.main(["data", "build"]) == 0
    assert cli.main(["backtest", "--experiment", "EDGE-001A", "--exploratory", "--force"]) == 0
    run = next((repo / "outputs" / "experiments" / "EDGE-001A").iterdir())
    s = _summary(run)
    assert s["meta"]["end"] == "2023-08-31" and s["meta"]["oos"] == "sealed"
    assert any("sealed" in w for w in s["warnings"])
    import pandas as pd
    daily = pd.read_csv(run / "daily_portfolio.csv")
    assert daily.date.max() <= "2023-08-31"
    parts = pd.read_csv(run / "partitions.csv").set_index("partition")
    assert parts.loc["development", "status"] == "complete"
    assert parts.loc["validation", "status"] == "complete"
    assert parts.loc["out_of_sample", "status"] == "sealed"
    assert "Partitions" in (run / "experiment_summary.html").read_text(encoding="utf-8")
    for page in (run / "experiment_summary.html", run / "data_quality_report.html"):
        _assert_mobile(page)


def test_walkforward_writes_outputs_and_oos_is_once_only(repo, capsys):
    _short_periods(repo)
    assert cli.main(["data", "build"]) == 0
    capsys.readouterr()
    assert cli.main(["walkforward", "--experiment", "EDGE-001A", "--exploratory", "--force"]) == 0
    assert "walk-forward" in capsys.readouterr().out
    run = next((repo / "outputs" / "experiments" / "EDGE-001A").iterdir())
    assert run.name.endswith("_wf")
    assert {"walk_forward.csv", "walk_forward.html", "summary.json", "data_quality_report.html"} <= {
        p.name for p in run.iterdir()}
    import pandas as pd
    table = pd.read_csv(run / "walk_forward.csv")
    assert list(table.test_start) == ["2023-02-01", "2023-04-01", "2023-06-01", "2023-08-01"]
    assert list(table.status) == ["complete", "complete", "complete", "partial"]   # last cut at the 2023-08-31 seal
    assert _summary(run)["consistency"]["complete_windows"] == 3
    _assert_mobile(run / "walk_forward.html")
    assert any("partial" in w for w in _summary(run)["warnings"])
    assert "| exploratory-wf |" in (repo / "EXPERIMENT_REGISTRY.md").read_text(encoding="utf-8")

    # --final-oos unlocks once per experiment and run kind; a repeat needs --repeat-oos
    wf_oos = ["walkforward", "--experiment", "EDGE-001A", "--exploratory", "--force", "--final-oos"]
    assert cli.main(wf_oos) == 0
    assert cli.main(wf_oos) == cli.EXIT_ERROR
    assert "already unlocked" in capsys.readouterr().err
    assert cli.main(wf_oos + ["--repeat-oos"]) == 0
    # the backtest kind has its own once-only record
    assert cli.main(["backtest", "--experiment", "EDGE-001A", "--exploratory", "--force", "--final-oos"]) == 0
    registry = (repo / "EXPERIMENT_REGISTRY.md").read_text(encoding="utf-8")
    assert registry.count("| exploratory-wf+oos |") == 2 and registry.count("| exploratory+oos |") == 1
