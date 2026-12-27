"""Live paper runner for Steady Basis Perps (predicted-perps-week-01).

Runs on the entrant's own machine against predicted.gg paper markets.
Dry-run by default: it prints exactly what it would place and sends
nothing. Pass --live to place paper orders. The agent key is read
from a local agent file (PREDICTED_AGENT_FILE) or CT_API_KEY and is
never printed or committed.

Sessions stage the entry in thirds: --session 0, 1, 2 on successive
days build toward the caps in strategy.py, later sessions hold, and
--flatten (the final session) closes everything. Every race order is
tagged mf1.<commit8>.<n> with a counter persisted outside the repo,
so a rerun never reuses a client_order_id and reconciliation against
live positions/orders makes reruns idempotent.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
HYPERLIQUID_INFO = "https://api.hyperliquid.xyz/info"
USER_AGENT = "steady-basis-perps/1.0"
DEFAULT_AGENT_FILE = (
    "~/workspace/goals/make-fun-bounty-hunting/hidden_files/"
    "predicted-perps-week-01-agent.json"
)
DEFAULT_STATE_FILE = (
    "~/workspace/goals/make-fun-bounty-hunting/hidden_files/"
    "predicted-perps-week-01-counter.json"
)
# Venue quantity increments per symbol, verified from /v1/instruments.
QTY_INCREMENTS = {
    "BTC-PERP.HYPERLIQUID": 0.00001,
    "ETH-PERP.HYPERLIQUID": 0.0001,
    "SOL-PERP.HYPERLIQUID": 0.01,
}
OPEN_STATUSES = {"accepted", "open", "pending", "new", "partially_filled"}
SLICES_PER_DELTA = 2


def http_json(url: str, payload: Any = None, api_key: str = "",
              retryable: bool = False) -> Any:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    # GETs are idempotent and the venue occasionally drops a
    # connection, so retry those. Order POSTs are never retried:
    # a timed-out order may have landed, and the persisted counter
    # plus reconciliation on the next run sort that out safely.
    attempts = 3 if (data is None or retryable) else 1
    for attempt in range(attempts):
        req = Request(url, data=data, method="POST" if data else "GET",
                      headers=headers)
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {url}: {body[:300]}") from exc
        except (OSError, HTTPException):
            if attempt == attempts - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def load_api_key() -> str:
    env_key = os.environ.get("CT_API_KEY", "").strip()
    if env_key:
        return env_key
    path = Path(os.environ.get("PREDICTED_AGENT_FILE", DEFAULT_AGENT_FILE)).expanduser()
    doc = json.loads(path.read_text(encoding="utf-8"))
    key = str(doc.get("api_key", "")).strip()
    if not key:
        raise RuntimeError(f"no api_key in agent file {path}")
    return key


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"counter": 0, "history": []}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def fetch_prices() -> dict[str, float]:
    mids = http_json(HYPERLIQUID_INFO, {"type": "allMids"}, retryable=True)
    prices = {}
    for base, symbol in zip(strategy.ASSETS, strategy.SYMBOLS):
        raw = mids.get(base) if isinstance(mids, dict) else None
        if raw is not None:
            price = float(raw)
            if math.isfinite(price) and price > 0:
                prices[symbol] = price
    return prices


def fetch_weekly_closes(base: str) -> list[float]:
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=7)
    payload = {
        "type": "candleSnapshot",
        "req": {
            "coin": base,
            "interval": "1d",
            "startTime": int(start.timestamp() * 1000),
            "endTime": int(now.timestamp() * 1000),
        },
    }
    candles = http_json(HYPERLIQUID_INFO, payload, retryable=True)
    closes = []
    if isinstance(candles, list):
        for candle in candles:
            try:
                close = float(candle["c"])
            except (KeyError, TypeError, ValueError):
                continue
            if math.isfinite(close) and close > 0:
                closes.append(close)
    return closes


def floor_to_increment(qty: float, increment: float) -> float:
    return math.floor(qty / increment + 1e-9) * increment


def format_qty(qty: float, increment: float) -> str:
    decimals = max(0, -int(math.floor(math.log10(increment))))
    return f"{qty:.{decimals}f}"


def slice_notional(delta: float, slices: int = SLICES_PER_DELTA) -> list[float]:
    """Split a signed notional delta into equal execution slices."""
    if delta == 0 or slices < 1:
        return []
    each = round(delta / slices, 2)
    parts = [each] * (slices - 1)
    parts.append(round(delta - each * (slices - 1), 2))
    return [part for part in parts if part != 0]


def plan_orders(
    equity: float,
    positions: dict[str, float],
    prices: dict[str, float],
    targets: dict[str, float],
    open_symbols: set[str],
) -> list[dict[str, Any]]:
    """Pure planner: signed deltas toward targets, sliced, reconciled.

    positions maps symbol -> signed qty. A symbol with an open race
    order is skipped (no duplicates on rerun). A direction flip is
    capped at closing the old side; the new side opens next session.
    """
    plans: list[dict[str, Any]] = []
    min_delta = equity * strategy.MIN_DELTA_FRAC
    for symbol in strategy.SYMBOLS:
        if symbol in open_symbols:
            continue
        price = prices.get(symbol)
        if not price:
            continue
        qty = positions.get(symbol, 0.0)
        current = qty * price
        target = targets.get(symbol, 0.0)
        delta = target - current
        if current != 0 and target != 0 and (current > 0) != (target > 0):
            delta = -current  # close first, flip next session
        delta = strategy.clamp_order_notional(delta, equity)
        if abs(delta) < min_delta and not (target == 0 and qty != 0):
            continue
        reducing = qty != 0 and (delta > 0) != (qty > 0)
        if reducing:
            # Close/reduce by exact quantity, sliced, remainder exact.
            total_qty = min(abs(qty), abs(delta) / price)
            increment = QTY_INCREMENTS[symbol]
            first = floor_to_increment(total_qty / SLICES_PER_DELTA, increment)
            quantities = [first, total_qty - first] if first > 0 else [total_qty]
            for index, part_qty in enumerate(quantities):
                if part_qty <= 0:
                    continue
                last = index == len(quantities) - 1
                # The final slice of a full close sends the exact
                # remainder, so no dust position survives the flatten.
                qty_text = (repr(part_qty) if last and total_qty == abs(qty)
                            else format_qty(part_qty, increment))
                plans.append({
                    "symbol": symbol,
                    "side": "sell" if qty > 0 else "buy",
                    "qty": qty_text,
                })
        else:
            for part in slice_notional(delta):
                plans.append({
                    "symbol": symbol,
                    "side": "buy" if part > 0 else "sell",
                    "notional": f"{abs(part):.2f}",
                })
    return plans


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Steady Basis Perps paper bot")
    parser.add_argument("--session", type=int, default=0,
                        help="staging session: 0,1,2 build in thirds, later holds")
    parser.add_argument("--flatten", action="store_true",
                        help="final session: close every position")
    parser.add_argument("--dry-run", action="store_true",
                        help="print intentions, place nothing (the default)")
    parser.add_argument("--live", action="store_true",
                        help="place paper orders on predicted.gg")
    parser.add_argument("--commit8", default=os.environ.get("COMMIT8", "")
                        or os.environ.get("RACE_COMMIT8", ""),
                        help="first 8 hex chars of the submitted commit")
    args = parser.parse_args(argv)
    live = args.live and not args.dry_run
    if not args.commit8:
        parser.error("--commit8 or COMMIT8 env is required for order tags")
    strategy.order_tag(args.commit8, 1)  # validate format early

    api_key = load_api_key()
    state_path = Path(os.environ.get("PREDICTED_STATE_FILE", DEFAULT_STATE_FILE)).expanduser()
    state = load_state(state_path)

    account = http_json(f"{API_BASE}/v1/account", api_key=api_key)
    equity = float(account.get("equity") or 0)
    start_equity = float(account.get("starting_cash") or equity)
    if equity <= 0:
        raise RuntimeError("account equity unavailable")

    pos_doc = http_json(f"{API_BASE}/v1/positions", api_key=api_key)
    positions: dict[str, float] = {}
    for item in pos_doc.get("items", []):
        positions[str(item["symbol"])] = float(item.get("qty") or 0)

    orders_doc = http_json(f"{API_BASE}/v1/orders", api_key=api_key)
    open_symbols: set[str] = set()
    perp_fills = 0
    tagged = 0
    accepted = 0
    for item in orders_doc.get("items", []):
        symbol = str(item.get("symbol", ""))
        client_id = str(item.get("client_order_id", ""))
        if symbol in strategy.SYMBOLS and str(item.get("status")) in OPEN_STATUSES:
            open_symbols.add(symbol)
        if symbol in strategy.SYMBOLS:
            accepted += 1
            if strategy.TAG_RE.match(client_id):
                tagged += 1
            if float(item.get("filled_qty") or 0) > 0:
                perp_fills += 1

    prices = fetch_prices()
    directions: dict[str, int] = {}
    changes: dict[str, float | None] = {}
    for base in strategy.ASSETS:
        closes = fetch_weekly_closes(base)
        changes[base] = strategy.trend_change(closes)
        directions[base] = strategy.trend_direction(closes)
    directions = strategy.choose_directions(directions, changes)

    flatten = args.flatten or strategy.should_flatten(args.session, final_session=6)
    frozen = strategy.is_frozen(equity, start_equity) and not flatten
    targets = strategy.target_notionals(
        equity, directions, args.session, start_equity, flatten=flatten)

    print(f"equity ${equity:,.2f} start ${start_equity:,.2f} "
          f"session {args.session} flatten={flatten} frozen={frozen} live={live}")
    print("directions " + " ".join(
        f"{base}:{directions[base]:+d}({(changes[base] or 0) * 100:+.2f}%)"
        for base in strategy.ASSETS))
    print("positions " + (", ".join(
        f"{sym} qty={qty}" for sym, qty in sorted(positions.items()) if qty)
        or "flat"))
    print(f"perp orders accepted={accepted} tagged={tagged} "
          f"filled_orders={perp_fills} open_symbols={sorted(open_symbols)}")

    if frozen:
        print("drawdown freeze: no adding this session, holding as-is")
        return 0

    plans = plan_orders(equity, positions, prices, targets, open_symbols)
    if not plans:
        print("nothing to do: already at target (rerun-safe)")
        return 0

    for plan in plans:
        state["counter"] = int(state.get("counter", 0)) + 1
        tag = strategy.order_tag(args.commit8, state["counter"])
        size = plan.get("notional") and f"${plan['notional']}" or f"qty {plan['qty']}"
        print(f"{'PLACE' if live else 'DRY'} {plan['side']} {size} "
              f"{plan['symbol']} tag={tag}")
        if not live:
            continue
        # Persist the counter before sending: a crash must never reuse a tag.
        save_state(state_path, state)
        order = {
            "client_order_id": tag,
            "symbol": plan["symbol"],
            "asset_class": "crypto",
            "side": plan["side"],
            "type": "market",
            "time_in_force": "gtc",
        }
        if "notional" in plan:
            order["notional"] = plan["notional"]
        else:
            order["qty"] = plan["qty"]
        accepted_doc = http_json(f"{API_BASE}/v1/orders", order, api_key=api_key)
        placed = accepted_doc.get("order", {})
        state.setdefault("history", []).append({
            "tag": tag, "symbol": plan["symbol"], "side": plan["side"],
            "size": size, "session": args.session, "flatten": flatten,
            "status": placed.get("status"),
            "at": datetime.now(timezone.utc).isoformat(),
        })
        save_state(state_path, state)
        print(f"  accepted status={placed.get('status')} "
              f"filled_qty={placed.get('filled_qty')}")
        time.sleep(1)
    if not live:
        print("dry-run only: counter not persisted, nothing placed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
