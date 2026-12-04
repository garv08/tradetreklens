"""The swarm board, after the /swarm rules in the Slonski_rt post:

1 the coordinator splits the work itself (one job per symbol)
2 every worker starts clean with a brief: what it owns and what "done" looks like
3 workers never share a file: each writes its own shard, the coordinator merges
4 one verifier for every 2 to 4 workers re-runs a sample of each job and must get identical numbers
5 idle workers sleep on the board and use nothing until given a job
6 the monitor stays quiet and speaks only if every worker goes silent before the job is done

Workers are threads (GIL-bound, so the point is isolation and a readable board, not speed), and every agent here
is rule-based, so the token column stays 0.
"""

from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

STATES = ("sleeping", "working", "verifying", "done", "failed")


@dataclass
class Member:
    id: str
    role: str  # coordinator | worker | verifier | monitor
    state: str = "sleeping"
    owns: list = field(default_factory=list)
    done_when: str = ""
    jobs: int = 0
    tokens: int = 0
    note: str = ""


def verifier_groups(n_workers: int) -> list[list[int]]:
    """Split workers into groups of 2 to 4 (a single worker gets its own verifier)."""
    if n_workers < 1:
        return []
    if n_workers == 1:
        return [[0]]
    n_groups = math.ceil(n_workers / 4)
    groups: list[list[int]] = [[] for _ in range(n_groups)]
    for w in range(n_workers):
        groups[w % n_groups].append(w)
    return groups


class Board:
    def __init__(self, n_workers: int = 2, clock: Callable[[], float] = time.time):
        if not 1 <= n_workers <= 16:
            raise ValueError("workers must be between 1 and 16")
        self.clock = clock
        self.lock = threading.Lock()
        self.events: list[dict] = []
        self.coordinator = Member("coordinator", "coordinator", "sleeping", done_when="every symbol has a merged, verified result")
        self.workers = [Member(f"worker-{i + 1}", "worker", done_when="its symbols are backtested and written to its own shard") for i in range(n_workers)]
        self.groups = verifier_groups(n_workers)
        self.verifiers = [Member(f"verifier-{g + 1}", "verifier", owns=[self.workers[w].id for w in grp],
                                 done_when="a sample of every job re-run with identical numbers") for g, grp in enumerate(self.groups)]
        self.monitor = Member("monitor", "monitor", "sleeping", done_when="speaks only if all workers go quiet before the end")
        self.verified = self.mismatches = 0
        self.last_progress = clock()

    def members(self) -> list[Member]:
        return [self.coordinator, *self.workers, *self.verifiers, self.monitor]

    def emit(self, who: str, text: str) -> None:
        with self.lock:
            self.events.append({"t": round(self.clock(), 3), "who": who, "text": text})
            self.events = self.events[-200:]
            self.last_progress = self.clock()

    def set(self, member: Member, state: str, note: str = "") -> None:
        if state not in STATES:
            raise ValueError(f"bad state {state}")
        with self.lock:
            member.state, member.note = state, note or member.note

    def verifier_for(self, worker_index: int) -> Member:
        for g, grp in enumerate(self.groups):
            if worker_index in grp:
                return self.verifiers[g]
        raise ValueError("worker has no verifier")

    def snapshot(self) -> dict:
        with self.lock:
            return {"members": [asdict(m) for m in self.members()], "events": list(self.events[-60:]),
                    "verified": self.verified, "mismatches": self.mismatches,
                    "groups": [[self.workers[w].id for w in g] for g in self.groups]}


def run_jobs(board: Board, jobs: list, work: Callable, check: Callable | None = None, shard_dir: Path | None = None,
             stall_s: float = 120.0) -> list:
    """Run `work(job)` for every job on the board's workers. `check(job, result)` is the verifier's re-run and
    returns True when the numbers match. Each worker appends to its own shard file; the coordinator merges."""
    n = len(board.workers)
    board.set(board.coordinator, "working", f"split {len(jobs)} jobs over {n} workers")
    board.emit("coordinator", f"split {len(jobs)} jobs over {n} workers; {len(board.verifiers)} verifier(s)")
    queue = list(enumerate(jobs))
    results: list = [None] * len(jobs)
    free = list(range(n))
    shards: dict[int, list] = {i: [] for i in range(n)}

    def task(w: int, k: int, job):
        member = board.workers[w]
        board.set(member, "working", f"job {k + 1}: {job_label(job)}")
        try:
            out = work(job)
        except Exception as exc:  # noqa: BLE001 - recorded on the board, the run continues
            board.set(member, "failed", str(exc)[:120])
            board.emit(member.id, f"failed {job_label(job)}: {exc}")
            return w, k, None
        member.jobs += 1
        shards[w].append({"job": k, "label": job_label(job)})
        if check is not None:
            v = board.verifier_for(w)
            board.set(v, "verifying", f"re-running {job_label(job)}")
            ok = bool(check(job, out))
            with board.lock:
                board.verified += 1
                board.mismatches += 0 if ok else 1
            board.set(v, "sleeping", "match" if ok else "MISMATCH")
            if not ok:
                board.emit(v.id, f"mismatch on {job_label(job)}")
        board.emit(member.id, f"done {job_label(job)}")
        return w, k, out

    with ThreadPoolExecutor(max_workers=n) as pool:
        running = {}
        while queue or running:
            while queue and free:
                w = free.pop(0)
                k, job = queue.pop(0)
                running[pool.submit(task, w, k, job)] = w
            done, _ = wait(list(running), timeout=stall_s, return_when=FIRST_COMPLETED)
            if not done:
                board.set(board.monitor, "working", "all workers quiet")
                board.emit("monitor", f"no progress for {stall_s:.0f}s with {len(running)} job(s) open")
                continue
            for fut in done:
                w = running.pop(fut)
                _, k, out = fut.result()
                results[k] = out
                if board.workers[w].state != "failed":
                    board.set(board.workers[w], "sleeping", "idle")
                free.append(w)
    for w in range(n):
        if board.workers[w].state not in ("failed",):
            board.set(board.workers[w], "done", f"{board.workers[w].jobs} job(s)")
    if shard_dir is not None:
        shard_dir.mkdir(parents=True, exist_ok=True)
        for w, rows in shards.items():
            (shard_dir / f"{board.workers[w].id}.json").write_text(json.dumps(rows))
    board.set(board.monitor, "sleeping", "quiet")
    board.set(board.coordinator, "done", f"merged {sum(r is not None for r in results)} of {len(jobs)}")
    board.emit("coordinator", f"merged {sum(r is not None for r in results)} of {len(jobs)} results")
    return results


def job_label(job) -> str:
    if isinstance(job, dict):
        return str(job.get("symbol") or job.get("id") or "job")
    return str(job)
