"""tender-feed: poll public procurement feeds, score notices against a profile and write a dated digest.

Standard library only. One feed failing never stops the others. The tool reads a register file to mark
notices already held, and never writes it.
"""

__version__ = "1.0.0"
