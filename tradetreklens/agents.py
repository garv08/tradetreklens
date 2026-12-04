"""Strategy families and the research agents that propose them (after roan-maverick/ai-trading-strategy-agents, MIT).

No language model is needed: each agent proposes parameter sets for its family from a market brief (trend,
volatility, how often the stock dips), deterministically from a seed. An evolver mutates the leaders. A strategy
is a plain dict: {"id", "family", "params", "agent"}, so winners can be written to JSON and read by any bot.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

from tradetreklens import indicators as ind

FAMILIES = ("momentum", "mean_reversion", "breakout", "trend", "volatility", "dip_hunter")

SPACE = {
    "momentum": {"lookback": (20, 40, 60, 90, 120), "threshold": (0.0, 0.03, 0.06, 0.1), "filter": (50, 100, 200)},
    "mean_reversion": {"period": (2, 3, 5, 7, 14), "low": (5, 10, 20, 30), "high": (50, 60, 70, 80)},
    "breakout": {"enter": (20, 40, 55, 100), "exit": (10, 20, 30)},
    "trend": {"fast": (5, 10, 20, 30, 50), "slow": (50, 100, 150, 200)},
    "volatility": {"period": (20, 30), "width": (1.5, 2.0, 2.5), "squeeze": (0.04, 0.06, 0.08, 0.1)},
    "dip_hunter": {"window": (5,), "dip": (0.05, 0.08, 0.1, 0.12), "tp": (1.05, 1.08, 1.1, 1.12), "max_hold": (20, 40, 60)},
}


def strategy_id(family: str, params: dict) -> str:
    raw = family + json.dumps(params, sort_keys=True)
    return f"{family}-{hashlib.sha1(raw.encode()).hexdigest()[:8]}"


def make(family: str, params: dict, agent: str | None = None) -> dict:
    if family not in FAMILIES:
        raise ValueError(f"unknown family {family}")
    for k in SPACE[family]:
        if k not in params:
            raise ValueError(f"{family} needs {k}")
    return {"id": strategy_id(family, params), "family": family, "params": dict(params), "agent": agent or family}


def signals(strategy: dict, bars: list[dict]) -> tuple[list, list, dict]:
    """(entry, exit, backtest options) for one strategy. Every value at bar i uses bars up to i."""
    f, p = strategy["family"], strategy["params"]
    c = [b["close"] for b in bars]
    h = [b["high"] for b in bars]
    lo = [b["low"] for b in bars]
    n = len(bars)
    entry, exit_ = [False] * n, [False] * n
    opts: dict = {}
    if f == "momentum":
        r, m = ind.roc(c, p["lookback"]), ind.sma(c, p["filter"])
        for i in range(n):
            if r[i] is not None and m[i] is not None:
                entry[i] = r[i] > p["threshold"] and c[i] > m[i]
                exit_[i] = r[i] < 0 or c[i] < m[i]
    elif f == "mean_reversion":
        r = ind.rsi(c, p["period"])
        for i in range(n):
            if r[i] is not None:
                entry[i] = r[i] < p["low"]
                exit_[i] = r[i] > p["high"]
    elif f == "breakout":
        up, dn = ind.rolling_max(h, p["enter"]), ind.rolling_min(lo, p["exit"])
        for i in range(1, n):
            if up[i - 1] is not None:
                entry[i] = c[i] > up[i - 1]
            if dn[i - 1] is not None:
                exit_[i] = c[i] < dn[i - 1]
    elif f == "trend":
        if p["fast"] >= p["slow"]:
            raise ValueError("fast must be below slow")
        a, b = ind.ema(c, p["fast"]), ind.ema(c, p["slow"])
        for i in range(n):
            if a[i] is not None and b[i] is not None:
                entry[i] = a[i] > b[i]
                exit_[i] = a[i] < b[i]
    elif f == "volatility":
        m, s = ind.sma(c, p["period"]), ind.stdev(c, p["period"])
        width = [None if m[i] is None or s[i] is None or m[i] == 0 else 2 * p["width"] * s[i] / m[i] for i in range(n)]
        for i in range(1, n):
            if m[i] is None or width[i - 1] is None:
                continue
            entry[i] = width[i - 1] < p["squeeze"] and c[i] > m[i] + p["width"] * s[i]
            exit_[i] = c[i] < m[i]
    elif f == "dip_hunter":
        d = ind.drawdown_from_high(c, h, p["window"])
        for i in range(n):
            entry[i] = d[i] is not None and d[i] <= -p["dip"]
        opts = {"tp": p["tp"], "max_hold": p["max_hold"]}
    return entry, exit_, opts


# ---------------------------------------------------------------- analyst brief and agents

def brief(bars: list[dict]) -> dict:
    """Pure statistics, no model: trend, volatility and how often the stock dips 8% under its 5-day high."""
    c = [b["close"] for b in bars]
    h = [b["high"] for b in bars]
    if len(c) < 210:
        return {"trend": 0.0, "vol": 0.0, "dip_rate": 0.0, "regime": "unknown"}
    s200 = ind.sma(c, 200)[-1]
    rets = [c[i] / c[i - 1] - 1 for i in range(len(c) - 120, len(c))]
    vol = (sum(r * r for r in rets) / len(rets)) ** 0.5 * 252 ** 0.5
    d = ind.drawdown_from_high(c, h, 5)
    dips = sum(1 for x in d[-500:] if x is not None and x <= -0.08)
    trend = c[-1] / s200 - 1 if s200 else 0.0
    regime = "uptrend" if trend > 0.03 else "downtrend" if trend < -0.03 else "range"
    return {"trend": round(trend, 4), "vol": round(vol, 4), "dip_rate": round(dips / min(500, len(d)), 4), "regime": regime}


@dataclass
class Agent:
    name: str
    family: str
    state: str = "sleeping"
    ideas: int = 0
    last: str = ""
    tokens: int = 0  # always 0: rule-based agents use no model tokens; kept so the board matches LLM swarms
    history: list = field(default_factory=list)

    def propose(self, b: dict, rng: random.Random, k: int = 6) -> list[dict]:
        """k distinct parameter sets for this agent's family, biased by the brief."""
        space = SPACE[self.family]
        weight = 1.0
        if self.family in ("momentum", "trend", "breakout") and b.get("regime") == "uptrend":
            weight = 1.5
        if self.family in ("mean_reversion", "dip_hunter") and b.get("dip_rate", 0) > 0.02:
            weight = 1.5
        k = max(1, int(round(k * weight)))
        seen, out = set(), []
        for _ in range(k * 6):
            params = {key: rng.choice(vals) for key, vals in space.items()}
            if self.family == "trend" and params["fast"] >= params["slow"]:
                continue
            s = make(self.family, params, self.name)
            if s["id"] not in seen:
                seen.add(s["id"])
                out.append(s)
            if len(out) >= k:
                break
        self.ideas += len(out)
        self.last = out[-1]["id"] if out else ""
        return out


def default_agents() -> list[Agent]:
    names = {"momentum": "Momentum Hunter", "mean_reversion": "Reversion Scout", "breakout": "Breakout Watcher",
             "trend": "Trend Rider", "volatility": "Squeeze Spotter", "dip_hunter": "Dip Hunter"}
    return [Agent(names[f], f) for f in FAMILIES]


def evolve(leaders: list[dict], rng: random.Random, k: int = 6) -> list[dict]:
    """Neighbours of the leaders: one parameter moved to an adjacent value in its grid."""
    out, seen = [], {s["id"] for s in leaders}
    for s in leaders:
        space = SPACE[s["family"]]
        for _ in range(4):
            key = rng.choice(list(space))
            vals = space[key]
            i = vals.index(s["params"][key]) if s["params"][key] in vals else 0
            j = min(len(vals) - 1, max(0, i + rng.choice((-1, 1))))
            params = dict(s["params"], **{key: vals[j]})
            if s["family"] == "trend" and params["fast"] >= params["slow"]:
                continue
            child = make(s["family"], params, "Evolver")
            if child["id"] not in seen:
                seen.add(child["id"])
                out.append(child)
                break
        if len(out) >= k:
            break
    return out
