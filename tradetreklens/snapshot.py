"""Dashboard snapshot: four sides of the square, the gate tornado in the middle, and the panels below.

Built only from data/last_run.json and the memory journal; nothing is fetched here. Missing parts say so.
"""

from __future__ import annotations

import math
from datetime import date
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


def _count(n) -> str:
    if n is None:
        return "—"
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e4 else f"{n / 1e3:.1f}K" if n >= 1e3 else str(n)


def _missing(side: str, cid: str, title: str, short: str, why: str) -> dict:
    return {**card(side, cid, title, "—", "no data yet", why, ok=False, weight=0.1), "short": short}


def _market(run: dict) -> list[dict]:
    """Top side, NSE · BSE: Nifty 50, Sensex, Bank Nifty, India VIX and the universe's breadth."""
    idx = (run.get("context") or {}).get("indices") or {}
    cards = []
    for key, short in (("NIFTY50", "Nifty 50"), ("SENSEX", "Sensex"), ("BANKNIFTY", "Bank Nifty")):
        x = idx.get(key)
        if not x:
            cards.append(_missing("top", key.lower(), f"{short} · 1y", short, "Start your TOP desk or allow Yahoo, then run again."))
            continue
        cards.append({**card("top", key.lower(), f"{x['name']} · 1y", pct(x["chg_1y"]), f"{x['exchange']} · {x['close']:,.0f} · {x['as_of']}",
                             f"{x['exchange']} index from {x['source']}; 20 sessions {pct(x['chg_20d'])}.",
                             "up" if x["chg_1y"] >= 0 else "down", abs(x["chg_1y"]) * 3 + 0.2), "short": short})
    v = idx.get("INDIAVIX")
    if v:
        lvl = v["close"]
        cards.append({**card("top", "vix", "India VIX", f"{lvl:.2f}", f"NSE · {v['as_of']}", "Above 20 is stressed, below 13 calm.",
                             "down" if lvl >= 20 else "up" if lvl <= 13 else "neutral", min(1, lvl / 30)), "short": "India VIX"})
    else:
        cards.append(_missing("top", "vix", "India VIX", "India VIX", "No India VIX series available."))
    briefs = list((run.get("briefs") or {}).values())
    if briefs:
        up = sum(1 for b in briefs if b.get("regime") == "uptrend")
        down = sum(1 for b in briefs if b.get("regime") == "downtrend")
        label = "Demo names" if run.get("source") == "demo" else "Universe"
        cards.append({**card("top", "breadth", "Above 200-DMA", f"{up}/{len(briefs)}", f"{label} · {down} in downtrend",
                             "Names more than 3% above their 200-session average.", "up" if up * 2 >= len(briefs) else "down", up / len(briefs)),
                      "short": ">200-DMA"})
    else:
        cards.append(_missing("top", "breadth", "Above 200-DMA", ">200-DMA", "No run yet."))
    return cards


def _fno_social(run: dict) -> list[dict]:
    """Left side, F&O · Social: the next Nifty expiry and lot, FII index-futures positioning, Telegram, X, calls."""
    ctx = run.get("context") or {}
    fo, so = ctx.get("fo") or {}, ctx.get("social") or {}
    cards = []
    if fo.get("expiry"):
        d = date.fromisoformat(fo["expiry"])
        lot = f"lot {fo['lot']}" if fo.get("lot") else "lot —"
        cards.append({**card("left", "expiry", "Nifty F&O expiry", d.strftime("%d %b"), f"{fo.get('expiry_kind', '')} · {lot}",
                             f"Next Nifty expiry ({fo.get('expiry_source', '')}). Lot size from NSE.", "neutral", 0.6), "short": "Nifty F&O"})
    else:
        cards.append(_missing("left", "expiry", "Nifty F&O expiry", "Nifty F&O", "No expiry data."))
    if fo.get("fii_long_pct") is not None:
        f = fo["fii_long_pct"]
        cards.append({**card("left", "fii", "FII index futures", f"{f:.0f}%", f"long share · NSE · {fo.get('oi_day', '')}",
                             "FII long contracts ÷ (long + short) in index futures, from NSE participant-wise open interest.",
                             "down" if f < 35 else "up" if f > 60 else "neutral", f / 100), "short": "FII F&O"})
    else:
        cards.append(_missing("left", "fii", "FII index futures", "FII F&O", "NSE participant OI not reachable."))
    if so:
        cards.append({**card("left", "telegram", "Telegram", _count(so["tg_posts"]), f"posts · {so['tg_channels']} channels",
                             "Telegram posts archived by social-alpha. Counts only.", "neutral", min(1, so["tg_posts"] / 2e5 + 0.15)), "short": "Telegram"})
        cards.append({**card("left", "x", "X (Twitter)", _count(so["x_posts"]), f"posts · {so['x_accounts']} handles",
                             "X posts archived by social-alpha. Counts only.", "neutral", min(1, so["x_posts"] / 2e5 + 0.15)), "short": "X posts"})
        cards.append({**card("left", "calls", "Social calls", _count(so["scored"]), f"scored vs Nifty · of {_count(so['calls'])}",
                             "Stock calls found in those posts and scored on later closes against the Nifty 50.", "neutral",
                             min(1, so["scored"] / 2e4 + 0.15)), "short": "Calls"})
    else:
        for cid, t, sh in (("telegram", "Telegram", "Telegram"), ("x", "X (Twitter)", "X posts"), ("calls", "Social calls", "Calls")):
            cards.append(_missing("left", cid, t, sh, "Point TRADETREKLENS_SOCIAL_DIR at social-alpha's output folder."))
    return cards


def _survivors(run: dict) -> list[dict]:
    rows = run.get("survivors") or []
    cards = [{**card("right", f"s{i}", f"Hypothesis · {w['symbol']} {w['family'].replace('_', ' ')}", f"{w['sharpe_oos']:.2f}",
                  f"OOS Sharpe on past data · DSR {w['dsr']:.2f} · {w['trades']} trades",
                  f"{w['id']} by {w.get('agent') or w['family']} passed all seven tests on data to {w.get('last_validated')}. "
                  "A hypothesis to test forward, not a pick or advice.",
                  "up", min(1, w["dsr"]), True), "short": f"H · {w['symbol']}"[:13]} for i, w in enumerate(rows[:5])]
    for d in (run.get("demoted") or [])[: 5 - len(cards)]:
        cards.append({**card("right", f"d{len(cards)}", f"{d['symbol']} · demoted", d["family"].replace("_", " "), d.get("reason", ""),
                          "Failed its re-test on fresh data.", "down", 0.3), "short": "Demoted"})
    while len(cards) < 5:
        cards.append({**card("right", f"s{len(cards)}", "Survivor slot", "—", "nothing passed all seven tests",
                          "An empty slot is an answer: on this data no idea beat luck.", ok=False, weight=0.08), "short": "Empty slot"})
    return cards


def _dip(run: dict) -> list[dict]:
    d = run.get("dip")
    if not d:
        return [{**card("bottom", f"dip{i}", "Dip Hunter", "—", "no run yet", ok=False, weight=0.1), "short": "Dip Hunter"} for i in range(5)]
    wr = d.get("win_rate")
    short = {"winrate": "Lots won", "bags": "Bags", "locked": "Locked", "book": "Book", "watch": "Watch pool"}
    return [{**c, "short": short[c["id"]]} for c in [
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
    ]]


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
        "sides": {"top": _market(run), "right": _survivors(run), "bottom": _dip(run), "left": _fno_social(run)},
        "context_errors": (run.get("context") or {}).get("errors") or {},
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
