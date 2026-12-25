"""Corporate actions: parse MCP actions, reconcile factors, apply reviewed overrides (spec §3.4, v1.1 §3.0.4).

Factor convention: `factor` multiplies pre-ex prices (a 1:2 split has factor 0.5). Raw prices are never
changed; adjustment happens downstream from the accepted action list.

Status values:
  accepted  - used for adjustment
  review    - needs a reviewed override before strict mode can pass (not applied)
  info      - no price effect (dividends are handled as cash, not price adjustment)
  skipped   - rejected by a reviewed override
"""

from __future__ import annotations

import re
from datetime import date

import pandas as pd

DIVIDEND_RE = re.compile(r"(?:Rs\.?|Re\.?|INR)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/-)?\s*(?:Per|/)\s*Sh", re.I)
NON_EQUITY_BONUS_RE = re.compile(r"ncrps|preference|debenture|\bncd\b", re.I)
FACTOR_TOLERANCE = 0.25

ACTION_COLUMNS = ["symbol", "ex_date", "effective_date", "kind", "factor", "dividend", "status", "reason",
                  "purpose", "source"]


def parse_dividend(purpose: str) -> float | None:
    amounts = [float(m) for m in DIVIDEND_RE.findall(purpose or "")]
    return sum(amounts) if amounts else None


def parse_mcp_actions(payloads: list[dict]) -> tuple[pd.DataFrame, list[dict]]:
    """Turn get_corporate_actions payloads into an action table plus per-symbol flags."""
    rows, flags = [], []
    for p in payloads:
        sym = p.get("symbol")
        if p.get("error"):
            flags.append({"symbol": sym, "flag": "actions_unknown", "detail": str(p["error"])})
            continue
        if p.get("warning"):
            flags.append({"symbol": sym, "flag": "actions_incomplete", "detail": str(p["warning"])})
        for a in p.get("actions", []):
            purpose = a.get("purpose", "")
            ex = date.fromisoformat(a["exDate"])
            typ = (a.get("actionType") or "").upper()
            row = {"symbol": sym, "ex_date": ex, "effective_date": ex, "kind": "other", "factor": 1.0,
                   "dividend": None, "status": "info", "reason": "", "purpose": purpose, "source": "nse_mcp"}
            if typ in ("SPLIT", "BONUS"):
                row.update(kind="split_bonus", factor=float(a.get("adjustmentFactor") or 1.0), status="accepted")
                if NON_EQUITY_BONUS_RE.search(purpose):
                    row.update(status="review", reason="non_equity_bonus")
                elif not 0 < row["factor"] < 1:
                    row.update(status="review", reason="factor_out_of_range")
            elif typ == "DIVIDEND":
                amount = parse_dividend(purpose)
                row.update(kind="dividend", dividend=amount)
                if amount is None:
                    row.update(status="review", reason="dividend_unparsed")
            elif "demerg" in purpose.lower():
                row.update(kind="demerger", status="review", reason="demerger_needs_override")
            rows.append(row)
    return pd.DataFrame(rows, columns=ACTION_COLUMNS), flags


def reconcile_factors(actions: pd.DataFrame, bars: pd.DataFrame) -> pd.DataFrame:
    """Send accepted split/bonus factors to review when the raw ex-date gap disagrees by > 25%.

    `bars`: raw equity bars with symbol, trade_date, open, close. Same-day actions are combined.
    """
    out = actions.copy()
    sb = out[(out.kind == "split_bonus") & (out.status == "accepted")]
    by_sym = {s: g.set_index("trade_date").sort_index() for s, g in bars.groupby("symbol")}
    for (sym, ex), grp in sb.groupby(["symbol", "ex_date"]):
        factor = float(grp.factor.prod())
        g = by_sym.get(sym)
        reason = None
        if g is None:
            reason = "no_price_data"
        else:
            before = g[g.index < ex]
            on = g[g.index >= ex]
            if before.empty or on.empty or on.index[0] != ex:
                reason = "no_price_on_ex_date"
            else:
                implied = on.iloc[0].open / before.iloc[-1].close
                if abs(implied / factor - 1) > FACTOR_TOLERANCE:
                    reason = f"factor_mismatch(implied={implied:.3f}, mcp={factor:.3f})"
        if reason:
            out.loc[grp.index, ["status", "reason"]] = ["review", reason]
    return out


def apply_overrides(actions: pd.DataFrame, overrides: list[dict]) -> pd.DataFrame:
    """Apply reviewed overrides. Each override replaces the matching review/accepted actions of its kind."""
    out = actions.copy()
    added = []
    for o in overrides:
        for k in ("symbol", "ex_date", "kind", "source"):
            if not o.get(k):
                raise ValueError(f"override missing '{k}': {o}")
        ex = o["ex_date"] if isinstance(o["ex_date"], date) else date.fromisoformat(str(o["ex_date"]))
        match = (out.symbol == o["symbol"]) & (out.ex_date == ex) & (out.kind != "dividend")
        if o["kind"] == "skip":
            if not match.any():
                raise ValueError(f"skip override matches no action: {o}")
            out.loc[match, ["status", "reason"]] = ["skipped", f"override: {o['source']}"]
            continue
        if o["kind"] not in ("split_bonus", "demerger"):
            raise ValueError(f"unknown override kind {o['kind']}")
        factor = float(o["factor"])
        if not 0 < factor < 1:
            raise ValueError(f"override factor must be in (0, 1): {o}")
        out.loc[match, ["status", "reason"]] = ["skipped", "replaced by override"]
        eff = o.get("effective_date") or ex
        eff = eff if isinstance(eff, date) else date.fromisoformat(str(eff))
        added.append({"symbol": o["symbol"], "ex_date": ex, "effective_date": eff, "kind": o["kind"],
                      "factor": factor, "dividend": None, "status": "accepted", "reason": "override",
                      "purpose": o.get("note", ""), "source": o["source"]})
    if added:
        out = pd.concat([out, pd.DataFrame(added, columns=ACTION_COLUMNS)], ignore_index=True)
    return out


def cumulative_factor(dates: pd.DatetimeIndex, events: list[tuple[date, float]]) -> pd.Series:
    """K_t = product of factors of events whose effective date is after t. Adjusted price = raw * K_t."""
    k = pd.Series(1.0, index=dates)
    for eff, factor in events:
        k[dates < pd.Timestamp(eff)] *= factor
    return k
