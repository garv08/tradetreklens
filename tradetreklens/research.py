"""One research run: brief -> agents propose -> backtest on the swarm -> gate -> evolve -> gate -> survivors.

Yesterday's survivors are re-tested on fresh data first and demoted the moment they fail. Survivors are written to
data/survivors.json (any bot can read it); the dashboard reads data/last_run.json. Memory: the run's facts go into the
journal and MEMORY.md is re-dreamt.
"""

from __future__ import annotations

import json
import random
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path

from tradetreklens import agents as ag
from tradetreklens import data as dt
from tradetreklens import diphunter, gate, memory, swarm

SCHEMA = "tradetreklens/run@1"
DIP_BARS = 750  # three years of daily bars per name for the Dip Hunter book keeps memory small


def paths(home: Path) -> dict:
    d = Path(home)
    return {"home": d, "survivors": d / "survivors.json", "last": d / "last_run.json", "memory_db": d / "memory.sqlite",
            "memory_md": d / "MEMORY.md", "cache": d / "cache", "shards": d / "shards"}


def load_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def research_symbol(symbol: str, bars: list[dict], board_agents: list[ag.Agent], seed: int, cfg: gate.GateConfig,
                    per_agent: int = 4, generations: int = 1) -> dict:
    rng = random.Random(f"{seed}:{symbol}")
    b = ag.brief(bars)
    ideas: list[dict] = []
    for a in board_agents:
        ideas += a.propose(b, rng, per_agent)
    evals = gate.apply([gate.evaluate(symbol, s, bars, cfg) for s in ideas], cfg)
    for _ in range(generations):
        leaders = [e.strategy for e in sorted(evals, key=lambda e: -e.score)[:3] if not e.error]
        children = ag.evolve(leaders, rng, 6)
        if not children:
            break
        evals = gate.apply(evals + [gate.evaluate(symbol, s, bars, cfg) for s in children], cfg)
    return {"symbol": symbol, "brief": b, "evals": evals, "as_of": bars[-1]["time"] if bars else ""}


def revalidate(previous: list[dict], fetch, cfg: gate.GateConfig) -> tuple[list[dict], list[dict]]:
    """Re-test stored survivors on fresh bars. Returns (still alive, demoted)."""
    alive, demoted = [], []
    for w in previous:
        try:
            bars = fetch(w["symbol"])
        except Exception as exc:  # noqa: BLE001 - a missing symbol keeps the old entry on probation
            alive.append({**w, "status": "probation", "note": f"no fresh data: {exc}"[:120]})
            continue
        ev = gate.apply([gate.evaluate(w["symbol"], w["strategy"], bars, cfg)], cfg)[0]
        if ev.passed:
            alive.append({**w, "status": "active", "last_validated": bars[-1]["time"], "sharpe_oos": ev.out_of_sample["sharpe"], "dsr": ev.dsr})
        else:
            demoted.append({**w, "status": "demoted", "reason": ev.reasons[0] if ev.reasons else "failed", "demoted_on": bars[-1]["time"]})
    return alive, demoted


def survivor_row(ev: gate.Evaluation, as_of: str, previous: dict | None = None) -> dict:
    s = ev.strategy
    return {"symbol": ev.symbol, "id": s["id"], "family": s["family"], "params": s["params"], "agent": s.get("agent"), "strategy": s,
            "sharpe_is": ev.in_sample["sharpe"], "sharpe_oos": ev.out_of_sample["sharpe"], "dsr": ev.dsr,
            "max_drawdown": ev.full["max_drawdown"], "trades": ev.full["trades"], "wf_positive": ev.wf_positive, "score": ev.score,
            "first_seen": (previous or {}).get("first_seen", as_of), "last_validated": as_of, "status": "active"}


class Run:
    """A run that the server can start in the background and poll."""

    def __init__(self, home: Path, provider: dt.Provider, universe: str = "nifty50", workers: int = 2, limit: int | None = None,
                 seed: int = 11, cfg: gate.GateConfig | None = None, dip_cfg: diphunter.Config | None = None, per_agent: int = 4,
                 context_fn=None):
        self.p = paths(home)
        self.provider, self.universe, self.limit, self.seed = provider, universe, limit, seed
        self.cfg, self.dip_cfg, self.per_agent = cfg or gate.GateConfig(), dip_cfg or diphunter.Config(), per_agent
        self.context_fn = context_fn
        self.board = swarm.Board(workers)
        self.agents = ag.default_agents()
        self.status = {"running": False, "stage": "idle", "done": 0, "total": 0, "error": None}

    def execute(self) -> dict:
        self.status.update(running=True, stage="symbols", error=None)
        try:
            symbols = self.provider.symbols(self.universe)
            if self.limit:
                symbols = symbols[: self.limit]
            self.status["total"] = len(symbols)
            previous = load_json(self.p["survivors"], {"survivors": []}).get("survivors", [])
            self.status["stage"] = "revalidate"
            alive, demoted = revalidate(previous, self.provider.bars, self.cfg)
            self.board.emit("coordinator", f"re-tested {len(previous)} stored survivor(s): {len(demoted)} demoted")
            dip_data: dict = {}
            lock = threading.Lock()

            def work(job):
                bars = self.provider.bars(job["symbol"])
                with lock:
                    dip_data[job["symbol"]] = bars[-DIP_BARS:]
                for a in self.agents:
                    a.state = "working"
                out = research_symbol(job["symbol"], bars, self.agents, self.seed, self.cfg, self.per_agent)
                for a in self.agents:
                    a.state = "sleeping"
                with lock:
                    self.status["done"] += 1
                return out

            def check(job, out):
                best = max(out["evals"], key=lambda e: e.score)
                again = gate.evaluate(job["symbol"], best.strategy, self.provider.bars(job["symbol"]), self.cfg)
                return again.full == best.full and again.out_of_sample == best.out_of_sample

            self.status["stage"] = "research"
            results = [r for r in swarm.run_jobs(self.board, [{"symbol": s} for s in symbols], work, check, self.p["shards"]) if r]
            self.status["stage"] = "dip hunter"
            dip = diphunter.simulate(dip_data, self.dip_cfg) if dip_data else None
            index = None
            try:
                index = self.provider.index_bars()[-260:]
            except Exception:  # noqa: BLE001 - the market card says so
                index = None
            out = self.assemble(results, alive, demoted, dip, index)
            if self.context_fn is not None:
                self.status["stage"] = "market context"
                try:
                    out["context"] = self.context_fn()
                except Exception as exc:  # noqa: BLE001 - the cards say "no data"
                    out["context"] = {"errors": {"context": str(exc)[:200]}}
            self.status["stage"] = "memory"
            self.remember(out)
            self.p["home"].mkdir(parents=True, exist_ok=True)
            self.p["last"].write_text(json.dumps(out, separators=(",", ":")))
            self.p["survivors"].write_text(json.dumps({"schema": "tradetreklens/survivors@1", "generated": out["generated"],
                                                        "survivors": out["survivors"], "demoted": out["demoted"]}, indent=1))
            self.status.update(stage="done")
            return out
        except Exception as exc:
            self.status.update(stage="failed", error=str(exc)[:300])
            raise
        finally:
            self.status["running"] = False

    def assemble(self, results, alive, demoted, dip, index) -> dict:
        evals = [e for r in results for e in r["evals"]]
        as_of = max((r["as_of"] for r in results), default="")
        prev = {(w["symbol"], w["id"]): w for w in alive}
        fresh = [e for e in evals if e.passed]
        best: dict = {}
        for e in sorted(fresh, key=lambda e: -e.score):
            key = (e.symbol, e.cluster)
            best.setdefault(key, e)
        survivors = {(w["symbol"], w["id"]): w for w in alive}
        for e in best.values():
            survivors[(e.symbol, e.strategy["id"])] = survivor_row(e, as_of, prev.get((e.symbol, e.strategy["id"])))
        surv = sorted(survivors.values(), key=lambda w: -w.get("score", 0))[:40]
        clusters = {(e.symbol, e.cluster) for e in evals if not e.error}
        fails = Counter(gate.first_failure(e) for e in evals if not e.passed and not e.error)
        family_pass = Counter(e.strategy["family"] for e in fresh)
        family_try = Counter(e.strategy["family"] for e in evals)
        rejected = sorted((e for e in evals if not e.passed and not e.error),
                          key=lambda e: (-sum(bool(v) for v in e.checks.values()), -e.score))[:12]
        return {
            "schema": SCHEMA, "generated": dt.now_ist().isoformat(timespec="seconds"), "as_of": as_of, "source": self.provider.name,
            "universe": self.universe, "symbols": len(results),
            "funnel": gate.funnel(evals), "tried": len(evals), "effective_trials": len(clusters),
            "survivors": surv, "demoted": demoted, "first_failures": dict(fails),
            "families": {f: {"tried": family_try.get(f, 0), "passed": family_pass.get(f, 0)} for f in ag.FAMILIES},
            "rejected": [{"symbol": e.symbol, "family": e.strategy["family"], "id": e.strategy["id"], "reason": e.reasons[0],
                          "passed_tests": sum(bool(v) for v in e.checks.values()),
                          "sharpe_oos": e.out_of_sample.get("sharpe"), "dsr": e.dsr} for e in rejected],
            "briefs": {r["symbol"]: r["brief"] for r in results},
            "agents": [{"name": a.name, "family": a.family, "ideas": a.ideas, "last": a.last, "tokens": a.tokens,
                        "passed": family_pass.get(a.family, 0)} for a in self.agents],
            "board": self.board.snapshot(), "dip": dip,
            "index": [{"time": b["time"], "close": b["close"]} for b in (index or [])],
            "config": {"gate": self.cfg.__dict__, "workers": len(self.board.workers), "per_agent": self.per_agent},
        }

    def remember(self, out: dict) -> None:
        mem = memory.Memory(self.p["memory_db"])
        try:
            notes = [("Survivors", f"{w['symbol']} {w['family']} {w['id']} survived: OOS Sharpe {w['sharpe_oos']:.2f}, DSR {w['dsr']:.2f}")
                     for w in out["survivors"][:15]]
            notes += [("Demoted", f"{d['symbol']} {d['family']} {d['id']} demoted: {d.get('reason', '')}") for d in out["demoted"][:15]]
            if out["first_failures"]:
                top, n = max(out["first_failures"].items(), key=lambda kv: kv[1])
                notes.append(("Lessons", f"most ideas died at {gate.LABELS.get(top, top)} ({n} of {out['tried']})"))
            for f, v in out["families"].items():
                if v["tried"]:
                    notes.append(("Lessons", f"{f} family: {v['passed']} of {v['tried']} passed the gate"))
            d = out.get("dip") or {}
            if d:
                wr = d.get("win_rate")
                notes.append(("Dip Hunter", f"closed {d['closed']} lots, win rate {'n/a' if wr is None else f'{wr:.0%}'}, "
                                            f"{d['underwater']} bag(s) under water, deepest {d['worst_bag']:.0%}"))
                for b in d.get("bags", [])[:5]:
                    notes.append(("Dip Hunter", f"{b['symbol']} bag since {b['since']}: {b['unrealised']:.0%} at avg cost {b['avg_cost']}"))
            mem.record(out["source"], f"{out['tried']} ideas, {len(out['survivors'])} survivors", notes, out["generated"])
            memory.write_memory(mem.dream(), self.p["memory_md"])
        finally:
            mem.close()


def started_at() -> str:
    return datetime.now().isoformat(timespec="seconds")
