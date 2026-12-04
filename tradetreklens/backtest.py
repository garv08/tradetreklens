"""Long-or-flat daily backtest: signal at the close of bar i, fill at the open of bar i+1. Optional take-profit,
stop and maximum hold are checked intrabar on later bars. Costs are per side in basis points (India delivery
charges are about 12 bps a side: STT 0.1%, stamp, exchange, SEBI and GST)."""

from __future__ import annotations

from dataclasses import dataclass, field

INDIA_COST_BPS = 12.0
SLIPPAGE_BPS = 5.0


@dataclass
class Result:
    returns: list = field(default_factory=list)  # one per bar after the first, close-to-close on equity
    trades: list = field(default_factory=list)
    equity: list = field(default_factory=list)
    exposure: float = 0.0


def run(bars: list[dict], entry: list, exit_: list, cost_bps: float = INDIA_COST_BPS, slip_bps: float = SLIPPAGE_BPS,
        tp: float | None = None, stop: float | None = None, max_hold: int | None = None) -> Result:
    """entry/exit are booleans per bar (decided at that bar's close)."""
    n = len(bars)
    if len(entry) != n or len(exit_) != n:
        raise ValueError("entry and exit must match the bars")
    side = (cost_bps + slip_bps) / 1e4
    eq, pos, entry_px, entry_i = 1.0, False, 0.0, -1
    pending_buy = pending_sell = False
    out = Result()
    held = 0
    if n > 1 and entry[0]:
        pending_buy = True
    for i in range(1, n):
        o, h, lo, c, pc = bars[i]["open"], bars[i]["high"], bars[i]["low"], bars[i]["close"], bars[i - 1]["close"]
        start = eq
        if pending_buy and not pos:
            pos, entry_px, entry_i = True, o, i
            eq *= 1 - side
            ref = o  # mark today's move from the fill price
            pending_buy = False
        elif pos:
            ref = pc
        if pos and pending_sell:
            eq *= (o / ref) * (1 - side)
            out.trades.append(_trade(bars, entry_i, i, entry_px, o, "signal"))
            pos, pending_sell = False, False
        elif pos:
            exit_px = None
            why = ""
            if stop is not None and lo <= entry_px * (1 - stop):
                exit_px, why = min(o, entry_px * (1 - stop)), "stop"
            elif tp is not None and h >= entry_px * tp:
                exit_px, why = max(o, entry_px * tp), "target"
            elif max_hold is not None and i - entry_i >= max_hold:
                exit_px, why = c, "time"
            if exit_px is not None:
                eq *= (exit_px / ref) * (1 - side)
                out.trades.append(_trade(bars, entry_i, i, entry_px, exit_px, why))
                pos = False
            else:
                eq *= c / ref
        if pos:
            held += 1
            if exit_[i]:
                pending_sell = True
        elif entry[i] and i < n - 1:
            pending_buy = True
        out.returns.append(eq / start - 1)
        out.equity.append(eq)
    if pos:
        out.trades.append(_trade(bars, entry_i, n - 1, entry_px, bars[-1]["close"], "open"))
    out.exposure = held / max(1, n - 1)
    return out


def _trade(bars, i, j, px_in, px_out, why):
    return {"entry": bars[i]["time"], "exit": bars[j]["time"], "entry_px": round(px_in, 4), "exit_px": round(px_out, 4),
            "ret": round(px_out / px_in - 1, 6), "bars": j - i, "reason": why}
