"""tradetreklens: run | serve | dip | memory | alert"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from tradetreklens import alerts, context, data, diphunter, memory, research, server, snapshot


def home_dir(arg: str | None) -> Path:
    return Path(arg or os.environ.get("TRADETREKLENS_HOME") or Path.cwd() / "data")


def cmd_run(a) -> int:
    home = home_dir(a.home)
    while True:
        prov = data.pick(a.provider, research.paths(home)["cache"])
        print(f"provider: {prov.name}", flush=True)
        out = research.Run(home, prov, a.universe, a.workers, a.limit, context_fn=context.gather).execute()
        f = " → ".join(f"{x['remaining']}" for x in out["funnel"])
        print(f"{out['tried']} ideas ({out['effective_trials']} independent): {f}", flush=True)
        for w in out["survivors"][:10]:
            print(f"  survivor {w['symbol']:<12} {w['family']:<15} OOS Sharpe {w['sharpe_oos']:.2f}  DSR {w['dsr']:.2f}", flush=True)
        for d in out["demoted"][:10]:
            print(f"  demoted  {d['symbol']:<12} {d['family']:<15} {d.get('reason', '')}", flush=True)
        print(f"survivors: {research.paths(home)['survivors']}", flush=True)
        if not a.forever:
            return 0
        time.sleep(a.interval)


def prepare_demo(home: Path, live_context: bool = False) -> bool:
    """Make sure `home` has a run to show: a synthetic demo run (about 10 s) the first time. True if it ran.
    The market context is synthetic too, unless `live_context` asks for today's real NSE/BSE numbers."""
    if research.paths(home)["last"].is_file():
        return False
    print("preparing a synthetic demo run (about 10 s, made-up DEMOxx names, no real stocks)...", flush=True)
    research.Run(home, data.DemoProvider(), workers=2, context_fn=context.gather if live_context else context.demo).execute()
    return True


def cmd_dip(a) -> int:
    home = home_dir(a.home)
    prov = data.pick(a.provider, research.paths(home)["cache"])
    syms = prov.symbols(a.universe)[: a.limit] if a.limit else prov.symbols(a.universe)
    rows = {s: prov.bars(s)[-research.DIP_BARS:] for s in syms}
    r = diphunter.simulate(rows, diphunter.Config(dip=a.dip))
    print(json.dumps({k: r[k] for k in ("closed", "wins", "losses", "win_rate", "bag_count", "underwater", "worst_bag", "return", "max_drawdown", "watch")}, indent=1))
    return 0


def cmd_memory(a) -> int:
    p = research.paths(home_dir(a.home))
    mem = memory.Memory(p["memory_db"])
    try:
        if a.action == "search":
            for h in mem.search(" ".join(a.query)):
                print(f"[{h['ts']}] {h['section']}: {h['text']}")
        elif a.action == "dream":
            memory.write_memory(mem.dream(), p["memory_md"])
            print(p["memory_md"].read_text())
        else:
            print(json.dumps(mem.stats()))
    finally:
        mem.close()
    return 0


def cmd_alert(a) -> int:
    snap = snapshot.build(home_dir(a.home))
    text = alerts.digest(snap)
    print(text)
    if a.send:
        print(f"discord: {alerts.send(text)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="tradetreklens", description="Neon research desk for NSE: agents, a 7-test gate, Dip Hunter, swarm board and memory. Paper only.")
    ap.add_argument("--home", help="data folder (default ./data or TRADETREKLENS_HOME)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="one research run (or --forever)")
    p.add_argument("--provider", default="auto", choices=("auto", "top", "yahoo", "demo"))
    p.add_argument("--universe", default="nifty50")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int)
    p.add_argument("--forever", action="store_true")
    p.add_argument("--interval", type=int, default=3600)
    p = sub.add_parser("serve", help="dashboard on 127.0.0.1:8777")
    p.add_argument("--port", type=int, default=server.PORT)
    p.add_argument("--provider", default="auto", choices=("auto", "top", "yahoo", "demo"))
    p.add_argument("--demo", action="store_true", help="first look: load a synthetic run into ./data-demo before serving")
    p.add_argument("--live-context", action="store_true", help="with --demo: real NSE/BSE, F&O and social numbers around the synthetic run")
    p = sub.add_parser("dip", help="Dip Hunter book and today's watch pool")
    p.add_argument("--provider", default="auto", choices=("auto", "top", "yahoo", "demo"))
    p.add_argument("--universe", default="nifty50")
    p.add_argument("--limit", type=int)
    p.add_argument("--dip", type=float, default=0.08)
    p = sub.add_parser("memory", help="search the journal or re-dream MEMORY.md")
    p.add_argument("action", choices=("search", "dream", "stats"))
    p.add_argument("query", nargs="*")
    p = sub.add_parser("alert", help="Discord digest (dry run unless --send)")
    p.add_argument("--send", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        home = home_dir(a.home) if a.home or not a.demo else Path.cwd() / "data-demo"
        if a.demo:
            prepare_demo(home, a.live_context)
        server.serve(home, a.port, "demo" if a.demo else a.provider, a.live_context)
        return 0
    return {"run": cmd_run, "dip": cmd_dip, "memory": cmd_memory, "alert": cmd_alert}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
