"""Indicators on plain lists. Values before warm-up are None. Each value at i uses data up to i only."""

from __future__ import annotations

import math
from collections import deque
from typing import Sequence

Series = list


def sma(xs: Sequence[float], n: int) -> Series:
    if n < 1:
        raise ValueError("n must be >= 1")
    out: Series = [None] * len(xs)
    s = 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(xs: Sequence[float], n: int) -> Series:
    if n < 1:
        raise ValueError("n must be >= 1")
    out: Series = [None] * len(xs)
    if len(xs) < n:
        return out
    k = 2 / (n + 1)
    e = sum(xs[:n]) / n
    out[n - 1] = e
    for i in range(n, len(xs)):
        e = xs[i] * k + e * (1 - k)
        out[i] = e
    return out


def rsi(xs: Sequence[float], n: int = 14) -> Series:
    """Wilder's RSI."""
    out: Series = [None] * len(xs)
    if len(xs) <= n:
        return out
    gain = loss = 0.0
    for i in range(1, n + 1):
        ch = xs[i] - xs[i - 1]
        gain += max(ch, 0.0)
        loss += max(-ch, 0.0)
    gain, loss = gain / n, loss / n
    out[n] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    for i in range(n + 1, len(xs)):
        ch = xs[i] - xs[i - 1]
        gain = (gain * (n - 1) + max(ch, 0.0)) / n
        loss = (loss * (n - 1) + max(-ch, 0.0)) / n
        out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def rolling_max(xs: Sequence[float], n: int) -> Series:
    out: Series = [None] * len(xs)
    q: deque = deque()
    for i, x in enumerate(xs):
        while q and xs[q[-1]] <= x:
            q.pop()
        q.append(i)
        if q[0] <= i - n:
            q.popleft()
        if i >= n - 1:
            out[i] = xs[q[0]]
    return out


def rolling_min(xs: Sequence[float], n: int) -> Series:
    neg = rolling_max([-x for x in xs], n)
    return [None if v is None else -v for v in neg]


def stdev(xs: Sequence[float], n: int) -> Series:
    out: Series = [None] * len(xs)
    if n < 2:
        raise ValueError("n must be >= 2")
    s = s2 = 0.0
    for i, x in enumerate(xs):
        s += x
        s2 += x * x
        if i >= n:
            old = xs[i - n]
            s -= old
            s2 -= old * old
        if i >= n - 1:
            out[i] = math.sqrt(max(0.0, (s2 - s * s / n) / (n - 1)))
    return out


def atr(high: Sequence[float], low: Sequence[float], close: Sequence[float], n: int = 14) -> Series:
    tr = [high[0] - low[0]] + [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])) for i in range(1, len(close))]
    out: Series = [None] * len(close)
    if len(close) < n:
        return out
    a = sum(tr[:n]) / n
    out[n - 1] = a
    for i in range(n, len(close)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def roc(xs: Sequence[float], n: int) -> Series:
    return [None if i < n or xs[i - n] == 0 else xs[i] / xs[i - n] - 1 for i in range(len(xs))]


def drawdown_from_high(close: Sequence[float], high: Sequence[float], n: int = 5) -> Series:
    """d_t = (close - max(high over the last n bars)) / that max. The dip filter from the Dip Hunter post."""
    top = rolling_max(high, n)
    return [None if t is None or t <= 0 else (c - t) / t for c, t in zip(close, top)]
