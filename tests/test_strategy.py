import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bot
import strategy


class NonceTests(unittest.TestCase):
    def test_nonce_shape_and_determinism(self):
        nonce = strategy.bind_nonce("predicted-perps-week-01", "acct-1", "agt_x")
        self.assertRegex(nonce, strategy.NONCE_RE)
        self.assertEqual(len(nonce), 44)
        self.assertEqual(
            nonce,
            strategy.bind_nonce("predicted-perps-week-01", "acct-1", "agt_x"))

    def test_nonce_depends_on_agent(self):
        self.assertNotEqual(
            strategy.bind_nonce("s", "a", "agt_1"),
            strategy.bind_nonce("s", "a", "agt_2"))


class TrendTests(unittest.TestCase):
    def test_long_short_flat(self):
        self.assertEqual(strategy.trend_direction([100, 101, 103]), 1)
        self.assertEqual(strategy.trend_direction([100, 99, 96]), -1)
        self.assertEqual(strategy.trend_direction([100, 100.4, 100.2]), 0)

    def test_unknown_is_flat(self):
        self.assertEqual(strategy.trend_direction([]), 0)
        self.assertEqual(strategy.trend_direction([100]), 0)
        self.assertIsNone(strategy.trend_change([0, -1]))

    def test_choose_directions_promotes_to_two_assets(self):
        chosen = strategy.choose_directions(
            {"BTC": 1, "ETH": 0, "SOL": 0},
            {"BTC": 0.05, "ETH": -0.004, "SOL": 0.002})
        self.assertEqual(chosen["BTC"], 1)
        self.assertEqual(chosen["ETH"], -1)  # strongest remaining move
        self.assertEqual(chosen["SOL"], 0)

    def test_choose_directions_never_promotes_unknown(self):
        chosen = strategy.choose_directions(
            {"BTC": 0, "ETH": 0, "SOL": 0},
            {"BTC": None, "ETH": None, "SOL": None})
        self.assertEqual(set(chosen.values()), {0})


class SizingTests(unittest.TestCase):
    def test_caps_and_staging(self):
        targets = strategy.target_notionals(
            100_000, {"BTC": 1, "ETH": -1, "SOL": 1}, session=2,
            start_equity=100_000)
        self.assertEqual(targets["BTC-PERP.HYPERLIQUID"], 2_000)
        self.assertEqual(targets["ETH-PERP.HYPERLIQUID"], -2_000)
        gross = sum(abs(v) for v in targets.values())
        self.assertLessEqual(gross, 100_000 * strategy.GROSS_CAP_FRAC)
        self.assertLessEqual(strategy.LEVERAGE, strategy.VENUE_LEVERAGE_CAP)

    def test_first_session_is_a_third(self):
        targets = strategy.target_notionals(
            90_000, {"BTC": 1}, session=0, start_equity=90_000)
        self.assertAlmostEqual(targets["BTC-PERP.HYPERLIQUID"], 600)

    def test_drawdown_freeze_and_flatten(self):
        self.assertTrue(strategy.is_frozen(98_900, 100_000))
        self.assertFalse(strategy.is_frozen(99_500, 100_000))
        frozen = strategy.target_notionals(
            98_900, {"BTC": 1}, session=2, start_equity=100_000)
        self.assertEqual(set(frozen.values()), {0.0})
        flat = strategy.target_notionals(
            100_000, {"BTC": 1}, session=2, start_equity=100_000,
            flatten=True)
        self.assertEqual(set(flat.values()), {0.0})

    def test_order_cap_clamp(self):
        self.assertEqual(strategy.clamp_order_notional(90_000, 100_000), 25_000)
        self.assertEqual(strategy.clamp_order_notional(-90_000, 100_000), -25_000)
        self.assertEqual(strategy.clamp_order_notional(500, 0), 0.0)

    def test_flatten_decision(self):
        self.assertFalse(strategy.should_flatten(5, final_session=6))
        self.assertTrue(strategy.should_flatten(6, final_session=6))
        self.assertTrue(strategy.should_flatten(9, final_session=6))


class TagTests(unittest.TestCase):
    def test_tag_format(self):
        self.assertEqual(strategy.order_tag("ABCDEF12", 7), "mf1.abcdef12.7")
        self.assertRegex(strategy.order_tag("0123abcd", 1), strategy.TAG_RE)

    def test_tag_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            strategy.order_tag("xyz", 1)
        with self.assertRaises(ValueError):
            strategy.order_tag("0123abcd", 0)

    def test_counter_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "counter.json")
            from pathlib import Path
            bot.save_state(Path(path), {"counter": 41, "history": []})
            self.assertEqual(bot.load_state(Path(path))["counter"], 41)
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")


class PlannerTests(unittest.TestCase):
    def test_sliced_entry_and_rerun_idempotence(self):
        prices = {s: 100.0 for s in strategy.SYMBOLS}
        targets = {s: 0.0 for s in strategy.SYMBOLS}
        targets["BTC-PERP.HYPERLIQUID"] = 2_000
        plans = bot.plan_orders(100_000, {}, prices, targets, set())
        self.assertEqual(len(plans), 2)  # two execution slices
        self.assertTrue(all(p["side"] == "buy" for p in plans))
        # Already at target: a rerun plans nothing.
        held = {"BTC-PERP.HYPERLIQUID": 20.0}
        self.assertEqual(bot.plan_orders(100_000, held, prices, targets, set()), [])

    def test_open_order_blocks_duplicate(self):
        prices = {s: 100.0 for s in strategy.SYMBOLS}
        targets = {s: 2_000.0 for s in strategy.SYMBOLS}
        plans = bot.plan_orders(
            100_000, {}, prices, targets, {"BTC-PERP.HYPERLIQUID"})
        self.assertNotIn("BTC-PERP.HYPERLIQUID", [p["symbol"] for p in plans])

    def test_flatten_closes_exactly_including_shorts(self):
        prices = {s: 50.0 for s in strategy.SYMBOLS}
        targets = {s: 0.0 for s in strategy.SYMBOLS}
        held = {"BTC-PERP.HYPERLIQUID": 0.12345,
                "ETH-PERP.HYPERLIQUID": -3.25}
        plans = bot.plan_orders(100_000, held, prices, targets, set())
        by_symbol = {}
        for plan in plans:
            by_symbol.setdefault(plan["symbol"], []).append(plan)
        btc_qty = sum(float(p["qty"]) for p in by_symbol["BTC-PERP.HYPERLIQUID"])
        eth_qty = sum(float(p["qty"]) for p in by_symbol["ETH-PERP.HYPERLIQUID"])
        self.assertAlmostEqual(btc_qty, 0.12345, places=10)
        self.assertAlmostEqual(eth_qty, 3.25, places=10)
        self.assertTrue(all(p["side"] == "sell"
                            for p in by_symbol["BTC-PERP.HYPERLIQUID"]))
        self.assertTrue(all(p["side"] == "buy"
                            for p in by_symbol["ETH-PERP.HYPERLIQUID"]))

    def test_flip_closes_before_opening(self):
        prices = {s: 100.0 for s in strategy.SYMBOLS}
        targets = {s: 0.0 for s in strategy.SYMBOLS}
        targets["SOL-PERP.HYPERLIQUID"] = -2_000
        held = {"SOL-PERP.HYPERLIQUID": 10.0}
        plans = bot.plan_orders(100_000, held, prices, targets, set())
        self.assertTrue(plans)
        self.assertTrue(all(p["side"] == "sell" and "qty" in p for p in plans))


class SandboxCopyTests(unittest.TestCase):
    def test_main_copies_receipt_byte_identical_twice(self):
        repo = os.path.join(os.path.dirname(__file__), "..")
        receipt = open(os.path.join(repo, "PREDICTED.json"), "rb").read()
        doc = json.loads(receipt)
        self.assertIn("handle", doc)
        self.assertRegex(doc["order"]["client_order_id"], strategy.NONCE_RE)
        outputs = []
        for _ in range(2):
            result = subprocess.run(
                [sys.executable, "-P", "-s", os.path.join(repo, "main.py")],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(
                open(os.path.join(repo, "output", "PREDICTED.json"), "rb").read())
        self.assertEqual(outputs[0], receipt)
        self.assertEqual(outputs[1], receipt)


if __name__ == "__main__":
    unittest.main()
