"""Scoring a normalised record against the profile: keywords, CPV prefixes, countries and the closing rule.

Matching is deliberately deterministic and explainable: every candidate carries a reason string naming
the phrases and CPV code that qualified it, and every rejected record carries one reject code.
"""

import datetime as dt
import re
from functools import cache

from .normalise import STATE_CODES

# Reject codes, in the order the checks run.
EXCLUDED = "excluded keyword"
NO_KEYWORD = "no include keyword"
COUNTRY = "country not in profile"
CLOSED_AT_SOURCE = "source shows closed"
CLOSES_TOO_SOON = "closes on or before run date"
STALE = "no close and older than max_age_days_without_close"


@cache
def kw_pattern(kw: str) -> re.Pattern:
    """Case-insensitive whole-word phrase; a trailing s or es and hyphen/space variation between words match."""
    words = [re.escape(w) for w in kw.lower().split()]
    return re.compile(r"(?<![a-z0-9])" + r"[\s-]+".join(words) + r"(?:s|es)?(?![a-z0-9])")


def keyword_hits(text: str, profile: dict) -> tuple[list[str], list[str]]:
    low = (text or "").lower()
    inc = [k for k in profile.get("include_keywords", []) if kw_pattern(k).search(low)]
    exc = [k for k in profile.get("exclude_keywords", []) if kw_pattern(k).search(low)]
    return inc, exc


def country_ok(country: str, profile: dict) -> bool:
    """``aus`` in include_countries admits every Australian state code and ``aus-unknown``."""
    inc = {c.lower() for c in profile.get("include_countries", [])}
    return country in inc or ("aus" in inc and (country in STATE_CODES or country == "aus-unknown"))


def evaluate(rec: dict, profile: dict, run_date: dt.date) -> dict:
    """Score and qualify one record. Score = distinct include phrases hit, plus 1 for a CPV prefix match.

    A CPV match never qualifies a notice alone. A stated close must fall on a calendar date after the
    run date (in the source's own zone); a record with no stated close is kept and flagged close UNKNOWN
    unless it was published more than ``max_age_days_without_close`` days ago.
    """
    inc, exc = keyword_hits(rec["match_text"], profile)
    prefixes = [str(p) for p in profile.get("cpv_prefixes", [])]
    cpv_codes = [c[4:] for c in rec["categories"] if c.startswith("CPV:")]
    cpv_hit = next((code for code in cpv_codes if any(code.startswith(p) for p in prefixes)), None)
    score = len(inc) + (1 if cpv_hit else 0)
    reasons = []
    if inc:
        reasons.append("keywords: " + ", ".join(inc))
    if cpv_hit:
        reasons.append(f"CPV {cpv_hit}")
    code = reject = None
    if exc:
        code, reject = EXCLUDED, f"{EXCLUDED}: " + ", ".join(exc)
    elif len(inc) < int(profile.get("min_keyword_hits", 1)):
        code = reject = NO_KEYWORD
    elif not country_ok(rec["country"], profile):
        code, reject = COUNTRY, f"country {rec['country']} not in profile"
    elif rec.get("closed_at_source"):
        code = reject = CLOSED_AT_SOURCE
    elif rec.get("close_date"):
        if dt.date.fromisoformat(rec["close_date"]) <= run_date:
            code, reject = CLOSES_TOO_SOON, f"closes {rec['close_date']}, not after run date {run_date.isoformat()}"
    else:
        max_age = profile.get("max_age_days_without_close")
        if max_age is not None and rec.get("published"):
            age = (run_date - dt.date.fromisoformat(rec["published"][:10])).days
            if age > int(max_age):
                code = STALE
                reject = f"no stated close and published {age} days ago (max_age_days_without_close {max_age})"
        if reject is None:
            reasons.append("close UNKNOWN")
    return {"matched": reject is None, "score": score, "reason": "; ".join(reasons) or "—", "reject": reject,
            "reject_code": code, "include_hits": inc, "exclude_hits": exc}
