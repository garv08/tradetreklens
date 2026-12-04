"""Indian market context: parsers, fallbacks, social counts and the NSE · BSE / F&O · Social sides of the square."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.support import gen
from tradetreklens import context as cx
from tradetreklens import data, research, snapshot

PART = '''""Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Dec 03, 2026"",,,
Client Type,Future Index Long,Future Index Short,Future Stock Long
Client,161960,76176,3132567
DII,51559,33325,321230
FII,40000,140421,1500000
TOTAL,283519,283922,5453797
'''
VALUATION = """Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield
Nifty 50,04-12-2026,25677.65,25802.65,25457.15,25698.9,50.4,.2,296632748,28669.54,20.93,3.15,1.33
Nifty Bank,04-12-2026,63285.7,64379.7,62616,64118.75,843.05,1.33,405589140,13124.71,14.17,1.93,.98
"""
RSS = """<rss><channel>
<item><title>Indian shares extend losses as high crude, US yields bite</title><pubDate>Fri, 04 Dec 2026 10:04:37 GMT</pubDate></item>
<item><title>Rupee slips as tariff worries return</title><pubDate>Fri, 04 Dec 2026 06:00:00 GMT</pubDate></item>
<item><title>Nifty closes flat ahead of RBI policy</title><pubDate>Thu, 03 Dec 2026 12:00:00 GMT</pubDate></item>
<item><title>Old war news</title><pubDate>Mon, 30 Nov 2026 12:00:00 GMT</pubDate></item>
<item><title>Broken date</title><pubDate>not a date</pubDate></item>
</channel></rss>"""
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)


def fake_text(url):
    if "participant" in url:
        return PART
    if "ind_close_all" in url:
        return VALUATION
    if "news.google" in url:
        return RSS
    return MKTLOTS


MKTLOTS = """UNDERLYING ,SYMBOL ,DEC-26 ,JAN-27
NIFTY 50 ,NIFTY ,65 ,65
NIFTY BANK ,BANKNIFTY ,30 ,30
"""


def bars(n=300, start=100.0, step=0.1):
    d0 = date(2025, 1, 1)
    return [{"time": (d0 + timedelta(days=i)).isoformat(), "close": start + i * step} for i in range(n)]


def fake_top(url):
    if url.endswith("/api/health"):
        return {"ok": True}
    if "/api/bars" in url:
        return {"bars": [dict(b, volume=1000 + (500 if i >= 395 else 0)) for i, b in enumerate(bars(400))]}
    if "/api/fo/specs" in url:
        return {"expiries": [{"date": "2026-12-08", "kind": "weekly"}], "lot_now": 65}
    raise RuntimeError("unknown")


def social_dir(tmp):
    d = Path(tmp)
    (d / "sources.csv").write_text("author,platform,posts\na,x,100\nb,x,50\nc,tg,70\nd,web,9\n")
    (d / "calls.csv").write_text("id,x20\n1,0.1\n2,\n3,-0.02\n")
    return d


class Offline(unittest.TestCase):
    def test_tests_run_offline(self):
        self.assertEqual(cx.gather(), {"offline": True})

    def test_offline_flag(self):
        with mock.patch.dict(os.environ, {"TRADETREKLENS_OFFLINE": "0"}):
            self.assertFalse(cx.offline())


class Parsers(unittest.TestCase):
    def test_participant_oi(self):
        p = cx.parse_participant_oi(PART)
        self.assertEqual(p, {"fii_long_pct": round(40000 / 180421 * 100, 2), "dii_long_pct": round(51559 / 84884 * 100, 2), "day": "2026-12-03"})

    def test_participant_needs_both_fii_and_dii(self):
        self.assertIsNone(cx.parse_participant_oi(PART.replace("DII,51559,33325,321230\n", "")))
        self.assertIsNone(cx.parse_participant_oi(PART.replace("FII,40000,140421,1500000\n", "")))

    def test_participant_bad(self):
        self.assertIsNone(cx.parse_participant_oi("hello"))
        self.assertIsNone(cx.parse_participant_oi('""Participant wise Open Interest""\nh\nClient,1,2\n'))

    def test_mktlots(self):
        self.assertEqual(cx.parse_mktlots(MKTLOTS), 65)
        self.assertEqual(cx.parse_mktlots(MKTLOTS, "BANKNIFTY"), 30)
        self.assertIsNone(cx.parse_mktlots(MKTLOTS, "FINNIFTY"))

    def test_yahoo_closes(self):
        payload = {"chart": {"result": [{"meta": {"gmtoffset": 19800}, "timestamp": [1764633600, 1764720000],
                                          "indicators": {"quote": [{"close": [100.0, None]}]}}]}}
        self.assertEqual(cx.yahoo_closes(payload), [("2025-12-02", 100.0)])
        self.assertEqual(cx.yahoo_closes({}), [])


gen(Parsers, "summarise", [(10, None), (1, None), (40, "ok"), (400, "ok")],
    lambda self, c: (self.assertIsNone(cx.summarise([(b["time"], b["close"]) for b in bars(c[0])][:1])) if c[1] is None
                     else self.assertEqual(cx.summarise([(b["time"], b["close"]) for b in bars(c[0])])["as_of"], bars(c[0])[-1]["time"])))
gen(Parsers, "next_tuesday", [("2026-12-04", "2026-12-08"), ("2026-12-08", "2026-12-08"), ("2026-12-09", "2026-12-15"), ("2026-12-07", "2026-12-08")],
    lambda self, c: self.assertEqual(cx.next_tuesday(date.fromisoformat(c[0])).isoformat(), c[1]))


class Summary(unittest.TestCase):
    def test_one_year_change(self):
        s = cx.summarise([(b["time"], b["close"]) for b in bars(400)])
        self.assertAlmostEqual(s["chg_1y"], round((100 + 399 * 0.1) / (100 + 34 * 0.1) - 1, 4), places=3)
        self.assertGreater(s["chg_20d"], 0)


class Gather(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"TRADETREKLENS_OFFLINE": "0"})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_top_first(self):
        with tempfile.TemporaryDirectory() as t:
            ctx = cx.gather("http://top", social_dir(t), fake_top, fake_text, date(2026, 12, 4), NOW)
        self.assertEqual(set(ctx["indices"]), {"NIFTY50", "SENSEX", "BANKNIFTY", "INDIAVIX"})
        self.assertEqual(ctx["indices"]["SENSEX"]["exchange"], "BSE")
        self.assertTrue(all(v["source"] == "TOP" for v in ctx["indices"].values()))
        self.assertEqual((ctx["fo"]["expiry"], ctx["fo"]["lot"]), ("2026-12-08", 65))
        self.assertEqual(ctx["fo"]["oi_day"], "2026-12-03")
        self.assertEqual(ctx["social"]["x_posts"], 150)
        self.assertEqual((ctx["social"]["x_accounts"], ctx["social"]["tg_channels"]), (2, 1))
        self.assertEqual((ctx["social"]["calls"], ctx["social"]["scored"]), (3, 2))

    def test_yahoo_fallback_and_rule_expiry(self):
        def fetch(url):
            if "yahoo" in url:
                ts = [1730000000 + 86400 * i for i in range(300)]
                return {"chart": {"result": [{"meta": {}, "timestamp": ts, "indicators": {"quote": [{"close": [100 + i for i in range(300)]}]}}]}}
            raise OSError("TOP is down")

        ctx = cx.gather("http://top", Path("/nonexistent"), fetch, lambda u: MKTLOTS if "mktlots" in u else (_ for _ in ()).throw(OSError("x")), date(2026, 12, 4))
        self.assertTrue(all(v["source"] == "Yahoo" for v in ctx["indices"].values()))
        self.assertEqual((ctx["fo"]["expiry"], ctx["fo"]["lot"]), ("2026-12-08", 65))
        self.assertIn("rule", ctx["fo"]["expiry_source"])
        self.assertNotIn("fii_long_pct", ctx["fo"])
        self.assertEqual(ctx["social"], {})
        self.assertIn("social", ctx["errors"])

    def test_dead_top_is_skipped_quickly(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if "yahoo" in url:
                ts = [1730000000 + 86400 * i for i in range(300)]
                return {"chart": {"result": [{"meta": {}, "timestamp": ts, "indicators": {"quote": [{"close": [100 + i for i in range(300)], "volume": [5] * 300}]}}]}}
            raise OSError("hang")

        with mock.patch.object(cx.time, "sleep") as nap:
            ctx = cx.gather("http://top", Path("/nonexistent"), fetch, fake_text, date(2026, 12, 4), NOW)
        self.assertEqual([u for u in calls if "http://top" in u], ["http://top/api/health"] * 3)
        self.assertEqual(nap.call_count, 2)
        self.assertIn("top", ctx["errors"])
        self.assertEqual(ctx["indices"]["NIFTY50"]["source"], "Yahoo")
        self.assertEqual(ctx["indices"]["NIFTY50"]["tech"]["trend"], "Up")

    def test_everything_down(self):
        def down(url):
            raise OSError("offline")
        ctx = cx.gather("http://top", Path("/nonexistent"), down, down, date(2026, 12, 4))
        self.assertEqual(ctx["indices"], {})
        self.assertEqual(ctx["fo"]["expiry"], "2026-12-08")


class Square(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name)
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"TRADETREKLENS_OFFLINE": "0"}):
            sd = social_dir(t)
            fn = lambda: cx.gather("http://top", sd, fake_top, fake_text, date(2026, 12, 4), NOW)  # noqa: E731
            research.Run(home, data.DemoProvider(4, 600), workers=1, context_fn=fn).execute()
        cls.snap = snapshot.build(home)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_valid(self):
        self.assertEqual(snapshot.validate(self.snap), [])

    def test_top_is_nse_bse(self):
        titles = [c["title"] for c in self.snap["sides"]["top"]]
        self.assertEqual([t.split(" · ")[0] for t in titles], ["Nifty 50", "Sensex", "Bank Nifty", "India VIX", "Above 200-DMA"])
        self.assertTrue(any("BSE" in c["sub"] for c in self.snap["sides"]["top"]))

    def test_left_is_fno_social(self):
        left = {c["id"]: c for c in self.snap["sides"]["left"]}
        self.assertEqual(list(left), ["expiry", "fii", "dii", "telegram", "x"])
        self.assertEqual(left["dii"]["value"], "61%")
        self.assertEqual(left["fii"]["sub"], left["dii"]["sub"])
        self.assertEqual(left["expiry"]["value"], "08 Dec")
        self.assertIn("lot 65", left["expiry"]["sub"])
        self.assertEqual(left["fii"]["value"], "22%")
        self.assertEqual(left["telegram"]["value"], "70")
        self.assertEqual(left["x"]["value"], "150")

    def test_every_card_has_a_short_title(self):
        for side, cards in self.snap["sides"].items():
            for c in cards:
                self.assertTrue(c.get("short"), (side, c["id"]))
                self.assertLessEqual(len(c["short"]), 13, c["short"])

    def test_no_stock_names_from_context(self):
        blob = json.dumps(self.snap["sides"]["top"] + self.snap["sides"]["left"])
        self.assertNotIn("DEMO", blob)


gen(Square, "count", [(None, "—"), (0, "0"), (999, "999"), (1500, "1.5K"), (70865, "71K"), (128801, "129K"), (2_500_000, "2.5M")],
    lambda self, c: self.assertEqual(snapshot._count(c[0]), c[1]))


if __name__ == "__main__":
    unittest.main()


class Analysis(unittest.TestCase):
    def test_valuation(self):
        v = cx.parse_valuation(VALUATION)
        self.assertEqual((v["pe"], v["pb"], v["dy"], v["day"]), (20.93, 3.15, 1.33, "04-12-2026"))
        self.assertEqual(cx.parse_valuation(VALUATION, "Nifty Bank")["pe"], 14.17)
        self.assertIsNone(cx.parse_valuation("hello"))
        self.assertIsNone(cx.parse_valuation(VALUATION, "Nifty IT"))

    def test_news_counts_recent_and_flags(self):
        n = cx.parse_news(RSS, NOW)
        self.assertEqual((n["headlines"], n["flagged"]), (3, 3))
        self.assertIn("crude", n["top"])
        self.assertIsNone(cx.parse_news("<rss></rss>", NOW))

    def test_news_never_returns_headlines(self):
        self.assertNotIn("Rupee slips", json.dumps(cx.parse_news(RSS, NOW)))

    def test_technicals_short(self):
        self.assertIsNone(cx.technicals([("2026-01-01", 1.0, 1.0)] * 10))

    def test_technicals_down_and_volume(self):
        rows = [(f"d{i}", 300.0 - i * 0.5, 100.0 if i < 395 else 300.0) for i in range(400)]
        t = cx.technicals(rows)
        self.assertEqual((t["trend"], t["above"]), ("Down", 0))
        self.assertLess(t["ema_gap"], 0)
        self.assertGreater(t["vol_surge"], 2.5)

    def test_technicals_mixed_and_no_volume(self):
        rows = [(f"d{i}", 100.0 + i * 0.5, 0.0) for i in range(300)] + [(f"e{i}", 240.0 - i * 2, 0.0) for i in range(12)]
        t = cx.technicals(rows)
        self.assertEqual(t["trend"], "Mixed")
        self.assertIsNone(t["vol_surge"])


gen(Analysis, "geo_word", [("war fears hit markets", True), ("crude above $95", True), ("tariff talk", True), ("RBI holds rates", True),
                           ("Rupee weakens", True), ("software stocks rally", False), ("warm weather", False)],
    lambda self, c: self.assertEqual(cx.parse_news(f"<item><title>{c[0]}</title><pubDate>Fri, 04 Dec 2026 10:00:00 GMT</pubDate></item>", NOW)["flagged"], int(c[1])))


class RightSide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not hasattr(Square, "snap"):
            Square.setUpClass()

    def test_no_empty_slots_and_order(self):
        right = Square.snap["sides"]["right"]
        self.assertFalse(any(c["title"] == "Survivor slot" for c in right))
        ids = [c["id"] for c in right]
        analysis = [i for i in ids if i.startswith("a_")]
        self.assertEqual(analysis, ["a_trend", "a_ema", "a_vol", "a_pe", "a_geo"][: len(analysis)])
        self.assertEqual(len(right), 5)

    def test_values(self):
        right = {c["id"]: c for c in Square.snap["sides"]["right"]}
        self.assertEqual(right["a_trend"]["value"], "Up")
        if "a_pe" in right:
            self.assertEqual(right["a_pe"]["value"], "20.9")

    def test_offline_analysis_says_no_data(self):
        with tempfile.TemporaryDirectory() as d:
            research.Run(Path(d), data.DemoProvider(2, 600), workers=1).execute()
            s = snapshot.build(Path(d))
        right = s["sides"]["right"]
        self.assertFalse(any(c["title"] == "Survivor slot" for c in right))
        for c in right:
            if c["id"].startswith("a_"):
                self.assertFalse(c["ok"])
                self.assertEqual(c["value"], "—")

    def test_all_five_analysis_cards(self):
        run = {"context": {"indices": {"NIFTY50": {"source": "Yahoo", "tech": {"trend": "Up", "above": 3, "of": 3, "ema20": 1, "ema50": 1,
               "ema200": 1, "ema_gap": 0.01, "vol_surge": 1.4}}}, "valuation": {"pe": 25.0, "pb": 3.1, "dy": 1.2, "day": "x"},
               "news": {"headlines": 40, "flagged": 12, "top": ["war", "oil"], "hours": 48}}}
        cards = snapshot._analysis(run)
        self.assertEqual([c["short"] for c in cards], ["Nifty trend", "EMA 20/50", "Volume", "Nifty P/E", "Geo & news"])
        tones = {c["id"]: c["tone"] for c in cards}
        self.assertEqual((tones["a_trend"], tones["a_vol"], tones["a_pe"], tones["a_geo"]), ("up", "up", "down", "down"))
        self.assertTrue(all(len(c["short"]) <= 13 for c in cards))


class Balance(unittest.TestCase):
    def setUp(self):
        if not hasattr(Square, "snap"):
            Square.setUpClass()
        self.snap = json.loads(json.dumps(Square.snap))

    def test_balanced(self):
        self.assertEqual(snapshot.balance(self.snap), [])

    def test_pairs_cover_the_obvious(self):
        labels = {label for _, _, label in snapshot.PAIRS}
        self.assertEqual(labels, {"NSE vs BSE", "FII vs DII", "Telegram vs X", "closed wins vs open losses"})


def _drop(self, cid):
    snap = json.loads(json.dumps(Square.snap if hasattr(Square, "snap") else (Square.setUpClass() or Square.snap)))
    for side in snap["sides"].values():
        side[:] = [c for c in side if c["id"] != cid]
    errs = snapshot.balance(snap)
    self.assertTrue(errs and "unbalanced" in errs[0], errs)


def _half_live(self, cid):
    snap = json.loads(json.dumps(Square.snap if hasattr(Square, "snap") else (Square.setUpClass() or Square.snap)))
    for side in snap["sides"].values():
        for c in side:
            if c["id"] == cid:
                c["ok"] = not c["ok"]
    self.assertTrue(snapshot.balance(snap))


gen(Balance, "drop_one_half", [x for a, b, _ in snapshot.PAIRS for x in (a, b)], _drop)
gen(Balance, "one_half_live", [x for a, b, _ in snapshot.PAIRS for x in (a, b)], _half_live)


class DemoContext(unittest.TestCase):
    """The demo and every screenshot use synthetic, coherent market numbers, never live ones."""

    @classmethod
    def setUpClass(cls):
        cls.ctx = cx.demo(date(2026, 12, 4))
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name)
        with mock.patch.object(cx, "_get", side_effect=AssertionError("demo must not touch the network")):
            from tradetreklens import cli
            cli.prepare_demo(home)
        cls.snap = snapshot.build(home)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_labelled_demo(self):
        self.assertTrue(self.ctx["demo"])
        self.assertTrue(all(x["source"] == "demo" for x in self.ctx["indices"].values()))

    def test_indices_move_together(self):
        y = [self.ctx["indices"][k]["chg_1y"] for k in ("NIFTY50", "SENSEX", "BANKNIFTY")]
        self.assertTrue(all(v > 0 for v in y) or all(v < 0 for v in y), y)
        self.assertLess(max(y) - min(y), 0.03, y)
        m = [self.ctx["indices"][k]["chg_20d"] for k in ("NIFTY50", "SENSEX", "BANKNIFTY")]
        self.assertLess(max(m) - min(m), 0.02, m)

    def test_fii_dii_sum_sane(self):
        fo = self.ctx["fo"]
        self.assertTrue(0 < fo["fii_long_pct"] < 100 and 0 < fo["dii_long_pct"] < 100)

    def test_expiry_is_a_tuesday_on_or_after_today(self):
        e = date.fromisoformat(self.ctx["fo"]["expiry"])
        self.assertEqual(e.weekday(), 1)
        self.assertTrue(0 <= (e - date(2026, 12, 4)).days < 7)

    def test_demo_run_uses_demo_context(self):
        self.assertEqual(snapshot.validate(self.snap), [])
        top = {c["id"]: c for c in self.snap["sides"]["top"]}
        self.assertEqual([top[k]["value"] for k in ("nifty50", "sensex", "banknifty")], ["+6.4%", "+5.8%", "+7.1%"])

    def test_no_missing_cards_in_demo(self):
        for side, cards in self.snap["sides"].items():
            for c in cards:
                self.assertNotEqual(c["value"], "—", (side, c["id"]))

    def test_index_titles_say_1y(self):
        top = {c["id"]: c for c in self.snap["sides"]["top"]}
        for k in ("nifty50", "sensex", "banknifty"):
            self.assertTrue(top[k]["short"].endswith("1y"), top[k]["short"])
            self.assertLessEqual(len(top[k]["short"]), 13)

    def test_live_context_flag(self):
        from tradetreklens import cli
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cx, "gather", return_value={"offline": True}) as g:
            with mock.patch.object(research.Run, "execute", lambda self: self.context_fn()):
                cli.prepare_demo(Path(d), live_context=True)
            g.assert_called_once()

    def test_server_demo_provider_uses_demo_context(self):
        src = (Path(cx.__file__).parent / "server.py").read_text()
        self.assertIn("context.demo if", src)


class HealthRetry(unittest.TestCase):
    def test_slow_first_answer_still_counts(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if len(calls) == 1:
                raise TimeoutError("slow")
            return {"ok": True}
        self.assertTrue(cx.top_alive("http://t", fetch, pause=0))
        self.assertEqual(len(calls), 2)

    def test_gives_up_after_tries(self):
        calls = []
        self.assertFalse(cx.top_alive("http://t", lambda u: calls.append(u) or {"ok": False}, tries=3, pause=0))
        self.assertEqual(len(calls), 3)


class HypothesisLabel(unittest.TestCase):
    def test_big_label_names_the_metric_not_the_stock(self):
        run = {"survivors": [{"symbol": "RELIANCE", "family": "mean_reversion", "sharpe_oos": 3.47, "dsr": 0.97, "trades": 40,
                              "id": "x", "last_validated": "2026-12-04"}] * 2}
        cards = snapshot._survivors(run)
        self.assertEqual([c["short"] for c in cards[:2]], ["Hyp 1 Sharpe", "Hyp 2 Sharpe"])
        self.assertEqual(cards[0]["value"], "3.47")
        self.assertTrue(all("RELIANCE" not in c["short"] for c in cards))
