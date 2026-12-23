"""Text, date and country normalisation shared by every adapter, and the normalised record shape."""

import datetime as dt
import email.utils
import html
import json
import re
from importlib import resources

STATE_CODES = ("nsw", "qld", "vic", "sa", "wa", "tas", "act", "nt")


def strip_tags(text: str | None) -> str:
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text or "", flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>|</tr>|</div>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def one_line(text: str | None, limit: int = 0) -> str:
    s = re.sub(r"\s+", " ", text or "").strip()
    if limit and len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return s


def _load_countries() -> tuple[dict[str, str], set[str]]:
    data = json.loads(resources.files(__package__).joinpath("country.json").read_text(encoding="utf-8"))
    return data["names"], set(data["regional"])


COUNTRY_NAMES, REGIONAL = _load_countries()
ALPHA3 = set(COUNTRY_NAMES.values())


def country_code(name: str | None) -> str:
    """Map a country name or code to ISO 3166-1 alpha-3 lowercase; regional names give ``int``."""
    if not name:
        return "unknown"
    low = one_line(name).lower()
    if low in COUNTRY_NAMES:
        return COUNTRY_NAMES[low]
    if re.fullmatch(r"[a-z]{3}", low) and low in ALPHA3:
        return low
    low2 = low.replace("-", " ").replace("_", " ")
    if low2 in COUNTRY_NAMES:
        return COUNTRY_NAMES[low2]
    if low2 in REGIONAL or re.match(r"(pacific|east asia|south asia|africa|world|regional|multi)", low2):
        return "int"
    return "unknown"


def parse_rfc822(text: str | None) -> dt.datetime | None:
    """RFC 822 dates, plus the ``Oct 8, 2026`` style some feeds put in pubDate."""
    if not text:
        return None
    try:
        return email.utils.parsedate_to_datetime(text.strip())
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def date_only(t: dt.datetime | None) -> str | None:
    return t.date().isoformat() if t else None


def iso_date(text: str | None) -> str | None:
    """The leading YYYY-MM-DD of a source date string, or None when it does not start with a valid date."""
    s = (text or "")[:10]
    try:
        return dt.date.fromisoformat(s).isoformat()
    except ValueError:
        return None


def iso_parse(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    s = text.strip().replace("Z", "+00:00")
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})([+-]\d{2}:\d{2})?$", s)
        if m:
            return dt.datetime.fromisoformat(m.group(1))
    return None


def _offset_label(t: dt.datetime) -> str:
    if t.tzinfo is None:
        return "not stated"
    if t.utcoffset() == dt.timedelta(0):
        return "UTC"
    z = t.strftime("%z")
    return f"UTC{z[:3]}:{z[3:]}"


def close_fields(text: str | None, zone_label: str | None = None) -> dict:
    """Normalise a closing time to close (ISO, source offset kept), close_date and close_zone.

    The close date is taken in the source's own zone, never converted, because the closing rule
    compares calendar dates as the buyer states them.
    """
    if not text:
        return {"close": None, "close_date": None, "close_zone": None}
    s = text.strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2})([+-]\d{2}:\d{2}|Z)?$", s)
    if m:  # a date with an optional offset and no time
        offset = m.group(2)
        zone = zone_label or (("UTC" if offset == "Z" else "UTC" + offset) if offset else "not stated")
        return {"close": s, "close_date": m.group(1), "close_zone": zone}
    t = iso_parse(s)
    if t is None:
        return {"close": s, "close_date": None, "close_zone": zone_label or "not stated"}
    return {"close": t.isoformat(timespec="minutes"), "close_date": t.date().isoformat(),
            "close_zone": zone_label if zone_label is not None else _offset_label(t)}


def record(feed: str, source: str, **fields) -> dict:
    """A normalised notice. ``match_text`` is what the keyword matcher reads; it is not written to the digest.

    Every record has the same keys, so candidates in ``digest.json`` share one shape whichever feed they came from.
    """
    rec = {
        "feed": feed, "source": source, "external_id": None, "title": None, "buyer": None, "country": "unknown",
        "published": None, "close": None, "close_date": None, "close_zone": None, "closed_at_source": False, "url": None,
        "categories": [], "notice_type": None, "note": None, "match_text": "",
    }
    rec.update(fields)
    rec["title"] = one_line(rec["title"]) or "UNKNOWN"
    rec["buyer"] = one_line(rec["buyer"]) or "UNKNOWN"
    return rec


def add_note(rec: dict, text: str) -> None:
    rec["note"] = one_line(f"{rec.get('note') or ''}; {text}".strip("; "))
