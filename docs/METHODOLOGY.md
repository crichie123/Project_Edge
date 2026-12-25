# Methodology: EDGE-001

**Hypothesis (EDGE-001A).** A fresh 20-session closing breakout above a rising 200-session EMA, with ATR stops
and a 63-session maximum hold, earns positive net expectancy on the point-in-time Nifty LargeMidcap 250 after
costs.

**EDGE-001B** is identical, except that it also requires the Nifty LargeMidcap 250 price index to be above its
rising 200-session EMA.

## Universe
An instrument is eligible on day *t* only if it is an index member on *t*, according to point-in-time
membership. Membership that is unknown is not treated as membership.

## Indicators (computed on back-adjusted series)
- **EMA(200)** is seeded with the SMA of the first 200 closes. "Rising" means EMA(t) > EMA(t − 20).
- **ATR(14)** uses Wilder smoothing, seeded with the mean of the first 14 true ranges.
- A missing session for an instrument ends its segment, and warm-up starts again. Indicators are never bridged
  across a gap.
- Adjustment factors apply only from the ex-date onward, so there is no look-ahead.

## Signal at the close of t
All of the following must hold:
1. close > EMA200, and EMA200 is rising over 20 sessions.
2. close > the highest close of the previous 20 sessions (today excluded).
3. The breakout is fresh: the condition was not already true at t − 1.
4. The median traded value over 20 sessions is at least ₹10 crore.
5. For B only, the regime filter passes.

## Ranking
Rank by breakout strength (close − prior high) / ATR, then by median traded value, then by symbol. Orders are
created for the free slots (at most 15 positions), within the risk caps.

## Entry and exits
These are summarised here; the full rules are in EXECUTION_MODEL.md.
- **Entry**: at the next session's open. Skip the trade if open > close(t) + 1·ATR (gap up), or if open ≤ close(t) − 2·ATR.
- **Initial stop**: open − 2·ATR.
- **Trailing stop**: highest close since entry − 3·ATR. It only ratchets up.
- **Time exit**: after 63 sessions; the entry day counts as session 1.

## Periods (D-2)
| Partition | Window |
|---|---|
| development | 2022-11-01 → 2024-06-30 |
| validation | 2024-07-01 → 2025-06-30 |
| out_of_sample | 2025-07-01 → latest; used **once** |

Walk-forward: 24 months of training, 6 months of testing, stepping 6 months. Per-partition and walk-forward
reporting is not built yet (IMPLEMENTATION_PLAN step 10b).

## Metrics
- CAGR, annual volatility, Sharpe and Sortino (risk-free rate 6.5%), and Calmar.
- Maximum drawdown and its duration.
- Exposure, cash share and turnover.
- Gross return before costs vs net return; total costs and slippage.
- Trade statistics.
- Excess return, tracking error and information ratio against the TRI. A metric that cannot be computed reads
  "Not available" together with the reason.
