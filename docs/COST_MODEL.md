# Cost model

The cost model is defined in `config/costs.yaml` and has two layers.

**1. Statutory rates.** Each rate has a date window and a cited source:
- STT on delivery, 0.1% on both sides;
- stamp duty, 0.015% on buys;
- NSE transaction charge (two windows);
- SEBI fee of ₹10 per crore;
- GST of 18% on brokerage, exchange charges, the SEBI fee and DP charges.

**2. Broker profile:**
- `statutory_baseline` has no broker charges.
- `retail_delivery_generic` assumes zero brokerage plus a ₹13.5 DP charge per scrip per sell day. This is an
  assumption, not a specific broker's rates.

**Slippage** is a separate charge: 10 bps per side by default. Stress runs change it with `--slippage-bps`, and
scale all costs with `--cost-multiplier`.

The rate in force on the trade date is the one used. A date with no rate window raises `CostError`; it never
falls back to a default.

> **Every rate is `verified: false`.** Reports label the cost model "approximate" until each rate has been
> checked against its circular and marked `verified: true`, with the date of the check.
