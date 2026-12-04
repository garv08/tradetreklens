"""Indian market context for the square: NSE and BSE indices, F&O, and social reach. Aggregates only, never a stock.

Sources, each optional (a missing one leaves its card saying "no data"):
- indices: your TOP desk's /api/bars (IDX:NIFTY50, IDX:BSE:SENSEX, IDX:NIFTYBANK, IDX:INDIAVIX), else Yahoo
  (^NSEI, ^BSESN, ^NSEBANK, ^INDIAVIX);
- F&O: the next Nifty expiry and lot from TOP's /api/fo/specs; otherwise the lot from NSE's fo_mktlots.csv and the
  expiry from the current rule (weekly, Tuesday), labelled as rule-based. The FII index-futures long share comes from
  NSE's participant-wise open interest file;
- social: social-alpha's output/sources.csv (X and Telegram posts and accounts) and output/calls.csv (calls scored).

TRADETREKLENS_OFFLINE=1 turns every fetch off (tests, CI).
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
INDICES = {"NIFTY50": ("IDX:NIFTY50", "^NSEI", "Nifty 50", "NSE"), "SENSEX": ("IDX:BSE:SENSEX", "^BSESN", "Sensex", "BSE"),
           "BANKNIFTY": ("IDX:NIFTYBANK", "^NSEBANK", "Bank Nifty", "NSE"), "INDIAVIX": ("IDX:INDIAVIX", "^INDIAVIX", "India VIX", "NSE")}
MKTLOTS = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
PART_OI = "https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{dmy}.csv"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=2y&interval=1d"
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}


def offline() -> bool:
    return os.environ.get("TRADETREKLENS_OFFLINE", "") not in ("", "0")


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _json(url: str) -> dict:
    return json.loads(_get(url).decode("utf-8", "replace"))


def _text(url: str) -> str:
    return _get(url).decode("utf-8", "replace")


# ---------------------------------------------------------------- indices

def summarise(closes: list[tuple[str, float]]) -> dict | None:
    """Last close, 1-year and 20-session change from [(day, close)], oldest first."""
    pts = [(d, c) for d, c in closes if c and c > 0]
    if len(pts) < 2:
        return None
    last_day, last = pts[-1]
    year_ago = date.fromisoformat(last_day) - timedelta(days=365)
    base = next((c for d, c in pts if date.fromisoformat(d) >= year_ago), pts[0][1])
    m20 = pts[-21][1] if len(pts) > 20 else pts[0][1]
    return {"close": round(last, 2), "as_of": last_day, "chg_1y": round(last / base - 1, 4), "chg_20d": round(last / m20 - 1, 4)}


def yahoo_closes(payload: dict) -> list[tuple[str, float]]:
    try:
        res = payload["chart"]["result"][0]
        ts, cl = res["timestamp"], res["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError):
        return []
    off = int((res.get("meta") or {}).get("gmtoffset") or 19800)
    return [(datetime.utcfromtimestamp(t + off).date().isoformat(), float(c)) for t, c in zip(ts, cl) if c]


def indices(top_url: str, fetch: Callable[[str], dict]) -> tuple[dict, dict]:
    out, errors = {}, {}
    for key, (top_sym, yahoo_sym, name, exch) in INDICES.items():
        summary, source = None, None
        try:
            bars = fetch(f"{top_url}/api/bars?symbol={urllib.parse.quote(top_sym, safe='')}").get("bars") or []
            summary, source = summarise([(str(b["time"])[:10], float(b["close"])) for b in bars]), "TOP"
        except Exception as exc:  # noqa: BLE001 - fall back to Yahoo
            errors[f"{key}/top"] = str(exc)[:80]
        if summary is None:
            try:
                summary, source = summarise(yahoo_closes(fetch(YAHOO.format(sym=urllib.parse.quote(yahoo_sym, safe=""))))), "Yahoo"
            except Exception as exc:  # noqa: BLE001
                errors[f"{key}/yahoo"] = str(exc)[:80]
        if summary:
            out[key] = {**summary, "name": name, "exchange": exch, "source": source}
    return out, errors


# ---------------------------------------------------------------- F&O

def parse_mktlots(text: str, underlying: str = "NIFTY") -> int | None:
    """Lot for the nearest listed month of `underlying` in NSE's fo_mktlots.csv."""
    for raw in text.replace("\r", "").split("\n"):
        cells = [c.strip() for c in raw.split(",")]
        if len(cells) > 2 and cells[1].upper() == underlying:
            for c in cells[2:]:
                if c.isdigit() and int(c) > 0:
                    return int(c)
    return None


def parse_participant_oi(text: str) -> dict | None:
    """FII index-futures long share and the file's date from NSE's fao_participant_oi file."""
    lines = [x for x in text.replace("\r", "").split("\n") if x.strip()]
    if not lines or "participant wise open interest" not in lines[0].lower():
        return None
    m = re.search(r"as on\s+([A-Za-z]{3})\s+(\d{1,2}),\s*(\d{4})", lines[0])
    for row in csv.reader(io.StringIO("\n".join(lines[2:]))):
        if row and row[0].strip() == "FII":
            try:
                lo, sh = float(row[1]), float(row[2])
            except (IndexError, ValueError):
                return None
            day = date(int(m.group(3)), MONTHS[m.group(1).upper()], int(m.group(2))).isoformat() if m and m.group(1).upper() in MONTHS else None
            return {"fii_long_pct": round(lo / (lo + sh) * 100, 2) if lo + sh > 0 else None, "day": day}
    return None


def next_tuesday(today: date) -> date:
    return today + timedelta(days=(1 - today.weekday()) % 7)


def fno(top_url: str, fetch: Callable[[str], dict], text: Callable[[str], str], today: date) -> tuple[dict, dict]:
    out: dict = {}
    errors: dict = {}
    try:
        s = fetch(f"{top_url}/api/fo/specs?symbol=IDX%3ANIFTY50")
        exp = (s.get("expiries") or [None])[0]
        if exp:
            out.update(expiry=exp["date"], expiry_kind=exp.get("kind", ""), lot=s.get("lot_now"), expiry_source="TOP rules + bhavcopy")
    except Exception as exc:  # noqa: BLE001
        errors["fo/top"] = str(exc)[:80]
    if not out.get("lot"):
        try:
            out["lot"] = parse_mktlots(text(MKTLOTS))
        except Exception as exc:  # noqa: BLE001
            errors["fo/mktlots"] = str(exc)[:80]
    if not out.get("expiry"):
        out.update(expiry=next_tuesday(today).isoformat(), expiry_kind="weekly", expiry_source="rule: Nifty weekly on Tuesday")
    for back in range(0, 8):
        d = today - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            p = parse_participant_oi(text(PART_OI.format(dmy=d.strftime("%d%m%Y"))))
        except Exception:  # noqa: BLE001 - not published yet; try the day before
            continue
        if p:
            out.update(fii_long_pct=p["fii_long_pct"], oi_day=p["day"])
            break
    else:
        errors["fo/participant_oi"] = "no file in the last week"
    return out, errors


# ---------------------------------------------------------------- social

def social(folder: Path | None) -> tuple[dict, dict]:
    if folder is None or not (Path(folder) / "sources.csv").is_file():
        return {}, {"social": "social-alpha output folder not found"}
    folder = Path(folder)
    posts = {"x": 0, "tg": 0}
    accounts: dict[str, set] = {"x": set(), "tg": set()}
    with (folder / "sources.csv").open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            p = (r.get("platform") or "").strip()
            if p in posts:
                try:
                    posts[p] += int(float(r.get("posts") or 0))
                except ValueError:
                    pass
                accounts[p].add((r.get("author") or "").strip())
    calls = scored = 0
    if (folder / "calls.csv").is_file():
        with (folder / "calls.csv").open(newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                calls += 1
                scored += 1 if (r.get("x20") or "").strip() else 0
    mtime = datetime.fromtimestamp((folder / "sources.csv").stat().st_mtime).date().isoformat()
    return {"x_posts": posts["x"], "x_accounts": len(accounts["x"] - {""}), "tg_posts": posts["tg"], "tg_channels": len(accounts["tg"] - {""}),
            "calls": calls, "scored": scored, "as_of": mtime}, {}


def default_social_dir() -> Path | None:
    env = os.environ.get("TRADETREKLENS_SOCIAL_DIR")
    if env:
        return Path(env)
    guess = Path.home() / "projects" / "social-alpha" / "output"
    return guess if guess.is_dir() else None


def gather(top_url: str | None = None, social_dir: Path | None = None, fetch: Callable[[str], dict] = _json,
           text: Callable[[str], str] = _text, today: date | None = None) -> dict:
    if offline():
        return {"offline": True}
    top = (top_url or os.environ.get("TRADETREKLENS_TOP_URL") or "http://127.0.0.1:8000").rstrip("/")
    t = today or date.today()
    idx, e1 = indices(top, fetch)
    fo, e2 = fno(top, fetch, text, t)
    so, e3 = social(social_dir if social_dir is not None else default_social_dir())
    return {"indices": idx, "fo": fo, "social": so, "errors": {**e1, **e2, **e3}, "gathered": t.isoformat()}
