"""Dashboard snapshot: four sides of the square, the gate tornado in the middle, and the panels below.

Built only from data/last_run.json and the memory journal; nothing is fetched here. Missing parts say so.
"""

from __future__ import annotations

import math
from pathlib import Path

from tradetreklens import gate, memory
from tradetreklens.research import load_json, paths

SCHEMA = "tradetreklens/snapshot@1"
SIDES = ("top", "right", "bottom", "left")
DISCLAIMER = "Paper only · not a broker · not advice. Strategies that pass the gate are hypotheses about past data, not picks."


def card(side: str, cid: str, title: str, value: str, sub: str = "", detail: str = "", tone: str = "neutral",
         weight: float = 0.5, ok: bool = True) -> dict:
    w = 0.05 if not isinstance(weight, (int, float)) or math.isnan(weight) else max(0.05, min(1.0, float(weight)))
    return {"id": cid, "side": side, "title": title, "value": value, "sub": sub, "detail": detail,
            "tone": tone if tone in ("up", "down", "neutral") else "neutral", "weight": w, "ok": ok}


def pct(x, digits: int = 1, sign: bool = True) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x * 100:+.{digits}f}%" if sign else f"{x * 100:.{digits}f}%"


def _market(run: dict) -> list[dict]:
    idx = run.get("index") or []
    briefs = list((run.get("briefs") or {}).values())
    name = "Demo index" if run.get("source") == "demo" else "Nifty 50"
    cards = []
    if len(idx) >= 2:
        first, last = idx[0]["close"], idx[-1]["close"]
        chg = last / first - 1
        cards.append(card("top", "nifty", f"{name} · 1y", pct(chg), f"close {last:,.0f}", f"Index bars to {idx[-1]['time']}.",
                          "up" if chg >= 0 else "down", abs(chg) * 3 + 0.2))
        tail = [b["close"] for b in idx[-21:]]
        m20 = tail[-1] / tail[0] - 1 if len(tail) > 1 else 0.0
        cards.append(card("top", "nifty20", f"{name} · 20 sessions", pct(m20), "momentum", "Index change over the last 20 sessions.",
                          "up" if m20 >= 0 else "down", abs(m20) * 8 + 0.2))
    else:
        cards += [card("top", "nifty", "Nifty 50", "—", "no index bars", "The provider gave no index series.", ok=False, weight=0.1),
                  card("top", "nifty20", "Nifty · 20 sessions", "—", "no index bars", ok=False, weight=0.1)]
    if briefs:
        up = sum(1 for b in briefs if b.get("regime") == "uptrend")
        down = sum(1 for b in briefs if b.get("regime") == "downtrend")
        cards.append(card("top", "breadth", "Above 200-DMA", f"{up}/{len(briefs)}", f"{down} in downtrend",
                          "Names more than 3% above their 200-session average.", "up" if up * 2 >= len(briefs) else "down", up / len(briefs)))
        vols = sorted(b.get("vol", 0) for b in briefs)
        med = vols[len(vols) // 2]
        cards.append(card("top", "vol", "Median volatility", pct(med, 0, False), "annualised, 120 sessions",
                          "Across the universe.", "down" if med > 0.35 else "neutral", min(1, med / 0.6)))
        dips = sum(b.get("dip_rate", 0) for b in briefs) / len(briefs)
        cards.append(card("top", "diprate", "Dip frequency", pct(dips, 1, False), "days 8% under the 5-day high",
                          "How often names hand the Dip Hunter a signal.", "neutral", min(1, dips * 10 + 0.1)))
    else:
        cards += [card("top", c, t, "—", "no run yet", ok=False, weight=0.1) for c, t in (("breadth", "Above 200-DMA"), ("vol", "Median volatility"), ("diprate", "Dip frequency"))]
    return cards


def _survivors(run: dict) -> list[dict]:
    rows = run.get("survivors") or []
    cards = [card("right", f"s{i}", f"Hypothesis · {w['symbol']} {w['family'].replace('_', ' ')}", f"{w['sharpe_oos']:.2f}",
                  f"OOS Sharpe on past data · DSR {w['dsr']:.2f} · {w['trades']} trades",
                  f"{w['id']} by {w.get('agent') or w['family']} passed all seven tests on data to {w.get('last_validated')}. "
                  "A hypothesis to test forward, not a pick or advice.",
                  "up", min(1, w["dsr"]), True) for i, w in enumerate(rows[:5])]
    for d in (run.get("demoted") or [])[: 5 - len(cards)]:
        cards.append(card("right", f"d{len(cards)}", f"{d['symbol']} · demoted", d["family"].replace("_", " "), d.get("reason", ""),
                          "Failed its re-test on fresh data.", "down", 0.3))
    while len(cards) < 5:
        cards.append(card("right", f"s{len(cards)}", "Survivor slot", "—", "nothing passed all seven tests",
                          "An empty slot is an answer: on this data no idea beat luck.", ok=False, weight=0.08))
    return cards


def _dip(run: dict) -> list[dict]:
    d = run.get("dip")
    if not d:
        return [card("bottom", f"dip{i}", "Dip Hunter", "—", "no run yet", ok=False, weight=0.1) for i in range(5)]
    wr = d.get("win_rate")
    return [
        card("bottom", "winrate", "Closed lots won", "—" if wr is None else pct(wr, 0, False), "losers are never sold, so never counted",
             f"{d['wins']} won, {d['losses']} lost. Counts only closed lots; the open bags are where the losses sit.", "neutral", wr or 0.1),
        card("bottom", "bags", "Bags under water", f"{d['underwater']}", f"of {d['bag_count']} open · deepest {pct(d['worst_bag'], 0)}",
             "The original never cuts a loss: these are held until a rebound.", "down" if d["underwater"] else "neutral",
             min(1, d["underwater"] / 10 + 0.1)),
        card("bottom", "locked", "Capital locked", f"₹{d['locked'] / 1e5:,.1f} L", f"of ₹{d['config']['capital'] / 1e5:,.0f} L book",
             "Market value of open positions.", "neutral", min(1, d["locked"] / max(1, d["config"]["capital"]))),
        card("bottom", "book", "Book return", pct(d["return"]), f"max drawdown {pct(d['max_drawdown'], 0, False)}",
             "Paper book, India delivery costs, 25% name cap.", "up" if d["return"] >= 0 else "down", min(1, abs(d["return"]) * 3 + 0.15)),
        card("bottom", "watch", "Watch pool today", f"{len(d['watch'])}", ", ".join(w["symbol"] for w in d["watch"][:3]) or "no name 8% under its 5-day high",
             "Names whose close is 8% or more under the 5-day high; each gets a ladder plan.", "neutral", min(1, len(d["watch"]) / 8 + 0.1)),
    ]


def _swarm(run: dict) -> list[dict]:
    b = run.get("board") or {}
    members = b.get("members") or []
    workers = [m for m in members if m["role"] == "worker"]
    verifiers = [m for m in members if m["role"] == "verifier"]
    agents = run.get("agents") or []
    best = max(agents, key=lambda a: a["passed"], default=None)
    return [
        card("left", "workers", "Workers", f"{len(workers)}", f"{sum(m['jobs'] for m in workers)} jobs · 0 tokens",
             "Each worker owns its symbols and writes its own shard.", "neutral", min(1, len(workers) / 6 + 0.2)),
        card("left", "verifiers", "Verifiers", f"{len(verifiers)}", f"{b.get('verified', 0)} re-runs · {b.get('mismatches', 0)} mismatch",
             "One verifier per 2 to 4 workers re-runs a sample of every job.", "down" if b.get("mismatches") else "up", 0.5),
        card("left", "agents", "Research agents", f"{len(agents)}", f"{sum(a['ideas'] for a in agents)} ideas proposed",
             "Momentum, reversion, breakout, trend, squeeze and dip hunter, plus the evolver.", "neutral", 0.6),
        card("left", "bestagent", "Best family", (best or {}).get("family", "—").replace("_", " "), f"{(best or {}).get('passed', 0)} survivor(s) · {(best or {}).get('name', '')}",
             "The family with the most ideas through the gate.", "up" if best and best["passed"] else "neutral", 0.4 if best else 0.1, bool(best)),
        card("left", "monitor", "Monitor", "quiet" if not any(e["who"] == "monitor" for e in b.get("events", [])) else "spoke",
             f"{len(b.get('events', []))} board events", "Speaks only if every worker goes silent.", "neutral", 0.3),
    ]


def build(home: Path) -> dict:
    p = paths(home)
    run = load_json(p["last"], None)
    mem = memory.Memory(p["memory_db"]) if Path(p["memory_db"]).is_file() else memory.Memory()
    try:
        mstats = mem.stats()
    finally:
        mem.close()
    md = Path(p["memory_md"]).read_text(encoding="utf-8").splitlines() if Path(p["memory_md"]).is_file() else []
    run = run or {}
    funnel = run.get("funnel") or [{"test": "tried", "label": "Ideas backtested", "remaining": 0}] + [
        {"test": t, "label": gate.LABELS[t], "remaining": 0} for t in gate.TESTS]
    return {
        "schema": SCHEMA, "generated": run.get("generated"), "as_of": run.get("as_of"), "source": run.get("source", "none"),
        "universe": run.get("universe", "nifty50"), "ready": bool(run),
        "sides": {"top": _market(run), "right": _survivors(run), "bottom": _dip(run), "left": _swarm(run)},
        "center": {"funnel": funnel, "tried": run.get("tried", 0), "survivors": len(run.get("survivors") or []),
                   "effective_trials": run.get("effective_trials", 0), "first_failures": run.get("first_failures", {}),
                   "families": run.get("families", {})},
        "survivors": run.get("survivors") or [], "demoted": run.get("demoted") or [], "rejected": run.get("rejected") or [],
        "board": run.get("board") or {"members": [], "events": []}, "agents": run.get("agents") or [],
        "dip": {k: v for k, v in (run.get("dip") or {}).items() if k != "log"},
        "memory": {**mstats, "lines": len(md), "max_lines": memory.MAX_LINES, "head": md[:40]},
        "disclaimer": DISCLAIMER,
    }


def validate(snap) -> list[str]:
    errs: list[str] = []
    if not isinstance(snap, dict):
        return ["snapshot is not an object"]
    for k in ("schema", "sides", "center", "survivors", "board", "dip", "memory", "disclaimer"):
        if k not in snap:
            errs.append(f"missing {k}")
    if errs:
        return errs
    if snap["schema"] != SCHEMA:
        errs.append("wrong schema")
    for side in SIDES:
        cards = snap["sides"].get(side)
        if not isinstance(cards, list) or len(cards) != 5:
            errs.append(f"{side} must have 5 cards")
            continue
        for c in cards:
            if c.get("side") != side or not 0.05 <= c.get("weight", -1) <= 1 or c.get("tone") not in ("up", "down", "neutral"):
                errs.append(f"{side} card {c.get('id')} malformed")
    f = snap["center"].get("funnel") or []
    if len(f) != len(gate.TESTS) + 1 or any(f[i]["remaining"] < f[i + 1]["remaining"] for i in range(len(f) - 1)):
        errs.append("funnel must narrow through all seven tests")
    if snap["memory"].get("lines", 0) > memory.MAX_LINES:
        errs.append("MEMORY.md over 200 lines")
    return errs
