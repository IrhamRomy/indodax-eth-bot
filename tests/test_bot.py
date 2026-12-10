import json
import math
import os
import sys
import time
import unittest
from decimal import Decimal
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot  # noqa: E402

MINS = {c: (10_000, 1e-8) for c in ["btc", "eth", "sol", "xrp", "doge"]}


class TestSafety(unittest.TestCase):
    def test_official_doc_vector(self):
        # Example from Indodax official Private REST API docs (getInfo)
        secret = ("f60617a68fcce028f0a90bc9eb765d17379eb548cc935c01a7ee3186eecf870e"
                  "9b68f27a31bcfe8d")
        body = "method=getInfo&timestamp=1578304294000&recvWindow=1578303937000"
        self.assertEqual(
            bot.sign(secret, body),
            "bab004e5a518740d7a33b38b44dbebecd3fb39f40b42391af39fcce06edabff5"
            "233b3e8064a07c528d1c751a6923d5116026c7786e01b22e2d35277a098cae99")

    def test_withdraw_blocked(self):
        with self.assertRaises(ValueError):
            bot.private("withdrawCoin", "k", "s")

    def test_other_hosts_blocked(self):
        with self.assertRaises(ValueError):
            bot._http("https://evil.example.com/tapi")
        with self.assertRaises(ValueError):
            bot._http("https://indodax.com.evil.example/api")


class TestSignal(unittest.TestCase):
    def test_drops_today_candle(self):
        day = 86400
        now = 100 * day + 5000
        candles = [{"Time": 98 * day, "Close": 1}, {"Time": 99 * day, "Close": 2},
                   {"Time": 100 * day, "Close": 99}]
        self.assertEqual(bot.completed_daily_closes(candles, now), [(98 * day, 1.0), (99 * day, 2.0)])

    def test_momentum(self):
        self.assertGreater(bot.momentum([100] + [1] * 20 + [110], 21), 0)
        self.assertLess(bot.momentum([100] + [1] * 20 + [90], 21), 0)
        with self.assertRaises(RuntimeError):
            bot.momentum([1] * 10, 21)

    def test_vol(self):
        closes = [100 * math.exp(0.02 * (-1) ** k) for k in range(61)]
        self.assertAlmostEqual(bot.annual_vol(closes), 0.04 * math.sqrt(365), delta=0.05)

    def test_weights(self):
        w = bot.target_weights({"btc": (0.1, 0.40), "eth": (-0.1, 0.6), "doge": (0.2, 0.10)})
        self.assertAlmostEqual(w["btc"], 0.15)
        self.assertEqual(w["eth"], 0.0)
        self.assertEqual(w["doge"], 0.25)            # capped at MAX_WEIGHT
        w = bot.target_weights({c: (0.1, 0.05) for c in "abcde"})
        self.assertAlmostEqual(sum(w.values()), 1.0)  # never more than 100% invested


class TestPlan(unittest.TestCase):
    bids = {"btc": 1_000_000_000.0, "eth": 30_000_000.0}

    def test_exit_sells_everything(self):
        s, b = bot.plan_orders({"btc": 0.0, "eth": 0.0}, {"eth": Decimal("0.0048")}, self.bids, 0, MINS)
        self.assertEqual(s, [{"coin": "eth", "type": "sell", "order_type": "market", "eth": "0.00480000"}])
        self.assertEqual(b, [])

    def test_buy_from_cash(self):
        s, b = bot.plan_orders({"btc": 0.15, "eth": 0.10}, {}, self.bids, 1_000_000, MINS)
        self.assertEqual(s, [])
        orders = bot.size_buys(b, 1_000_000)
        self.assertEqual({o["coin"]: o["idr"] for o in orders}, {"btc": 150_000, "eth": 100_000})

    def test_band_no_trade(self):
        # target 10%, holding 12% → inside the 50% band
        s, b = bot.plan_orders({"eth": 0.10}, {"eth": Decimal("0.004")}, {"eth": 30_000_000.0},
                               880_000, MINS)
        self.assertEqual((s, b), ([], []))

    def test_trim_when_too_big(self):
        # target 10%, holding ~40% → sell back to 10%
        s, _ = bot.plan_orders({"eth": 0.10}, {"eth": Decimal("0.01")}, {"eth": 30_000_000.0},
                               450_000, MINS)
        self.assertEqual(len(s), 1)
        self.assertAlmostEqual(float(s[0]["eth"]) * 30_000_000, 225_000, delta=100)

    def test_below_minimum_skipped(self):
        s, b = bot.plan_orders({"eth": 0.05}, {}, {"eth": 30_000_000.0}, 100_000, MINS)
        self.assertEqual(b, [])  # Rp5,000 < Rp10,000 minimum

    def test_buys_scaled_to_cash(self):
        orders = bot.size_buys([{"coin": "btc", "want_idr": 200_000, "min_idr": 10_000},
                                {"coin": "eth", "want_idr": 200_000, "min_idr": 10_000}], 200_000)
        self.assertLessEqual(sum(o["idr"] for o in orders), 200_000)

    def test_cap(self):
        s, b = bot.plan_orders({"btc": 0.25}, {}, self.bids, 50_000_000, MINS)
        self.assertEqual(b[0]["want_idr"], bot.MAX_TRADE_IDR)


class TestMainFlow(unittest.TestCase):
    """End-to-end against a fake Indodax: checks exactly what would be sent."""

    PRICES = {"btc": 1.0e9, "eth": 3.0e7, "sol": 2.0e6, "xrp": 3.0e4, "doge": 3.0e3}

    @staticmethod
    def make_fake_http(trend, balance=None, sent=None, volume=None, delisted=()):
        day = 86400
        today = int(time.time()) // day * day
        prices = TestMainFlow.PRICES

        def series(c):
            n = 90
            vol_idr = (volume or {}).get(c, 5e9)
            rows = []
            for i in range(n):
                px = prices[c] * (1 + trend[c] * i / n) * (1 + 0.02 * (-1) ** i)
                rows.append({"Time": today - (n - i) * day, "Close": px, "Volume": str(vol_idr / px)})
            return rows

        def fake_http(url, data=None, headers=None):
            if url.endswith("/api/pairs"):
                return [{"id": f"{c}idr", "trade_min_base_currency": 10000,
                         "trade_min_traded_currency": 1e-8} for c in prices if c not in delisted]
            if url.endswith("/api/summaries"):
                return {"tickers": {f"{c}_idr": {"buy": str(p), "sell": str(p * 1.001), "vol_idr": "1e9"}
                                    for c, p in prices.items() if c not in delisted}}
            if "history_v2" in url:
                return series(url.split("symbol=")[1].split("IDR")[0].lower())
            body = data.decode()
            if sent is not None:
                sent.append(body)
            if "method=getInfo" in body:
                return {"success": 1, "return": {"balance": balance or {}}}
            return {"success": 1, "return": {"order_id": 1}}
        return fake_http

    def run_main(self, live, trend, balance):
        sent = []
        fake_http = TestMainFlow.make_fake_http(trend, balance, sent)
        return self._run_with(fake_http, sent, live)

    def _run_with(self, fake_http, sent, live, ml=(None, "ML off in tests"), ml_weight=0.0):
        env = {"LIVE_TRADING": "true" if live else "false",
               "INDODAX_API_KEY": "k", "INDODAX_API_SECRET": "s", "GITHUB_STEP_SUMMARY": ""}
        with mock.patch.object(bot, "_http", fake_http), mock.patch.object(bot.time, "sleep"), \
                mock.patch.object(bot, "ml_part", lambda coins: ml), \
                mock.patch.object(bot, "ML_WEIGHT", ml_weight), \
                mock.patch.dict(os.environ, env):
            self.assertEqual(bot.main(), 0)
        return [b for b in sent if "method=trade" in b]

    down = {"btc": -0.3, "eth": -0.3, "sol": -0.3, "xrp": -0.3, "doge": -0.3}
    mixed = {"btc": 0.3, "eth": -0.3, "sol": 0.3, "xrp": -0.3, "doge": -0.3}

    def test_dry_run_sends_nothing(self):
        self.assertEqual(self.run_main(False, self.down, {"idr": 0, "eth": "0.0048"}), [])

    def test_all_down_sells_eth(self):
        trades = self.run_main(True, self.down, {"idr": 0, "eth": "0.0048"})
        self.assertEqual(len(trades), 1)
        self.assertIn("pair=eth_idr", trades[0])
        self.assertIn("type=sell", trades[0])
        self.assertIn("eth=0.00480000", trades[0])
        self.assertIn("client_order_id=tsmom-", trades[0])

    def test_mixed_rotates(self):
        trades = self.run_main(True, self.mixed, {"idr": 500000, "eth": "0.0048"})
        pairs = sorted(t.split("pair=")[1].split("&")[0] + ":" + t.split("type=")[1].split("&")[0] for t in trades)
        self.assertEqual(pairs, ["btc_idr:buy", "eth_idr:sell", "sol_idr:buy"])
        self.assertTrue(trades[0].count("type=sell"))  # sells go first


class TestShadowRules(unittest.TestCase):
    def test_sma50(self):
        self.assertTrue(bot.sma50_on([1.0] * 49 + [2.0]))
        self.assertFalse(bot.sma50_on([2.0] * 49 + [1.0]))
        with self.assertRaises(RuntimeError):
            bot.sma50_on([1.0] * 10)

    def test_donchian_enter_and_exit(self):
        base = [100.0] * 30
        self.assertTrue(bot.donchian_on(base + [101.0] * 1 + [100.5] * 19))   # breakout, no exit yet
        self.assertFalse(bot.donchian_on(base + [101.0] + [100.5] * 9 + [99.0] + [100.0] * 9))  # exited

    def test_donchian_matches_study_definition(self):
        import random
        rnd = random.Random(7)
        for _ in range(200):
            px, p = [], 100.0
            for _ in range(120):
                p *= 1 + rnd.gauss(0, 0.04)
                px.append(p)
            on = False  # study: hi20/lo10 over PRIOR closes, state = where(state, ~exit, enter)
            for i in range(20, len(px)):
                hi, lo = max(px[i - 20:i]), min(px[i - 10:i])
                on = (px[i] >= lo) if on else (px[i] > hi)
            self.assertEqual(bot.donchian_on(px), on)

    def test_alt_targets_in_record_and_never_traded(self):
        up = {c: 0.3 for c in TestMainFlow.PRICES}
        sent = []
        fake = TestMainFlow.make_fake_http(up, {"idr": 0}, sent)
        TestMainFlow._run_with(self, fake, sent, True)
        self.assertEqual(set(bot.RECORD["alt_targets"]), {"SMA50", "DONCHIAN_20_10"})
        self.assertGreater(sum(bot.RECORD["alt_targets"]["SMA50"].values()), 0)
        self.assertEqual([b for b in sent if "method=trade" in b], [])  # no rupiah → no trades at all


class TestSafetyGuard(unittest.TestCase):
    def _run(self, trend, balance, **kw):
        sent = []
        fake = TestMainFlow.make_fake_http(trend, balance, sent, **kw)
        TestMainFlow._run_with(self, fake, sent, True)
        return [b for b in sent if "method=trade" in b]

    def test_median_volume(self):
        day, now = 86400, 100 * 86400 + 10
        candles = [{"Time": (70 + i) * day, "Close": 2.0, "Volume": str(v)} for i, v in enumerate([1] * 15 + [3] * 15)]
        self.assertEqual(bot.median_idr_volume(candles, now), 4.0)  # median of 2s and 6s
        self.assertTrue(math.isnan(bot.median_idr_volume(candles[:5], now)))

    def test_low_liquidity_sells_and_never_buys(self):
        up = {c: 0.3 for c in TestMainFlow.PRICES}
        trades = self._run(up, {"idr": 1_000_000, "eth": "0.01"}, volume={"eth": 1e8})  # ETH Rp100M/day
        eth = [t for t in trades if "pair=eth_idr" in t]
        self.assertEqual(len(eth), 1)
        self.assertIn("type=sell", eth[0])
        self.assertTrue(bot.RECORD["coins"]["eth"]["exit_only"])
        self.assertTrue(any("pair=btc_idr" in t and "type=buy" in t for t in trades))

    def test_delisted_holding_warns(self):
        down = TestMainFlow.down
        self._run(down, {"idr": 0, "sol": "1.0"}, delisted=("sol",))
        self.assertTrue(any("SOL" in w for w in bot.RECORD.get("warnings", [])))

    def test_watch_excludes_stables_and_wide_spreads(self):
        tick = {"usdt_idr": {"buy": "1", "sell": "1", "vol_idr": "9e12"},
                "btc_idr": {"buy": "100", "sell": "100.1", "vol_idr": "5e9"},
                "junk_idr": {"buy": "90", "sell": "100", "vol_idr": "8e9"},
                "pepe_idr": {"buy": "1", "sell": "1.0005", "vol_idr": "3e9"}}
        w = bot.big_coin_watch(tick, ["btc"])
        self.assertEqual([c for c, _, _ in w], ["btc", "pepe"])
        self.assertEqual([b for _, _, b in w], [True, False])


class TestMLSleeve(unittest.TestCase):
    def test_blend(self):
        b = bot.blend({"btc": 0.2, "eth": 0.0}, {"btc": 0.0, "eth": 0.1}, 0.5)
        self.assertAlmostEqual(b["btc"], 0.1)
        self.assertAlmostEqual(b["eth"], 0.05)
        self.assertEqual(bot.blend({"btc": 0.2}, {"btc": 0.9}, 0.0)["btc"], 0.2)

    def _run(self, ml_weight, ml_result, trend, balance):
        sent = []
        fake = TestMainFlow.make_fake_http(trend, balance, sent)
        return TestMainFlow._run_with(self, fake, sent, True, ml=ml_result, ml_weight=ml_weight)

    def test_shadow_never_trades_ml(self):
        # TSMOM says all cash; ML says buy BTC. Shadow mode → only TSMOM trades (nothing to do).
        trades = self._run(0.0, ({"btc": 0.2, "eth": 0, "sol": 0, "xrp": 0, "doge": 0}, "ml"),
                           TestMainFlow.down, {"idr": 500000})
        self.assertEqual(trades, [])

    def test_shadow_ml_failure_does_not_block_tsmom(self):
        trades = self._run(0.0, (None, "ML signal unavailable"), TestMainFlow.down,
                           {"idr": 0, "eth": "0.0048"})
        self.assertEqual(len(trades), 1)
        self.assertIn("type=sell", trades[0])

    def test_live_blend_buys_ml_half(self):
        trades = self._run(0.5, ({"btc": 0.2, "eth": 0, "sol": 0, "xrp": 0, "doge": 0}, "ml"),
                           TestMainFlow.down, {"idr": 1000000})
        self.assertEqual(len(trades), 1)
        self.assertIn("pair=btc_idr", trades[0])
        self.assertIn("idr=100000", trades[0])  # 50% x 20% x Rp1,000,000

    def test_live_ml_failure_blocks_all_trades(self):
        from unittest import mock as m
        env = {"LIVE_TRADING": "true", "INDODAX_API_KEY": "k", "INDODAX_API_SECRET": "s",
               "GITHUB_STEP_SUMMARY": ""}
        sent = []
        with m.patch.object(bot, "ML_WEIGHT", 0.5), \
                m.patch.object(bot, "ml_part", lambda coins: (None, "down")), \
                m.patch.dict(os.environ, env), \
                m.patch.object(bot, "private", lambda *a, **k: sent.append(a) or {"balance": {}}):
            # reuse the fake public endpoints from TestMainFlow
            fake = TestMainFlow.make_fake_http(TestMainFlow.down)
            with m.patch.object(bot, "_http", fake):
                self.assertEqual(bot.main(), 1)
        self.assertEqual(sent, [])


class TestSharedAccount(unittest.TestCase):
    """BOT_SHARE < 1: 50:50 with the local intraday bot on the same Indodax account."""

    @staticmethod
    def wib(y, mo, d, h, mi):
        from datetime import datetime, timedelta, timezone
        return datetime(y, mo, d, h, mi, tzinfo=timezone(timedelta(hours=7))).timestamp()

    def test_window(self):
        w = self.wib
        self.assertTrue(bot.in_intraday_window(w(2026, 12, 10, 7, 0)))    # Thu 07:00
        self.assertTrue(bot.in_intraday_window(w(2026, 12, 10, 15, 44)))
        self.assertFalse(bot.in_intraday_window(w(2026, 12, 10, 15, 45)))
        self.assertFalse(bot.in_intraday_window(w(2026, 12, 10, 6, 59)))
        self.assertFalse(bot.in_intraday_window(w(2026, 12, 12, 10, 0)))  # Saturday

    def _buys(self, share, window):
        sent = []
        fake = TestMainFlow.make_fake_http(TestMainFlow.mixed, {"idr": 1_000_000}, sent)
        with mock.patch.object(bot, "BOT_SHARE", share), \
                mock.patch.object(bot, "in_intraday_window", lambda ts, *a: window):
            trades = TestMainFlow._run_with(self, fake, sent, True)
        return {t.split("pair=")[1].split("&")[0]: int(t.split("idr=")[1].split("&")[0]) for t in trades}, bot.RECORD

    def test_half_share_buys_half(self):
        full, _ = self._buys(1.0, False)
        half, rec = self._buys(0.5, False)
        self.assertEqual(sorted(full), ["btc_idr", "sol_idr"])
        self.assertEqual(sorted(half), sorted(full))
        for k in full:
            self.assertAlmostEqual(half[k] / full[k], 0.5, delta=0.01)
        self.assertEqual(rec["bot_share"], 0.5)

    def test_no_trades_inside_intraday_window(self):
        half, rec = self._buys(0.5, True)
        self.assertEqual(half, {})
        self.assertIn("intraday", rec["skipped"])
        self.assertIn("tsmom_target", rec)  # signals still recorded for the shadow ledger

    def test_full_share_ignores_window(self):
        full, _ = self._buys(1.0, True)
        self.assertTrue(full)


if __name__ == "__main__":
    unittest.main()


class TestPublicLog(unittest.TestCase):
    """While the repo is public, nothing in stdout or RESULT_JSON may reveal account size."""

    def _capture(self, public: str):
        import contextlib
        import io
        buf = io.StringIO()
        sent = []
        fake = TestMainFlow.make_fake_http(TestMainFlow.mixed, {"idr": 523456, "eth": "0.0048"}, sent)
        with mock.patch.dict(os.environ, {"PUBLIC_LOG": public}), contextlib.redirect_stdout(buf):
            trades = TestMainFlow._run_with(self, fake, sent, True)
            bot.print_record(0)
        return buf.getvalue(), trades

    def test_public_hides_balances_and_sizes(self):
        out, trades = self._capture("true")
        self.assertTrue(trades)                         # still trades normally
        for secret in ("523,456", "523456", "0.0048", "eth=0.0048", "idr="):
            self.assertNotIn(secret, out)
        rec = json.loads(out.split("RESULT_JSON ", 1)[1])
        for k in ("equity", "idr_free", "holdings"):
            self.assertNotIn(k, rec)
        self.assertIn("live_invested", rec)
        self.assertTrue(all(set(o) <= {"coin", "type", "success", "fee_pct"} for o in rec["orders_sent"]))

    def test_private_mode_keeps_full_detail(self):
        out, _ = self._capture("false")
        self.assertIn("523,456", out)
        rec = json.loads(out.split("RESULT_JSON ", 1)[1])
        self.assertIn("equity", rec)

    def test_order_summary_fee_pct(self):
        s = bot.order_summary({"receive_rp": "185987", "fee": "771", "balance": {"idr": 9}})
        self.assertEqual(s, {"success": True, "fee_pct": 0.4145})
        self.assertIsNone(bot.order_summary("garbage")["fee_pct"])
