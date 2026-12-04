"""Indian market context: parsers, fallbacks, social counts and the NSE · BSE / F&O · Social sides of the square."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from tests.support import gen
from tradetreklens import context as cx
from tradetreklens import data, research, snapshot

PART = '''""Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Dec 03, 2026"",,,
Client Type,Future Index Long,Future Index Short,Future Stock Long
Client,161960,76176,3132567
FII,40000,140421,1500000
TOTAL,283519,283922,5453797
'''
MKTLOTS = """UNDERLYING ,SYMBOL ,DEC-26 ,JAN-27
NIFTY 50 ,NIFTY ,65 ,65
NIFTY BANK ,BANKNIFTY ,30 ,30
"""


def bars(n=300, start=100.0, step=0.1):
    d0 = date(2025, 1, 1)
    return [{"time": (d0 + timedelta(days=i)).isoformat(), "close": start + i * step} for i in range(n)]


def fake_top(url):
    if "/api/bars" in url:
        return {"bars": bars(400)}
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
        self.assertEqual(p, {"fii_long_pct": round(40000 / 180421 * 100, 2), "day": "2026-12-03"})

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
            ctx = cx.gather("http://top", social_dir(t), fake_top, lambda u: PART if "participant" in u else MKTLOTS, date(2026, 12, 4))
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
            fn = lambda: cx.gather("http://top", sd, fake_top, lambda u: PART, date(2026, 12, 4))  # noqa: E731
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
        self.assertEqual(list(left), ["expiry", "fii", "telegram", "x", "calls"])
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
