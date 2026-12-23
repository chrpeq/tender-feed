"""Whole runs: outputs and hashes, optional headers, failure isolation, dedupe, refusals and configuration."""

import datetime as dt
import gzip
import hashlib
import http.client
import io
import json
import os
import shutil
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests.support import LIVE, NOW, PROFILE, RunCase, cli, sha, toml_config, tree_hashes

from tender_feed import fetch, output
from tender_feed.adapters import FEEDS
from tender_feed.errors import FeedError, RefusalError
from tender_feed.fetch import Fetcher
from tender_feed.output import PORTABLE_BAD, WriteGuard, atomic_write, render_md

HTTP_500_BODY = (b"<!DOCTYPE html>\n<html><head><title>500 Internal Server Error</title></head>"
                 b"<body><h1>Internal Server Error</h1><p>The server encountered an internal error.</p></body></html>\n")
FIRST_REQUEST = {"austender": "austender-rss.xml", "vendorpanel": "vendorpanel-home.html", "buynsw": "buynsw-rss.xml",
                 "tas": "tas-open.html", "nt": "nt-current-p1.html",
                 "worldbank": "worldbank-east-asia-and-pacific-reoi.json", "gets": "gets-rss.xml", "aiib": "aiib-rss.xml",
                 "uk-fts": "uk-fts-p1.json", "uk-cf": "uk-cf.json", "ted": "ted-p1.json", "vanuatu": "vanuatu-rss.xml",
                 "kiribati": "kiribati-rss.xml", "canadabuys": "canadabuys.csv"}
RUN_META = {"now": "2026-10-09T19:00:00+10:00", "run_date": "2026-10-09", "created_stamp": "261009-190000",
            "timezone": "Australia/Brisbane", "version": "test", "profile": "/p/feed-profile.json", "profile_sha256": "0" * 64,
            "out_dir": "/o/261009-feed", "register": None, "feeds_requested": ["gets"], "offline_fixture": None}


class FakeResponse:
    """What ``urlopen`` yields: a context manager whose ``read`` returns the body or raises."""

    def __init__(self, body: bytes, url: str, read_error: Exception | None = None):
        self.body, self.url, self.read_error, self.status = body, url, read_error, 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        if self.read_error:
            raise self.read_error
        return self.body

    def geturl(self) -> str:
        return self.url


def live_fetcher() -> Fetcher:
    return Fetcher(lambda: dt.datetime(2026, 10, 9, 19, 0, tzinfo=dt.timezone.utc))


class OutputTest(RunCase):
    def test_outputs_and_manifest(self):
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        run_dir = self.out / "261009-feed"
        md = (run_dir / "digest.md").read_text(encoding="utf-8")
        self.assertTrue(md.startswith("# Tender feed digest — 2026-10-09\n"))
        self.assertNotIn("## Stats", md)
        self.assertNotIn("History", md)
        for table in ("**Table-1 Run counts**", "**Table-2 Feed status**", "**Table-3 AusTender RSS candidates**"):
            self.assertIn(table, md)
        self.assertFalse((run_dir / "provenance").exists())
        shapes = {tuple(c) for c in self.digest()["candidates"]}
        self.assertEqual(len(shapes), 1, "every candidate has the same keys whichever feed it came from")
        man = json.loads((run_dir / "raw" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(man["responses"]), sum(f["requests"] for f in self.digest()["feeds"]))
        for r in man["responses"]:
            self.assertRegex(r["sha256"], r"^[0-9a-f]{64}$")
            stored = run_dir / r["raw"]
            data = stored.read_bytes()
            self.assertEqual(stored.suffix, ".gz")
            self.assertEqual(hashlib.sha256(data).hexdigest(), r["raw_sha256"])
            original = gzip.decompress(data)
            self.assertEqual(hashlib.sha256(original).hexdigest(), r["sha256"])
            self.assertEqual(len(original), r["bytes"])
            self.assertEqual(original, (LIVE / r["key"]).read_bytes())
        for p in run_dir.rglob("*"):
            self.assertIsNone(PORTABLE_BAD.search(p.name), p)
            self.assertFalse(p.name.startswith(".tmp-"), p)

    def test_stats_header_and_sidecars_are_opt_in(self):
        config = self.write_config("stats.toml", stats_header=True)
        code, _, err = self.run_tool("--provenance-sidecars", config=config)
        self.assertEqual(code, 0, err)
        run_dir = self.out / "261009-feed"
        md = (run_dir / "digest.md").read_text(encoding="utf-8")
        self.assertTrue(md.startswith("## Stats\n"))
        self.assertIn(f"- Lines: {md.count(chr(10))}\n", md)
        self.assertIn("- Created: 261009-190000\n", md)
        self.assertIn("## History", md)
        man = json.loads((run_dir / "raw" / "manifest.json").read_text(encoding="utf-8"))
        for r in man["responses"]:
            sidecar = (run_dir / "provenance" / (r["raw"] + ".md")).read_text(encoding="utf-8")
            self.assertTrue(sidecar.startswith("## Stats\n"))
            self.assertIn(f"- Lines: {sidecar.count(chr(10))}\n", sidecar)
            self.assertIn(f"- File: [{r['raw']}](../../{r['raw']})\n", sidecar)
            self.assertIn(r["sha256"], sidecar)
        for rel in ("digest.json", "raw/manifest.json"):
            self.assertTrue((run_dir / "provenance" / (rel + ".md")).is_file(), rel)
        code, _, _ = self.run_tool("--no-stats-header", config=config)
        self.assertTrue((run_dir / "digest.md").read_text(encoding="utf-8").startswith("# Tender feed digest"))

    def test_stats_line_count_never_rewrites_the_digest_text(self):
        """The Stats line count is computed; a tender title that contains the old placeholder word is left alone."""
        feeds = [{"feed": "gets", "source": "GETS", "label": "GETS NZ RSS", "status": "ok", "http": 200, "requests": 1,
                  "items": 1, "matched": 1, "checked": NOW, "note": None, "error": None}]
        cand = {"feed": "gets", "title": "Patterson LINECOUNT Road", "buyer": "Council", "country": "nzl", "close": None,
                "close_zone": None, "url": "https://example.invalid/1", "score": 1, "reason": "keywords: road", "status": "new"}
        counts = {"Feeds run": 1}
        for with_stats in (False, True):
            with self.subTest(with_stats=with_stats):
                md = render_md(RUN_META, feeds, [cand], counts, with_stats)
                self.assertIn("Patterson LINECOUNT Road", md)
                self.assertEqual(with_stats, md.startswith("## Stats\n"))
                if with_stats:
                    self.assertIn(f"- Lines: {md.count(chr(10))}\n", md)


class FailureTest(RunCase):
    def test_one_feed_failing_never_stops_the_others(self):
        broken = self.broken_fixtures()
        (broken / "gets-rss.xml.error").write_text("503")
        (broken / "aiib-rss.xml").unlink()
        (broken / "vanuatu-rss.xml").write_text("<rss><channel><item><title>bad")
        (broken / "ted-p1.json").write_text("{not json")
        code, _, _ = self.run_tool(fixture=broken)
        self.assertEqual(code, 1)
        d = self.digest()
        st = {f["feed"]: f for f in d["feeds"]}
        self.assertEqual((st["gets"]["status"], st["gets"]["http"]), ("error", 503))
        self.assertIn("fixture missing", st["aiib"]["note"])
        self.assertIsNone(st["aiib"]["http"], "a failed request without an HTTP code leaves the integer field None")
        self.assertIn("fixture missing", st["aiib"]["error"])
        self.assertIn("XML parse error", st["vanuatu"]["note"])
        self.assertIn("JSON parse error", st["ted"]["note"])
        for f in ("austender", "worldbank", "uk-fts", "uk-cf", "kiribati"):
            self.assertEqual(st[f]["status"], "ok", f)
        self.assertTrue(any(c["feed"] == "austender" for c in d["candidates"]))
        self.assertEqual(d["counts"]["Feeds failed"], 4)
        self.assertIn("No candidates: feed status error.", (self.out / "261009-feed" / "digest.md").read_text(encoding="utf-8"))

    def test_http_500_body_fails_only_that_feed(self):
        """Each feed in turn gets an HTTP 500 error page as its first response; the other 13 still produce rows."""
        self.assertEqual(set(FIRST_REQUEST), set(FEEDS))
        for fid, key in FIRST_REQUEST.items():
            with self.subTest(feed=fid):
                broken = self.tmp / f"broken-{fid}"
                shutil.copytree(LIVE, broken)
                (broken / key).write_bytes(HTTP_500_BODY)
                out = self.tmp / f"out-{fid}"
                code, _, err = self.run_tool("--feeds", "all", "--output-dir", str(out), fixture=broken)
                self.assertEqual(code, 1, err)
                st = {f["feed"]: f for f in self.digest(out=out)["feeds"]}
                self.assertEqual(st[fid]["status"], "error")
                self.assertEqual(st[fid]["items"], 0)
                self.assertTrue(st[fid]["note"])
                others = [f for f in FEEDS if f != fid]
                self.assertEqual(len(others), 13)
                for other in others:
                    self.assertEqual(st[other]["status"], "ok", (fid, other))
                    self.assertGreater(st[other]["items"], 0, (fid, other))

    def test_http_500_status_keeps_error_body(self):
        broken = self.broken_fixtures()
        (broken / "gets-rss.xml").write_bytes(HTTP_500_BODY)
        (broken / "gets-rss.xml.error").write_text("500")
        code, _, _ = self.run_tool("--feeds", "gets,aiib", fixture=broken)
        self.assertEqual(code, 1)
        run_dir = self.out / "261009-feed"
        st = {f["feed"]: f for f in self.digest()["feeds"]}
        self.assertEqual((st["gets"]["status"], st["gets"]["http"]), ("error", 500))
        self.assertEqual(st["aiib"]["status"], "ok")
        entry = next(e for e in json.loads((run_dir / "raw" / "manifest.json").read_text())["responses"] if e["feed"] == "gets")
        self.assertEqual((entry["http"], entry["error"]), (500, "HTTP 500 (fixture)"))
        self.assertEqual(gzip.decompress((run_dir / entry["raw"]).read_bytes()), HTTP_500_BODY)

    def test_adapter_defect_is_isolated(self):
        def boom(ctx):
            raise KeyError("unexpected shape")

        with mock.patch.dict(FEEDS, {"gets": FEEDS["gets"]._replace(adapter=boom)}):
            code, _, _ = self.run_tool()
        self.assertEqual(code, 1)
        st = {f["feed"]: f for f in self.digest()["feeds"]}
        self.assertEqual(st["gets"]["status"], "error")
        self.assertIn("adapter error KeyError", st["gets"]["note"])
        self.assertEqual(st["austender"]["status"], "ok")

    def test_network_fault_while_reading_the_body_is_a_network_error(self):
        """IncompleteRead (an http.client.HTTPException) from ``read`` is logged as ``network: …``, not as an adapter defect."""
        f = live_fetcher()
        faulty = FakeResponse(b"", "https://example.invalid/rss", http.client.IncompleteRead(b"<rss>", 900))
        with mock.patch.object(fetch.urllib.request, "urlopen", return_value=faulty), \
                mock.patch.object(fetch.time, "sleep"):
            with self.assertRaises(FeedError) as caught:
                f.get("gets", "gets-rss.xml", "https://example.invalid/rss")
        self.assertIn("network error", str(caught.exception))
        self.assertIn("IncompleteRead", str(caught.exception))
        self.assertEqual(len(f.log), 1)
        self.assertTrue(f.log[0]["error"].startswith("network: IncompleteRead"))
        self.assertIsNone(f.log[0]["http"])
        self.assertEqual(f.bodies, {})

    def test_repeated_request_key_keeps_both_bodies(self):
        """Two requests with one key in a run get distinct stored keys, each log entry hashing its own body."""
        f = live_fetcher()
        bodies = [b"<rss><channel>first</channel></rss>", b"<rss><channel>second</channel></rss>"]
        responses = [FakeResponse(b, f"https://example.invalid/{i}") for i, b in enumerate(bodies)]
        with mock.patch.object(fetch.urllib.request, "urlopen", side_effect=responses), mock.patch.object(fetch.time, "sleep"):
            for i in range(2):
                f.get("austender", "austender-detail-same.html", f"https://example.invalid/{i}")
        self.assertEqual([e["key"] for e in f.log], ["austender-detail-same.html", "austender-detail-same.html-2"])
        for entry, body in zip(f.log, bodies):
            self.assertEqual(f.bodies[entry["key"]], body)
            self.assertEqual(entry["sha256"], hashlib.sha256(body).hexdigest())

    def test_detail_failure_keeps_rss_record(self):
        broken = self.broken_fixtures()
        for p in broken.glob("austender-detail-*.html"):
            p.unlink()
        code, _, _ = self.run_tool("--feeds", "austender", fixture=broken)
        self.assertEqual(code, 0)
        d = self.digest()
        st = d["feeds"][0]
        self.assertEqual(st["status"], "ok")
        self.assertIn("requests failed (enrichment)", st["note"])
        atm3 = self.cand(d, "austender", "EX-2026-0003")
        self.assertIsNone(atm3["close"])
        self.assertIn("detail page not read", atm3["note"])

    def test_write_failure_part_way_exits_3(self):
        real_replace = os.replace
        calls = []

        def flaky(src, dst):
            calls.append(dst)
            if len(calls) == 3:
                raise OSError(28, "No space left on device")
            return real_replace(src, dst)

        with mock.patch.object(output.os, "replace", flaky):
            code, _, err = self.run_tool("--feeds", "gets")
        self.assertEqual(code, 3)
        self.assertIn("No space left on device", err)
        self.assertIn("may be incomplete", err)
        self.assertFalse([p for p in (self.out / "261009-feed").rglob(".tmp-*")])


class DedupeTest(RunCase):
    def test_register_and_previous_digest(self):
        with open(self.root / "register.md", "a", encoding="utf-8") as fh:
            fh.write("\nOther-source note: [GETS 27-023](https://www.gets.govt.nz//NPDC/ExternalTenderDetails.htm?id=34921850) "
                     "and World Bank OP00473275.\n")
        self.run_tool()
        d = self.digest()
        self.assertEqual(self.cand(d, "worldbank", "Works Supervision (ISWS)")["status"], "in register")
        self.assertEqual(self.cand(d, "gets", "Patterson Road")["status"], "in register")
        self.assertEqual(self.cand(d, "gets", "Teal Valley")["status"], "new")
        self.assertEqual(self.cand(d, "uk-cf", "Fire Engineer")["status"], "new")
        self.run_tool(now="2026-10-10T07:00:00+10:00")
        d2 = self.digest("261010")
        self.assertEqual(self.cand(d2, "uk-cf", "Fire Engineer")["status"], "seen 261009")
        self.assertEqual(self.cand(d2, "worldbank", "Works Supervision (ISWS)")["status"], "in register")
        self.assertGreater(d2["counts"]["Seen in an earlier digest"], 0)
        self.assertEqual(d2["counts"]["New"], 0)
        self.run_tool()  # a same-day re-run ignores its own earlier output and any later-dated digest
        self.assertEqual(self.cand(self.digest(), "uk-cf", "Fire Engineer")["status"], "new")

    def test_no_register_configured(self):
        code, _, _ = self.run_tool("--register", "")
        self.assertEqual(code, 0)
        self.assertIsNone(self.digest()["run"]["register"])


class RefusalTest(RunCase):
    def test_refuses_protected_dir_and_register(self):
        before = sha(self.root / "register.md")
        code, _, err = self.run_tool("--output-dir", str(self.root / "request"))
        self.assertEqual(code, 2)
        self.assertIn("protected directory", err)
        self.assertEqual(list((self.root / "request").iterdir()), [])
        link = self.tmp / "sneaky"
        link.symlink_to(self.root / "request", target_is_directory=True)
        code, _, err = self.run_tool("--output-dir", str(link))
        self.assertEqual(code, 2)
        self.assertEqual(list((self.root / "request").iterdir()), [])
        guard = WriteGuard(self.root / "register.md", [self.root / "request"])
        with self.assertRaises(RefusalError):
            guard.check(self.root / "register.md")
        with self.assertRaises(RefusalError):
            atomic_write(self.root / "register.md", b"x", guard)
        with self.assertRaises(RefusalError):
            atomic_write(self.root / "request" / "x-dossier" / "notes.md", b"x", guard)
        with self.assertRaises(RefusalError):
            guard.check(self.tmp / "bad:name.md")
        self.assertEqual(sha(self.root / "register.md"), before)
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(sha(self.root / "register.md"), before)
        self.assertEqual(list((self.root / "request").iterdir()), [])

    def read_only(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o555)
        self.addCleanup(os.chmod, path, 0o755)

    def test_read_only_output_dir_refused(self):
        """config output_dir read-only: the refusal is reported, exit 2, nothing written (also as root)."""
        ro = self.root / "read-only-digests"
        self.read_only(ro)
        config = self.write_config("ro.toml", output_dir="read-only-digests")
        code, out, err = self.run_tool(config=config)
        self.assertEqual(code, 2, out)
        self.assertIn("read-only", err)
        self.assertIn("nothing written", err)
        self.assertEqual(list(ro.iterdir()), [])
        self.assertEqual(out, "")

    def test_read_only_parent_and_existing_run_refused(self):
        parent = self.root / "ro-parent"
        self.read_only(parent)
        code, _, err = self.run_tool("--output-dir", str(parent / "new" / "digests"))
        self.assertEqual(code, 2)
        self.assertIn("read-only", err)
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(self.run_tool()[0], 0)
        run_dir = self.out / "261009-feed"
        before = tree_hashes(run_dir)
        self.read_only(run_dir / "raw")
        code, _, err = self.run_tool()
        self.assertEqual(code, 2)
        self.assertIn("raw is read-only", err)
        self.assertEqual(tree_hashes(run_dir), before)

    def test_bad_profile_and_feed_name(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{")
        self.assertEqual(self.run_tool("--profile", str(bad))[0], 2)
        wrong = self.tmp / "wrong.json"
        wrong.write_text(json.dumps({"include_keywords": ["x"], "exclude_keywords": [], "include_countries": [],
                                     "feeds": {"nosuch": {"enabled": True}}}))
        code, _, err = self.run_tool("--profile", str(wrong))
        self.assertEqual(code, 2)
        self.assertIn("unknown feed id(s) nosuch", err)
        self.assertEqual(self.run_tool("--feeds", "nosuch")[0], 2)
        self.assertFalse(self.out.exists())


class ConfigTest(RunCase):
    def test_config_errors_write_nothing(self):
        cases = {"unknown.toml": "output_directory = 'x'\n", "invalid.toml": "output_dir = \n",
                 "type.toml": "timeout = 'slow'\n", "zone.toml": toml_config(profile=str(PROFILE), timezone="Mars/Olympus")}
        for name, text in cases.items():
            with self.subTest(config=name):
                path = self.tmp / name
                path.write_text(text, encoding="utf-8")
                code, _, err = self.run_tool(config=path)
                self.assertEqual(code, 2, name)
                self.assertTrue(err.startswith("tender-feed: "), err)
        self.assertFalse(self.out.exists())
        self.assertFalse((self.tmp / "digests").exists())

    def test_relative_paths_resolve_against_root_and_flags_override(self):
        cfg_dir = self.tmp / "etc"
        cfg_dir.mkdir()
        shutil.copy(PROFILE, self.root / "my-profile.json")
        cfg = cfg_dir / "tender-feed.toml"
        cfg.write_text(toml_config(root="../workspace", profile="my-profile.json", output_dir="runs", protected_dirs=["request"]),
                       encoding="utf-8")
        code, _, err = self.run_tool("--feeds", "gets", config=cfg)
        self.assertEqual(code, 0, err)
        d = self.digest(out=self.root / "runs")
        self.assertEqual(d["run"]["profile"], str((self.root / "my-profile.json").resolve()))
        self.assertEqual(d["run"]["timezone"], "UTC")
        self.assertTrue(d["run"]["now"].endswith("+00:00"))
        other = self.tmp / "elsewhere"
        code, _, _ = self.run_tool("--feeds", "gets", "--output-dir", str(other), "--timezone", "Pacific/Auckland", config=cfg)
        self.assertEqual(code, 0)
        self.assertTrue(self.digest("261009", out=other)["run"]["now"].endswith("+13:00"))

    def test_defaults_without_config(self):
        shutil.copy(PROFILE, self.root / "feed-profile.json")
        with redirect_stdout(io.StringIO()):
            code = cli.main(["--root", str(self.root), "--now", NOW, "--offline-fixture", str(LIVE), "--feeds", "gets"])
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "digests" / "261009-feed" / "digest.json").is_file())


if __name__ == "__main__":
    unittest.main()
