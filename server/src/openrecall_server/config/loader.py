"""Turn config.toml + OPENRECALL__* overrides into a validated AppConfig.

This module and cli.py are the only code that looks at environment variables
(enforced by tests/test_no_env_reads.py). Everything else receives AppConfig.
"""
from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping

from pydantic import ValidationError

from .errors import ConfigError
from .legacy import check_legacy_env, check_legacy_file
from .schema import AppConfig

ENV_PREFIX = "OPENRECALL__"
#: Environment variable name for specifying the config file path
CONFIG_PATH_ENV = "OPENRECALL_CONFIG"


@dataclass(frozen=True)
class LoadedConfig:
    config: AppConfig
    path: Path | None
    #: dotted key -> "file" | "env:NAME"; keys absent here came from defaults.
    sources: dict[str, str] = field(default_factory=dict)


def resolve_config_path(cli_path: str | None, env: Mapping[str, str]) -> Path:
    if cli_path:
        path, origin = Path(cli_path), "--config"
    elif env.get(CONFIG_PATH_ENV):
        path, origin = Path(env[CONFIG_PATH_ENV]), CONFIG_PATH_ENV
    else:
        path, origin = Path("config.toml"), "the default ./config.toml"
    if not path.is_file():
        raise ConfigError(
            f"config file not found: {path} (from {origin}).\n"
            f"Copy config.example.toml to config.toml, or pass --config PATH, "
            f"or set {CONFIG_PATH_ENV}.")
    return path


def parse_override_value(raw: str) -> Any:
    """Arrays and tables use TOML syntax; everything else stays a string and
    is converted by the target field's type. Leaving scalars as strings is what
    keeps an all-digit API key or model name a string."""
    stripped = raw.strip()
    if stripped.startswith(("[", "{")):
        try:
            return tomllib.loads(f"v = {stripped}")["v"]
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"cannot parse {raw!r} as a TOML array/table: {e}") from None
    return raw


def _env_overrides(env: Mapping[str, str]) -> list[tuple[str, list[str], Any]]:
    out = []
    for name in sorted(env):
        if not name.upper().startswith(ENV_PREFIX):
            continue
        path = [part.lower() for part in name[len(ENV_PREFIX):].split("__")]
        if not all(path):
            raise ConfigError(f"{name}: empty path segment (use one '__' between levels)")
        out.append((name, path, parse_override_value(env[name])))
    return out


def _set_path(data: dict, path: list[str], value: Any) -> None:
    node = data
    for i, key in enumerate(path[:-1]):
        child = node.setdefault(key, {})
        if not isinstance(child, dict):
            raise ConfigError(
                f"cannot set {'.'.join(path)}: {'.'.join(path[:i + 1])} is a value, not a table")
        node = child
    node[path[-1]] = value


def _leaf_keys(data: Mapping[str, Any], prefix: str = "") -> Iterator[str]:
    for key, value in data.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            yield from _leaf_keys(value, dotted + ".")
        else:
            yield dotted


_SECRET_WORDS = ("key", "token", "secret", "password")


def _may_echo(err: Mapping[str, Any]) -> bool:
    """Never print a value that may be a credential: unknown keys (a typo'd
    `apikey` holds the secret) and anything under a secret-looking key."""
    if err["type"] in ("missing", "extra_forbidden"):
        return False
    return not any(w in str(p).lower() for p in err["loc"] for w in _SECRET_WORDS)


def _format(e: ValidationError, sources: Mapping[str, str], path: Path | None) -> str:
    lines = [f"invalid configuration{f' in {path}' if path else ''}:"]
    for err in e.errors():
        key = ".".join(str(p) for p in err["loc"])
        origin = sources.get(key)
        where = f" (from {origin})" if origin else ""
        shown = f" = {err.get('input')!r}" if _may_echo(err) else ""
        lines.append(f"  {key}{shown}{where}: {err['msg']}")
    return "\n".join(lines)


def build_config(data: Mapping[str, Any], env: Mapping[str, str],
                 path: Path | None = None) -> LoadedConfig:
    check_legacy_env(env)
    check_legacy_file(data)
    merged = copy.deepcopy(dict(data))
    sources = {key: "file" for key in _leaf_keys(merged)}
    for name, keypath, value in _env_overrides(env):
        _set_path(merged, keypath, value)
        sources[".".join(keypath)] = f"env:{name}"
    try:
        config = AppConfig.model_validate(merged)
    except ValidationError as e:
        raise ConfigError(_format(e, sources, path)) from None
    return LoadedConfig(config=config, path=path, sources=sources)


def load_config(cli_path: str | None, env: Mapping[str, str]) -> LoadedConfig:
    check_legacy_env(env)  # before the file lookup: the likelier fix comes first
    path = resolve_config_path(cli_path, env)
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None
    return build_config(data, env, path)
