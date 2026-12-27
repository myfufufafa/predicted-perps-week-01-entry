# Steady Basis Perps

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/myfufufafa/predicted-perps-week-01-entry/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/myfufufafa/predicted-perps-week-01-entry/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

A tiny, steady crypto perpetuals paper book for the make.fun
[predicted-perps-week-01](https://make.fun/bounty/predicted-perps-week-01)
race on predicted.gg: seven days, ranked by annualized MPPM at
gamma 10, paid places only above the zero-excess-return cash floor.

## Strategy

Gamma 10 taxes variance hard and one liquidation floors the score at
-100, so this book is sized to make both irrelevant:

- Universe: BTC, ETH and SOL USD perpetuals
  (`<BASE>-PERP.HYPERLIQUID`, asset_class crypto) and nothing else.
  A spot fill would be out of class and fail a hard gate.
- Gross cap 6% of equity, 2% per asset, 1x leverage (venue cap 5x).
  A simultaneous 30% adverse move in all three names costs about
  1.8% of equity, so liquidation is impossible by sizing.
- Direction per asset from its 7-day trend on Hyperliquid public
  daily candles: long if up more than 1%, short if down more than
  1%, flat inside the noise band, with the strongest remaining move
  promoted so at least two assets trade and staged fills clear the
  10-fill gate. Unknown data is never traded.
- Entries stage in thirds across daily sessions 0, 1 and 2, each
  delta split into two execution slices; later sessions hold.
- No adding once equity is down more than 1% from the start; the
  final session flattens every position to cash.
- Every race order is a market order tagged `mf1.<commit8>.<n>` with
  a counter persisted outside the repo, reconciled against live
  positions and open orders before placing, so reruns never
  duplicate an order or reuse a tag.

## Honest risk

Paper trading only; no real funds are involved. The book can still
lose: a choppy week whipsaws the trend signal, funding accrues
hourly against crowded positions, and at 6% gross a flat-to-down
week finishes at or below par and takes no prize. What sizing does
guarantee is distance from the floor: no plausible week liquidates
a 1x book at 6% gross, so the -100 liquidation score is a rule this
entry is built never to meet, not a risk it manages around.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` (the
  bind-by-receipt for the fresh predicted.gg agent) to
  `/output/PREDICTED.json` byte for byte.
- `strategy.py` — pure direction and sizing rules, no network.
- `bot.py` — live paper runner for the entrant's own machine.
  Dry-run by default; `--live` places paper orders. The agent key
  is read from a local agent file or `CT_API_KEY`, never printed.
- `tests/` — offline unit tests: nonce, trend, caps, tags, counter,
  planner reconciliation, flatten, and the sandbox copy.
- `BRIEF.md`, `CANDIDATES.md` — board research and the strategy duel.

## Run

```sh
python3 -m unittest discover -s tests
python3 bot.py --commit8 <submitted-commit8> --session 0            # dry run
python3 bot.py --commit8 <submitted-commit8> --session 0 --live     # paper orders
python3 bot.py --commit8 <submitted-commit8> --session 1 --live     # next day
python3 bot.py --commit8 <submitted-commit8> --session 2 --live     # next day
python3 bot.py --commit8 <submitted-commit8> --flatten --live       # final session
```

The agent file defaults to the entrant's local hidden-files path;
override with `PREDICTED_AGENT_FILE` or set `CT_API_KEY` directly.
The order-tag counter defaults beside it; override with
`PREDICTED_STATE_FILE`.
