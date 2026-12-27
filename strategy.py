"""Pure sizing and direction rules for Steady Basis Perps.

No network, no secrets, no I/O: every function here is deterministic
and unit-tested offline. The live runner in bot.py feeds these rules
with account equity, current positions and Hyperliquid candles.
"""

from __future__ import annotations

import base64
import hashlib
import re

# Universe: USD perpetuals only. A spot symbol would be out of class.
ASSETS = ("BTC", "ETH", "SOL")
SYMBOLS = tuple(f"{base}-PERP.HYPERLIQUID" for base in ASSETS)

# Sizing caps, as fractions of account equity. Gross 6% at 1x means a
# simultaneous 30% adverse move in every name costs ~1.8% of equity,
# so margin liquidation is out of reach by construction.
GROSS_CAP_FRAC = 0.06
PER_ASSET_CAP_FRAC = 0.02
LEVERAGE = 1.0
VENUE_LEVERAGE_CAP = 5.0
VENUE_ORDER_CAP_FRAC = 0.25

# A 7-day move inside this band is noise: stay flat on that asset.
TREND_FLAT_BAND = 0.01
# Stop adding exposure once equity is down this much from the start.
DRAWDOWN_FREEZE_FRAC = 0.01
# Entries stage in thirds across sessions 0, 1, 2; session 3+ holds.
STAGE_FRACTIONS = (1.0 / 3.0, 2.0 / 3.0, 1.0)
# Ignore dust deltas below this fraction of equity.
MIN_DELTA_FRAC = 0.0005

TAG_RE = re.compile(r"^mf1\.[0-9a-f]{8}\.[0-9]+$")
NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    """Deterministic bind nonce: mf1: plus 40 base32 chars of sha256."""
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def trend_change(closes: list[float]) -> float | None:
    """First-to-last fractional move, or None when data is unknown."""
    usable = [c for c in closes if isinstance(c, (int, float)) and c > 0]
    if len(usable) < 2:
        return None
    return usable[-1] / usable[0] - 1.0


def trend_direction(closes: list[float]) -> int:
    """+1 long, -1 short, 0 flat, from first-to-last move of the window.

    Needs at least two positive closes; anything else is unknown and
    therefore flat. Moves inside TREND_FLAT_BAND are treated as noise.
    """
    change = trend_change(closes)
    if change is None:
        return 0
    if change > TREND_FLAT_BAND:
        return 1
    if change < -TREND_FLAT_BAND:
        return -1
    return 0


def choose_directions(
    directions: dict[str, int], changes: dict[str, float | None]
) -> dict[str, int]:
    """Guarantee at least two traded assets when data allows it.

    Staged slices plus the flatten must clear the 10-fill gate. With
    two directional assets that is comfortably true; with fewer, the
    strongest remaining move (even inside the flat band, but with a
    known sign) is promoted so the book still builds and unwinds in
    slices. Unknown data is never promoted: no candles, no trade.
    """
    chosen = {base: directions.get(base, 0) for base in ASSETS}
    active = sum(1 for value in chosen.values() if value != 0)
    if active >= 2:
        return chosen
    candidates = [
        (abs(changes[base]), base)
        for base in ASSETS
        if chosen[base] == 0 and changes.get(base)
    ]
    for _, base in sorted(candidates, reverse=True):
        if active >= 2:
            break
        chosen[base] = 1 if changes[base] > 0 else -1
        active += 1
    return chosen


def is_frozen(equity: float, start_equity: float) -> bool:
    """True once equity is down more than the freeze line: no adding."""
    return start_equity > 0 and equity < start_equity * (1.0 - DRAWDOWN_FREEZE_FRAC)


def stage_fraction(session: int) -> float:
    """Share of the full target that session N may hold."""
    if session < 0:
        return 0.0
    if session >= len(STAGE_FRACTIONS):
        return 1.0
    return STAGE_FRACTIONS[session]


def target_notionals(
    equity: float,
    directions: dict[str, int],
    session: int,
    start_equity: float,
    flatten: bool = False,
) -> dict[str, float]:
    """Signed target notional per symbol for this session.

    Flatten overrides everything with zeros. Past the drawdown
    freeze line targets are also zero, but bot.py checks is_frozen
    first and simply holds in that state: freezing means no adding,
    never a forced exit. Only an explicit flatten closes positions.
    """
    targets = {symbol: 0.0 for symbol in SYMBOLS}
    if flatten or equity <= 0:
        return targets
    if is_frozen(equity, start_equity):
        return targets
    per_asset = equity * PER_ASSET_CAP_FRAC * stage_fraction(session)
    gross = 0.0
    for base, symbol in zip(ASSETS, SYMBOLS):
        direction = directions.get(base, 0)
        if direction not in (1, -1):
            continue
        notional = direction * per_asset
        # Respect the gross cap even if the universe ever grows.
        if gross + abs(notional) > equity * GROSS_CAP_FRAC:
            room = equity * GROSS_CAP_FRAC - gross
            if room <= 0:
                break
            notional = direction * room
        targets[symbol] = notional
        gross += abs(notional)
    return targets


def clamp_order_notional(delta: float, equity: float) -> float:
    """Clamp one order's notional to the venue's 25%-of-equity cap."""
    if equity <= 0:
        return 0.0
    cap = equity * VENUE_ORDER_CAP_FRAC
    return max(-cap, min(cap, delta))


def order_tag(commit8: str, counter: int) -> str:
    """Repo-to-tape tag mf1.<commit8>.<n>; validates both parts."""
    commit8 = commit8.lower()
    if not re.fullmatch(r"[0-9a-f]{8}", commit8):
        raise ValueError("commit8 must be 8 hex characters")
    if counter < 1:
        raise ValueError("counter starts at 1")
    return f"mf1.{commit8}.{counter}"


def should_flatten(session: int, final_session: int) -> bool:
    """The final session (or anything past it) flattens to cash."""
    return session >= final_session
