"""Shared test setup: a temporary workspace per test, the example profile and the recorded responses.

Every run reads responses from tests/fixture/live (trimmed responses recorded on 2026-10-09 for the portals
whose terms permit redistribution, synthetic responses of the same shape for the others; see
tests/fixture/SOURCES.md) and writes only inside a temporary directory. The fixture and example trees are hashed before and after
each test class and must be unchanged.
"""

import datetime as dt
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from tender_feed import cli  # noqa: E402

FIX = REPO / "tests" / "fixture"
LIVE = FIX / "live"
EXAMPLES = REPO / "examples"
PROFILE = EXAMPLES / "feed-profile.json"
NOW = "2026-10-09T19:00:00+10:00"
RUN_DATE = dt.date(2026, 10, 9)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_hashes(*roots: Path) -> dict[Path, str]:
    return {p: sha(p) for r in roots for p in r.rglob("*") if p.is_file()}


def toml_config(**values) -> str:
    """Minimal TOML writer for flat string/bool/int/list-of-string values (JSON string escapes are valid TOML)."""
    lines = []
    for k, v in values.items():
        if isinstance(v, bool):
            lines.append(f"{k} = {'true' if v else 'false'}")
        elif isinstance(v, int):
            lines.append(f"{k} = {v}")
        elif isinstance(v, list):
            lines.append(f"{k} = [{', '.join(json.dumps(str(x)) for x in v)}]")
        else:
            lines.append(f"{k} = {json.dumps(str(v))}")
    return "\n".join(lines) + "\n"


class RunCase(unittest.TestCase):
    """A workspace with register.md, a protected request/ directory and a config file pointing at them."""

    @classmethod
    def setUpClass(cls):
        cls.input_hashes = tree_hashes(FIX, EXAMPLES)

    @classmethod
    def tearDownClass(cls):
        assert tree_hashes(FIX, EXAMPLES) == cls.input_hashes, "fixture or example tree changed"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tender-feed-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "workspace"
        (self.root / "request").mkdir(parents=True)
        shutil.copy(EXAMPLES / "register.md", self.root / "register.md")
        self.out = self.root / "digests"
        self.config = self.write_config()

    def write_config(self, name: str = "tender-feed.toml", **overrides) -> Path:
        values = {"profile": str(PROFILE), "output_dir": "digests", "protected_dirs": ["request"],
                  "timezone": "Australia/Brisbane"}
        values.update(overrides)
        path = self.root / name
        path.write_text(toml_config(**values), encoding="utf-8")
        return path

    def run_tool(self, *extra, fixture=LIVE, now=NOW, config=None):
        argv = ["--config", str(config or self.config), "--now", now, "--offline-fixture", str(fixture), *extra]
        so, se = io.StringIO(), io.StringIO()
        with redirect_stdout(so), redirect_stderr(se):
            code = cli.main(argv)
        return code, so.getvalue(), se.getvalue()

    def digest(self, day: str = "261009", out: Path | None = None) -> dict:
        return json.loads(((out or self.out) / f"{day}-feed" / "digest.json").read_text(encoding="utf-8"))

    def cand(self, d: dict, feed: str, needle: str) -> dict:
        hits = [c for c in d["candidates"] if c["feed"] == feed and needle in c["title"]]
        self.assertEqual(len(hits), 1, f"{feed} candidate containing {needle!r}: "
                                       f"{[c['title'] for c in d['candidates'] if c['feed'] == feed]}")
        return hits[0]

    def broken_fixtures(self) -> Path:
        broken = self.tmp / "broken"
        shutil.copytree(LIVE, broken)
        return broken
