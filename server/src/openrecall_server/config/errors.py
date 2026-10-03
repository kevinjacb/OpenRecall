"""The one exception every configuration problem surfaces as."""
from __future__ import annotations


class ConfigError(Exception):
    """Startup configuration is wrong. The message lists every problem found
    and how to fix it; entry points print it and exit 2."""
