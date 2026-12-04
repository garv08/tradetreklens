"""Helpers: one unittest method per case, and synthetic bars."""

from __future__ import annotations

import random
from datetime import date, timedelta


def gen(cls, prefix, items, check):
    for i, item in enumerate(items):
        def method(self, item=item):
            check(self, item)
        method.__doc__ = f"{prefix} #{i}: {str(item)[:90]}"
        setattr(cls, f"test_{prefix}_{i:03d}", method)


def walk(seed, n=300, drift=0.0003, vol=0.015, start=100.0):
    rng = random.Random(seed)
    out, p, d = [], start, date(2022, 1, 3)
    for _ in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        o = p * (1 + rng.gauss(0, 0.004))
        c = max(1.0, p * (1 + drift + rng.gauss(0, vol)))
        out.append({"time": d.isoformat(), "open": o, "high": max(o, c) * (1 + abs(rng.gauss(0, 0.005))),
                    "low": min(o, c) * (1 - abs(rng.gauss(0, 0.005))), "close": c, "volume": 1000})
        p = c
        d += timedelta(days=1)
    return out


def path_bars(closes, start=date(2024, 1, 1), spread=0.0):
    out, d = [], start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append({"time": d.isoformat(), "open": c, "high": c * (1 + spread), "low": c * (1 - spread), "close": c, "volume": 1})
        d += timedelta(days=1)
    return out
