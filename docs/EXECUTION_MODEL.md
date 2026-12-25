# Execution model

The simulation is daily and event-driven. Signals are computed at the close of *t*; orders act at the open of
*t + 1*. Fills are at raw prices.

## Order of events in each session
1. Apply the day's corporate actions to held positions: split or bonus, demerger, dividend.
2. Exits on the open: if open ≤ stop, exit at the open (`stop_gap`).
3. Entries at the open for pending orders, using the gap rules below.
4. Intraday exits: if low ≤ stop, exit at the stop (`stop_intraday`). If this happens on the entry bar, the exit
   is `stop_same_bar` and an exception is logged.
5. At the close: time exits (session 63), trailing-stop update, mark to market, new signals and orders.

## Entry rules
- Reject when open > signal close + 1·ATR (`rejected_gap_up`).
- Reject when open ≤ signal close − 2·ATR, i.e. the open is already at or below where the stop would sit
  (`rejected_stop_infeasible`).
- Locked bar (high == low): no fill. With `order_expiry_sessions: 1` the order expires (`expired_locked_bar`);
  with longer expiry it is deferred.

## Stop fills
- Gap through the stop: fill at the open, which is worse than the stop.
- Touch during the session: fill at the stop.
- Exits on a locked bar are deferred.

## Sizing
Quantity = min(Q_risk, Q_alloc, Q_cash, Q_liq), floored to whole shares:

| Term | Formula |
|---|---|
| Q_risk | 0.5% × NAV / (entry − stop) |
| Q_alloc | (NAV / 15) / entry |
| Q_cash | cash / (entry + buy cost per share) |
| Q_liq | 1% × median traded value / entry |

NAV is the previous session's close. The binding constraint is recorded.

**Portfolio caps:**
- Total committed initial risk ≤ 4% of NAV.
- Stock weight ≤ 20%.
- Sector weight ≤ 25%, applied only when sectors are known (D-3).

## Corporate actions while held
See DECISIONS.md, engine decisions 2–4.
