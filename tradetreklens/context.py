"""Indian market context for the square: NSE and BSE indices, F&O, and social reach. Aggregates only, never a stock.

Sources, each optional (a missing one leaves its card saying "no data"):
- indices: your TOP desk's /api/bars (IDX:NIFTY50, IDX:BSE:SENSEX, IDX:NIFTYBANK, IDX:INDIAVIX), else Yahoo
  (^NSEI, ^BSESN, ^NSEBANK, ^INDIAVIX);
- F&O: the next Nifty expiry and lot from TOP's /api/fo/specs; otherwise the lot from NSE's fo_mktlots.csv and the
  expiry from the current rule (weekly, Tuesday), labelled as rule-based. FII and DII index-futures long shares come
  together from one NSE participant-wise open interest file (never one without the other);
- social: social-alpha's output/sources.csv (X and Telegram posts and accounts) and output/calls.csv (calls scored).
- analysis: Nifty trend, EMA 20/50/200 and volume surge from the same index series; P/E, P/B and dividend yield from
  NSE's daily index file; geopolitical and macro risk words counted in Google News India headlines (counts only).

TRADETREKLENS_OFFLINE=1 turns every fetch off (tests, CI).
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
INDICES = {"NIFTY50": ("IDX:NIFTY50", "^NSEI", "Nifty 50", "NSE"), "SENSEX": ("IDX:BSE:SENSEX", "^BSESN", "Sensex", "BSE"),
           "BANKNIFTY": ("IDX:NIFTYBANK", "^NSEBANK", "Bank Nifty", "NSE"), "INDIAVIX": ("IDX:INDIAVIX", "^INDIAVIX", "India VIX", "NSE")}
MKTLOTS = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
PART_OI = "https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{dmy}.csv"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=2y&interval=1d"
VALUATION = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{dmy}.csv"
NEWS = ("https://news.google.com/rss/search?q=India+stock+market+geopolitics+OR+tariff+OR+sanctions+OR+war+OR+crude"
        "&hl=en-IN&gl=IN&ceid=IN:en")
GEO_WORDS = ("war", "missile", "border", "sanction", "tariff", "crude", "oil", "opec", "fed", "rbi", "election", "ceasefire",
             "conflict", "attack", "strike", "geopolitic", "dollar", "rupee", "china", "pakistan", "russia", "iran", "israel", "us yield")
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}


def offline() -> bool:
    return os.environ.get("TRADETREKLENS_OFFLINE", "") not in ("", "0")


def _get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _json(url: str) -> dict:
    timeout = 5 if url.endswith("/api/health") else 15
    return json.loads(_get(url, timeout).decode("utf-8", "replace"))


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


def yahoo_rows(payload: dict) -> list[tuple[str, float, float]]:
    """[(day, close, volume)] from a Yahoo chart response; rows without a close are dropped."""
    try:
        res = payload["chart"]["result"][0]
        q = res["indicators"]["quote"][0]
        ts, cl = res["timestamp"], q["close"]
    except (KeyError, IndexError, TypeError):
        return []
    vol = q.get("volume") or [0] * len(ts)
    off = int((res.get("meta") or {}).get("gmtoffset") or 19800)
    return [(datetime.utcfromtimestamp(t + off).date().isoformat(), float(c), float(v or 0)) for t, c, v in zip(ts, cl, vol) if c]


def yahoo_closes(payload: dict) -> list[tuple[str, float]]:
    return [(d, c) for d, c, _ in yahoo_rows(payload)]


def _ema_last(xs: list[float], n: int) -> float | None:
    if len(xs) < n:
        return None
    k, e = 2 / (n + 1), sum(xs[:n]) / n
    for x in xs[n:]:
        e = x * k + e * (1 - k)
    return e


def technicals(rows: list[tuple[str, float, float]]) -> dict | None:
    """Trend, EMA stack and volume surge for an index from [(day, close, volume)], oldest first."""
    closes = [c for _, c, _ in rows if c and c > 0]
    if len(closes) < 60:
        return None
    last = closes[-1]
    e20, e50, e200 = _ema_last(closes, 20), _ema_last(closes, 50), _ema_last(closes, 200)
    above = [e for e in (e20, e50, e200) if e is not None and last > e]
    known = [e for e in (e20, e50, e200) if e is not None]
    if len(above) == len(known):
        trend = "Up"
    elif not above:
        trend = "Down"
    else:
        trend = "Mixed"
    vols = [v for _, _, v in rows if v and v > 0]
    surge = round((sum(vols[-5:]) / 5) / (sum(vols[-60:]) / 60), 2) if len(vols) >= 60 and sum(vols[-60:]) > 0 else None
    return {"trend": trend, "above": len(above), "of": len(known), "ema20": round(e20, 2), "ema50": round(e50, 2),
            "ema200": None if e200 is None else round(e200, 2), "ema_gap": round(e20 / e50 - 1, 4), "vol_surge": surge}


def parse_valuation(text: str, name: str = "Nifty 50") -> dict | None:
    """P/E, P/B, dividend yield and volume for one index from NSE's ind_close_all file."""
    body = text.lstrip("\ufeff")
    if not body.startswith("Index Name"):
        return None
    for r in csv.DictReader(io.StringIO(body)):
        if (r.get("Index Name") or "").strip().lower() == name.lower():
            def num(k):
                try:
                    return float((r.get(k) or "").strip())
                except ValueError:
                    return None
            return {"pe": num("P/E"), "pb": num("P/B"), "dy": num("Div Yield"), "volume": num("Volume"), "day": (r.get("Index Date") or "").strip()}
    return None


def parse_news(text: str, now: datetime, hours: int = 48) -> dict | None:
    """Headline count and geopolitical keyword hits in the last `hours` from a Google News RSS feed. Counts only."""
    from email.utils import parsedate_to_datetime

    items = re.findall(r"<item>(.*?)</item>", text or "", re.S)
    if not items:
        return None
    recent, hits = 0, {}
    for it in items:
        m = re.search(r"<pubDate>(.*?)</pubDate>", it)
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        try:
            when = parsedate_to_datetime(m.group(1)) if m else None
        except (TypeError, ValueError):
            when = None
        if when is None or (now - when).total_seconds() > hours * 3600:
            continue
        recent += 1
        title = (t.group(1) if t else "").lower()
        flagged = False
        for w in GEO_WORDS:
            if re.search(rf"\b{re.escape(w)}(?:s|es|ed|ing|al)?\b", title):
                hits[w] = hits.get(w, 0) + 1
                flagged = True
        if flagged:
            hits["_flagged"] = hits.get("_flagged", 0) + 1
    flagged = hits.pop("_flagged", 0)
    top = [w for w, _ in sorted(hits.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    return {"headlines": recent, "flagged": flagged, "top": top, "hours": hours}


def indices(top_url: str | None, fetch: Callable[[str], dict]) -> tuple[dict, dict]:
    out, errors = {}, {}
    for key, (top_sym, yahoo_sym, name, exch) in INDICES.items():
        rows, source = [], None
        if top_url:
            try:
                bars = fetch(f"{top_url}/api/bars?symbol={urllib.parse.quote(top_sym, safe='')}").get("bars") or []
                rows, source = [(str(b["time"])[:10], float(b["close"]), float(b.get("volume") or 0)) for b in bars], "TOP"
            except Exception as exc:  # noqa: BLE001 - fall back to Yahoo
                errors[f"{key}/top"] = str(exc)[:80]
        if not rows:
            try:
                rows, source = yahoo_rows(fetch(YAHOO.format(sym=urllib.parse.quote(yahoo_sym, safe="")))), "Yahoo"
            except Exception as exc:  # noqa: BLE001
                errors[f"{key}/yahoo"] = str(exc)[:80]
        summary = summarise([(d, c) for d, c, _ in rows])
        if summary:
            out[key] = {**summary, "name": name, "exchange": exch, "source": source}
            if key == "NIFTY50":
                out[key]["tech"] = technicals(rows)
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
    """FII and DII index-futures long share, from one NSE fao_participant_oi file, so both are the same day.

    Returns None unless both rows are present: one side of the flow without the other is not reported."""
    lines = [x for x in text.replace("\r", "").split("\n") if x.strip()]
    if not lines or "participant wise open interest" not in lines[0].lower():
        return None
    m = re.search(r"as on\s+([A-Za-z]{3})\s+(\d{1,2}),\s*(\d{4})", lines[0])
    shares = {}
    for row in csv.reader(io.StringIO("\n".join(lines[2:]))):
        who = row[0].strip() if row else ""
        if who in ("FII", "DII"):
            try:
                lo, sh = float(row[1]), float(row[2])
            except (IndexError, ValueError):
                return None
            shares[who] = round(lo / (lo + sh) * 100, 2) if lo + sh > 0 else None
    if set(shares) != {"FII", "DII"}:
        return None
    day = date(int(m.group(3)), MONTHS[m.group(1).upper()], int(m.group(2))).isoformat() if m and m.group(1).upper() in MONTHS else None
    return {"fii_long_pct": shares["FII"], "dii_long_pct": shares["DII"], "day": day}


def next_tuesday(today: date) -> date:
    return today + timedelta(days=(1 - today.weekday()) % 7)


def fno(top_url: str | None, fetch: Callable[[str], dict], text: Callable[[str], str], today: date) -> tuple[dict, dict]:
    out: dict = {}
    errors: dict = {}
    try:
        if not top_url:
            raise OSError("TOP desk not reachable")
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
            out.update(fii_long_pct=p["fii_long_pct"], dii_long_pct=p["dii_long_pct"], oi_day=p["day"])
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


def valuation(text: Callable[[str], str], today: date) -> tuple[dict, dict]:
    for back in range(0, 8):
        d = today - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            v = parse_valuation(text(VALUATION.format(dmy=d.strftime("%d%m%Y"))))
        except Exception:  # noqa: BLE001 - not published yet
            continue
        if v and v.get("pe"):
            return v, {}
    return {}, {"valuation": "no NSE index file in the last week"}


def news(text: Callable[[str], str], now: datetime) -> tuple[dict, dict]:
    try:
        n = parse_news(text(NEWS), now)
    except Exception as exc:  # noqa: BLE001
        return {}, {"news": str(exc)[:80]}
    return (n, {}) if n else ({}, {"news": "no headlines"})


def top_alive(top_url: str, fetch: Callable[[str], dict], tries: int = 3, pause: float = 2.0) -> bool:
    """True if the TOP desk answers /api/health. Retried, because one slow answer (for example during its evening
    update) would otherwise blank every index card for the whole run."""
    for n in range(tries):
        try:
            if fetch(f"{top_url}/api/health").get("ok"):
                return True
        except Exception:  # noqa: BLE001
            pass
        if n + 1 < tries:
            time.sleep(pause)
    return False


def demo(today: date | None = None) -> dict:
    """Synthetic market context for the demo and for screenshots: no network, labelled "demo", and internally
    consistent (Nifty 50, Sensex and Bank Nifty move the same way by similar amounts), so a post never shows a real
    or odd-looking market number."""
    t = (today or date.today()).isoformat()
    exp = today or date.today()
    exp = exp + timedelta(days=(1 - exp.weekday()) % 7)

    def ix(name, exch, close, y, m):
        return {"close": close, "as_of": t, "chg_1y": y, "chg_20d": m, "name": name, "exchange": exch, "source": "demo"}

    nifty = ix("Nifty 50", "NSE", 24800.0, 0.064, 0.021)
    nifty["tech"] = {"trend": "Up", "above": 3, "of": 3, "ema20": 24610.0, "ema50": 24180.0, "ema200": 23420.0,
                     "ema_gap": 0.0178, "vol_surge": 1.12}
    return {"demo": True,
            "indices": {"NIFTY50": nifty, "SENSEX": ix("Sensex", "BSE", 81500.0, 0.058, 0.019),
                        "BANKNIFTY": ix("Bank Nifty", "NSE", 55200.0, 0.071, 0.024),
                        "INDIAVIX": ix("India VIX", "NSE", 13.9, -0.08, -0.03)},
            "fo": {"expiry": exp.isoformat(), "expiry_kind": "weekly", "lot": 75, "expiry_source": "demo",
                   "fii_long_pct": 38.0, "dii_long_pct": 57.0, "oi_day": t},
            "social": {"x_posts": 42000, "x_accounts": 40, "tg_posts": 36000, "tg_channels": 4, "calls": 3100,
                       "scored": 2900, "as_of": t},
            "valuation": {"pe": 21.5, "pb": 3.4, "dy": 1.3, "volume": 0.0, "day": t},
            "news": {"flagged": 5, "top": ["crude", "rbi", "tariff"], "hours": 48, "headlines": 64},
            "errors": {}, "gathered": t}


def gather(top_url: str | None = None, social_dir: Path | None = None, fetch: Callable[[str], dict] = _json,
           text: Callable[[str], str] = _text, today: date | None = None, now: datetime | None = None) -> dict:
    if offline():
        return {"offline": True}
    top = (top_url or os.environ.get("TRADETREKLENS_TOP_URL") or "http://127.0.0.1:8000").rstrip("/")
    t = today or date.today()
    errors: dict = {}
    if not top_alive(top, fetch):
        errors["top"] = "TOP desk not reachable; using Yahoo and NSE archives"
        top = None
    idx, e1 = indices(top, fetch)
    fo, e2 = fno(top, fetch, text, t)
    so, e3 = social(social_dir if social_dir is not None else default_social_dir())
    val, e4 = valuation(text, t)
    nw, e5 = news(text, now or datetime.now(timezone.utc))
    return {"indices": idx, "fo": fo, "social": so, "valuation": val, "news": nw,
            "errors": {**errors, **e1, **e2, **e3, **e4, **e5}, "gathered": t.isoformat()}
