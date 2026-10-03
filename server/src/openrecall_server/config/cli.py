"""Entry-point glue: --config / --check-config, and the only os.environ read."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Mapping

from .bridge import (
    build_chat_model, build_text_embedder, build_vision_model, validate_conversions,
)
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


def _check_clients(cfg: AppConfig, require: tuple[str, ...]) -> None:
    """Build the model clients an entry point will use, so a missing model name
    fails here (and under --check-config) instead of as a traceback at boot."""
    builders = {"llm": lambda: build_chat_model(cfg.llm),
                "embed": lambda: build_text_embedder(cfg),
                "vision": lambda: build_vision_model(cfg)}
    problems = []
    for name in require:
        try:
            builders[name]()
        except ConfigError as e:
            problems.append(str(e))
    if problems:
        raise ConfigError("\n".join(problems))


def load_for_cli(args: argparse.Namespace, env: Mapping[str, str] | None = None,
                 require: tuple[str, ...] = ()) -> AppConfig:
    """`require` names the model clients ("llm", "embed", "vision") this entry
    point builds; each is constructed once up front to surface config errors."""
    env = current_environment() if env is None else env
    try:
        loaded = load_config(args.config, env)
        validate_conversions(loaded.config)
        _check_clients(loaded.config, require)
    except ConfigError as e:
        print(f"config error:\n{e}", file=sys.stderr)
        raise SystemExit(2)
    if args.check_config:
        print(render(loaded))
        raise SystemExit(0)
    return loaded.config
