"""Dip Hunter: the "下跌猎手" system from the TGweb3333 post, rebuilt for NSE daily bars and paper money.

Rules, as published:
  1 dip filter    d_t = (close - 5-day high) / 5-day high; a name joins the watch pool when d_t <= -8%
  2 ladder        limit buys placed below the close, each rung `step` lower than the one before
  3 average cost  quantity-weighted average of every filled rung
  4 take profit   sell in tranches at 1.05x, 1.08x and 1.12x the average cost
  5 position cap  one name's cost may not exceed 25% of the book's equity

The original never cuts a loss: it holds and waits. This simulation does the same by default, and reports what that
costs: positions still under water ("bags"), the deepest unrealised loss and the capital they lock. A win rate that
counts only closed lots looks perfect while bags pile up; the dashboard shows both. Not advice, no broker.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tradetreklens import indicators as ind

COST = 0.0017  # per side: India delivery charges plus slippage, ~17 bps


@dataclass
class Config:
    window: int = 5
    dip: float = 0.08
    rungs: int = 4
    step: float = 0.02
    rung_growth: float = 1.0  # size of each rung vs the previous (1.0 = equal)
    targets: tuple = (1.05, 1.08, 1.12)
    cap: float = 0.25
    order_days: int = 5  # ladder orders expire after this many sessions
    stop: float | None = None  # None = the original's "never cut a loss"
    capital: float = 1_000_000.0


def dip(close: list, high: list, window: int = 5) -> list:
    return ind.drawdown_from_high(close, high, window)


def ladder(price: float, rungs: int, step: float, budget: float, growth: float = 1.0) -> list[dict]:
    """Rung prices price*(1-step)^k for k=1..rungs, budget split by weights growth^k, whole shares only."""
    if price <= 0 or rungs < 1 or not 0 < step < 1 or budget <= 0 or growth <= 0:
        return []
    weights = [growth ** k for k in range(rungs)]
    total = sum(weights)
    out = []
    for k in range(rungs):
        px = round(price * (1 - step) ** (k + 1), 2)
        qty = int(budget * weights[k] / total // px)
        if qty > 0:
            out.append({"rung": k + 1, "price": px, "qty": qty})
    return out


def avg_cost(fills: list[tuple[float, float]]) -> float:
    qty = sum(q for _, q in fills)
    return sum(p * q for p, q in fills) / qty if qty else 0.0


def tranches(qty: int, n: int) -> list[int]:
    """Split qty into n whole tranches, the remainder going to the last."""
    if n < 1 or qty < 0:
        return []
    base = qty // n
    out = [base] * n
    out[-1] += qty - base * n
    return out


@dataclass
class Position:
    symbol: str
    fills: list = field(default_factory=list)  # (price, qty)
    qty: int = 0
    cost: float = 0.0
    targets_left: list = field(default_factory=list)  # [(price, qty)]
    opened: str = ""
    worst: float = 0.0  # deepest unrealised return seen


@dataclass
class Book:
    cash: float
    positions: dict = field(default_factory=dict)
    orders: list = field(default_factory=list)  # dicts: symbol, price, qty, expires (index)
    closed: list = field(default_factory=list)  # realised lots: symbol, entry, exit, ret, pnl
    equity: list = field(default_factory=list)
    log: list = field(default_factory=list)


def simulate(data: dict[str, list[dict]], cfg: Config | None = None) -> dict:
    """Walk every symbol day by day on a shared calendar. Orders placed at a close fill from the next bar."""
    cfg = cfg or Config()
    days = sorted({b["time"] for bars in data.values() for b in bars})
    idx = {s: {b["time"]: i for i, b in enumerate(bars)} for s, bars in data.items()}
    dd = {s: dip([b["close"] for b in bars], [b["high"] for b in bars], cfg.window) for s, bars in data.items()}
    book = Book(cash=cfg.capital)
    last_close: dict[str, float] = {}
    for t, day in enumerate(days):
        today = {s: data[s][idx[s][day]] for s in data if day in idx[s]}
        # 1) fill resting ladder orders
        keep = []
        for o in book.orders:
            bar = today.get(o["symbol"])
            if bar is None or t > o["expires"]:
                if t <= o["expires"]:
                    keep.append(o)
                continue
            if bar["low"] <= o["price"]:
                px = min(o["price"], bar["open"])
                need = px * o["qty"] * (1 + COST)
                if need <= book.cash:
                    book.cash -= need
                    _add_fill(book, o["symbol"], px, o["qty"], day, cfg)
                    book.log.append({"day": day, "event": "fill", "symbol": o["symbol"], "price": round(px, 2), "qty": o["qty"]})
            else:
                keep.append(o)
        book.orders = keep
        # 2) take profit in tranches, optional stop
        for s, pos in list(book.positions.items()):
            bar = today.get(s)
            if bar is None or pos.qty <= 0:
                continue
            ac = pos.cost / pos.qty
            pos.worst = min(pos.worst, bar["low"] / ac - 1)
            if cfg.stop is not None and bar["low"] <= ac * (1 - cfg.stop):
                _sell(book, s, pos, min(bar["open"], ac * (1 - cfg.stop)), pos.qty, day, "stop")
                continue
            for target in list(pos.targets_left):
                tp, q = target
                if bar["high"] >= tp and q > 0:
                    _sell(book, s, pos, max(tp, bar["open"]), min(q, pos.qty), day, "target")
                    pos.targets_left.remove(target)
            if pos.qty <= 0:
                book.positions.pop(s, None)
        # 3) new ladders on names that just dipped, within the cap
        eq = _equity(book, {s: b["close"] for s, b in today.items()}, last_close)
        for s, bar in today.items():
            i = idx[s][day]
            d = dd[s][i]
            if d is None or d > -cfg.dip or any(o["symbol"] == s for o in book.orders):
                continue
            held = book.positions[s].cost if s in book.positions else 0.0
            room = min(cfg.cap * eq - held, book.cash)
            plan = ladder(bar["close"], cfg.rungs, cfg.step, room, cfg.rung_growth)
            for r in plan:
                book.orders.append({"symbol": s, "price": r["price"], "qty": r["qty"], "expires": t + cfg.order_days, "placed": day})
            if plan:
                book.log.append({"day": day, "event": "ladder", "symbol": s, "dip": round(d, 4), "rungs": len(plan)})
        for s, b in today.items():
            last_close[s] = b["close"]
        book.equity.append({"time": day, "equity": round(_equity(book, {}, last_close), 2)})
    return _report(book, data, dd, cfg, last_close)


def _add_fill(book: Book, s: str, px: float, qty: int, day: str, cfg: Config) -> None:
    pos = book.positions.get(s) or Position(s, opened=day)
    pos.fills.append((px, qty))
    pos.qty += qty
    pos.cost += px * qty
    ac = pos.cost / pos.qty
    pos.targets_left = [(round(ac * m, 2), q) for m, q in zip(cfg.targets, tranches(pos.qty, len(cfg.targets)))]
    book.positions[s] = pos


def _sell(book: Book, s: str, pos: Position, px: float, qty: int, day: str, why: str) -> None:
    ac = pos.cost / pos.qty
    book.cash += px * qty * (1 - COST)
    pnl = (px * (1 - COST) - ac * (1 + COST)) * qty
    book.closed.append({"symbol": s, "entry": pos.opened, "exit": day, "avg_cost": round(ac, 2), "price": round(px, 2), "qty": qty,
                        "ret": round(px / ac - 1, 4), "pnl": round(pnl, 2), "reason": why})
    pos.qty -= qty
    pos.cost = ac * pos.qty
    book.log.append({"day": day, "event": why, "symbol": s, "price": round(px, 2), "qty": qty})


def _equity(book: Book, prices: dict, last: dict) -> float:
    v = book.cash
    for s, p in book.positions.items():
        v += p.qty * prices.get(s, last.get(s, p.cost / p.qty if p.qty else 0))
    return v


def _report(book: Book, data, dd, cfg: Config, last_close: dict) -> dict:
    wins = [c for c in book.closed if c["pnl"] > 0]
    bags = []
    for s, p in book.positions.items():
        if p.qty <= 0:
            continue
        ac = p.cost / p.qty
        px = last_close.get(s, ac)
        bags.append({"symbol": s, "qty": p.qty, "avg_cost": round(ac, 2), "price": round(px, 2), "unrealised": round(px / ac - 1, 4),
                     "worst": round(p.worst, 4), "since": p.opened, "locked": round(p.qty * px, 2)})
    bags.sort(key=lambda b: b["unrealised"])
    eq = [e["equity"] for e in book.equity]
    peak, mdd = cfg.capital, 0.0
    for v in eq:
        peak = max(peak, v)
        mdd = max(mdd, 1 - v / peak)
    final = eq[-1] if eq else cfg.capital
    watch = []
    for s, bars in data.items():
        d = dd[s][-1] if dd[s] else None
        if d is not None and d <= -cfg.dip:
            watch.append({"symbol": s, "dip": round(d, 4), "close": bars[-1]["close"],
                          "ladder": ladder(bars[-1]["close"], cfg.rungs, cfg.step, cfg.cap * final, cfg.rung_growth)})
    watch.sort(key=lambda w: w["dip"])
    return {
        "config": {k: getattr(cfg, k) for k in ("window", "dip", "rungs", "step", "targets", "cap", "order_days", "stop", "capital")},
        "closed": len(book.closed), "wins": len(wins), "losses": len(book.closed) - len(wins),
        "win_rate": round(len(wins) / len(book.closed), 4) if book.closed else None,
        "realised": round(sum(c["pnl"] for c in book.closed), 2),
        "final_equity": round(final, 2), "return": round(final / cfg.capital - 1, 4), "max_drawdown": round(mdd, 4),
        "bags": bags, "bag_count": len(bags), "underwater": sum(1 for b in bags if b["unrealised"] < 0),
        "locked": round(sum(b["locked"] for b in bags), 2), "worst_bag": min((b["worst"] for b in bags), default=0.0),
        "watch": watch, "equity": book.equity, "recent": book.closed[-12:], "log": book.log[-40:],
    }
