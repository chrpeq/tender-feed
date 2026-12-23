"""Matcher rules against a small inline profile, so each expectation is visible in the test itself."""

import unittest

from tests.support import PROFILE, RUN_DATE

from tender_feed.adapters import FEEDS
from tender_feed.config import load_profile
from tender_feed.match import evaluate, keyword_hits
from tender_feed.normalise import close_fields, country_code, record

UNIT_PROFILE = {
    "include_keywords": ["civil", "design", "road", "stormwater", "drainage", "design review", "bridge inspection", "bridge",
                         "GIS", "software", "asset management"],
    "exclude_keywords": ["supply of goods", "vehicle"],
    "cpv_prefixes": ["71", "72"],
    "include_countries": ["aus", "png", "fji", "nzl", "gbr", "irl", "deu", "int"],
    "min_keyword_hits": 1,
    "max_age_days_without_close": 180,
}


def rec(text, country="nzl", close=None, published="2026-10-01", cats=()):
    return record("gets", "GETS", external_id="1", title=text, country=country, published=published, categories=list(cats),
                  match_text=text, **close_fields(close))


class MatchTest(unittest.TestCase):
    p = UNIT_PROFILE

    def test_keywords_plural_multiword_exclude(self):
        inc, exc = keyword_hits("Roads and stormwater drainage design review; bridge inspections", self.p)
        for k in ("road", "stormwater", "drainage", "design review", "bridge inspection", "bridge", "design"):
            self.assertIn(k, inc)
        self.assertEqual(exc, [])
        self.assertEqual(keyword_hits("Bridge-inspection services", self.p)[0], ["bridge inspection", "bridge"])  # hyphen variant
        inc, exc = keyword_hits("Supply of goods: vehicles for road maintenance", self.p)
        self.assertEqual(exc, ["supply of goods", "vehicle"])
        self.assertEqual(keyword_hits("Broadband railroads", self.p)[0], [])  # whole word only
        ev = evaluate(rec("Supply of goods: vehicles for road maintenance", close="2026-11-01"), self.p, RUN_DATE)
        self.assertFalse(ev["matched"])
        self.assertEqual(ev["reject_code"], "excluded keyword")

    def test_score_reason_and_cpv(self):
        ev = evaluate(rec("GIS software for asset management", close="2026-11-01", cats=["CPV:72212000"]), self.p, RUN_DATE)
        self.assertTrue(ev["matched"])
        self.assertEqual(ev["score"], 4)
        self.assertEqual(ev["reason"], "keywords: GIS, software, asset management; CPV 72212000")
        ev = evaluate(rec("Catering for staff", close="2026-11-01", cats=["CPV:71000000"]), self.p, RUN_DATE)
        self.assertEqual((ev["matched"], ev["reject_code"], ev["score"]), (False, "no include keyword", 1))  # CPV never alone

    def test_countries(self):
        for c in ("qld", "aus-unknown", "png", "fji", "nzl", "gbr", "irl", "deu", "int"):
            self.assertTrue(evaluate(rec("civil design", country=c, close="2026-11-01"), self.p, RUN_DATE)["matched"], c)
        for c in ("chn", "usa", "can", "unknown"):
            ev = evaluate(rec("civil design", country=c, close="2026-11-01"), self.p, RUN_DATE)
            self.assertEqual(ev["reject_code"], "country not in profile", c)
        self.assertEqual(country_code("Lao People's Democratic Republic"), "lao")
        self.assertEqual(country_code("Micronesia, Federated States of"), "fsm")
        self.assertEqual(country_code("Pacific 1"), "int")
        self.assertEqual(country_code("El salvador"), "slv")
        self.assertEqual(country_code("NLD"), "nld")
        self.assertEqual(country_code("ENG"), "gbr")
        self.assertEqual(country_code("Atlantis"), "unknown")

    def test_closing_rule(self):
        cases = [("2026-10-09T23:59+13:00", False), ("2026-10-10", True), ("2026-10-10T09:00:00Z", True), ("2026-10-08", False)]
        for close, ok in cases:
            ev = evaluate(rec("civil design", close=close), self.p, RUN_DATE)
            self.assertEqual(ev["matched"], ok, close)
            if not ok:
                self.assertEqual(ev["reject_code"], "closes on or before run date")
        ev = evaluate(rec("civil design", close=None, published="2026-09-01"), self.p, RUN_DATE)
        self.assertTrue(ev["matched"])
        self.assertIn("close UNKNOWN", ev["reason"])
        ev = evaluate(rec("civil design", close=None, published="2025-06-20"), self.p, RUN_DATE)
        self.assertEqual(ev["reject_code"], "no close and older than max_age_days_without_close")
        self.assertTrue(evaluate(rec("civil design", close=None, published=None), self.p, RUN_DATE)["matched"])

    def test_example_profile_valid(self):
        prof, raw = load_profile(PROFILE)
        self.assertTrue(raw)
        for key in ("include_keywords", "exclude_keywords", "cpv_prefixes", "include_countries", "feeds"):
            self.assertIn(key, prof)
        self.assertEqual(set(prof["feeds"]), set(FEEDS))
        self.assertFalse(prof["feeds"]["canadabuys"]["enabled"])
        self.assertNotIn("can", prof["include_countries"])


if __name__ == "__main__":
    unittest.main()
