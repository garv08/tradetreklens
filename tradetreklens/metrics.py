"""Performance metrics and the Deflated Sharpe Ratio (Bailey and López de Prado, 2014). Stdlib only."""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Sequence

PERIODS = 252
_N = NormalDist()
EULER = 0.5772156649015329


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def std(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def sharpe(returns: Sequence[float], periods: int = PERIODS) -> float:
    """Annualised Sharpe of per-period returns (risk-free 0). Flat series give 0."""
    s = std(returns)
    if s <= 1e-12:
        return 0.0
    return mean(returns) / s * math.sqrt(periods)


def equity(returns: Sequence[float], start: float = 1.0) -> list[float]:
    out, e = [], start
    for r in returns:
        e *= 1 + r
        out.append(e)
    return out


def max_drawdown(returns: Sequence[float]) -> float:
    peak, worst, e = 1.0, 0.0, 1.0
    for r in returns:
        e *= 1 + r
        peak = max(peak, e)
        worst = max(worst, 1 - e / peak)
    return worst


def cagr(returns: Sequence[float], periods: int = PERIODS) -> float:
    if not returns:
        return 0.0
    growth = equity(returns)[-1]
    if growth <= 0:
        return -1.0
    return growth ** (periods / len(returns)) - 1


def calmar(returns: Sequence[float]) -> float:
    dd = max_drawdown(returns)
    return cagr(returns) / dd if dd > 1e-9 else 0.0


def skew_kurt(xs: Sequence[float]) -> tuple[float, float]:
    n = len(xs)
    if n < 3:
        return 0.0, 3.0
    m = mean(xs)
    m2 = sum((x - m) ** 2 for x in xs) / n
    if m2 <= 0:
        return 0.0, 3.0
    m3 = sum((x - m) ** 3 for x in xs) / n
    m4 = sum((x - m) ** 4 for x in xs) / n
    return m3 / m2 ** 1.5, m4 / m2 ** 2


def expected_max_sharpe(trial_sharpes: Sequence[float]) -> float:
    """Expected maximum per-period Sharpe among N independent trials with zero true edge."""
    n = len(trial_sharpes)
    if n < 2:
        return 0.0
    sd = std(trial_sharpes)
    a = _N.inv_cdf(1 - 1 / n)
    b = _N.inv_cdf(1 - 1 / (n * math.e))
    return sd * ((1 - EULER) * a + EULER * b)


def deflated_sharpe(returns: Sequence[float], trial_sharpes: Sequence[float]) -> float:
    """Probability that the true per-period Sharpe exceeds the best expected by luck across the trials."""
    t = len(returns)
    s = std(returns)
    if t < 3 or s <= 1e-12:
        return 0.0
    sr = mean(returns) / s
    sr0 = expected_max_sharpe(trial_sharpes)
    g3, g4 = skew_kurt(returns)
    denom = 1 - g3 * sr + (g4 - 1) / 4 * sr * sr
    if denom <= 0:
        return 0.0
    return _N.cdf((sr - sr0) * math.sqrt(t - 1) / math.sqrt(denom))


def correlation(a: Sequence[float], b: Sequence[float]) -> float:
    n = min(len(a), len(b))
    if n < 3:
        return 0.0
    a, b = a[-n:], b[-n:]
    ma, mb = mean(a), mean(b)
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def effective_trials(series: list[Sequence[float]], threshold: float = 0.7) -> tuple[list[float], list[int]]:
    """Greedy correlation clustering: variants of one idea (corr > threshold) count once.

    Returns (per-period Sharpe of each cluster's first member, cluster label of every series)."""
    labels = [-1] * len(series)
    heads: list[int] = []
    for i, s in enumerate(series):
        for c, h in enumerate(heads):
            if correlation(s, series[h]) > threshold:
                labels[i] = c
                break
        else:
            labels[i] = len(heads)
            heads.append(i)
    srs = []
    for h in heads:
        sd = std(series[h])
        srs.append(mean(series[h]) / sd if sd > 1e-12 else 0.0)
    return srs, labels
