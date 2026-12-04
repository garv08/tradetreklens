"""Indicators and metrics against brute-force references."""

from __future__ import annotations

import math
import random
import statistics
import unittest
from statistics import NormalDist

from tradetreklens import indicators as ind
from tradetreklens import metrics as mt
from tests.support import gen


def xs(seed, n=120):
    rng = random.Random(seed)
    p, out = 100.0, []
    for _ in range(n):
        p *= 1 + rng.gauss(0, 0.02)
        out.append(p)
    return out


class Indicators(unittest.TestCase):
    def test_bad_args(self):
        for fn, args in ((ind.sma, ([1, 2], 0)), (ind.ema, ([1, 2], 0)), (ind.stdev, ([1, 2], 1))):
            with self.assertRaises(ValueError):
                fn(*args)

    def test_short_series(self):
        self.assertEqual(ind.ema([1, 2], 5), [None, None])
        self.assertEqual(ind.rsi([1, 2, 3], 14), [None] * 3)
        self.assertEqual(ind.atr([1], [1], [1], 14), [None])


def _sma(self, c):
    seed, n = c
    a = xs(seed)
    got = ind.sma(a, n)
    for i in range(len(a)):
        if i < n - 1:
            self.assertIsNone(got[i])
        else:
            self.assertAlmostEqual(got[i], sum(a[i - n + 1:i + 1]) / n, places=7)


def _ema(self, c):
    seed, n = c
    a = xs(seed)
    got = ind.ema(a, n)
    k, e = 2 / (n + 1), sum(a[:n]) / n
    self.assertAlmostEqual(got[n - 1], e)
    for i in range(n, len(a)):
        e = a[i] * k + e * (1 - k)
        self.assertAlmostEqual(got[i], e, places=7)


def _rmax(self, c):
    seed, n = c
    a = xs(seed)
    got, low = ind.rolling_max(a, n), ind.rolling_min(a, n)
    for i in range(n - 1, len(a)):
        self.assertEqual(got[i], max(a[i - n + 1:i + 1]))
        self.assertEqual(low[i], min(a[i - n + 1:i + 1]))


def _stdev(self, c):
    seed, n = c
    a = xs(seed)
    got = ind.stdev(a, n)
    for i in range(n - 1, len(a)):
        self.assertAlmostEqual(got[i], statistics.stdev(a[i - n + 1:i + 1]), places=5)


def _rsi_bounds(self, seed):
    got = ind.rsi(xs(seed, 200), 2 + seed % 12)
    self.assertTrue(all(v is None or 0 <= v <= 100 for v in got))


def _roc(self, c):
    seed, n = c
    a = xs(seed)
    got = ind.roc(a, n)
    for i in range(n, len(a)):
        self.assertAlmostEqual(got[i], a[i] / a[i - n] - 1)


def _causal(self, seed):
    a = xs(seed, 150)
    b = a[:100] + [x * 5 for x in a[100:]]
    for fn in (lambda s: ind.sma(s, 10), lambda s: ind.ema(s, 10), lambda s: ind.rsi(s, 14), lambda s: ind.rolling_max(s, 20),
               lambda s: ind.stdev(s, 20), lambda s: ind.roc(s, 5)):
        self.assertEqual(fn(a)[:100], fn(b)[:100])


def _dip(self, seed):
    a = xs(seed, 80)
    h = [x * 1.01 for x in a]
    got = ind.drawdown_from_high(a, h, 5)
    for i in range(4, len(a)):
        top = max(h[i - 4:i + 1])
        self.assertAlmostEqual(got[i], (a[i] - top) / top)
        self.assertLessEqual(got[i], 0)


PAIRS = [(s, n) for s in range(6) for n in (2, 5, 14, 30)]
gen(Indicators, "sma", PAIRS, _sma)
gen(Indicators, "ema", PAIRS, _ema)
gen(Indicators, "rolling", PAIRS, _rmax)
gen(Indicators, "stdev", PAIRS, _stdev)
gen(Indicators, "rsi_bounds", list(range(12)), _rsi_bounds)
gen(Indicators, "roc", PAIRS[:12], _roc)
gen(Indicators, "causal", list(range(10)), _causal)
gen(Indicators, "dip", list(range(10)), _dip)


class Metrics(unittest.TestCase):
    def test_flat(self):
        self.assertEqual(mt.sharpe([0.0] * 10), 0.0)
        self.assertEqual(mt.max_drawdown([]), 0.0)
        self.assertEqual(mt.cagr([]), 0.0)
        self.assertEqual(mt.deflated_sharpe([0.01, 0.01, 0.01], [0.1, 0.2]), 0.0)

    def test_wipeout(self):
        self.assertEqual(mt.cagr([-1.0]), -1.0)

    def test_expected_max_grows_with_trials(self):
        srs = [random.Random(1).gauss(0, 0.05) for _ in range(5)]
        many = srs * 20
        self.assertGreater(mt.expected_max_sharpe(many), mt.expected_max_sharpe(srs) - 1e-9)
        self.assertEqual(mt.expected_max_sharpe([0.1]), 0.0)


def _rets(seed, mu=0.0005, n=500):
    rng = random.Random(seed)
    return [rng.gauss(mu, 0.01) for _ in range(n)]


def _sharpe(self, seed):
    r = _rets(seed)
    self.assertAlmostEqual(mt.sharpe(r), statistics.fmean(r) / statistics.stdev(r) * math.sqrt(252), places=9)


def _mdd(self, seed):
    r = _rets(seed, 0)
    e, peak, worst = 1.0, 1.0, 0.0
    for x in r:
        e *= 1 + x
        peak = max(peak, e)
        worst = max(worst, 1 - e / peak)
    self.assertAlmostEqual(mt.max_drawdown(r), worst)
    self.assertTrue(0 <= worst < 1)


def _dsr_props(self, seed):
    r = _rets(seed, 0.001)
    rng = random.Random(seed)
    few = [rng.gauss(0, 0.02) for _ in range(3)]
    many = few + [rng.gauss(0, 0.02) for _ in range(60)]
    a, b = mt.deflated_sharpe(r, few), mt.deflated_sharpe(r, many)
    self.assertTrue(0 <= a <= 1 and 0 <= b <= 1)
    self.assertGreaterEqual(a + 0.05, b)


def _dsr_sign(self, seed):
    good, bad = _rets(seed, 0.002), _rets(seed, -0.002)
    trials = [0.0, 0.01, -0.01]
    self.assertGreater(mt.deflated_sharpe(good, trials), mt.deflated_sharpe(bad, trials))


def _corr(self, seed):
    a = _rets(seed, 0, 100)
    self.assertAlmostEqual(mt.correlation(a, a), 1.0)
    self.assertAlmostEqual(mt.correlation(a, [-x for x in a]), -1.0)
    self.assertAlmostEqual(mt.correlation(a, [2 * x + 1 for x in a]), 1.0)


def _clusters(self, seed):
    base = [_rets(seed + k, 0, 200) for k in range(3)]
    series = base + [[x * 1.5 for x in base[0]], [x + 1e-6 for x in base[1]]]
    srs, labels = mt.effective_trials(series)
    self.assertEqual(len(srs), 3)
    self.assertEqual(labels[3], labels[0])
    self.assertEqual(labels[4], labels[1])


def _skew(self, seed):
    s, k = mt.skew_kurt(_rets(seed, 0, 3000))
    self.assertLess(abs(s), 0.25)
    self.assertLess(abs(k - 3), 0.5)


gen(Metrics, "sharpe", list(range(10)), _sharpe)
gen(Metrics, "drawdown", list(range(10)), _mdd)
gen(Metrics, "dsr_trials", list(range(10)), _dsr_props)
gen(Metrics, "dsr_sign", list(range(8)), _dsr_sign)
gen(Metrics, "correlation", list(range(6)), _corr)
gen(Metrics, "clusters", list(range(6)), _clusters)
gen(Metrics, "normal", list(range(4)), _skew)
gen(Metrics, "cagr", [([0.01] * 252, 1.01 ** 252 - 1), ([0.0] * 10, 0.0), ([-0.5, 1.0], 0.0)],
    lambda self, c: self.assertAlmostEqual(mt.cagr(c[0]), c[1], places=6))
gen(Metrics, "normdist", [0.1, 0.5, 0.9], lambda self, p: self.assertAlmostEqual(NormalDist().cdf(NormalDist().inv_cdf(p)), p))


if __name__ == "__main__":
    unittest.main()
