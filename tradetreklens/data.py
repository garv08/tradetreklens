"""Daily bars for Indian stocks. Providers, tried in order by `auto`:

- top:   your local TOP desk's HTTP API (http://127.0.0.1:8000), split/bonus adjusted. No database lock is taken.
- yahoo: Yahoo's public chart endpoint (SYMBOL.NS), adjusted closes rescaled onto OHLC.
- demo:  deterministic synthetic bars, for CI and for trying the desk offline. Always labelled as demo.

Bars are cached as small JSON files so a second run does not refetch. One symbol is loaded at a time.
"""

from __future__ import annotations

import json
import math
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

IST = timezone(timedelta(hours=5, minutes=30))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
NIFTY50 = ["ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV", "BEL", "BHARTIARTL",
           "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT", "ETERNAL", "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO",
           "HINDALCO", "HINDUNILVR", "ICICIBANK", "INDUSINDBK", "INFY", "ITC", "JIOFIN", "JSWSTEEL", "KOTAKBANK", "LT",
           "M&M", "MARUTI", "NESTLEIND", "NTPC", "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SBIN", "SHRIRAMFIN",
           "SUNPHARMA", "TATACONSUM", "TATAMOTORS", "TATASTEEL", "TCS", "TECHM", "TITAN", "TRENT", "ULTRACEMCO", "WIPRO"]
INDEX = "NIFTY50"
FIELDS = ("time", "open", "high", "low", "close", "volume")


class NoData(RuntimeError):
    pass


def _get_json(url: str, timeout: float = 25) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def clean(bars: list[dict]) -> list[dict]:
    """Sorted, de-duplicated bars with positive, consistent OHLC."""
    seen, out = set(), []
    for b in sorted(bars, key=lambda x: str(x.get("time"))):
        t = str(b.get("time"))[:10]
        try:
            o, h, lo, c = (float(b[k]) for k in ("open", "high", "low", "close"))
        except (KeyError, TypeError, ValueError):
            continue
        if t in seen or not all(math.isfinite(v) and v > 0 for v in (o, h, lo, c)):
            continue
        seen.add(t)
        h, lo = max(h, o, c), min(lo, o, c)
        v = b.get("volume") or 0
        out.append({"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": int(v) if isinstance(v, (int, float)) and v > 0 else 0})
    return out


class Provider:
    name = "base"

    def symbols(self, universe: str = "nifty50") -> list[str]:
        raise NotImplementedError

    def bars(self, symbol: str) -> list[dict]:
        raise NotImplementedError

    def index_bars(self) -> list[dict]:
        return self.bars(INDEX)


class TopProvider(Provider):
    name = "top"

    def __init__(self, base: str | None = None, fetch: Callable[[str], dict] = _get_json):
        self.base = (base or os.environ.get("TRADETREKLENS_TOP_URL") or "http://127.0.0.1:8000").rstrip("/")
        self.fetch = fetch

    def symbols(self, universe: str = "nifty50") -> list[str]:
        rows = self.fetch(f"{self.base}/api/symbols").get("symbols") or []
        out = [r["symbol"] for r in rows if r.get("universe") == universe]
        if not out:
            raise NoData(f"TOP has no symbols in universe {universe}")
        return out

    def bars(self, symbol: str) -> list[dict]:
        sym = "IDX:NIFTY50" if symbol == INDEX else symbol
        payload = self.fetch(f"{self.base}/api/bars?symbol={urllib.parse.quote(sym, safe='')}")
        bars = clean(payload.get("bars") or [])
        if not bars:
            raise NoData(f"TOP returned no bars for {symbol}")
        return bars


class YahooProvider(Provider):
    name = "yahoo"
    URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d&events=div%2Csplit"

    def __init__(self, rng: str = "10y", fetch: Callable[[str], dict] = _get_json):
        self.rng, self.fetch = rng, fetch

    def symbols(self, universe: str = "nifty50") -> list[str]:
        if universe != "nifty50":
            raise NoData("the yahoo provider only knows the Nifty 50 list")
        return list(NIFTY50)

    @staticmethod
    def ticker(symbol: str) -> str:
        return "^NSEI" if symbol == INDEX else symbol.split(":")[-1] + ".NS"

    def bars(self, symbol: str) -> list[dict]:
        url = self.URL.format(sym=urllib.parse.quote(self.ticker(symbol), safe=""), rng=self.rng)
        return parse_yahoo(self.fetch(url))


def parse_yahoo(payload: dict) -> list[dict]:
    """Yahoo chart JSON -> bars, with O/H/L rescaled by adjclose/close so splits and dividends line up."""
    try:
        res = payload["chart"]["result"][0]
        ts = res["timestamp"]
        q = res["indicators"]["quote"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise NoData("not a Yahoo chart response") from exc
    adj = ((res["indicators"].get("adjclose") or [{}])[0] or {}).get("adjclose")
    offset = int((res.get("meta") or {}).get("gmtoffset") or 19800)
    out = []
    for i, t in enumerate(ts):
        vals = [q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close")]
        if any(v is None for v in vals) or vals[3] <= 0:
            continue
        f = (adj[i] / vals[3]) if adj and adj[i] else 1.0
        day = datetime.fromtimestamp(t + offset, timezone.utc).date().isoformat()
        out.append({"time": day, "open": vals[0] * f, "high": vals[1] * f, "low": vals[2] * f, "close": vals[3] * f,
                    "volume": (q.get("volume") or [0] * len(ts))[i] or 0})
    bars = clean(out)
    if not bars:
        raise NoData("Yahoo returned no usable bars")
    return bars


class DemoProvider(Provider):
    """Synthetic, deterministic bars: trending, ranging and crashing stretches, so every strategy family gets tested.

    Every fourth symbol has a planted edge (a day's move partly reverses the next day), so the demo shows what a
    survivor looks like. The other symbols are noise, and the gate should find nothing in them. Names are synthetic
    (DEMO00, DEMO01, ...) so a demo screenshot never shows a real stock."""

    name = "demo"
    PLANTED = 0.7

    def __init__(self, n_symbols: int = 12, n_bars: int = 1200, seed: int = 7):
        self.n_symbols, self.n_bars, self.seed = n_symbols, n_bars, seed

    def planted(self, symbol: str) -> bool:
        syms = self.symbols()
        return symbol in syms and syms.index(symbol) % 4 == 0

    def symbols(self, universe: str = "nifty50") -> list[str]:
        return [f"DEMO{k:02d}" for k in range(self.n_symbols)]

    def bars(self, symbol: str) -> list[dict]:
        rng = random.Random(f"{self.seed}:{symbol}")
        p = 100 + rng.random() * 1900
        out = []
        d = date(2023, 1, 2)
        regime, left = 0, 0
        prev_r = 0.0
        revert = self.PLANTED if self.planted(symbol) else 0.0
        for _ in range(self.n_bars):
            while d.weekday() >= 5:
                d += timedelta(days=1)
            if left <= 0:
                regime, left = rng.choice([(0.0008, 0), (-0.0006, 0), (0.0, 0), (0.0015, 0)])[0], rng.randint(30, 120)
            left -= 1
            shock = -rng.uniform(0.06, 0.12) if rng.random() < 0.008 else 0.0
            r = regime + rng.gauss(0, 0.014) + shock - revert * prev_r
            prev_r = r
            o = p * (1 + rng.gauss(0, 0.004))
            c = max(1.0, p * (1 + r))
            h = max(o, c) * (1 + abs(rng.gauss(0, 0.006)))
            lo = min(o, c) * (1 - abs(rng.gauss(0, 0.006)))
            out.append({"time": d.isoformat(), "open": round(o, 2), "high": round(h, 2), "low": round(lo, 2), "close": round(c, 2),
                        "volume": int(rng.uniform(2e5, 4e6))})
            p = c
            d += timedelta(days=1)
        return out


class Cached(Provider):
    """Wraps a provider with a JSON file cache that expires after `ttl` seconds."""

    def __init__(self, inner: Provider, folder: Path, ttl: float = 6 * 3600):
        self.inner, self.folder, self.ttl = inner, Path(folder) / inner.name, ttl
        self.name = inner.name

    def symbols(self, universe: str = "nifty50") -> list[str]:
        return self.inner.symbols(universe)

    def _path(self, symbol: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in symbol)
        return self.folder / f"{safe}.json"

    def bars(self, symbol: str) -> list[dict]:
        path = self._path(symbol)
        if path.is_file() and time.time() - path.stat().st_mtime < self.ttl:
            try:
                return json.loads(path.read_text())
            except ValueError:
                pass
        bars = self.inner.bars(symbol)
        self.folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(bars, separators=(",", ":")))
        return bars


def pick(name: str = "auto", cache: Path | None = None, probe: Callable[[Provider], bool] | None = None) -> Provider:
    """A provider by name; `auto` tries top, then yahoo, then demo."""
    names = {"top": TopProvider, "yahoo": YahooProvider, "demo": DemoProvider}
    if name != "auto":
        if name not in names:
            raise ValueError(f"provider must be auto, {', '.join(names)}")
        prov = names[name]()
        return Cached(prov, cache) if cache and name != "demo" else prov

    def works(p: Provider) -> bool:
        try:
            return bool(p.symbols()) and bool(p.bars(p.symbols()[0]))
        except (NoData, OSError, urllib.error.URLError, ValueError, KeyError):
            return False

    probe = probe or works
    for cls in (TopProvider, YahooProvider):
        p = cls()
        if probe(p):
            return Cached(p, cache) if cache else p
    return DemoProvider()


def now_ist() -> datetime:
    return datetime.now(IST)
