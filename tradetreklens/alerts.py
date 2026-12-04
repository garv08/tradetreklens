"""A Discord digest of the latest run (most Indian trading communities live on Discord). Dry run by default.

The digest never names a stock. Strategies that passed the gate are hypotheses about past data, and a list of
tickers in a channel reads like a tip sheet, so the post carries counts and families only.

The message stays under Discord's 2,000-character limit, never pings anyone (allowed_mentions is empty and
@everyone/@here are defused), carries the disclaimer, and is only sent when TRADETREKLENS_DISCORD_WEBHOOK is set and
`--send` is given. The webhook URL is a secret: keep it in the environment, never in the repo.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections import Counter

LIMIT = 2000
DISCLAIMER = "Paper only, not a broker, not advice. Past-data hypotheses, not picks."
WEBHOOK = re.compile(r"^https://(?:canary\.|ptb\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$")


def defuse(text: str) -> str:
    text = text.replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
    return re.sub(r"<@[!&]?\d+>", "[mention]", text)


def digest(snap: dict) -> str:
    c = snap.get("center", {})
    dip = snap.get("dip", {})
    lines = [f"**TradeTrekLens** · paper research · {snap.get('universe', '?')} · data: {snap.get('source', '?')} · {str(snap.get('generated', ''))[:16]}",
             f"Gate: {c.get('tried', 0)} ideas ({c.get('effective_trials', 0)} independent) → {c.get('survivors', 0)} passed all seven tests on past data"]
    fams = Counter(w.get("family", "?") for w in snap.get("survivors") or [])
    if fams:
        lines.append("Hypotheses by family: " + ", ".join(f"{f.replace('_', ' ')} {n}" for f, n in fams.most_common()))
    if snap.get("demoted"):
        lines.append(f"Demoted on fresh data: {len(snap['demoted'])}")
    if dip:
        lines.append(f"Dip Hunter rules: {dip.get('closed', 0)} closed lots, losers never sold, so {dip.get('underwater', 0)} position(s) "
                     f"still under water (deepest {dip.get('worst_bag', 0):.0%})")
    lines.append(DISCLAIMER)
    text = defuse("\n".join(lines))
    if len(text) > LIMIT:
        text = text[: LIMIT - len(DISCLAIMER) - 2].rsplit("\n", 1)[0] + "\n" + DISCLAIMER
    return text


def payload(text: str) -> dict:
    return {"content": text[:LIMIT], "allowed_mentions": {"parse": []}, "username": "TradeTrekLens"}


def send(text: str, url: str | None = None, opener=urllib.request.urlopen) -> int:
    url = url or os.environ.get("TRADETREKLENS_DISCORD_WEBHOOK", "")
    if not WEBHOOK.match(url):
        raise ValueError("set TRADETREKLENS_DISCORD_WEBHOOK to a Discord webhook URL")
    req = urllib.request.Request(url, data=json.dumps(payload(text)).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "TradeTrekLens"})
    with opener(req, timeout=20) as r:
        return int(getattr(r, "status", 204))
