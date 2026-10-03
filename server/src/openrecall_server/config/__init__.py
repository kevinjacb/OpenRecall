"""Single source of configuration: config.toml + OPENRECALL__* overrides."""
from .errors import ConfigError
from .schema import AppConfig

__all__ = ["AppConfig", "ConfigError"]
