"""Command line. Exit codes: 0 every feed ok; 1 at least one feed failed (the digest is still written);
2 configuration error or refusal (nothing fetched or written); 3 a write failed part-way."""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import __version__
from .adapters import FEEDS
from .config import build_config
from .errors import ConfigError, OutputError, RefusalError
from .runner import run

EXIT_OK, EXIT_FEED_FAILED, EXIT_REFUSED, EXIT_WRITE_FAILED = 0, 1, 2, 3


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tender-feed",
        description="Poll public tender feeds, score each notice against a profile and write a dated digest.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--config", help="TOML config file (keys: root, profile, output_dir, register, protected_dirs, timezone, "
                                    "timeout, user_agent, stats_header, provenance_sidecars)")
    p.add_argument("--root", help="workspace root that relative config paths resolve against (default: the config file's "
                                  "directory, else the current directory)")
    p.add_argument("--profile", help="profile JSON (default <root>/feed-profile.json)")
    p.add_argument("--output-dir", dest="output_dir", help="digest parent directory; a run writes <output-dir>/<yymmdd>-feed/ "
                                                          "(default <root>/digests)")
    p.add_argument("--register", help="read-only register file whose identities mark candidates 'in register' "
                                      "(default <root>/register.md; empty string for none)")
    p.add_argument("--timezone", help="IANA zone for the run date and timestamps (default UTC)")
    p.add_argument("--now", help="ISO run time instead of the clock (for fixtures and tests); without an offset it is in "
                                 "--timezone")
    p.add_argument("--feeds", help="comma-separated feeds to run, or 'all'; overrides the profile's enabled flags. "
                                   "Known: " + ",".join(FEEDS))
    p.add_argument("--offline-fixture", dest="offline_fixture",
                   help="read every response from this directory instead of the network")
    p.add_argument("--timeout", type=int, help="per-request timeout in seconds (default 90)")
    p.add_argument("--stats-header", dest="stats_header", action=argparse.BooleanOptionalAction, default=None,
                   help="start digest.md with a Stats block (line count, created time, role, tags) and end it with a "
                        "History section (default off)")
    p.add_argument("--provenance-sidecars", dest="provenance_sidecars", action=argparse.BooleanOptionalAction, default=None,
                   help="write provenance/<file>.md, a Markdown record of what each non-Markdown output is and when the "
                        "run wrote it (default off)")
    p.add_argument("--json", action="store_true", help="print the run summary as JSON")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        cfg = build_config(args.config, {k: getattr(args, k) for k in (
            "root", "profile", "output_dir", "register", "timezone", "timeout", "stats_header", "provenance_sidecars")})
        try:
            now = dt.datetime.fromisoformat(args.now) if args.now else None
        except ValueError:
            raise ConfigError(f"--now is not an ISO date-time: {args.now!r}") from None
        result = run(cfg, now=now, feeds=args.feeds, offline_dir=Path(args.offline_fixture) if args.offline_fixture else None)
    except (ConfigError, RefusalError) as exc:
        print(f"tender-feed: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except OutputError as exc:
        print(f"tender-feed: {exc}; the run directory may be incomplete", file=sys.stderr)
        return EXIT_WRITE_FAILED
    if args.json:
        print(json.dumps({k: v for k, v in result.items() if k != "exit_code"}, indent=1, ensure_ascii=False))
    else:
        print(f"tender-feed: {result['out_dir']}")
        for f in result["feeds"]:
            print(f"  {f['feed']:<11} {f['status']:<8} http={f['http']} items={f['items']} matched={f['matched']}"
                  + (f"  {f['note']}" if f["note"] else ""))
        for k, v in result["counts"].items():
            print(f"  {k}: {v}")
    return result["exit_code"]
