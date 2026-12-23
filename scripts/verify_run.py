#!/usr/bin/env python3
"""Check a run directory's evidence: every manifest entry's stored .gz matches raw_sha256, and its
decompressed body matches sha256 and bytes. Also checks digest.json against the manifest.

Usage: python3 scripts/verify_run.py <output_dir>/<yymmdd>-feed
Exit 0 when every check passes, 1 otherwise. Standard library only.
"""

import gzip
import hashlib
import json
import sys
from pathlib import Path


def verify(run_dir: Path) -> list[str]:
    problems = []
    manifest = json.loads((run_dir / "raw" / "manifest.json").read_text(encoding="utf-8"))
    digest = json.loads((run_dir / "digest.json").read_text(encoding="utf-8"))
    entries = manifest["responses"]
    if sum(f["requests"] for f in digest["feeds"]) != len(entries):
        problems.append("digest.json request count differs from manifest entries")
    for e in entries:
        if not e.get("raw"):
            if e.get("bytes"):
                problems.append(f"{e['key']}: {e['bytes']} bytes received but no raw file recorded")
            continue
        stored = (run_dir / e["raw"]).read_bytes()
        if hashlib.sha256(stored).hexdigest() != e["raw_sha256"]:
            problems.append(f"{e['raw']}: raw_sha256 mismatch")
        body = gzip.decompress(stored)
        if hashlib.sha256(body).hexdigest() != e["sha256"] or len(body) != e["bytes"]:
            problems.append(f"{e['raw']}: response sha256 or byte count mismatch")
    stored_files = {p.relative_to(run_dir).as_posix() for p in (run_dir / "raw").glob("*.gz")}
    listed = {e["raw"] for e in entries if e.get("raw")}
    if listed - stored_files:
        problems.append(f"listed but missing: {sorted(listed - stored_files)}")
    print(f"{run_dir}: {len(entries)} manifest entries, {len(listed)} raw files verified, {len(problems)} problem(s)")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    problems = verify(Path(argv[1]))
    for p in problems:
        print("  " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
