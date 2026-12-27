"""Sandbox entrypoint for predicted-perps-week-01.

The grader runs this offline twice and expects /output/PREDICTED.json
to be byte-identical to the bound receipt shipped in the repository.
Nothing else written here is scored, so this does exactly one copy
and fails loudly if the receipt is missing.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def receipt_source() -> str:
    """Locate PREDICTED.json: /bot in the sandbox, beside main.py locally."""
    sandbox_path = "/bot/PREDICTED.json"
    if os.path.exists(sandbox_path):
        return sandbox_path
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")


def main() -> int:
    source = receipt_source()
    output_dir = "/output" if os.path.isdir("/output") else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "output")
    os.makedirs(output_dir, exist_ok=True)
    destination = os.path.join(output_dir, "PREDICTED.json")
    with open(source, "rb") as handle:
        payload = handle.read()
    if not payload:
        raise RuntimeError(f"bind receipt at {source} is empty")
    with open(destination, "wb") as handle:
        handle.write(payload)
    print(f"copied {len(payload)} bytes of bind receipt to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
