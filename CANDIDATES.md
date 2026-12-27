# Candidates and duel

Five candidate shapes were considered against the board's scoring:
annualized MPPM at gamma 10 over eight daily splits, paid only above
par, one liquidation flooring the score at -100.

## A. Leveraged momentum (3-5x, gross 150-250%)

Fast trend following at high gross. Expected drift is real in a
trending week, but daily sigma of several percent is savaged by the
gamma-10 variance penalty, and a single gap day can approach margin
stress. One liquidation ends the entry. Rejected: the score function
explicitly taxes exactly this shape.

## B. Market-neutral pairs (long BTC / short ETH, dollar neutral)

Low directional variance, but the pair spread over seven days is
mostly noise, funding on both legs is a steady drag, and halving the
legs to stay neutral also halves any drift. Expected MPPM hovers near
par with meaningful chance of finishing just under it. Rejected:
too little expected edge above the cash floor.

## C. Funding harvest (short the crowded perp, delta-hedged spot)

Not available as designed: a spot fill is out of class on this board
and fails a hard gate. A perp-only version is just a naked short with
extra steps. Rejected on rules, before economics.

## D. Flat until the final day, one concentrated trade

Minimizes variance for six splits, then bets the week on one day.
That concentrates all risk into the split where the (1+r)^-9 term
hurts most, and risks missing the 10-fill gate if anything refuses.
Rejected: variance timing is backwards for gamma 10.

## E. Tiny trend slices (winner)

Gross cap 6% of equity, 2% per asset across BTC/ETH/SOL perps, 1x
leverage, direction from each asset's 7-day trend, staged in thirds
across daily sessions, no adding into a >1% drawdown, full flatten in
the final session. Daily sigma stays in the low tens of basis points
even on a violent crypto day, liquidation is arithmetically out of
reach, and a persistent weekly trend still pays a positive drift
above par. Fills come from staged building plus the flatten, well
past the 10-fill gate without churn.

## Duel result

E beats B on expected drift above par at comparable variance, beats
A and D on variance and liquidation distance by an order of
magnitude, and is the only candidate besides B that cannot plausibly
touch the -100 floor. C is illegal on this board. Winner: E,
"Steady Basis Perps".
