"""Every adapter against its fixture response (recorded, or synthetic in the portal's shape; see tests/fixture/SOURCES.md):
counts, buyer, country, close and zone, URL and categories. Each feed's expectations sit in their own subTest, so one
feed's failure does not hide another's."""

import json
import unittest

from tests.support import FIX, PROFILE, RUN_DATE, RunCase

from tender_feed.adapters.australia import austender_detail
from tender_feed.match import evaluate
from tender_feed.normalise import STATE_CODES, record

STALE = "no close and older than max_age_days_without_close"


class AdapterTest(RunCase):
    def test_every_default_adapter_offline(self):
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err + out)
        d = self.digest()
        st = {f["feed"]: f for f in d["feeds"]}
        rej = {r["external_id"]: r for r in d["rejected"]}
        expected_items = {"austender": 4, "worldbank": 8, "gets": 3, "aiib": 3, "uk-fts": 3, "uk-cf": 4, "ted": 4, "vanuatu": 3,
                          "kiribati": 3}
        for feed, n in expected_items.items():
            with self.subTest(feed=feed, check="status"):
                self.assertEqual(st[feed]["status"], "ok")
                self.assertEqual(st[feed]["http"], 200)
                self.assertEqual(st[feed]["items"], n)
                self.assertRegex(st[feed]["checked"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+10:00$")
        with self.subTest(feed="canadabuys"):
            self.assertEqual(st["canadabuys"]["status"], "disabled")
            self.assertIn("disabled", st["canadabuys"]["note"])

        with self.subTest(feed="austender"):
            self.assertEqual(st["austender"]["requests"], 5)  # RSS + 4 keyword-qualified detail pages (one closed)
            atm3 = self.cand(d, "austender", "EX-2026-0003")
            self.assertEqual(atm3["source"], "AusTender")
            self.assertEqual(atm3["buyer"], "Example Department of Foreign Affairs - Example Aid Program")
            self.assertEqual(atm3["close"], "2026-10-16T10:00+11:00")
            self.assertIn("Australia/Sydney (ACT Local Time)", atm3["close_zone"])
            self.assertEqual(atm3["country"], "aus-unknown")
            self.assertFalse(atm3["closed_at_source"])
            self.assertEqual(self.cand(d, "austender", "Example Training Area")["country"], "qld")
            au = [c for c in d["candidates"] if c["feed"] == "austender"]
            self.assertTrue(all(c["country"] in ("aus-unknown",) + STATE_CODES for c in au))

        with self.subTest(feed="worldbank"):
            wb = self.cand(d, "worldbank", "Works Supervision (ISWS)")
            self.assertEqual((wb["source"], wb["external_id"], wb["country"]), ("World Bank", "OP00473275", "lao"))
            self.assertEqual(wb["close"], "2026-10-23T17:00")
            self.assertIn("zone not stated", wb["close_zone"])
            self.assertTrue(wb["url"].endswith("/procurement-detail/OP00473275"))
            self.assertEqual(rej["OP00470777"]["country"], "chn")
            self.assertEqual((rej["OP00469130"]["country"], rej["OP00469130"]["close"]), ("idn", "2026-09-24T00:00"))
            self.assertNotIn("OP00473822", rej)  # contract award dropped by the adapter
            self.assertFalse(any(c["external_id"] == "OP00473822" for c in d["candidates"]))

        with self.subTest(feed="gets"):
            gets = self.cand(d, "gets", "Patterson Road")
            self.assertEqual((gets["source"], gets["external_id"], gets["country"]), ("GETS", "34921850", "nzl"))
            self.assertEqual(gets["url"], "https://www.gets.govt.nz//NPDC/ExternalTenderDetails.htm?id=34921850")
            self.assertEqual(gets["buyer"], "New Plymouth District Council")
            self.assertEqual(gets["close"], "2026-10-14T12:00+13:00")
            self.assertTrue(any(c.startswith("UNSPSC:") for c in gets["categories"]))

        with self.subTest(feed="aiib"):
            aiib = self.cand(d, "aiib", "Flood Mitigation")
            self.assertEqual((aiib["country"], aiib["close"]), ("khm", None))
            self.assertIn("close UNKNOWN", aiib["reason"])
            self.assertEqual(sorted(r["country"] for r in d["rejected"] if r["feed"] == "aiib"), ["aze", "slv"])

        with self.subTest(feed="uk-cf"):
            cf = self.cand(d, "uk-cf", "Fire Engineer")
            self.assertEqual((cf["source"], cf["country"]), ("Contracts Finder", "gbr"))
            self.assertTrue(cf["url"].startswith("https://www.contractsfinder.service.gov.uk/Notice/"))
            self.assertIn("CPV 72262000", self.cand(d, "uk-cf", "Spot Robot")["reason"])

        with self.subTest(feed="uk-fts"):
            self.assertEqual(sorted(r["reject_code"] for r in d["rejected"] if r["feed"] == "uk-fts"), ["excluded keyword"] * 3)

        with self.subTest(feed="ted"):
            ted = self.cand(d, "ted", "Civil engineering consultancy")
            self.assertEqual((ted["source"], ted["country"]), ("TED", "irl"))
            self.assertIn("CPV 713", ted["reason"])
            self.assertTrue(ted["url"].startswith("https://ted.europa.eu/en/notice/-/detail/"))
            self.assertTrue(any(r["feed"] == "ted" and r["country"] == "nor" and r["reject_code"] == "country not in profile"
                                for r in d["rejected"]))

        with self.subTest(feed="vanuatu"):
            self.assertFalse([c for c in d["candidates"] if c["feed"] == "vanuatu"])
            vut = {r["external_id"]: r["reject_code"] for r in d["rejected"] if r["feed"] == "vanuatu"}
            self.assertEqual(vut["9002"], STALE)  # drainage, June 2025, no close
            self.assertEqual(len(vut), 3)

        with self.subTest(feed="kiribati"):
            self.assertEqual(len([r for r in d["rejected"] + d["candidates"] if r["feed"] == "kiribati"]), 3)
            charter = [r for r in d["rejected"] if r["feed"] == "kiribati" and "Charter flight" in r["title"]]
            self.assertEqual(charter[0]["reject_code"], "excluded keyword")
            self.assertEqual(charter[0]["close"], "2026-11-03T05:00+00:00")

    def test_domestic_adapters_offline(self):
        code, out, err = self.run_tool("--feeds", "vendorpanel,buynsw,tas,nt")
        self.assertEqual(code, 0, err + out)
        d = self.digest()
        st = {f["feed"]: f for f in d["feeds"]}
        rej = {r["external_id"]: r["reject_code"] for r in d["rejected"]}
        for feed, n in {"vendorpanel": 3, "buynsw": 4, "tas": 3, "nt": 3}.items():
            with self.subTest(feed=feed, check="status"):
                self.assertEqual((st[feed]["status"], st[feed]["items"]), ("ok", n))

        with self.subTest(feed="vendorpanel"):
            self.assertEqual(st["vendorpanel"]["requests"], 2)  # listing page for the session id + one data page
            vp = self.cand(d, "vendorpanel", "Independent Verifier")
            self.assertEqual((vp["source"], vp["external_id"], vp["country"]), ("VendorPanel", "VP900002", "aus-unknown"))
            self.assertEqual(vp["buyer"], "Example Department of Transport")
            self.assertEqual((vp["close"], vp["close_zone"]), ("2026-10-13T17:00", "not stated"))
            self.assertTrue(vp["url"].startswith("https://www.vendorpanel.com.au/PublicTenderPreviewPop.aspx?id="))
            self.assertEqual(rej["VP900001"], "no include keyword")  # Example Commercial Painting and Related Services

        with self.subTest(feed="buynsw"):
            nsw = self.cand(d, "buynsw", "Digital Engineering Services")
            self.assertEqual((nsw["source"], nsw["external_id"], nsw["country"]), ("buy.nsw", "SCM7971", "nsw"))
            self.assertEqual(nsw["buyer"], "Transport for NSW")
            self.assertEqual((nsw["close"], nsw["close_zone"]), ("2027-09-30T17:00+10:00", "Australia/Sydney"))
            self.assertEqual(self.cand(d, "buynsw", "Mittagong")["close"], "2026-10-20T15:00+11:00")
            nsw_codes = [r["reject_code"] for r in d["rejected"] if r["feed"] == "buynsw"]
            self.assertIn("excluded keyword", nsw_codes)  # cleaning

        with self.subTest(feed="tas"):
            tas = self.cand(d, "tas", "Superintendent")
            self.assertEqual((tas["external_id"], tas["country"], tas["close"]), ("EX 2303", "tas", "2026-10-14T14:00+11:00"))
            self.assertEqual(tas["buyer"], "Example Department for Education")
            self.assertEqual(tas["published"], "2026-08-29")
            self.assertTrue(tas["url"].startswith("https://www.tenders.tas.gov.au/OpenForBids/Details/"))

        with self.subTest(feed="nt"):
            nt = self.cand(d, "nt", "Example Road")
            self.assertEqual((nt["external_id"], nt["country"], nt["close"]), ("EXT26-0002", "nt", "2026-11-02T14:00+09:30"))
            self.assertEqual(rej["EXQ26-0001"], "excluded keyword")  # pharmaceutical benefits dispensing panel
            self.assertTrue(all(r["url"].startswith("https://tendersonline.nt.gov.au/Tender/Details/")
                                for r in d["candidates"] if r["feed"] == "nt"))

    def test_tas_invalid_opened_date_gives_no_published_date(self):
        """An impossible opened date (31/02/2026) leaves ``published`` None instead of failing the feed later."""
        broken = self.broken_fixtures()
        page = (broken / "tas-open.html").read_text(encoding="utf-8")
        self.assertIn("<td>29/08/2026", page)
        (broken / "tas-open.html").write_text(page.replace("<td>29/08/2026", "<td>31/02/2026"), encoding="utf-8")
        code, _, err = self.run_tool("--feeds", "tas", fixture=broken)
        self.assertEqual(code, 0, err)
        d = self.digest()
        self.assertEqual(d["feeds"][3]["status"], "ok")
        self.assertIsNone(self.cand(d, "tas", "Superintendent")["published"])

    def test_tas_page_with_a_table_but_no_list_fails_the_feed(self):
        """A maintenance page that happens to contain a table must fail the feed, not read as zero tenders."""
        broken = self.broken_fixtures()
        (broken / "tas-open.html").write_text(
            "<html><body><h1>Scheduled maintenance</h1>"
            "<table><tbody><tr><td>Back at 06:00</td></tr></tbody></table></body></html>", encoding="utf-8")
        code, _, _ = self.run_tool("--feeds", "tas", fixture=broken)
        self.assertEqual(code, 1)
        st = self.digest()["feeds"][3]
        self.assertEqual((st["status"], st["items"]), ("error", 0))
        self.assertIn("site layout or response changed", st["note"])

    def test_worldbank_null_noticedate_is_not_a_defect(self):
        broken = self.broken_fixtures()
        path = broken / "worldbank-east-asia-and-pacific-reoi.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        notices = doc["procnotices"]
        first = notices[0] if isinstance(notices, list) else next(iter(notices.values()))
        first["noticedate"] = None
        path.write_text(json.dumps(doc), encoding="utf-8")
        code, _, err = self.run_tool("--feeds", "worldbank", fixture=broken)
        self.assertEqual(code, 0, err)
        d = self.digest()
        st = {f["feed"]: f for f in d["feeds"]}
        self.assertEqual((st["worldbank"]["status"], st["worldbank"]["items"]), ("ok", 8))
        self.assertIsNone(next(r for r in d["candidates"] + d["rejected"] if r["external_id"] == first["id"])["published"])

    def test_canadabuys_disabled_by_default_and_runs_on_request(self):
        code, _, _ = self.run_tool("--feeds", "canadabuys")
        self.assertEqual(code, 0)
        d = self.digest()
        st = {f["feed"]: f for f in d["feeds"]}
        self.assertEqual((st["canadabuys"]["status"], st["canadabuys"]["items"]), ("ok", 3))
        self.assertEqual(st["gets"]["status"], "disabled")
        self.assertEqual(d["candidates"], [])  # can is not an included country in the example profile
        prof = json.loads(PROFILE.read_text(encoding="utf-8"))
        prof["include_countries"].append("can")
        p2 = self.tmp / "profile-can.json"
        p2.write_text(json.dumps(prof), encoding="utf-8")
        self.run_tool("--feeds", "canadabuys", "--profile", str(p2))
        road = self.cand(self.digest(), "canadabuys", "Service Road Upgrades")
        self.assertEqual((road["source"], road["country"]), ("CanadaBuys", "can"))

    def test_austender_closed_detail_page(self):
        rec = record("austender", "AusTender", external_id="x", title="t", country="aus-unknown", match_text="")
        self.assertFalse(rec["closed_at_source"])
        page = (FIX / "austender-detail-closed.html").read_text(encoding="utf-8")
        austender_detail(rec, page, "https://www.tenders.gov.au/Atm/ShowClosed/00000000-0000-4000-8000-000000000005")
        self.assertTrue(rec["closed_at_source"])
        self.assertEqual(rec["buyer"], "Example Department of Defence - Example Group")
        self.assertEqual(rec["close"], "2026-10-09T14:00+11:00")
        self.assertEqual(rec["country"], "aus-unknown")  # nine locations
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        self.assertEqual(evaluate(dict(rec, match_text="civil road"), profile, RUN_DATE)["reject_code"], "source shows closed")


if __name__ == "__main__":
    unittest.main()
