"""Named errors. Each maps to one exit code in the command line (see cli.py)."""


class TenderFeedError(Exception):
    """Base class for every error the tool raises on purpose."""


class ConfigError(TenderFeedError):
    """The configuration, the profile or a command-line value is unusable. Nothing is fetched or written."""


class RefusalError(TenderFeedError):
    """A write target is protected or read-only. Raised before any write, so nothing is written."""


class OutputError(TenderFeedError):
    """A write failed after the run had started writing; the run directory may be incomplete."""


class FeedError(TenderFeedError):
    """One feed failed (HTTP, network, parse or unexpected document). The other feeds carry on."""
