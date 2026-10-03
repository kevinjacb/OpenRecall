"""config.example.toml documents every AppConfig key, and nothing else."""
import re
import tomllib
import types
import typing
from pathlib import Path

from pydantic import BaseModel

from openrecall_server.config import AppConfig, build_config
from openrecall_server.config.schema import Section

EXAMPLE = Path(__file__).resolve().parents[2] / "config.example.toml"


def _unwrap(annotation):
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return args[0] if len(args) == 1 else annotation
    return annotation


def _schema_keys(model: type[BaseModel], prefix: str = "") -> set[str]:
    keys = set()
    for name, f in model.model_fields.items():
        ann = _unwrap(f.annotation)
        if isinstance(ann, type) and issubclass(ann, Section):
            sub = _schema_keys(ann, f"{prefix}{name}.")
            keys |= sub if sub else {f"{prefix}{name}"}
        else:
            keys.add(f"{prefix}{name}")
    return keys


def _parses(line: str) -> bool:
    try:
        tomllib.loads(line.lstrip("#").strip())
        return True
    except tomllib.TOMLDecodeError:
        return False


def _documented_keys() -> set[str]:
    keys, table = set(), None
    for line in EXAMPLE.read_text().splitlines():
        header = re.match(r"^#?\s*\[([a-z_.0-9]+)\]\s*$", line)
        if header:
            table = header.group(1)
            continue
        key = re.match(r"^#?\s*([a-z_0-9]+)\s*=", line)
        if key and table and _parses(line):
            keys.add(f"{table}.{key.group(1)}")
    return keys


def _empty_tables() -> set[str]:
    """Modules with no settings appear as a bare (commented) header."""
    return {k for k in _schema_keys(AppConfig) if k.split(".")[-1] in ("none", "fake",
            "resemblyzer", "noisereduce", "planner")}


def test_every_schema_key_is_documented():
    missing = _schema_keys(AppConfig) - _documented_keys() - _empty_tables()
    assert not missing, f"document these in config.example.toml: {sorted(missing)}"


def test_every_documented_key_exists():
    extra = _documented_keys() - _schema_keys(AppConfig)
    assert not extra, f"config.example.toml documents keys that do not exist: {sorted(extra)}"


def test_the_example_loads_as_is():
    build_config(tomllib.loads(EXAMPLE.read_text()), {})
