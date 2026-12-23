"""Writing a run: the write guard, atomic writes, raw response store, manifest and digests.

Layout of ``<output_dir>/<yymmdd>-feed/``:
  digest.md             human digest (optional Stats block and History section, see ``stats_header``)
  digest.json           machine digest: run metadata, counts, feed status, candidates, rejected records
  raw/<key>.gz          every response body as received, gzip-compressed (byte-exact on decompression)
  raw/manifest.json     one entry per request: URL, method, HTTP code, bytes, sha256 of the body and of the .gz
  provenance/<file>.md  optional Markdown record per non-Markdown output (see ``provenance_sidecars``)
"""

import gzip
import json
import os
import stat
import tempfile
from pathlib import Path

from .errors import OutputError, RefusalError
from .fetch import PORTABLE_BAD, sha256
from .normalise import one_line

TOOL_NAME = "tender-feed"


class WriteGuard:
    """Decides whether a path may be written. Every write goes through ``check`` first.

    Refused: any file named register.md (the register is read-only input), the configured register file,
    anything inside a protected directory (symlinks resolved), and names that are not portable to Windows.
    """

    def __init__(self, register: Path | None, protected_dirs: list[Path]):
        self.register = Path(os.path.realpath(register)) if register else None
        self.protected = [Path(os.path.realpath(p)) for p in protected_dirs]

    def check(self, path: Path) -> None:
        p = Path(os.path.realpath(path))
        if p.name.lower() == "register.md" or (self.register is not None and p == self.register):
            raise RefusalError(f"refused: {p} is a register file; tender-feed never writes the register")
        for d in self.protected:
            if p == d or d in p.parents:
                raise RefusalError(f"refused: {p} is inside protected directory {d}; nothing written")
        for part in p.parts[1:]:
            if PORTABLE_BAD.search(part):
                raise RefusalError(f"refused: {p} has a name that is not portable (Windows-illegal character)")


def check_writable(run_dir: Path, subdirs: tuple[str, ...]) -> None:
    """Refuse a read-only target before anything is fetched or written.

    The run directory, its existing sub-directories, or (when the run directory does not exist yet) its
    nearest existing ancestor must be writable. A directory with no write permission bits at all is
    treated as read-only even for root, which the kernel would otherwise let through: the operator
    marked it read-only and the tool honours that.
    """
    targets = [run_dir] + [run_dir / s for s in subdirs]
    existing = [t for t in targets if t.exists()]
    if not run_dir.exists():
        anc = run_dir.parent
        while not anc.exists() and anc != anc.parent:
            anc = anc.parent
        existing = [anc]
    for t in existing:
        if not t.is_dir():
            raise RefusalError(f"refused: {t} exists and is not a directory; nothing written")
        mode = stat.S_IMODE(t.stat().st_mode)
        if not os.access(t, os.W_OK | os.X_OK) or not mode & 0o222:
            raise RefusalError(f"refused: output directory {t} is read-only; nothing written")


def atomic_write(path: Path, data: bytes, guard: WriteGuard) -> None:
    """Write via a temporary file and os.replace, mode 644, so a reader never sees a half-written file."""
    guard.check(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    except OSError as exc:
        raise OutputError(f"write failed: {path}: {exc}") from None
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise OutputError(f"write failed: {path}: {exc}") from None


def md_cell(v) -> str:
    s = one_line(str(v if v is not None else "UNKNOWN"))
    return s.replace("|", "\\|") or "UNKNOWN"


def close_display(rec: dict) -> str:
    if not rec.get("close"):
        return "UNKNOWN"
    return f"{rec['close']} ({rec['close_zone']})" if rec.get("close_zone") else rec["close"]


def stats_block(stamp: str, role: str, tags: str, body_lines: list[str]) -> list[str]:
    """A Markdown "Stats" block to put in front of ``body_lines``, for workspaces that index Markdown files by such a block.

    Lines: the line count of the whole file, this block included. Created / Created By: the run stamp
    (yymmdd-hhmmss in the run's zone) and the tool. Role: what the file is. Tags: words to index it by.
    The count is computed, never substituted into the text, so a title containing a placeholder word is safe.
    """
    def block(count: int) -> list[str]:
        return ["## Stats", f"- Lines: {count}", f"- Created: {stamp}", f"- Created By: {TOOL_NAME}", f"- Role: {role}",
                f"- Tags: {tags}", ""]

    total_lines = len(block(0)) + len(body_lines) - 1  # the file is "\n".join(block + body)
    return block(total_lines)


def history_section(stamp: str, what: str) -> list[str]:
    return ["## History", "", f"- {stamp} — {TOOL_NAME} — {what}", ""]


def render_md(run: dict, feeds: list[dict], cands: list[dict], counts: dict, with_stats: bool) -> str:
    stamp = run["created_stamp"]
    register = f"Register `{run['register']}` was read only" if run["register"] else "No register file was configured"
    lines = [
        f"# Tender feed digest — {run['run_date']}",
        "",
        (f"Run {run['now']} by `{TOOL_NAME}` {run['version']}. Profile `{run['profile']}` "
         f"(sha256 `{run['profile_sha256'][:16]}…`). "
         f"Candidates are discovery leads only: nothing here is a bid decision or a live verification. {register}. "
         f"Status `new` = not in the register and not in an earlier digest; `seen yymmdd` = listed by that earlier digest; "
         f"`in register` = its identity or URL already appears in the register. Close times keep the source zone; "
         f"UNKNOWN means the feed states no close. Machine copy: [digest.json](digest.json); "
         f"raw responses and hashes: [raw/manifest.json](raw/manifest.json)."),
        "",
        "## Counts",
        "",
        "**Table-1 Run counts**",
        "",
        "| Measure | Value |",
        "|---|---|",
    ]
    lines += [f"| {md_cell(k)} | {md_cell(v)} |" for k, v in counts.items()]
    lines += ["", "## Feed status", "", "**Table-2 Feed status**", "",
              "| Feed | Source | Status | HTTP | Requests | Items | Matched | Checked | Note |",
              "|---|---|---|---|---|---|---|---|---|"]
    for f in feeds:
        cells = (f["label"], f["source"], f["status"], f["http"], f["requests"], f["items"], f["matched"], f["checked"],
                 f["note"] or "—")
        lines.append("| " + " | ".join(md_cell(x) for x in cells) + " |")
    lines += ["", "## Candidates by source", ""]
    by_feed: dict[str, list] = {}
    for c in cands:
        by_feed.setdefault(c["feed"], []).append(c)
    n = 3
    for f in feeds:
        rows = by_feed.get(f["feed"], [])
        lines += [f"### {f['label']} ({f['source']})", ""]
        if not rows:
            lines += [("No matched candidate." if f["status"] == "ok" else f"No candidates: feed status {f['status']}."), ""]
            continue
        lines += [f"**Table-{n} {f['label']} candidates**", "",
                  "| # | Title | Buyer | Country | Close | URL | Score | Reason | Status |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for i, c in enumerate(rows, 1):
            url = c["url"] or ""
            link = f"[link]({url.replace(' ', '%20').replace(')', '%29')})" if url.startswith("http") else "UNKNOWN"
            cells = [str(i), md_cell(one_line(c["title"], 220)), md_cell(one_line(c["buyer"], 120)), md_cell(c["country"]),
                     md_cell(close_display(c)), link, str(c["score"]), md_cell(c["reason"]), md_cell(c["status"])]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
        n += 1
    if with_stats:
        lines += history_section(stamp, "generated run digest")
        lines = stats_block(stamp, "Generated candidate digest: public tender feeds scored against the profile, for human review",
                            "tender, feed, digest, discovery", lines) + lines
    return "\n".join(lines)


def render_sidecar(out_dir: Path, rel: str, what: str, stamp: str) -> str:
    """A Markdown record of one non-Markdown output: what the file is, which run wrote it and when."""
    body = [f"# {rel}", "", f"- File: [{rel}]({'../' * (rel.count('/') + 1)}{rel})", f"- Content: {what}",
            f"- Written: {stamp} by {TOOL_NAME}, run directory {out_dir.name}", ""]
    body += history_section(stamp, f"written by the run in {out_dir.name}")
    stats = stats_block(stamp, "Provenance record for a tender-feed run output", "tender, feed, provenance", body)
    return "\n".join(stats + body)


def write_run(out_dir: Path, guard: WriteGuard, log: list[dict], bodies: dict[str, bytes], digest: dict,
              with_stats: bool, with_sidecars: bool) -> None:
    """Write raw bodies, then the manifest, then the digests, then sidecars. Hashes are of the bytes written."""
    stored: dict[str, tuple[str, str]] = {}
    for key, body in bodies.items():
        name, payload = key + ".gz", gzip.compress(body, mtime=0)
        atomic_write(out_dir / "raw" / name, payload, guard)
        stored[key] = (f"raw/{name}", sha256(payload))
    manifest = []
    for e in log:
        item = dict(e)
        if e["key"] in stored:
            item["raw"], item["raw_sha256"] = stored[e["key"]]
        manifest.append(item)
    run = digest["run"]
    manifest_doc = {"tool": TOOL_NAME, "run": run["now"], "responses": manifest}
    manifest_bytes = (json.dumps(manifest_doc, indent=1, ensure_ascii=False) + "\n").encode()
    atomic_write(out_dir / "raw" / "manifest.json", manifest_bytes, guard)
    atomic_write(out_dir / "digest.json", (json.dumps(digest, indent=1, ensure_ascii=False) + "\n").encode(), guard)
    md = render_md(run, digest["feeds"], digest["candidates"], digest["counts"], with_stats)
    atomic_write(out_dir / "digest.md", md.encode(), guard)
    if not with_sidecars:
        return
    stamp = run["created_stamp"]
    sidecars = [("digest.json", "machine digest of the run: counts, feed status, candidates and rejected records"),
                ("raw/manifest.json", "request log: URL, method, HTTP code, bytes, sha256 and checked time per response")]
    sidecars += [(e["raw"], f"gzip of the response from {e['url']} ({e['method']}, HTTP {e['http']}, {e['bytes']} bytes, "
                            f"response sha256 {e['sha256']}), checked {e['checked']}") for e in manifest if e.get("raw")]
    for rel, what in sidecars:
        atomic_write(out_dir / "provenance" / (rel + ".md"), render_sidecar(out_dir, rel, what, stamp).encode(), guard)
