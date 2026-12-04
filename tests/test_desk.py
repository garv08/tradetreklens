"""Dip Hunter formulas and book, the swarm board, memory and the Discord digest."""

from __future__ import annotations

import json
import random
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tradetreklens import alerts, diphunter as dh, memory, swarm
from tests.support import gen, path_bars, walk


class Formulas(unittest.TestCase):
    def test_bad_ladders_are_empty(self):
        for args in ((0, 4, 0.02, 1e5), (100, 0, 0.02, 1e5), (100, 4, 0, 1e5), (100, 4, 1.0, 1e5), (100, 4, 0.02, 0), (100, 4, 0.02, 1e5, 0)):
            self.assertEqual(dh.ladder(*args), [])

    def test_avg_cost(self):
        self.assertAlmostEqual(dh.avg_cost([(871.07, 100), (871.07, 100)]), 871.07)
        self.assertEqual(dh.avg_cost([]), 0.0)
        self.assertAlmostEqual(dh.avg_cost([(860, 1), (880, 3)]), 875.0)

    def test_tranches_bad(self):
        self.assertEqual(dh.tranches(5, 0), [])
        self.assertEqual(dh.tranches(-1, 2), [])


def _ladder(self, c):
    price, rungs, step, budget, growth = c
    out = dh.ladder(price, rungs, step, budget, growth)
    self.assertLessEqual(sum(r["price"] * r["qty"] for r in out), budget + price * 0.01)
    prices = [r["price"] for r in out]
    self.assertEqual(prices, sorted(prices, reverse=True))
    for r in out:
        self.assertAlmostEqual(r["price"], round(price * (1 - step) ** r["rung"], 2))
        self.assertGreater(r["qty"], 0)
        self.assertLess(r["price"], price)


gen(Formulas, "ladder", [(p, r, s, b, g) for p in (95.5, 871.07, 25442.0) for r in (1, 3, 5) for s in (0.01, 0.03) for b in (5e4, 2.5e5) for g in (1.0, 1.5)], _ladder)
gen(Formulas, "tranches", [(q, n) for q in (0, 1, 7, 100, 20001) for n in (1, 2, 3, 4)],
    lambda self, c: (self.assertEqual(sum(dh.tranches(*c)), c[0]), self.assertEqual(len(dh.tranches(*c)), c[1])))
gen(Formulas, "dip_rule", [(-0.081, True), (-0.08, True), (-0.079, False), (0.0, False), (-0.2, True)],
    lambda self, c: self.assertEqual(c[0] <= -dh.Config().dip, c[1]))


def _crash_then_rebound():
    closes = [100.0] * 10 + [96, 92, 89, 87, 86, 86.5, 88, 90, 93, 95, 97, 99] + [99.0] * 8
    bars = path_bars(closes, spread=0.01)
    return {"AAA": bars}


class Book(unittest.TestCase):
    def test_rebound_closes_in_profit(self):
        r = dh.simulate(_crash_then_rebound(), dh.Config(capital=100000))
        self.assertGreater(r["closed"], 0)
        self.assertEqual(r["losses"], 0)
        self.assertTrue(all(c["ret"] >= 0.049 for c in r["recent"]))

    def test_no_rebound_leaves_a_bag(self):
        closes = [100.0] * 10 + [90, 85, 80, 75, 70, 66, 62, 60, 58, 57]
        r = dh.simulate({"BAG": path_bars(closes, spread=0.01)}, dh.Config(capital=100000))
        self.assertEqual(r["closed"], 0)
        self.assertEqual(r["bag_count"], 1)
        self.assertLess(r["bags"][0]["unrealised"], -0.1)
        self.assertLess(r["worst_bag"], -0.1)
        self.assertIsNone(r["win_rate"])

    def test_stop_option_cuts_the_bag(self):
        closes = [100.0] * 10 + [90, 85, 80, 75, 70, 66, 62, 60, 58, 57]
        r = dh.simulate({"BAG": path_bars(closes, spread=0.01)}, dh.Config(capital=100000, stop=0.1))
        self.assertGreater(r["losses"], 0)

    def test_watch_pool(self):
        closes = [100.0] * 10 + [90.0]
        r = dh.simulate({"W": path_bars(closes, spread=0.0)}, dh.Config(capital=100000))
        self.assertEqual(r["watch"][0]["symbol"], "W")
        self.assertTrue(r["watch"][0]["ladder"])

    def test_empty(self):
        r = dh.simulate({})
        self.assertEqual((r["closed"], r["return"]), (0, 0.0))


def _cap(self, seed):
    rng = random.Random(seed)
    data = {f"S{k}": walk(seed * 10 + k, 300, drift=0, vol=0.03) for k in range(rng.randint(2, 6))}
    cfg = dh.Config(capital=500000, cap=0.25)
    r = dh.simulate(data, cfg)
    for b in r["bags"]:
        self.assertLessEqual(b["qty"] * b["avg_cost"], 0.25 * max(e["equity"] for e in r["equity"]) * 1.02 + 1)
    self.assertEqual(r["wins"] + r["losses"], r["closed"])
    self.assertGreaterEqual(r["final_equity"], 0)
    self.assertTrue(0 <= r["max_drawdown"] <= 1)
    self.assertEqual(len(r["equity"]), len({b["time"] for v in data.values() for b in v}))


def _no_stop_never_loses(self, seed):
    data = {f"S{k}": walk(seed * 7 + k, 260, drift=0, vol=0.03) for k in range(3)}
    r = dh.simulate(data, dh.Config(capital=300000))
    self.assertEqual(r["losses"], 0)


gen(Book, "cap", list(range(12)), _cap)
gen(Book, "no_stop", list(range(8)), _no_stop_never_loses)


class Swarm(unittest.TestCase):
    def test_bounds(self):
        for n in (0, 17):
            with self.assertRaises(ValueError):
                swarm.Board(n)

    def test_bad_state(self):
        b = swarm.Board(1)
        with self.assertRaises(ValueError):
            b.set(b.workers[0], "dancing")

    def test_run_jobs_results_in_order(self):
        b = swarm.Board(3)
        out = swarm.run_jobs(b, [{"symbol": f"S{i}"} for i in range(10)], lambda j: j["symbol"].lower(), lambda j, r: True)
        self.assertEqual(out, [f"s{i}" for i in range(10)])
        self.assertEqual(b.verified, 10)
        self.assertEqual(b.mismatches, 0)
        self.assertEqual(sum(w.jobs for w in b.workers), 10)
        self.assertTrue(all(w.state == "done" for w in b.workers))
        self.assertEqual(b.coordinator.state, "done")

    def test_failure_is_recorded(self):
        b = swarm.Board(2)

        def work(j):
            if j == "bad":
                raise RuntimeError("boom")
            return j

        out = swarm.run_jobs(b, ["a", "bad", "c"], work)
        self.assertEqual(out, ["a", None, "c"])
        self.assertTrue(any("boom" in e["text"] for e in b.events))

    def test_mismatch_counted(self):
        b = swarm.Board(2)
        swarm.run_jobs(b, ["a", "b"], lambda j: j, lambda j, r: j == "a")
        self.assertEqual(b.mismatches, 1)

    def test_monitor_speaks_on_stall(self):
        b = swarm.Board(1)
        swarm.run_jobs(b, ["slow"], lambda j: time.sleep(0.3) or j, stall_s=0.05)
        self.assertTrue(any(e["who"] == "monitor" for e in b.events))

    def test_monitor_quiet_when_fast(self):
        b = swarm.Board(2)
        swarm.run_jobs(b, ["a", "b"], lambda j: j, stall_s=30)
        self.assertFalse(any(e["who"] == "monitor" for e in b.events))

    def test_shards_one_file_per_worker(self):
        with tempfile.TemporaryDirectory() as d:
            b = swarm.Board(3)
            swarm.run_jobs(b, list("abcdef"), lambda j: j, shard_dir=Path(d))
            files = sorted(p.name for p in Path(d).iterdir())
            self.assertEqual(files, ["worker-1.json", "worker-2.json", "worker-3.json"])
            jobs = sorted(r["job"] for f in files for r in json.loads((Path(d) / f).read_text()))
            self.assertEqual(jobs, list(range(6)))

    def test_concurrency_bounded(self):
        b = swarm.Board(2)
        live, peak, lock = [0], [0], threading.Lock()

        def work(j):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.01)
            with lock:
                live[0] -= 1
            return j

        swarm.run_jobs(b, list(range(12)), work)
        self.assertLessEqual(peak[0], 2)


def _groups(self, n):
    g = swarm.verifier_groups(n)
    flat = sorted(w for grp in g for w in grp)
    self.assertEqual(flat, list(range(n)))
    if n == 1:
        self.assertEqual(g, [[0]])
    else:
        self.assertTrue(all(2 <= len(grp) <= 4 for grp in g), g)
    b = swarm.Board(n)
    for w in range(n):
        self.assertIn(b.workers[w].id, b.verifier_for(w).owns)


gen(Swarm, "groups", list(range(1, 17)), _groups)


class Memory(unittest.TestCase):
    def setUp(self):
        self.m = memory.Memory()

    def tearDown(self):
        self.m.close()

    def test_bad_section(self):
        with self.assertRaises(ValueError):
            self.m.record("demo", "x", [("Gossip", "y")])

    def test_search(self):
        self.m.record("demo", "r1", [("Survivors", "BEL trend survived: OOS Sharpe 1.21"), ("Demoted", "TCS momentum demoted: drawdown")])
        self.assertEqual(len(self.m.search("BEL")), 1)
        self.assertEqual(self.m.search("demoted")[0]["section"], "Demoted")
        self.assertEqual(self.m.search(""), [])
        self.assertEqual(self.m.search("!!!"), [])
        self.assertEqual(self.m.search("nothing here"), [])

    def test_dream_merges_and_ranks(self):
        for i in range(3):
            self.m.record("demo", f"r{i}", [("Survivors", f"BEL trend survived: OOS Sharpe 1.{i}"), ("Lessons", f"one-off lesson {i} alpha")])
        lines = self.m.dream()
        surv = [l for l in lines if "BEL trend" in l]
        self.assertEqual(len(surv), 1)
        self.assertIn("seen 3x", surv[0])
        self.assertIn("1.2", surv[0])
        self.assertEqual(self.m.stats()["rounds"], 1)

    def test_write_caps_lines(self):
        with tempfile.TemporaryDirectory() as d:
            p = memory.write_memory([f"line {i}" for i in range(500)], Path(d) / "MEMORY.md")
            self.assertEqual(len(p.read_text().splitlines()), memory.MAX_LINES)

    def test_file_persists(self):
        with tempfile.TemporaryDirectory() as d:
            m = memory.Memory(Path(d) / "m.sqlite")
            m.record("demo", "x", [("Lessons", "persisted fact")])
            m.close()
            m2 = memory.Memory(Path(d) / "m.sqlite")
            self.assertEqual(len(m2.search("persisted")), 1)
            m2.close()


def _dream_cap(self, n):
    m = memory.Memory()
    rng = random.Random(n)
    for r in range(5):
        m.record("demo", "x", [(rng.choice(memory.SECTIONS), f"fact {rng.randint(0, 10 ** 6)} about {w}") for w in range(n)])
    lines = m.dream()
    m.close()
    self.assertLessEqual(len(lines), memory.MAX_LINES)
    self.assertTrue(lines[0].startswith("# TradeTrekLens memory"))


gen(Memory, "dream_cap", [1, 10, 60, 150, 400], _dream_cap)
gen(Memory, "key", [("OOS Sharpe 1.21", "OOS Sharpe 0.9"), ("deepest -54%", "deepest -12%"), ("since 2026-01-08", "since 2025-03-02")],
    lambda self, c: self.assertEqual(memory._key(c[0]), memory._key(c[1])))


SNAP = {"universe": "nifty50", "source": "top", "generated": "2026-12-04T12:00:00+05:30",
        "center": {"tried": 1619, "survivors": 4, "effective_trials": 564},
        "survivors": [{"symbol": "BEL", "family": "trend", "sharpe_oos": 1.21, "dsr": 0.98}],
        "demoted": [{"symbol": "TCS", "family": "momentum"}],
        "dip": {"closed": 372, "win_rate": 1.0, "underwater": 9, "worst_bag": -0.54, "watch": [{"symbol": "X", "dip": -0.09}]}}


class Alerts(unittest.TestCase):
    def test_digest(self):
        t = alerts.digest(SNAP)
        for part in ("1619 ideas", "trend 1", "Demoted on fresh data: 1", "9 position(s)", "losers never sold", "past data", alerts.DISCLAIMER):
            self.assertIn(part, t)

    def test_digest_never_names_a_stock(self):
        t = alerts.digest(SNAP)
        for name in ("BEL", "TCS", "X"):
            self.assertNotRegex(t, rf"\b{name}\b")
        self.assertNotIn("100%", t)

    def test_disclaimer_says_not_a_broker(self):
        self.assertIn("not a broker", alerts.DISCLAIMER)
        self.assertIn("Paper only", alerts.DISCLAIMER)

    def test_never_too_long(self):
        big = dict(SNAP, universe="U" * 1500, survivors=[{"symbol": "X", "family": "f" * 300, "sharpe_oos": 1.0, "dsr": 0.9}] * 5)
        t = alerts.digest(big)
        self.assertLessEqual(len(t), alerts.LIMIT)
        self.assertTrue(t.endswith(alerts.DISCLAIMER))

    def test_payload_never_pings(self):
        self.assertEqual(alerts.payload("hi")["allowed_mentions"], {"parse": []})

    def test_send_requires_webhook(self):
        with self.assertRaises(ValueError):
            alerts.send("x", "https://example.com/hook")

    def test_send_posts_json(self):
        seen = {}

        class R:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout):
            seen["body"] = json.loads(req.data)
            seen["method"] = req.get_method()
            return R()

        code = alerts.send("hello @everyone", "https://discord.com/api/webhooks/123/abc-DEF", opener)
        self.assertEqual((code, seen["method"]), (204, "POST"))
        self.assertEqual(seen["body"]["allowed_mentions"], {"parse": []})


gen(Alerts, "defuse", ["@everyone", "@here", "<@123>", "<@!456>", "<@&789>", "hi @everyone and <@1>"],
    lambda self, s: (self.assertNotIn("@everyone", alerts.defuse(s).replace("@\u200beveryone", "")),
                     self.assertNotIn("@here", alerts.defuse(s).replace("@\u200bhere", "")),
                     self.assertNotRegex(alerts.defuse(s), r"<@[!&]?\d+>")))
gen(Alerts, "webhook", [("https://discord.com/api/webhooks/1/a", True), ("https://discordapp.com/api/webhooks/9/x_y-z", True),
                        ("https://ptb.discord.com/api/webhooks/1/a", True), ("http://discord.com/api/webhooks/1/a", False),
                        ("https://evil.com/api/webhooks/1/a", False), ("https://discord.com/api/webhooks/x/a", False), ("", False)],
    lambda self, c: self.assertEqual(bool(alerts.WEBHOOK.match(c[0])), c[1]))


if __name__ == "__main__":
    unittest.main()
