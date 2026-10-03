"""Entry-point glue: --config / --check-config, and the only os.environ read."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Mapping

from .bridge import validate_conversions
from .errors import ConfigError
from .loader import load_config
from .report import render
from .schema import AppConfig


def current_environment() -> dict[str, str]:
    """The process environment. Everything else receives config, not this."""
    return dict(os.environ)


def add_config_arguments(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--config", default=None,
                    help="config.toml path (default: $OPENRECALL_CONFIG, else ./config.toml)")
    ap.add_argument("--check-config", action="store_true",
                    help="print the resolved config with each value's source, then exit")


def load_for_cli(args: argparse.Namespace, env: Mapping[str, str] | None = None) -> AppConfig:
    env = current_environment() if env is None else env
    try:
        loaded = load_config(args.config, env)
        validate_conversions(loaded.config)
    except ConfigError as e:
        print(f"config error:\n{e}", file=sys.stderr)
        raise SystemExit(2)
    if args.check_config:
        print(render(loaded))
        raise SystemExit(0)
    return loaded.config
