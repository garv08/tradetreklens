"""Backtest timing, agents, the seven-test gate and the funnel."""

from __future__ import annotations

import random
import unittest

from tradetreklens import agents as ag
from tradetreklens import backtest as bt
from tradetreklens import gate
from tests.support import gen, path_bars, walk


class Backtest(unittest.TestCase):
    def test_mismatch(self):
        with self.assertRaises(ValueError):
            bt.run(walk(1, 10), [False] * 9, [False] * 10)

    def test_no_signal_is_flat(self):
        r = bt.run(walk(1, 50), [False] * 50, [False] * 50)
        self.assertTrue(all(x == 0 for x in r.returns))
        self.assertEqual(r.trades, [])

    def test_fill_is_next_open(self):
        bars = path_bars([100, 100, 110, 121, 121])
        bars[2]["open"] = 105
        entry = [False, True, False, False, False]
        exit_ = [False, False, False, True, False]
        r = bt.run(bars, entry, exit_, cost_bps=0, slip_bps=0)
        t = r.trades[0]
        self.assertEqual((t["entry"], t["entry_px"], t["exit_px"]), (bars[2]["time"], 105, 121))
        self.assertAlmostEqual(r.equity[-1], 121 / 105)

    def test_last_bar_signal_ignored(self):
        r = bt.run(path_bars([1, 2, 3]), [False, False, True], [False] * 3)
        self.assertEqual(r.trades, [])

    def test_open_trade_reported(self):
        r = bt.run(path_bars([1, 2, 3, 4]), [True, False, False, False], [False] * 4, cost_bps=0, slip_bps=0)
        self.assertEqual(r.trades[-1]["reason"], "open")

    def test_take_profit_and_stop(self):
        bars = path_bars([100, 100, 100, 100, 100], spread=0.0)
        bars[3]["high"] = 112
        r = bt.run(bars, [True, False, False, False, False], [False] * 5, 0, 0, tp=1.1)
        self.assertEqual(r.trades[0]["reason"], "target")
        self.assertAlmostEqual(r.trades[0]["exit_px"], 110)
        bars[3]["high"], bars[3]["low"] = 100, 90
        r = bt.run(bars, [True, False, False, False, False], [False] * 5, 0, 0, stop=0.05)
        self.assertEqual(r.trades[0]["reason"], "stop")
        self.assertAlmostEqual(r.trades[0]["exit_px"], 95)

    def test_max_hold(self):
        r = bt.run(path_bars([100] * 8), [True] + [False] * 7, [False] * 8, 0, 0, max_hold=3)
        self.assertEqual((r.trades[0]["reason"], r.trades[0]["bars"]), ("time", 3))


def _costs_lower(self, seed):
    bars = walk(seed, 300)
    rng = random.Random(seed)
    entry = [rng.random() < 0.1 for _ in bars]
    exit_ = [rng.random() < 0.15 for _ in bars]
    cheap, dear = bt.run(bars, entry, exit_, 0, 0), bt.run(bars, entry, exit_, 30, 10)
    if cheap.trades:
        self.assertLess(dear.equity[-1], cheap.equity[-1])


def _no_lookahead(self, seed):
    bars = walk(seed, 260)
    s = ag.make("trend", {"fast": 10, "slow": 50})
    e1, x1, _ = ag.signals(s, bars)
    future = bars[:200] + [dict(b, close=b["close"] * 3, high=b["high"] * 3) for b in bars[200:]]
    e2, x2, _ = ag.signals(s, future)
    self.assertEqual((e1[:200], x1[:200]), (e2[:200], x2[:200]))


def _equity(self, seed):
    bars = walk(seed, 200)
    rng = random.Random(seed)
    r = bt.run(bars, [rng.random() < 0.2 for _ in bars], [rng.random() < 0.2 for _ in bars])
    self.assertEqual(len(r.returns), len(bars) - 1)
    e = 1.0
    for x, q in zip(r.returns, r.equity):
        e *= 1 + x
        self.assertAlmostEqual(e, q, places=9)
    self.assertTrue(0 <= r.exposure <= 1)


gen(Backtest, "costs", list(range(12)), _costs_lower)
gen(Backtest, "no_lookahead", list(range(8)), _no_lookahead)
gen(Backtest, "equity", list(range(10)), _equity)


class Agents(unittest.TestCase):
    def test_bad(self):
        with self.assertRaises(ValueError):
            ag.make("astrology", {})
        with self.assertRaises(ValueError):
            ag.make("trend", {"fast": 5})
        with self.assertRaises(ValueError):
            ag.signals(ag.make("trend", {"fast": 50, "slow": 50}), walk(1, 60))

    def test_ids_stable(self):
        self.assertEqual(ag.make("trend", {"fast": 5, "slow": 50})["id"], ag.make("trend", {"slow": 50, "fast": 5})["id"])

    def test_brief_short(self):
        self.assertEqual(ag.brief(walk(1, 50))["regime"], "unknown")

    def test_default_agents(self):
        self.assertEqual([a.family for a in ag.default_agents()], list(ag.FAMILIES))


def _propose(self, c):
    family, seed = c
    a = ag.Agent("x", family)
    out = a.propose(ag.brief(walk(seed, 400)), random.Random(seed), 5)
    self.assertTrue(out)
    self.assertEqual(len({s["id"] for s in out}), len(out))
    for s in out:
        self.assertEqual(s["family"], family)
        for k, v in s["params"].items():
            self.assertIn(v, ag.SPACE[family][k])
    self.assertEqual(a.ideas, len(out))
    self.assertEqual(a.tokens, 0)


def _signals_run(self, c):
    family, seed = c
    rng = random.Random(seed)
    params = {k: rng.choice(v) for k, v in ag.SPACE[family].items()}
    if family == "trend" and params["fast"] >= params["slow"]:
        params = {"fast": 10, "slow": 100}
    e, x, opts = ag.signals(ag.make(family, params), walk(seed, 300))
    self.assertEqual(len(e), 300)
    self.assertEqual(len(x), 300)
    self.assertTrue(all(isinstance(v, bool) for v in e + x))
    if family == "dip_hunter":
        self.assertEqual(set(opts), {"tp", "max_hold"})


def _evolve(self, seed):
    rng = random.Random(seed)
    leaders = [ag.make("momentum", {"lookback": 60, "threshold": 0.03, "filter": 100}), ag.make("mean_reversion", {"period": 3, "low": 10, "high": 70})]
    kids = ag.evolve(leaders, rng, 6)
    for k in kids:
        self.assertNotIn(k["id"], {s["id"] for s in leaders})
        self.assertEqual(k["agent"], "Evolver")
        parent = next(s for s in leaders if s["family"] == k["family"])
        self.assertEqual(sum(parent["params"][p] != k["params"][p] for p in parent["params"]), 1)


CASES = [(f, s) for f in ag.FAMILIES for s in range(5)]
gen(Agents, "propose", CASES, _propose)
gen(Agents, "signals", CASES, _signals_run)
gen(Agents, "evolve", list(range(8)), _evolve)


def _ev(**kw):
    e = gate.Evaluation("X", ag.make("trend", {"fast": 5, "slow": 50}))
    e.returns = [0.001, -0.0005] * 200
    e.full = {"sharpe": 1.0, "max_drawdown": 0.1, "cagr": 0.1, "calmar": 1.0, "trades": 30}
    e.in_sample, e.out_of_sample = {"sharpe": 1.0}, {"sharpe": 1.0}
    e.wf_positive, e.stress_sharpe = 0.8, 0.5
    for k, v in kw.items():
        setattr(e, k, v)
    return e


class Gate(unittest.TestCase):
    def test_error_fails_everything(self):
        e = gate.apply([gate.Evaluation("X", {}, error="boom")])[0]
        self.assertFalse(e.passed)
        self.assertEqual(e.score, -99.0)
        self.assertFalse(any(e.checks.values()))

    def test_evaluate_bad_strategy(self):
        ev = gate.evaluate("X", ag.make("trend", {"fast": 50, "slow": 50}) | {"params": {"fast": 50, "slow": 50}}, walk(1, 300))
        self.assertTrue(ev.error)

    def test_public_drops_returns(self):
        d = _ev().public()
        self.assertNotIn("returns", d)

    def test_funnel_monotone_and_complete(self):
        evals = gate.apply([gate.evaluate("X", s, walk(3, 500)) for s in ag.Agent("a", "trend").propose({}, random.Random(1), 6)])
        f = gate.funnel(evals)
        self.assertEqual([x["test"] for x in f], ["tried", *gate.TESTS])
        self.assertTrue(all(f[i]["remaining"] >= f[i + 1]["remaining"] for i in range(len(f) - 1)))


THRESHOLDS = [
    ("trades", {"full": {"sharpe": 1, "max_drawdown": 0.1, "cagr": 0.1, "calmar": 1, "trades": 14}}, "too few trades"),
    ("sharpe_is", {"in_sample": {"sharpe": 0.49}}, "in-sample"),
    ("sharpe_oos", {"out_of_sample": {"sharpe": 0.49}}, "out-of-sample"),
    ("drawdown", {"full": {"sharpe": 1, "max_drawdown": 0.36, "cagr": 0.1, "calmar": 1, "trades": 30}}, "drawdown"),
    ("walk_forward", {"wf_positive": 0.4}, "walk-forward"),
    ("cost_stress", {"stress_sharpe": 0.0}, "2x costs"),
]


def _threshold(self, c):
    test, kw, words = c
    e = gate.apply([_ev(**kw)], gate.GateConfig(min_dsr=0.0))[0]
    self.assertFalse(e.checks[test])
    self.assertIn(words, " ".join(e.reasons))
    self.assertEqual(gate.first_failure(e), test)
    ok = gate.apply([_ev()], gate.GateConfig(min_dsr=0.0))[0]
    self.assertTrue(ok.checks[test])


gen(Gate, "threshold", THRESHOLDS, _threshold)


def _strict_dsr(self, seed):
    e = gate.apply([_ev()], gate.GateConfig(min_dsr=1.01))[0]
    self.assertFalse(e.checks["deflated_sharpe"])
    self.assertFalse(e.passed)


def _noise_dies(self, seed):
    bars = walk(seed, 700, drift=0.0, vol=0.015)
    rng = random.Random(seed)
    ideas = [s for a in ag.default_agents() for s in a.propose(ag.brief(bars), rng, 3)]
    evals = gate.apply([gate.evaluate("N", s, bars) for s in ideas])
    self.assertEqual(sum(e.passed for e in evals), 0)


gen(Gate, "strict_dsr", list(range(3)), _strict_dsr)
gen(Gate, "noise", list(range(4)), _noise_dies)


if __name__ == "__main__":
    unittest.main()
