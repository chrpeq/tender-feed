"""Candidate status: ``in register``, ``seen yymmdd`` (listed by an earlier digest) or ``new``."""

import json
import re
from pathlib import Path

RUN_DIR = re.compile(r"\d{6}-feed")


def record_key(rec: dict) -> str:
    return f"{rec['feed']}|{rec['external_id']}"


def register_identities(register: Path | None) -> tuple[set[str], set[str]]:
    """URLs and digit-bearing tokens in the register file. The register is read, never written."""
    if register is None or not register.is_file():
        return set(), set()
    text = register.read_text(encoding="utf-8", errors="replace")
    urls = {u.rstrip("/").lower() for u in re.findall(r"https?://[^\s)\]>|\"'<]+", text)}
    tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,}[A-Za-z0-9]", text) if re.search(r"\d", t)}
    return urls, tokens


def previous_digests(output_dir: Path, current: Path) -> dict[str, str]:
    """Candidate keys listed by earlier-dated ``<yymmdd>-feed/digest.json`` files directly under output_dir.

    One level only, no recursive walk. A same-day re-run and a later-dated digest are not "earlier".
    An unreadable digest is skipped, because a damaged old run must not stop today's.
    """
    seen: dict[str, str] = {}
    if not output_dir.is_dir():
        return seen
    for d in sorted(output_dir.glob("*-feed")):
        if not d.is_dir() or not RUN_DIR.fullmatch(d.name) or d.name >= current.name:
            continue
        try:
            doc = json.loads((d / "digest.json").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        for c in doc.get("candidates", []) if isinstance(doc, dict) else []:
            k = c.get("key") if isinstance(c, dict) else None
            if k and k not in seen:
                seen[k] = d.name[:6]
    return seen


def identity_status(rec: dict, reg_urls: set[str], reg_tokens: set[str], prev: dict[str, str]) -> str:
    ext = str(rec.get("external_id") or "").lower()
    url = str(rec.get("url") or "").rstrip("/").lower()
    if (url and url in reg_urls) or (ext and ext in reg_tokens):
        return "in register"
    if rec["key"] in prev:
        return f"seen {prev[rec['key']]}"
    return "new"
