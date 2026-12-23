"""What every adapter shares: the run context and response parsers that reject the wrong kind of document.

A portal that is down often answers with an HTML error page. Each parser here checks that the body is
the document the adapter expects (an RSS channel, a JSON object with the expected key, a page with the
expected marker), so such a body fails that feed instead of being read as "zero notices".
"""

import datetime as dt
import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from ..errors import FeedError
from ..fetch import Fetcher


@dataclass
class Context:
    fetch: Fetcher
    profile: dict
    now: dt.datetime

    def lookback(self, feed: str, default: int) -> dt.date:
        days = int(self.profile.get("lookback_days", {}).get(feed, default))
        return (self.now - dt.timedelta(days=days)).date()


def _snippet(data: bytes) -> str:
    return " ".join(data[:80].decode("utf-8", "replace").split())


def parse_rss(data: bytes, what: str) -> list[ET.Element]:
    """The <item> elements of an RSS 2.0 document; FeedError when the body is not RSS."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FeedError(f"{what}: XML parse error: {exc}") from None
    if root.tag != "rss" or root.find("channel") is None:
        raise FeedError(f"{what}: not an RSS document (root <{root.tag}>)")
    return list(root.iter("item"))


def parse_json(data: bytes, what: str, required: str) -> dict:
    """A JSON object holding ``required``; FeedError for invalid JSON or the wrong document."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError(f"{what}: JSON parse error: {exc}; body starts {_snippet(data)!r}") from None
    if not isinstance(doc, dict) or required not in doc:
        raise FeedError(f"{what}: response has no {required!r} key; body starts {_snippet(data)!r}")
    return doc


def require_marker(page: str, marker: str, what: str) -> None:
    if marker not in page:
        raise FeedError(f"{what}: expected {marker!r} not found in the page; the site layout or response changed")
