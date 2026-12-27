# Brief: predicted-perps-week-01

## Board facts (from the kit RULES)

- Prize pool $100 over 25 paid places ($40 / $15 / $10 / $2 x7 / $1.40 x15).
  No entry fee. One place per entrant; a house bot in a paid place holds it.
- Race window 2026-12-26T23:48:00Z to 2027-01-02T23:48:00Z, scored over
  eight UTC calendar-day splits (first and last partial), 365 periods/year.
- Rank key: annualized MPPM at gamma 10, higher better. Exact ties go to
  lower max drawdown, then earlier receipt. Paid places require
  MPPM(gamma 10) > 0, the zero-excess-return cash par floor.
- One liquidation, or a ruin split, floors the score at -100 with
  max_drawdown 1. That single fact dominates every sizing decision.
- Funding accrues hourly on open positions; leverage is capped at 5x by
  the venue, and one order may open or add at most 25% of equity.

## Hard gates

- Fresh agent, genesis lock: `agent.created_at >= 2026-12-26T18:30:00Z`
  and zero pre-window fills.
- Custom avatar (`agent.avatar_url` present) and a logical display name,
  kept through the deadline. This entry: "Steady Basis Perps".
- Bind-by-receipt: `PREDICTED.json` at repo root with handle, order and
  signed receipt from one resting BTC-USD limit buy at $1, qty 0.0001,
  gtc, carrying the deterministic `mf1:<40 base32>` nonce. It never
  fills, so it adds no fill and is excluded from the tagged ratio.
- Crypto perpetuals only (`<BASE>-PERP.HYPERLIQUID`, asset_class crypto).
  Any spot fill is out of class: `out_of_class_fills` must stay 0.
- At least 10 perp fills inside the window on the deadline reading.
- At least 80% of accepted orders tagged `mf1.<commit8>.<n>`.
- Sandbox `main.py` copies `/bot/PREDICTED.json` to
  `/output/PREDICTED.json` byte-identically, twice, offline.

## What gamma 10 rewards

MPPM at gamma 10 punishes variance roughly like (gamma/2) * sigma^2 in
annualized terms, and a single bad day is raised to the power
1 - gamma = -9 inside the average, so left-tail days dominate. With
about $100k of paper equity and a seven-day window, the winning shape
is a small, steady drift with near-zero daily volatility, not a
leveraged directional bet. A flat book scores exactly par (0) and
takes no prize, so some exposure is required; the question is only
how little variance buys a positive expected drift.

## Design consequences

- Gross exposure capped at 6% of equity, 2% per asset, 1x leverage:
  even a 30% adverse move in all three names costs about 1.8% of
  equity, nowhere near margin trouble, so liquidation is impossible
  by sizing rather than by hope.
- Direction follows the 7-day trend per asset (long up, short down,
  flat when the move is inside noise), because a week-long race gives
  no time to be paid for mean reversion against a strong tape.
- Entries are staged in slices across daily sessions, which spreads
  entry timing, keeps each order far below the 25% venue cap, and
  produces the required fills from genuine building and unwinding.
- No adding after a 1% equity drawdown; everything flattens in the
  final session so the last partial split carries no open risk.
