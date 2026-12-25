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


def _scroll(table_html: str) -> str:
    """Wide tables scroll inside their own box so the page never scrolls sideways on a phone."""
    return f"<div class='scroll'>{table_html}</div>"


def _table(rows: list[tuple[str, object]]) -> str:
    return _scroll("<table>" + "".join(f"<tr><th>{html.escape(k)}</th><td>{_fmt(v)}</td></tr>"
                                       for k, v in rows) + "</table>")


_LIGHT = ("--bg:#f6f7f9;--surface:#fff;--fg:#1c2230;--muted:#5d6678;--line:#d9dde5;--warn-bg:#fff4e0;"
          "--warn-line:#c98a00;--fail:#b3261e;--pass:#11804a;--link:#2f4fb5")
_DARK = ("--bg:#12151c;--surface:#1a1e28;--fg:#e6e9f0;--muted:#9aa3b5;--line:#2d3342;--warn-bg:#2a2214;"
         "--warn-line:#d9a63a;--fail:#ff8a80;--pass:#4cc488;--link:#8ea4ff;color-scheme:dark")
CSS = (f":root{{{_LIGHT}}}@media (prefers-color-scheme:dark){{:root{{{_DARK}}}}}"
       "*{box-sizing:border-box}"
       "body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,'Segoe UI',sans-serif}"
       "main{max-width:1000px;margin:0 auto;padding:16px max(16px,env(safe-area-inset-right)) 40px "
       "max(16px,env(safe-area-inset-left))}"
       "h1{font-size:1.5rem;line-height:1.2;margin:.5rem 0 1rem}h2{font-size:1.1rem;margin:1.75rem 0 .5rem}"
       "a{color:var(--link)}p,li{overflow-wrap:anywhere}"
       ".scroll{overflow-x:auto;margin:.75rem 0;border:1px solid var(--line);border-radius:6px;background:var(--surface)}"
       "table{border-collapse:collapse;width:100%;font-size:.88rem;font-variant-numeric:tabular-nums}"
       "th,td{border-bottom:1px solid var(--line);padding:6px 10px;text-align:left;vertical-align:top}"
       "tr:last-child th,tr:last-child td{border-bottom:0}th{color:var(--muted);font-weight:500}"
       ".warn{background:var(--warn-bg);border-left:4px solid var(--warn-line);padding:8px 12px;border-radius:4px}"
       ".warn ul{margin:.25rem 0 0;padding-left:1.2rem}.fail{color:var(--fail)}.pass{color:var(--pass)}"
       "img{display:block;max-width:100%;height:auto;background:#fff;border-radius:6px;padding:4px}")  # charts are light PNGs


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>")


def quality_html(path: Path, gates, mode: str, dataset_meta: dict) -> None:
    rows = "".join(f"<tr><td>{g.number}</td><td>{html.escape(g.name)}</td><td class='{g.status}'>{g.status}</td>"
                   f"<td>{'yes' if g.required else 'no'}</td><td>{html.escape(g.detail)}</td></tr>" for g in gates)
    path.write_text(_page("Data quality",
                          f"<h1>Data-quality report</h1><p>Mode: <b>{mode}</b>. Dataset "
                          f"{html.escape(str(dataset_meta.get('version')))}"
                          f" ({dataset_meta.get('first_session')} → {dataset_meta.get('last_session')}).</p>"
                          + _scroll(f"<table><tr><th>#</th><th>Gate</th><th>Status</th><th>Required</th>"
                                    f"<th>Detail</th></tr>{rows}</table>")),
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
    return _scroll(f"<table><tr>{head}</tr>{body}</table>")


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
    (out / "walk_forward.html").write_text(_page(
        f"{meta['experiment_id']} walk-forward",
        f"<h1>{html.escape(meta['experiment_id'])} — walk-forward</h1>"
        f"<p class='warn'><b>{DISCLAIMER}</b></p>"
        + (f"<div class='warn'><b>Warnings and limitations</b><ul>{warn}</ul></div>" if warn else "")
        + "<h2>Run</h2>" + _table(meta_rows)
        + "<h2>Consistency (complete windows only)</h2>" + _table(list(consistency.items()))
        + "<h2>Test windows</h2><p>Each window is an independent backtest starting flat with the initial capital; "
          "positions open at the window end are marked to market. Training windows fit nothing (fixed parameters).</p>"
        + _df_table(table)
        + "<p>Data quality: see <a href='data_quality_report.html'>data_quality_report.html</a>.</p>"),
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
    html_doc = _page(f"{meta['experiment_id']} summary", (
        f"<h1>{html.escape(meta['experiment_id'])} — experiment summary</h1>"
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
        + "<p>Data quality: see <a href='data_quality_report.html'>data_quality_report.html</a>.</p>"))
    (out / "experiment_summary.html").write_text(html_doc, encoding="utf-8")
