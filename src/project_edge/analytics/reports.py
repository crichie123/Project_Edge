"""Experiment outputs (spec §12, §17). Unavailable metrics are shown as 'Not available' with a reason."""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from project_edge.analytics.metrics import drawdown, period_returns  # noqa: E402

DISCLAIMER = ("Simulated backtest results. They are not live or paper-trading results and do not include every "
              "real-world execution effect. Not investment advice.")


def _fmt(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "Not available"
    if isinstance(v, float):
        return f"{v:,.4f}"
    return html.escape(str(v))


def _table(rows: list[tuple[str, object]]) -> str:
    return "<table>" + "".join(f"<tr><th>{html.escape(k)}</th><td>{_fmt(v)}</td></tr>" for k, v in rows) + "</table>"


CSS = ("body{font-family:system-ui,sans-serif;max-width:1000px;margin:2rem auto;padding:0 16px;color:#222}"
       "table{border-collapse:collapse;margin:1rem 0}th,td{border:1px solid #ccc;padding:4px 8px;text-align:left}"
       ".warn{background:#fff4e0;border-left:4px solid #e0a000;padding:8px}.fail{color:#b00}.pass{color:#070}"
       "img{max-width:100%}")


def quality_html(path: Path, gates, mode: str, dataset_meta: dict) -> None:
    rows = "".join(f"<tr><td>{g.number}</td><td>{html.escape(g.name)}</td><td class='{g.status}'>{g.status}</td>"
                   f"<td>{'yes' if g.required else 'no'}</td><td>{html.escape(g.detail)}</td></tr>" for g in gates)
    path.write_text(f"<!doctype html><meta charset='utf-8'><title>Data quality</title><style>{CSS}</style>"
                    f"<h1>Data-quality report</h1><p>Mode: <b>{mode}</b>. Dataset {html.escape(str(dataset_meta.get('version')))}"
                    f" ({dataset_meta.get('first_session')} → {dataset_meta.get('last_session')}).</p>"
                    f"<table><tr><th>#</th><th>Gate</th><th>Status</th><th>Required</th><th>Detail</th></tr>{rows}</table>",
                    encoding="utf-8")


def charts(out: Path, daily: pd.DataFrame, aligned: pd.DataFrame | None, monthly: pd.DataFrame) -> None:
    nav = daily.set_index(pd.to_datetime(daily.date)).nav
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(nav.index, nav.values, color="#2a6fdb")
    ax.set_title("Equity curve (INR)")
    fig.tight_layout()
    fig.savefig(out / "equity_curve.png", dpi=110)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 3))
    dd = drawdown(nav) * 100
    ax.fill_between(dd.index, dd.values, 0, color="#c0392b", alpha=0.5)
    ax.set_title("Drawdown (%)")
    fig.tight_layout()
    fig.savefig(out / "drawdown.png", dpi=110)
    plt.close(fig)

    if len(monthly):
        m = monthly.copy()
        m["y"] = [d.year for d in m.period_end]
        m["m"] = [d.month for d in m.period_end]
        piv = m.pivot(index="y", columns="m", values="return") * 100
        fig, ax = plt.subplots(figsize=(10, 0.5 + 0.5 * len(piv)))
        lim = max(abs(piv.min().min()), abs(piv.max().max()), 1)
        im = ax.imshow(piv.values, cmap="RdYlGn", vmin=-lim, vmax=lim, aspect="auto")
        ax.set_xticks(range(len(piv.columns)), [str(c) for c in piv.columns])
        ax.set_yticks(range(len(piv.index)), [str(i) for i in piv.index])
        for (i, j), v in pd.DataFrame(piv.values).stack().items():
            ax.text(j, i, f"{v:.1f}", ha="center", va="center", fontsize=7)
        fig.colorbar(im, ax=ax, label="%")
        ax.set_title("Monthly returns (%)")
        fig.tight_layout()
        fig.savefig(out / "monthly_returns_heatmap.png", dpi=110)
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 4))
    if aligned is not None:
        a = aligned.set_index(pd.to_datetime(aligned.date))
        ax.plot(a.index, a.nav / a.nav.iloc[0], label="Strategy")
        ax.plot(a.index, a.tri / a.tri.iloc[0], label="Benchmark TRI")
        ax.legend()
        ax.set_title("Strategy vs benchmark TRI (rebased to 1)")
    else:
        ax.text(0.5, 0.5, "Benchmark TRI not available", ha="center", va="center", transform=ax.transAxes)
        ax.set_axis_off()
    fig.tight_layout()
    fig.savefig(out / "benchmark_comparison.png", dpi=110)
    plt.close(fig)


def _df_table(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "<p>Not available.</p>"
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    body = "".join("<tr>" + "".join(f"<td>{_fmt(v)}</td>" for v in row) + "</tr>"
                   for row in df.itertuples(index=False))
    return f"<table><tr>{head}</tr>{body}</table>"


def walk_forward_outputs(out: Path, table: pd.DataFrame, trades: pd.DataFrame, consistency: dict, meta: dict,
                         gates, warnings: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=False)  # never overwrite an earlier run
    table.to_csv(out / "walk_forward.csv", index=False)
    trades.to_csv(out / "walk_forward_trades.csv", index=False)
    (out / "summary.json").write_text(json.dumps({"meta": meta, "consistency": consistency, "warnings": warnings,
                                                  "windows": table.to_dict("records")}, indent=2, default=str),
                                      encoding="utf-8")
    quality_html(out / "data_quality_report.html", gates, meta["mode"], meta["dataset"])
    warn = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
    meta_rows = [("Experiment", meta["experiment_id"]), ("Run ID", meta["run_id"]), ("Mode", meta["mode"]),
                 ("Run timestamp (UTC)", meta["run_at"]), ("Code commit", meta["git_commit"]),
                 ("Config hash", meta["config_hash"]), ("Dataset version", meta["dataset"].get("version")),
                 ("Run end", meta["end"]), ("Out-of-sample", meta["oos"]),
                 ("Windows", f"train {meta['train_months']}m / test {meta['test_months']}m / step {meta['step_months']}m"),
                 ("Cost model verified", "yes" if meta["cost_verified"] else "no (approximate)")]
    (out / "walk_forward.html").write_text(
        f"<!doctype html><meta charset='utf-8'><title>{html.escape(meta['experiment_id'])} walk-forward</title>"
        f"<style>{CSS}</style><h1>{html.escape(meta['experiment_id'])} — walk-forward</h1>"
        f"<p class='warn'><b>{DISCLAIMER}</b></p>"
        + (f"<div class='warn'><b>Warnings and limitations</b><ul>{warn}</ul></div>" if warn else "")
        + "<h2>Run</h2>" + _table(meta_rows)
        + "<h2>Consistency (complete windows only)</h2>" + _table(list(consistency.items()))
        + "<h2>Test windows</h2><p>Each window is an independent backtest starting flat with the initial capital; "
          "positions open at the window end are marked to market. Training windows fit nothing (fixed parameters).</p>"
        + _df_table(table)
        + "<p>Data quality: see <a href='data_quality_report.html'>data_quality_report.html</a>.</p>",
        encoding="utf-8")


def write_outputs(out: Path, frames: dict[str, pd.DataFrame], summary: dict, bench: dict, bench_status: str,
                  meta: dict, gates, warnings: list[str], aligned: pd.DataFrame | None,
                  partitions: pd.DataFrame | None = None) -> None:
    out.mkdir(parents=True, exist_ok=False)  # never overwrite an earlier run
    for name, df in frames.items():
        df.to_csv(out / f"{name}.csv", index=False)
    daily = frames["daily_portfolio"]
    monthly = period_returns(daily, "ME")
    annual = period_returns(daily, "YE")
    monthly.to_csv(out / "monthly_returns.csv", index=False)
    annual.to_csv(out / "annual_returns.csv", index=False)
    if partitions is not None:
        partitions.to_csv(out / "partitions.csv", index=False)
    (out / "summary.json").write_text(json.dumps({"meta": meta, "summary": summary, "benchmark": bench,
                                                  "benchmark_status": bench_status, "warnings": warnings},
                                                 indent=2, default=str), encoding="utf-8")
    quality_html(out / "data_quality_report.html", gates, meta["mode"], meta["dataset"])
    charts(out, daily, aligned, monthly)

    n_obs = f"(n = {summary.get('sessions')} sessions, {summary.get('total_trades', 0)} trades)"
    warn = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
    meta_rows = [("Experiment", meta["experiment_id"]), ("Run ID", meta["run_id"]), ("Mode", meta["mode"]),
                 ("Run timestamp (UTC)", meta["run_at"]), ("Code commit", meta["git_commit"]),
                 ("Config hash", meta["config_hash"]), ("Dataset version", meta["dataset"].get("version")),
                 ("Dataset coverage", f"{meta['dataset'].get('first_session')} → {meta['dataset'].get('last_session')}"),
                 ("Window", f"{meta['start']} → {meta['end']}"),
                 ("Cost profile", meta["cost_profile"]), ("Cost multiplier", meta["cost_multiplier"]),
                 ("Slippage (bps/side)", meta["slippage_bps"]),
                 ("Cost model verified", "yes" if meta["cost_verified"] else "no (approximate)")]
    bench_rows = [("Status", bench_status)] + [(k, v) for k, v in bench.items()]
    html_doc = (
        f"<!doctype html><meta charset='utf-8'><title>{html.escape(meta['experiment_id'])} summary</title>"
        f"<style>{CSS}</style><h1>{html.escape(meta['experiment_id'])} — experiment summary</h1>"
        f"<p class='warn'><b>{DISCLAIMER}</b></p>"
        + (f"<div class='warn'><b>Warnings and limitations</b><ul>{warn}</ul></div>" if warn else "")
        + "<h2>Run</h2>" + _table(meta_rows)
        + f"<h2>Key metrics</h2><p>Annualized figures {n_obs}.</p>" + _table(list(summary.items()))
        + "<h2>Benchmark</h2>" + _table(bench_rows)
        + ("<h2>Partitions</h2><p>Slices of this run; trades counted by exit date.</p>" + _df_table(partitions)
           if partitions is not None else "")
        + "".join(f"<h2>{t}</h2><img src='{f}'>" for t, f in [
            ("Equity curve", "equity_curve.png"), ("Drawdown", "drawdown.png"),
            ("Monthly returns", "monthly_returns_heatmap.png"), ("Benchmark comparison", "benchmark_comparison.png")])
        + "<p>Data quality: see <a href='data_quality_report.html'>data_quality_report.html</a>.</p>")
    (out / "experiment_summary.html").write_text(html_doc, encoding="utf-8")
