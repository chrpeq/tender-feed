"""Configuration: a TOML file, overridden by command-line flags, with documented defaults.

Relative paths in the file resolve against ``root``; a relative ``root`` resolves against the file's
own directory. Relative paths given as flags resolve against the current directory. Without a file,
``root`` is the current directory.
"""

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .adapters import FEEDS
from .errors import ConfigError
from .fetch import DEFAULT_USER_AGENT

DEFAULTS = {
    "root": ".",
    "profile": "feed-profile.json",
    "output_dir": "digests",
    "register": "register.md",
    "protected_dirs": [],
    "timezone": "UTC",
    "timeout": 90,
    "user_agent": DEFAULT_USER_AGENT,
    "stats_header": False,
    "provenance_sidecars": False,
}
TYPES = {"root": str, "profile": str, "output_dir": str, "register": str, "protected_dirs": list, "timezone": str,
         "timeout": int, "user_agent": str, "stats_header": bool, "provenance_sidecars": bool}


@dataclass
class Config:
    root: Path
    profile: Path
    output_dir: Path
    register: Path | None
    protected_dirs: list[Path] = field(default_factory=list)
    timezone: str = "UTC"
    timeout: int = 90
    user_agent: str = DEFAULT_USER_AGENT
    stats_header: bool = False
    provenance_sidecars: bool = False

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def read_config_file(path: Path) -> dict:
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError as exc:
        raise ConfigError(f"config unreadable: {path}: {exc}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"config invalid TOML: {path}: {exc}") from None
    unknown = sorted(set(data) - set(DEFAULTS))
    if unknown:
        raise ConfigError(f"config {path}: unknown key(s) {', '.join(unknown)}; known: {', '.join(DEFAULTS)}")
    for key, value in data.items():
        if not isinstance(value, TYPES[key]) or (TYPES[key] is int and isinstance(value, bool)):
            raise ConfigError(f"config {path}: {key} must be a {TYPES[key].__name__}")
    if not all(isinstance(p, str) for p in data.get("protected_dirs", [])):
        raise ConfigError(f"config {path}: protected_dirs must be a list of path strings")
    return data


def build_config(config_file: str | None, overrides: dict) -> Config:
    """Merge defaults, the config file and flag overrides (``None`` means "not given")."""
    file_values = read_config_file(Path(config_file)) if config_file else {}
    base = Path(config_file).resolve().parent if config_file else Path.cwd()
    flags = {k: v for k, v in overrides.items() if v is not None}

    def pick(key):
        return flags.get(key, file_values.get(key, DEFAULTS[key]))

    if "root" in flags:
        root = Path(flags["root"]).resolve()
    else:
        root = (base / file_values.get("root", DEFAULTS["root"])).resolve()

    def path_of(key) -> Path:
        if key in flags:
            return Path(flags[key]).resolve()
        return (root / file_values.get(key, DEFAULTS[key])).resolve()

    register_value = pick("register")
    cfg = Config(
        root=root,
        profile=path_of("profile"),
        output_dir=path_of("output_dir"),
        register=path_of("register") if register_value else None,
        protected_dirs=[(root / p).resolve() for p in pick("protected_dirs")],
        timezone=pick("timezone"),
        timeout=int(pick("timeout")),
        user_agent=pick("user_agent"),
        stats_header=bool(pick("stats_header")),
        provenance_sidecars=bool(pick("provenance_sidecars")),
    )
    try:
        cfg.zone
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"unknown timezone {cfg.timezone!r}; use an IANA name such as UTC or Australia/Brisbane") from None
    if cfg.timeout <= 0:
        raise ConfigError("timeout must be a positive number of seconds")
    return cfg


def load_profile(path: Path) -> tuple[dict, bytes]:
    """Read and check the profile. Returns the parsed profile and its exact bytes (hashed into the digest)."""
    try:
        raw = path.read_bytes()
        profile = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"profile unreadable: {path}: {exc}") from None
    if not isinstance(profile, dict):
        raise ConfigError(f"profile invalid: {path}: top level must be a JSON object")
    for key in ("include_keywords", "exclude_keywords", "include_countries"):
        if not isinstance(profile.get(key), list) or not all(isinstance(x, str) for x in profile[key]):
            raise ConfigError(f"profile invalid: {key} must be a list of strings")
    feeds = profile.get("feeds", {})
    if not isinstance(feeds, dict):
        raise ConfigError("profile invalid: feeds must be an object keyed by feed id")
    unknown = sorted(set(feeds) - set(FEEDS))
    if unknown:
        raise ConfigError(f"profile invalid: unknown feed id(s) {', '.join(unknown)}; known: {', '.join(FEEDS)}")
    return profile, raw


def select_feeds(profile: dict, requested: str | None) -> list[str]:
    """Feeds to run: the ``--feeds`` list (``all`` for every feed), else those the profile enables."""
    if requested:
        wanted = [f.strip() for f in requested.split(",") if f.strip()]
        if wanted == ["all"]:
            return list(FEEDS)
        unknown = [f for f in wanted if f not in FEEDS]
        if unknown:
            raise ConfigError(f"unknown feed(s): {', '.join(unknown)}; known: all, {', '.join(FEEDS)}")
        return wanted
    return [fid for fid, feed in FEEDS.items()
            if profile.get("feeds", {}).get(fid, {}).get("enabled", feed.enabled_by_default)]
