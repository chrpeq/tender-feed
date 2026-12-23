"""HTTP fetching with a request log, or the same interface over a directory of recorded responses."""

import datetime as dt
import hashlib
import http.client
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from .errors import FeedError

# Every endpoint was verified on 2026-10-09 with this desktop-browser User-Agent; override it in the config.
DEFAULT_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
LIVE_REQUEST_DELAY_SECONDS = 0.3  # a pause before each live request, to be polite to small portals
PORTABLE_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def portable_name(name: str) -> str:
    """A file name that is legal on Windows as well as POSIX, so a digest can sit on any shared drive."""
    s = PORTABLE_BAD.sub("-", name).strip(" .")
    return s or "unnamed"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Fetcher:
    """Fetches responses and keeps every body as received, keyed by a stable request key.

    With ``offline_dir`` set, ``<offline_dir>/<key>`` is the response body, an optional ``<key>.url``
    holds the final URL after a redirect, and an optional ``<key>.error`` holds an HTTP status code
    that makes the request fail as that status (its body, when present, is kept like a live error body).

    A request key that repeats within a run is stored under ``<key>-2``, ``<key>-3`` and so on, so every
    log entry's hash refers to its own body. The offline file is still looked up under the plain key.
    """

    def __init__(self, clock: Callable[[], dt.datetime], offline_dir: Path | None = None, timeout: int = 90,
                 user_agent: str = DEFAULT_USER_AGENT):
        self.clock = clock
        self.offline = offline_dir
        self.timeout = timeout
        self.user_agent = user_agent
        self.log: list[dict] = []
        self.bodies: dict[str, bytes] = {}

    def get(self, feed: str, key: str, url: str, method: str = "GET", body: bytes | None = None,
            headers: dict | None = None) -> tuple[bytes, int, str]:
        """Return (body, HTTP status, final URL), or raise FeedError. Every attempt is logged."""
        file_key = portable_name(key)
        key = self._unique_key(file_key)
        entry = {"feed": feed, "key": key, "url": url, "method": method, "http": None, "bytes": 0, "sha256": None,
                 "final_url": url, "checked": self.clock().isoformat(timespec="seconds"), "error": None}
        if body is not None:
            entry["request_body"] = body.decode("utf-8", "replace")
        self.log.append(entry)
        if self.offline is not None:
            return self._offline(entry, file_key, url)
        hdr = {"User-Agent": self.user_agent, "Accept": "*/*"}
        hdr.update(headers or {})
        req = urllib.request.Request(url, data=body, method=method, headers=hdr)
        time.sleep(LIVE_REQUEST_DELAY_SECONDS)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = resp.read()
                entry.update(http=resp.status, final_url=resp.geturl())
        except urllib.error.HTTPError as exc:
            entry.update(http=exc.code, error=f"HTTP {exc.code}")
            self._keep(entry, exc.read() or b"")
            raise FeedError(f"HTTP {exc.code} from {url}") from None
        except (http.client.HTTPException, OSError) as exc:
            # URLError and TimeoutError are OSError subclasses; HTTPException covers a fault while the
            # body is being read (IncompleteRead, BadStatusLine). All are network failures, not defects.
            entry["error"] = f"network: {type(exc).__name__}: {exc}"
            raise FeedError(f"network error from {url}: {type(exc).__name__}: {exc}") from None
        self._keep(entry, data)
        return data, entry["http"], entry["final_url"]

    def _unique_key(self, key: str) -> str:
        used = {e["key"] for e in self.log}
        candidate, n = key, 1
        while candidate in used:
            n += 1
            candidate = f"{key}-{n}"
        return candidate

    def _keep(self, entry: dict, data: bytes) -> None:
        entry.update(bytes=len(data), sha256=sha256(data))
        if data:
            self.bodies[entry["key"]] = data

    def _offline(self, entry: dict, file_key: str, url: str) -> tuple[bytes, int, str]:
        base = self.offline / file_key
        err = self.offline / (file_key + ".error")
        if err.exists():
            text = err.read_text(encoding="utf-8").strip()
            code = int(text) if text.isdigit() else None
            entry.update(http=code, error=f"HTTP {code} (fixture)")
            if base.exists():
                self._keep(entry, base.read_bytes())
            raise FeedError(f"HTTP {code} from {url} (fixture)")
        if not base.exists():
            entry["error"] = "fixture missing"
            raise FeedError(f"fixture missing: {base}")
        data = base.read_bytes()
        final = self.offline / (file_key + ".url")
        entry.update(http=200, final_url=final.read_text(encoding="utf-8").strip() if final.exists() else url)
        self._keep(entry, data)
        return data, 200, entry["final_url"]
