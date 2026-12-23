"""One run: check the targets, fetch every selected feed in isolation, score, mark status and write the run directory."""

import datetime as dt
from pathlib import Path

from . import __version__
from .adapters import FEEDS, Context
from .config import Config, load_profile, select_feeds
from .dedupe import identity_status, previous_digests, record_key, register_identities
from .errors import FeedError
from .fetch import Fetcher, sha256
from .match import evaluate
from .output import TOOL_NAME, WriteGuard, check_writable, write_run

REJECTED_FIELDS = ("key", "feed", "source", "external_id", "title", "country", "close", "published")


def _feed_status(fid: str, status: str, note: str | None = None) -> dict:
    feed = FEEDS[fid]
    return {"feed": fid, "source": feed.source, "label": feed.label, "status": status, "http": None, "requests": 0,
            "items": 0, "matched": 0, "checked": None, "note": note, "error": None}


def run(cfg: Config, now: dt.datetime | None = None, feeds: str | None = None, offline_dir: Path | None = None) -> dict:
    """Run once and return a summary with ``exit_code`` 0 (all feeds ok) or 1 (at least one feed failed).

    Raises ConfigError or RefusalError before anything is fetched or written, and OutputError when a
    write fails part-way.
    """
    zone = cfg.zone
    now = (now or dt.datetime.now(zone))
    now = (now if now.tzinfo else now.replace(tzinfo=zone)).astimezone(zone)
    run_date = now.date()
    out_dir = cfg.output_dir / f"{now.strftime('%y%m%d')}-feed"

    guard = WriteGuard(cfg.register, cfg.protected_dirs)
    guard.check(out_dir / "digest.md")
    check_writable(out_dir, ("raw", "provenance") if cfg.provenance_sidecars else ("raw",))
    profile, profile_bytes = load_profile(cfg.profile)
    wanted = select_feeds(profile, feeds)

    fetcher = Fetcher(lambda: dt.datetime.now(zone), offline_dir, timeout=cfg.timeout, user_agent=cfg.user_agent)
    ctx = Context(fetcher, profile, now)
    reg_urls, reg_tokens = register_identities(cfg.register)
    prev = previous_digests(cfg.output_dir, out_dir)

    feed_status, candidates, rejected = [], [], []
    for fid, feed in FEEDS.items():
        if fid not in wanted:
            note = profile.get("feeds", {}).get(fid, {}).get("note") or (
                "not selected for this run" if feed.enabled_by_default else "disabled by default; enable it in the profile")
            feed_status.append(_feed_status(fid, "disabled", note))
            continue
        status = _feed_status(fid, "ok")
        start = len(fetcher.log)
        matched, failed = [], []
        try:
            recs = feed.adapter(ctx)
            seen_keys: set[str] = set()
            for rec in recs:
                rec["key"] = record_key(rec)
                if rec["key"] in seen_keys:
                    continue
                seen_keys.add(rec["key"])
                ev = evaluate(rec, profile, run_date)
                rec.update(score=ev["score"], reason=ev["reason"])
                rec["status"] = identity_status(rec, reg_urls, reg_tokens, prev)
                public = {k: v for k, v in rec.items() if k != "match_text"}
                if ev["matched"]:
                    matched.append(public)
                else:
                    failed.append({k: public.get(k) for k in REJECTED_FIELDS}
                                  | {"reject": ev["reject"], "reject_code": ev["reject_code"], "score": ev["score"]})
        except FeedError as exc:
            status.update(status="error", error=str(exc), note=str(exc))
            recs, matched, failed = [], [], []
        except Exception as exc:  # an adapter defect on unexpected data must not stop the other feeds
            status.update(status="error", error=f"{type(exc).__name__}: {exc}",
                          note=f"adapter error {type(exc).__name__}: {exc}")
            recs, matched, failed = [], [], []
        log = fetcher.log[start:]
        status["requests"] = len(log)
        if log:
            # The HTTP code of the first request when the feed succeeded, else of the request that failed.
            # It stays None when that request got no HTTP code; the error text is in ``error`` and ``note``.
            status["http"] = log[0]["http"] if status["status"] == "ok" else log[-1]["http"]
            status["checked"] = log[-1]["checked"]
            failed_sub = [e for e in log if e.get("error")]
            if failed_sub and status["status"] == "ok":
                status["note"] = f"{len(failed_sub)} of {len(log)} requests failed (enrichment); first: {failed_sub[0]['error']}"
        status["items"] = len(recs)
        status["matched"] = len(matched)
        candidates += matched
        rejected += failed
        feed_status.append(status)

    order = {f: i for i, f in enumerate(FEEDS)}
    candidates.sort(key=lambda c: (order[c["feed"]], -c["score"], c.get("close_date") or "9999", c["title"]))
    counts = {
        "Feeds run": sum(1 for f in feed_status if f["status"] != "disabled"),
        "Feeds ok": sum(1 for f in feed_status if f["status"] == "ok"),
        "Feeds failed": sum(1 for f in feed_status if f["status"] == "error"),
        "Records read": sum(f["items"] for f in feed_status),
        "Matched candidates": len(candidates),
        "New": sum(1 for c in candidates if c["status"] == "new"),
        "Seen in an earlier digest": sum(1 for c in candidates if c["status"].startswith("seen")),
        "Already in register": sum(1 for c in candidates if c["status"] == "in register"),
        "Close UNKNOWN among matched": sum(1 for c in candidates if not c.get("close")),
    }
    reject_counts: dict[str, int] = {}
    for r in rejected:
        reject_counts[r["reject_code"]] = reject_counts.get(r["reject_code"], 0) + 1
    for k, v in sorted(reject_counts.items()):
        counts[f"Rejected — {k}"] = v

    run_meta = {"now": now.isoformat(timespec="seconds"), "run_date": run_date.isoformat(),
                "created_stamp": now.strftime("%y%m%d-%H%M%S"), "timezone": cfg.timezone, "version": __version__,
                "profile": str(cfg.profile), "profile_sha256": sha256(profile_bytes), "out_dir": str(out_dir),
                "register": str(cfg.register) if cfg.register else None, "feeds_requested": wanted,
                "offline_fixture": str(offline_dir) if offline_dir else None}
    digest = {"tool": TOOL_NAME, "version": __version__, "run": run_meta, "counts": counts, "feeds": feed_status,
              "candidates": candidates, "rejected": rejected}
    write_run(out_dir, guard, fetcher.log, fetcher.bodies, digest, cfg.stats_header, cfg.provenance_sidecars)
    return {"out_dir": str(out_dir), "counts": counts, "feeds": feed_status,
            "exit_code": 1 if any(f["status"] == "error" for f in feed_status) else 0}
