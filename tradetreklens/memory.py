"""Memory, after the plusxbt thread: a searchable journal of every run and one small MEMORY.md.

- journal: every run's notes go into SQLite, with full-text search (FTS5 when the build has it, LIKE otherwise)
- dream:   consolidation rewrites MEMORY.md from the journal: facts seen in several runs rank higher, stale ones
           fall out, duplicates merge, and the file never grows past 200 lines (Claude Code only reads the
           first 200 lines of MEMORY.md, so a longer file is a file nobody reads)
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from pathlib import Path

MAX_LINES = 200
SECTIONS = ("Survivors", "Demoted", "Dip Hunter", "Lessons")


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"[-+]?\d[\d.,%]*", "#", text.lower())).strip()


class Memory:
    def __init__(self, path: Path | str = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, check_same_thread=False)
        self.con.execute("CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, ts TEXT, source TEXT, summary TEXT)")
        self.con.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, run_id INTEGER, section TEXT, key TEXT, text TEXT)")
        self.con.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        try:
            self.con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(text, section, content='notes', content_rowid='id')")
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    def record(self, source: str, summary: str, notes: list[tuple[str, str]], ts: str | None = None) -> int:
        """One run with its notes: [(section, text)]. Returns the run id."""
        cur = self.con.execute("INSERT INTO runs (ts, source, summary) VALUES (?, ?, ?)", [ts or datetime.now().isoformat(timespec="seconds"), source, summary])
        run_id = cur.lastrowid
        for section, text in notes:
            if section not in SECTIONS:
                raise ValueError(f"section must be one of {SECTIONS}")
            c = self.con.execute("INSERT INTO notes (run_id, section, key, text) VALUES (?, ?, ?, ?)", [run_id, section, _key(text), text])
            if self.fts:
                self.con.execute("INSERT INTO notes_fts (rowid, text, section) VALUES (?, ?, ?)", [c.lastrowid, text, section])
        self.con.commit()
        return int(run_id)

    def runs(self) -> int:
        return int(self.con.execute("SELECT count(*) FROM runs").fetchone()[0])

    def search(self, query: str, limit: int = 20) -> list[dict]:
        q = (query or "").strip()
        if not q:
            return []
        words = re.findall(r"[A-Za-z0-9&]+", q)[:8]
        if not words:
            return []
        if self.fts:
            expr = " AND ".join(f'"{w}"' for w in words)
            rows = self.con.execute("""SELECT n.text, n.section, r.ts FROM notes_fts f JOIN notes n ON n.id = f.rowid JOIN runs r ON r.id = n.run_id
                WHERE notes_fts MATCH ? ORDER BY r.id DESC LIMIT ?""", [expr, limit]).fetchall()
        else:
            sql = " AND ".join("lower(n.text) LIKE ?" for _ in words)
            rows = self.con.execute(f"""SELECT n.text, n.section, r.ts FROM notes n JOIN runs r ON r.id = n.run_id WHERE {sql}
                ORDER BY r.id DESC LIMIT ?""", [*(f"%{w.lower()}%" for w in words), limit]).fetchall()
        return [{"text": t, "section": s, "ts": ts} for t, s, ts in rows]

    def dream(self, keep_runs: int = 30, max_lines: int = MAX_LINES) -> list[str]:
        """Consolidate the journal into MEMORY.md lines: newest wording per fact, ranked by how often it recurred."""
        last = self.con.execute("SELECT max(id) FROM runs").fetchone()[0] or 0
        rows = self.con.execute("""SELECT section, key, text, run_id FROM notes WHERE run_id > ? ORDER BY run_id""", [last - keep_runs]).fetchall()
        facts: dict[tuple, dict] = {}
        for section, key, text, run_id in rows:
            f = facts.setdefault((section, key), {"text": text, "seen": 0, "last": run_id})
            f["seen"] += 1
            f["text"], f["last"] = text, run_id
        rounds = int(self.get("dream_rounds", "0")) + 1
        self.put("dream_rounds", str(rounds))
        header = [f"# TradeTrekLens memory", f"", f"Consolidated {rounds} time(s) from {self.runs()} run(s). Paper research, not advice.", ""]
        body_budget = max_lines - len(header)
        per_section = {s: sorted([v for (sec, _), v in facts.items() if sec == s], key=lambda v: (-v["seen"], -v["last"])) for s in SECTIONS}
        lines: list[str] = []
        shares = {s: max(3, body_budget // len(SECTIONS) - 2) for s in SECTIONS}
        for s in SECTIONS:
            items = per_section[s][: shares[s]]
            if not items:
                continue
            lines.append(f"## {s}")
            for v in items:
                tag = f" (seen {v['seen']}x)" if v["seen"] > 1 else ""
                lines.append(f"- {v['text']}{tag}")
            lines.append("")
        out = (header + lines)[:max_lines]
        return out

    def get(self, k: str, default: str = "") -> str:
        row = self.con.execute("SELECT v FROM meta WHERE k = ?", [k]).fetchone()
        return row[0] if row else default

    def put(self, k: str, v: str) -> None:
        self.con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", [k, v])
        self.con.commit()

    def stats(self) -> dict:
        n_notes = int(self.con.execute("SELECT count(*) FROM notes").fetchone()[0])
        return {"runs": self.runs(), "notes": n_notes, "rounds": int(self.get("dream_rounds", "0")), "fts": self.fts}


def write_memory(lines: list[str], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines[:MAX_LINES]).rstrip() + "\n", encoding="utf-8")
    return path
