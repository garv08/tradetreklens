"""The robustness gate: a strategy is a survivor only if it passes all seven tests.

Ported from roan-maverick/ai-trading-strategy-agents (MIT), src/atsa/backtest/gate.py, to plain Python and Indian
delivery costs. Tests:
  1 trades          enough trades to mean anything
  2 sharpe_is       Sharpe on the first 70% of history
  3 sharpe_oos      Sharpe on the last 30%, never used to pick anything
  4 drawdown        maximum drawdown cap
  5 walk_forward    positive Sharpe in most of five consecutive slices
  6 cost_stress     still positive at 2x costs and slippage
  7 deflated_sharpe DSR against every independent idea tried on that symbol (multiple-testing control)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from tradetreklens import backtest, metrics
from tradetreklens.agents import signals

TESTS = ("trades", "sharpe_is", "sharpe_oos", "drawdown", "walk_forward", "cost_stress", "deflated_sharpe")
LABELS = {"trades": "Enough trades", "sharpe_is": "In-sample Sharpe", "sharpe_oos": "Out-of-sample Sharpe", "drawdown": "Drawdown cap",
          "walk_forward": "Walk-forward", "cost_stress": "2x costs", "deflated_sharpe": "Deflated Sharpe"}


@dataclass
class GateConfig:
    min_trades: int = 15
    min_sharpe_is: float = 0.5
    min_sharpe_oos: float = 0.5
    max_drawdown: float = 0.35
    min_wf_positive: float = 0.6
    min_stress_sharpe: float = 0.0
    min_dsr: float = 0.9
    oos_share: float = 0.3
    wf_slices: int = 5


@dataclass
class Evaluation:
    symbol: str
    strategy: dict
    full: dict = field(default_factory=dict)
    in_sample: dict = field(default_factory=dict)
    out_of_sample: dict = field(default_factory=dict)
    wf_positive: float = 0.0
    stress_sharpe: float = 0.0
    dsr: float = 0.0
    checks: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)
    passed: bool = False
    score: float = 0.0
    cluster: int = -1
    returns: list = field(default_factory=list)
    trades: list = field(default_factory=list)
    error: str = ""

    def public(self) -> dict:
        d = asdict(self)
        d.pop("returns")
        d["trades"] = len(self.trades)
        return d


def _stats(returns: list, trades: int | None = None) -> dict:
    out = {"sharpe": round(metrics.sharpe(returns), 4), "max_drawdown": round(metrics.max_drawdown(returns), 4),
           "cagr": round(metrics.cagr(returns), 4), "calmar": round(metrics.calmar(returns), 4)}
    if trades is not None:
        out["trades"] = trades
    return out


def evaluate(symbol: str, strategy: dict, bars: list[dict], cfg: GateConfig | None = None) -> Evaluation:
    cfg = cfg or GateConfig()
    ev = Evaluation(symbol, strategy)
    try:
        entry, exit_, opts = signals(strategy, bars)
        res = backtest.run(bars, entry, exit_, **opts)
        stress = backtest.run(bars, entry, exit_, cost_bps=2 * backtest.INDIA_COST_BPS, slip_bps=2 * backtest.SLIPPAGE_BPS, **opts)
    except (ValueError, KeyError, ZeroDivisionError) as exc:
        ev.error = str(exc)
        return ev
    r = res.returns
    cut = int(len(r) * (1 - cfg.oos_share))
    ev.returns, ev.trades = r, res.trades
    ev.full = _stats(r, len(res.trades))
    ev.in_sample, ev.out_of_sample = _stats(r[:cut]), _stats(r[cut:])
    size = max(1, len(r) // cfg.wf_slices)
    slices = [r[i * size:(i + 1) * size] for i in range(cfg.wf_slices)]
    ev.wf_positive = round(sum(1 for s in slices if metrics.sharpe(s) > 0) / cfg.wf_slices, 4)
    ev.stress_sharpe = round(metrics.sharpe(stress.returns), 4)
    return ev


def raw_score(ev: Evaluation) -> float:
    if ev.error or not ev.full:
        return -99.0
    oos = ev.out_of_sample.get("sharpe", 0.0)
    ins = min(ev.in_sample.get("sharpe", 0.0), 3.0)
    cal = max(-3.0, min(3.0, ev.full.get("calmar", 0.0)))
    return (0.5 * oos + 0.3 * ins + 0.2 * cal) * (0.5 + 0.5 * ev.wf_positive)


def apply(evals: list[Evaluation], cfg: GateConfig | None = None) -> list[Evaluation]:
    """Score and pass/fail every evaluation of one symbol. DSR uses that symbol's independent ideas."""
    cfg = cfg or GateConfig()
    valid = [e for e in evals if not e.error and len(e.returns) > 10]
    trial_srs, labels = metrics.effective_trials([e.returns for e in valid]) if valid else ([], [])
    for e, lab in zip(valid, labels):
        e.cluster = lab
    for ev in evals:
        if ev.error or len(ev.returns) <= 10:
            ev.passed, ev.score = False, -99.0
            ev.reasons = ev.reasons or [f"error: {ev.error or 'too little history'}"]
            ev.checks = {t: False for t in TESTS}
            continue
        ev.dsr = round(metrics.deflated_sharpe(ev.returns, trial_srs), 4)
        f, i, o = ev.full, ev.in_sample, ev.out_of_sample
        ev.checks = {
            "trades": f["trades"] >= cfg.min_trades,
            "sharpe_is": i["sharpe"] >= cfg.min_sharpe_is,
            "sharpe_oos": o["sharpe"] >= cfg.min_sharpe_oos,
            "drawdown": f["max_drawdown"] <= cfg.max_drawdown,
            "walk_forward": ev.wf_positive >= cfg.min_wf_positive,
            "cost_stress": ev.stress_sharpe > cfg.min_stress_sharpe,
            "deflated_sharpe": ev.dsr >= cfg.min_dsr,
        }
        why = {
            "trades": f"too few trades ({f['trades']} < {cfg.min_trades})",
            "sharpe_is": f"in-sample Sharpe {i['sharpe']:.2f} < {cfg.min_sharpe_is}",
            "sharpe_oos": f"out-of-sample Sharpe {o['sharpe']:.2f} < {cfg.min_sharpe_oos}",
            "drawdown": f"max drawdown {f['max_drawdown']:.0%} > {cfg.max_drawdown:.0%}",
            "walk_forward": f"walk-forward: only {ev.wf_positive:.0%} of slices positive",
            "cost_stress": f"dies at 2x costs (Sharpe {ev.stress_sharpe:.2f})",
            "deflated_sharpe": f"deflated Sharpe {ev.dsr:.2f} < {cfg.min_dsr} (likely luck)",
        }
        ev.reasons = [why[t] for t in TESTS if not ev.checks[t]]
        ev.passed = not ev.reasons
        ev.score = round(raw_score(ev) * max(ev.dsr, 0.0), 4)
    return evals


def funnel(evals: list[Evaluation]) -> list[dict]:
    """How many strategies are still alive after each test, in order (the tornado's rings)."""
    alive = [e for e in evals if not e.error]
    out = [{"test": "tried", "label": "Ideas backtested", "remaining": len(evals)}]
    for t in TESTS:
        alive = [e for e in alive if e.checks.get(t)]
        out.append({"test": t, "label": LABELS[t], "remaining": len(alive)})
    return out


def first_failure(ev: Evaluation) -> str:
    for t in TESTS:
        if not ev.checks.get(t):
            return t
    return ""
