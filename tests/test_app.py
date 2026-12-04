"""Providers, the full research run (re-validation and demotion), snapshot validation, the server and the page."""

from __future__ import annotations

import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from tradetreklens import data, gate, research, server, snapshot
from tests.support import gen

WEB = Path(server.__file__).resolve().parent / "web"


def yahoo_payload(n=5, adj=True, gap=False):
    ts = [1764633600 + 86400 * i for i in range(n)]
    closes = [100.0 + i for i in range(n)]
    q = {"open": list(closes), "high": [c + 1 for c in closes], "low": [c - 1 for c in closes], "close": list(closes), "volume": [1000] * n}
    if gap:
        q["close"][2] = None
    ind = {"quote": [q]}
    if adj:
        ind["adjclose"] = [{"adjclose": [c / 2 for c in closes]}]
    return {"chart": {"result": [{"meta": {"gmtoffset": 19800}, "timestamp": ts, "indicators": ind}]}}


class Providers(unittest.TestCase):
    def test_yahoo_adjusts_ohlc(self):
        bars = data.parse_yahoo(yahoo_payload())
        self.assertEqual(len(bars), 5)
        self.assertAlmostEqual(bars[0]["close"], 50.0)
        self.assertAlmostEqual(bars[0]["high"], 50.5)
        self.assertEqual(bars[0]["time"], "2025-12-02")

    def test_yahoo_skips_gaps_and_no_adj(self):
        self.assertEqual(len(data.parse_yahoo(yahoo_payload(gap=True))), 4)
        self.assertAlmostEqual(data.parse_yahoo(yahoo_payload(adj=False))[0]["close"], 100.0)

    def test_yahoo_bad(self):
        for bad in ({}, {"chart": {"result": []}}, {"chart": {"result": [{"timestamp": [1], "indicators": {"quote": [{"close": [None], "open": [None], "high": [None], "low": [None]}]}}]}}):
            with self.assertRaises(data.NoData):
                data.parse_yahoo(bad)

    def test_yahoo_tickers(self):
        self.assertEqual(data.YahooProvider.ticker("TCS"), "TCS.NS")
        self.assertEqual(data.YahooProvider.ticker("NSE:M&M"), "M&M.NS")
        self.assertEqual(data.YahooProvider.ticker(data.INDEX), "^NSEI")

    def test_yahoo_universe(self):
        self.assertEqual(len(data.YahooProvider().symbols()), 50)
        with self.assertRaises(data.NoData):
            data.YahooProvider().symbols("smallcap")

    def test_top_provider(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if url.endswith("/api/symbols"):
                return {"symbols": [{"symbol": "TCS", "universe": "nifty50"}, {"symbol": "X", "universe": "bse"}]}
            return {"bars": [{"time": "2026-12-02", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 9}]}

        p = data.TopProvider("http://h:1", fetch)
        self.assertEqual(p.symbols(), ["TCS"])
        self.assertEqual(p.bars("NSE:M&M")[0]["close"], 1.5)
        self.assertIn("symbol=NSE%3AM%26M", calls[-1])
        p.index_bars()
        self.assertIn("IDX%3ANIFTY50", calls[-1])

    def test_top_empty(self):
        p = data.TopProvider("http://h:1", lambda u: {"symbols": [], "bars": []})
        with self.assertRaises(data.NoData):
            p.symbols()
        with self.assertRaises(data.NoData):
            p.bars("TCS")

    def test_pick(self):
        self.assertEqual(data.pick("auto", probe=lambda p: False).name, "demo")
        self.assertEqual(data.pick("auto", probe=lambda p: p.name == "yahoo").name, "yahoo")
        with self.assertRaises(ValueError):
            data.pick("bloomberg")

    def test_cache_hits(self):
        calls = []

        class P(data.Provider):
            name = "fake"

            def bars(self, s):
                calls.append(s)
                return [{"time": "2026-01-01", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 0}]

        with tempfile.TemporaryDirectory() as d:
            c = data.Cached(P(), Path(d))
            c.bars("NSE:M&M")
            c.bars("NSE:M&M")
            self.assertEqual(calls, ["NSE:M&M"])
            self.assertTrue((Path(d) / "fake" / "NSE_M_M.json").is_file())


def _clean(self, c):
    bars, n = c
    out = data.clean(bars)
    self.assertEqual(len(out), n)
    for b in out:
        self.assertTrue(b["low"] <= min(b["open"], b["close"]) <= max(b["open"], b["close"]) <= b["high"])
    self.assertEqual([b["time"] for b in out], sorted({b["time"] for b in out}))


B = {"time": "2026-01-02", "open": 10, "high": 9, "low": 11, "close": 10}
gen(Providers, "clean", [([B], 1), ([B, B], 1), ([dict(B, close=0)], 0), ([dict(B, open="x")], 0), ([dict(B, close=float("nan"))], 0),
                         ([dict(B, time="2026-01-03"), B], 2), ([{"time": "2026-01-02"}], 0), ([dict(B, volume=-5)], 1)], _clean)


def _demo(self, seed):
    p = data.DemoProvider(4, 300, seed)
    a, b = p.bars(p.symbols()[0]), p.bars(p.symbols()[0])
    self.assertEqual(a, b)
    self.assertEqual(len(a), 300)
    self.assertEqual(data.clean(a), [dict(x, volume=x["volume"]) for x in a])
    self.assertEqual([p.planted(s) for s in p.symbols()], [True, False, False, False])


gen(Providers, "demo", list(range(5)), _demo)


class DemoIsSynthetic(unittest.TestCase):
    def test_no_real_tickers(self):
        names = data.DemoProvider(20).symbols()
        self.assertTrue(all(n.startswith("DEMO") for n in names))
        self.assertFalse(set(names) & set(data.NIFTY50))

    def test_index_cards_never_use_synthetic_bars(self):
        with tempfile.TemporaryDirectory() as d:
            research.Run(Path(d), data.DemoProvider(2, 600), workers=1).execute()
            s = snapshot.build(Path(d))
        top = {c["id"]: c for c in s["sides"]["top"]}
        for cid in ("nifty50", "sensex", "banknifty", "vix"):
            self.assertFalse(top[cid]["ok"], cid)
            self.assertEqual(top[cid]["value"], "—")
        self.assertIn("Demo names", top["breadth"]["sub"])

    def test_hypothesis_wording(self):
        with tempfile.TemporaryDirectory() as d:
            research.Run(Path(d), data.DemoProvider(4, 1200), workers=1).execute()
            s = snapshot.build(Path(d))
        for c in s["sides"]["right"]:
            if c["ok"] and c["title"].startswith("Hypothesis"):
                self.assertIn("not a pick", c["detail"])
                self.assertIn("past data", c["sub"])
        self.assertIn("not a broker", s["disclaimer"])

    def test_prepare_demo_runs_once(self):
        from tradetreklens import cli
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(cli.prepare_demo(Path(d)))
            self.assertFalse(cli.prepare_demo(Path(d)))
            self.assertEqual(json.loads((Path(d) / "last_run.json").read_text())["source"], "demo")


class PaperOnly(unittest.TestCase):
    def test_page_shows_paper_only(self):
        self.assertIn("not a broker", HTML.split("<main>")[0])
        self.assertIn('id="paper-tag"', HTML)

    def test_readme_images_exist(self):
        root = Path(server.__file__).resolve().parents[1]
        readme = (root / "README.md").read_text()
        paths = re.findall(r'src="(docs/[^"]+)"', readme)
        self.assertGreaterEqual(len(paths), 2)
        for rel in paths:
            self.assertTrue((root / rel).is_file(), rel)

    def test_big_mode_styles(self):
        css = (WEB / "neon.css").read_text()
        self.assertIn(".big .card .v", css)
        self.assertIn("BIG", JS)

    def test_readme_says_paper_only_early(self):
        readme = (Path(server.__file__).resolve().parents[1] / "README.md").read_text()
        self.assertIn("not a broker", readme[:1500])


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        cls.out = research.Run(cls.home, data.DemoProvider(4, 1200), workers=2).execute()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_files(self):
        p = research.paths(self.home)
        for k in ("last", "survivors", "memory_db", "memory_md"):
            self.assertTrue(Path(p[k]).is_file(), k)
        self.assertTrue((p["shards"] / "worker-1.json").is_file())

    def test_shape(self):
        o = self.out
        self.assertEqual(o["schema"], research.SCHEMA)
        self.assertEqual(o["source"], "demo")
        self.assertEqual(o["symbols"], 4)
        self.assertEqual(o["funnel"][0]["remaining"], o["tried"])
        self.assertLessEqual(o["effective_trials"], o["tried"])
        self.assertEqual(o["board"]["verified"], 4)
        self.assertEqual(o["board"]["mismatches"], 0)

    def test_only_planted_survives(self):
        p = data.DemoProvider(4, 1200)
        self.assertTrue(all(p.planted(w["symbol"]) for w in self.out["survivors"]))

    def test_survivors_json_readable(self):
        s = json.loads(research.paths(self.home)["survivors"].read_text())
        self.assertEqual(s["schema"], "tradetreklens/survivors@1")
        for w in s["survivors"]:
            self.assertIn(w["family"], gate_families())
            self.assertIn("params", w)

    def test_demotion(self):
        p = research.paths(self.home)
        fake = {"symbol": data.DemoProvider(4, 1200).symbols()[1], "id": "trend-dead", "family": "trend", "params": {"fast": 50, "slow": 200},
                "strategy": {"id": "trend-dead", "family": "trend", "params": {"fast": 50, "slow": 200}}, "first_seen": "2025-01-01"}
        p["survivors"].write_text(json.dumps({"survivors": [fake]}))
        out = research.Run(self.home, data.DemoProvider(4, 1200), workers=1).execute()
        self.assertEqual([d["id"] for d in out["demoted"]], ["trend-dead"])
        self.assertTrue(out["demoted"][0]["reason"])

    def test_revalidate_missing_data(self):
        def boom(s):
            raise data.NoData("gone")
        alive, dead = research.revalidate([{"symbol": "X", "strategy": {}}], boom, gate.GateConfig())
        self.assertEqual((alive[0]["status"], dead), ("probation", []))


def gate_families():
    from tradetreklens.agents import FAMILIES
    return FAMILIES


class Snapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            research.Run(Path(d), data.DemoProvider(2, 600), workers=1).execute()
            cls.snap = snapshot.build(Path(d))

    def test_valid(self):
        self.assertEqual(snapshot.validate(self.snap), [])

    def test_empty_home_is_valid(self):
        with tempfile.TemporaryDirectory() as d:
            s = snapshot.build(Path(d))
            self.assertEqual(snapshot.validate(s), [])
            self.assertFalse(s["ready"])
            self.assertTrue(all(not c["ok"] for c in s["sides"]["right"]))

    def test_memory_counted(self):
        self.assertGreaterEqual(self.snap["memory"]["runs"], 1)
        self.assertLessEqual(self.snap["memory"]["lines"], 200)


def _mutate(path, value):
    def f(s):
        o = s
        for k in path[:-1]:
            o = o[k]
        if value is KeyError:
            del o[path[-1]]
        else:
            o[path[-1]] = value
    return f


MUTATIONS = [_mutate(["schema"], "x"), _mutate(["sides"], KeyError), _mutate(["sides", "top"], []), _mutate(["sides", "left", 0, "side"], "right"),
             _mutate(["sides", "right", 1, "weight"], 3), _mutate(["sides", "bottom", 2, "tone"], "angry"), _mutate(["memory", "lines"], 201),
             _mutate(["center", "funnel"], []), _mutate(["dip"], KeyError), lambda s: s["center"]["funnel"].reverse(), lambda s: s.clear()]


def _mutation(self, m):
    with tempfile.TemporaryDirectory() as d:
        s = snapshot.build(Path(d))
    s["center"]["funnel"][0]["remaining"] = 5
    self.assertEqual(snapshot.validate(s), [])
    m(s)
    self.assertNotEqual(snapshot.validate(s), [])


gen(Snapshot, "mutation", MUTATIONS, _mutation)
gen(Snapshot, "card_weight", [(-1, 0.05), (0, 0.05), (0.5, 0.5), (9, 1.0), (float("nan"), 0.05), ("x", 0.05)],
    lambda self, c: self.assertEqual(snapshot.card("top", "a", "t", "v", weight=c[0])["weight"], c[1]))
gen(Snapshot, "pct", [(0.0123, "+1.2%"), (-0.5, "-50.0%"), (None, "—"), (float("nan"), "—")], lambda self, c: self.assertEqual(snapshot.pct(c[0]), c[1]))


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.state = server.State(Path(cls.tmp.name), "demo")
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.state))
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path, body=None, raw=None):
        data_ = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data_, method="POST" if data_ is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_page(self):
        code, body = self.call("/")
        self.assertEqual(code, 200)
        self.assertIn(b"TradeTrekLens", body)

    def test_snapshot_before_run(self):
        with tempfile.TemporaryDirectory() as d:
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(server.State(Path(d), "demo")))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/snapshot", timeout=30) as r:
                    self.assertEqual(r.status, 200)
                    self.assertFalse(json.loads(r.read())["ready"])
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_status_idle(self):
        self.assertFalse(json.loads(self.call("/api/status")[1])["running"])

    def test_memory_search_empty(self):
        self.assertEqual(json.loads(self.call("/api/memory/search?q=x")[1])["hits"], [])

    def test_unknown_routes(self):
        self.assertEqual(self.call("/nope")[0], 404)
        self.assertEqual(self.call("/api/nope", {})[0], 404)

    def test_body_too_large(self):
        self.assertEqual(self.call("/api/run", raw=b"x" * 20000)[0], 413)

    def test_run_then_snapshot(self):
        code, _ = self.call("/api/run", {"provider": "demo", "workers": 1, "limit": 2})
        self.assertEqual(code, 202)
        self.state.thread.join(120)
        snap = json.loads(self.call("/api/snapshot")[1])
        self.assertTrue(snap["ready"])
        self.assertEqual(snap["source"], "demo")
        self.assertIn("survivors", json.loads(self.call("/api/survivors.json")[1]))
        self.assertGreaterEqual(len(json.loads(self.call("/api/memory/search?q=family")[1])["hits"]), 1)


gen(Server, "bad_run", [{"provider": "bloomberg"}, {"workers": 0}, {"workers": 9}, {"workers": "2"}, {"workers": True}, {"limit": 0},
                        {"limit": "x"}, {"limit": 501}],
    lambda self, b: self.assertEqual(self.call("/api/run", b)[0], 400))
gen(Server, "bad_json", [b"{", b"[1,2]", b"\"str\"", b"null"], lambda self, raw: self.assertEqual(self.call("/api/run", raw=raw)[0], 400))
gen(Server, "web_file", [("/", "index.html"), ("/app.js", "app.js"), ("/neon.css", "neon.css"), ("/../cli.py", None), ("/%2e%2e/cli.py", None),
                         ("/..%5cx", None), ("/nope.js", None), ("/a/../../x", None), ("/%00", None)],
    lambda self, c: self.assertEqual(None if server.web_file(c[0]) is None else server.web_file(c[0]).name, c[1]))


HTML = (WEB / "index.html").read_text()
JS = (WEB / "app.js").read_text()
IDS = sorted(set(re.findall(r'\$\("#([\w-]+)', JS)))


class Web(unittest.TestCase):
    def test_assets(self):
        for f in ("index.html", "app.js", "neon.css"):
            self.assertTrue((WEB / f).is_file())

    def test_no_inline_handlers(self):
        self.assertNotRegex(HTML, r"\son[a-z]+=")

    def test_escapes(self):
        self.assertIn("const esc", JS)
        self.assertNotRegex(JS, r"innerHTML = [^`\"'(]*\bc\.title\b")

    def test_neon_palette(self):
        css = (WEB / "neon.css").read_text().lower()
        for colour in ("#b026ff", "#2f6bff", "#22d3ee"):
            self.assertIn(colour, css)


gen(Web, "id", IDS, lambda self, i: self.assertRegex(HTML, rf'id="{re.escape(i)}"'))


if __name__ == "__main__":
    unittest.main()
