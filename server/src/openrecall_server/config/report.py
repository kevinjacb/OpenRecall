"""--check-config output: every resolved value, where it came from, secrets hidden."""
from __future__ import annotations

import json
from typing import Any, Iterator, Mapping

from .loader import LoadedConfig
from .schema import SLOT_SECTIONS


def _leaves(data: Mapping[str, Any], prefix: str = "") -> Iterator[tuple[str, Any]]:
    for key, value in data.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            yield from _leaves(value, dotted + ".")
        else:
            yield dotted, value


def render(loaded: LoadedConfig) -> str:
    cfg = loaded.config
    lines = [f"config file: {loaded.path or '(none)'}", "", "slots:"]
    for slot in SLOT_SECTIONS:
        section = getattr(cfg, slot)
        remote = getattr(section, "url", None)
        lines.append(f"  {slot}: module={section.module}"
                     + (f" (remote at {remote})" if remote else ""))
    lines += ["", "values:"]
    # mode="json" renders SecretStr as "**********".
    for key, value in _leaves(cfg.model_dump(mode="json")):
        source = loaded.sources.get(key, "default")
        lines.append(f"  {key} = {json.dumps(value)}  [{source}]")
    return "\n".join(lines)
