"""A Discord digest of the latest run (most Indian trading communities live on Discord). Dry run by default.

The message stays under Discord's 2,000-character limit, never pings anyone (allowed_mentions is empty and
@everyone/@here are defused), carries the disclaimer, and is only sent when NEONDALAL_DISCORD_WEBHOOK is set and
`--send` is given. The webhook URL is a secret: keep it in the environment, never in the repo.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request

LIMIT = 2000
DISCLAIMER = "Paper research, not advice. No broker, no order."
WEBHOOK = re.compile(r"^https://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$")


def defuse(text: str) -> str:
    text = text.replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
    return re.sub(r"<@[!&]?\d+>", "[mention]", text)


def digest(snap: dict) -> str:
    c = snap.get("center", {})
    dip = snap.get("dip", {})
    lines = [f"**NeonDalal** · {snap.get('universe', '?')} · data: {snap.get('source', '?')} · {str(snap.get('generated', ''))[:16]}",
             f"Gate: {c.get('tried', 0)} ideas → {c.get('survivors', 0)} survivor(s) ({c.get('effective_trials', 0)} independent)"]
    for w in (snap.get("survivors") or [])[:5]:
        lines.append(f"• {w['symbol']} {w['family']} OOS Sharpe {w['sharpe_oos']:.2f} · DSR {w['dsr']:.2f}")
    if snap.get("demoted"):
        lines.append(f"Demoted: {', '.join(d['symbol'] + ' ' + d['family'] for d in snap['demoted'][:4])}")
    if dip:
        wr = dip.get("win_rate")
        lines.append(f"Dip Hunter: {dip.get('closed', 0)} closed, win rate {'—' if wr is None else f'{wr:.0%}'}, "
                     f"{dip.get('underwater', 0)} bag(s) under water, deepest {dip.get('worst_bag', 0):.0%}")
        watch = dip.get("watch") or []
        if watch:
            lines.append("Watch pool: " + ", ".join(f"{w['symbol']} {w['dip']:.0%}" for w in watch[:6]))
    lines.append(DISCLAIMER)
    text = defuse("\n".join(lines))
    if len(text) > LIMIT:
        text = text[: LIMIT - len(DISCLAIMER) - 2].rsplit("\n", 1)[0] + "\n" + DISCLAIMER
    return text


def payload(text: str) -> dict:
    return {"content": text[:LIMIT], "allowed_mentions": {"parse": []}, "username": "NeonDalal"}


def send(text: str, url: str | None = None, opener=urllib.request.urlopen) -> int:
    url = url or os.environ.get("NEONDALAL_DISCORD_WEBHOOK", "")
    if not WEBHOOK.match(url):
        raise ValueError("set NEONDALAL_DISCORD_WEBHOOK to a Discord webhook URL")
    req = urllib.request.Request(url, data=json.dumps(payload(text)).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "NeonDalal"})
    with opener(req, timeout=20) as r:
        return int(getattr(r, "status", 204))
