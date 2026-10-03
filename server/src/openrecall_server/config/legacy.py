"""Old OPENRECALL_* names and the old flat config.toml layout.

Used for three things only: refusing to start when an old name is still set
(so nothing is silently ignored), refusing an old-layout config.toml with the
new location of each key, and converting either into the new layout
(scripts/migrate_config.py). Nothing reads settings through these names.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from .errors import ConfigError

_WHISPER_FILTERS = (
    "no_speech_threshold", "logprob_threshold", "compression_ratio_threshold",
    "condition_on_previous_text", "hallucination_blocklist_enabled",
    "hallucination_max_words", "hallucination_phrases", "vad_mode", "vad_aggressiveness",
)
_SPEAKER_POLICY = (
    "confirm_threshold", "tentative_threshold", "min_speech_ms", "cluster_threshold",
    "corroborate_n", "corroborate_window_s", "pending_ttl_s", "ring_buffer_n",
    "outlier_trim_pct", "ema_alpha", "coldstart_window_s", "confirm_turns",
    "name_nudge_turns", "min_confidence",
)

#: Simple renames: old env name -> new dotted path. Values are copied as-is
#: (pydantic converts the string when the result is validated).
_RENAMES: dict[str, str] = {
    "OPENRECALL_ASR_MODE": "asr.mode",
    "OPENRECALL_PARAKEET_MODEL": "asr.parakeet.model",
    "OPENRECALL_FASTER_WHISPER_MODEL": "asr.faster_whisper.model",
    "OPENRECALL_FASTER_WHISPER_DEVICE": "asr.faster_whisper.device",
    "OPENRECALL_FASTER_WHISPER_COMPUTE_TYPE": "asr.faster_whisper.compute_type",
    "OPENRECALL_FASTER_WHISPER_LANGUAGE": "asr.faster_whisper.language",
    "OPENRECALL_FASTER_WHISPER_TASK": "asr.faster_whisper.task",
    "OPENRECALL_INFERENCE_URL": "asr.url",
    "OPENRECALL_INFERENCE_TIMEOUT_S": "asr.timeout_s",
    "OPENRECALL_LLM_BASE_URL": "llm.openai_compatible.base_url",
    "OPENRECALL_LLM_MODEL": "llm.openai_compatible.model",
    "OPENRECALL_LLM_API_KEY": "llm.openai_compatible.api_key",
    "OPENRECALL_LLM_TEMPERATURE": "llm.openai_compatible.temperature",
    "OPENRECALL_EMBED_BASE_URL": "embed.openai_compatible.base_url",
    "OPENRECALL_EMBED_MODEL": "embed.openai_compatible.model",
    "OPENRECALL_EMBED_API_KEY": "embed.openai_compatible.api_key",
    "OPENRECALL_VLM_BASE_URL": "vision.openai_compatible.base_url",
    "OPENRECALL_VLM_API_KEY": "vision.openai_compatible.api_key",
    "OPENRECALL_VISION_KEYFRAME_THRESHOLD": "vision.keyframe_threshold",
    "OPENRECALL_VISION_KEYFRAME_MIN_GAP": "vision.keyframe_min_gap",
    "OPENRECALL_VISION_KEYFRAME_CAP": "vision.keyframe_cap",
    "OPENRECALL_VISION_KEYFRAME_THUMB_SIZE": "vision.keyframe_thumb_size",
    "OPENRECALL_COMMAND_DETECTOR_ENABLED": "command.enabled",
    "OPENRECALL_COMMAND_REQUIRE_WEARER": "command.require_wearer",
    "OPENRECALL_COMMAND_CONFIDENCE_THRESHOLD": "command.confidence_threshold",
    "OPENRECALL_COMMAND_COOLDOWN_S": "command.cooldown_s",
    "OPENRECALL_COMMAND_MAX_INFLIGHT": "command.max_inflight",
    "OPENRECALL_COMMAND_LLM_MODEL": "command.llm.openai_compatible.model",
    "OPENRECALL_COMMAND_LLM_BASE_URL": "command.llm.openai_compatible.base_url",
    "OPENRECALL_COMMAND_LLM_API_KEY": "command.llm.openai_compatible.api_key",
    "OPENRECALL_AGENT_SHADOW": "agent.shadow",
    "OPENRECALL_HERMES_TIMEOUT_S": "agent.hermes.timeout_s",
    "OPENRECALL_HERMES_PROACTIVE_TIMEOUT_S": "agent.hermes.proactive_timeout_s",
    "OPENRECALL_HERMES_STRICT_PROVENANCE": "agent.hermes.strict_provenance",
    "OPENRECALL_CONFIDENCE_AUTONOMOUS": "guardrails.confidence_autonomous",
    "OPENRECALL_CONFIDENCE_CONFIRM": "guardrails.confidence_confirm",
    "OPENRECALL_RATE_LIMIT_PER_MIN": "guardrails.rate_limit_per_min",
    "OPENRECALL_SENTENCE_PAUSE_MS": "sentence.pause_ms",
    # "0"/"1" convert to false/true when validated, so this is a plain rename —
    # and it must be one, or check_legacy_file would flag [sentence] coalesce,
    # which sits in the same place in both layouts.
    "OPENRECALL_SENTENCE_COALESCE": "sentence.coalesce",
    "OPENRECALL_PROACTIVE_PLAN_TIMEOUT_S": "proactive.plan_timeout_s",
    "OPENRECALL_LOG_LEVEL": "log.level",
    **{f"OPENRECALL_SPEAKER_{f.upper()}": f"speaker.{f}" for f in _SPEAKER_POLICY},
}

#: Renamed values that are lower-case enums or free text compared case-insensitively.
_NORMALIZED = frozenset({
    "OPENRECALL_FASTER_WHISPER_LANGUAGE", "OPENRECALL_FASTER_WHISPER_DEVICE",
    "OPENRECALL_FASTER_WHISPER_COMPUTE_TYPE", "OPENRECALL_FASTER_WHISPER_TASK",
    "OPENRECALL_ASR_MODE",
})

#: Names whose value needs converting; handled in migrate_legacy().
_SPECIAL: dict[str, str] = {
    "OPENRECALL_ASR_BACKEND": '[asr] module ("whisper" is now "whisper_mlx")',
    "OPENRECALL_SPEAKER_ENABLED": '[speaker] module ("none" = off, "resemblyzer" = on)',
    "OPENRECALL_SPEAKER_EMBED_MODEL": '[speaker] module ("resemblyzer" or "fake")',
    "OPENRECALL_DENOISE_ENABLED": '[denoise] module ("none" or "noisereduce")',
    "OPENRECALL_VLM_MODEL": '[vision] module = "openai_compatible" + '
                            '[vision.openai_compatible] model ("dummy" is now module "fake")',
    "OPENRECALL_COMMAND_PHRASES": '[command.phrases] table: "phrase" = "command_type"',
    "OPENRECALL_AGENT_BACKEND": "[agent] module",
    **{f"OPENRECALL_WHISPER_{f.upper()}": (
       f"[asr.whisper_mlx] / [asr.faster_whisper] / [asr.parakeet] {f}"
       if f in ("vad_mode", "vad_aggressiveness")
       else f"[asr.whisper_mlx] / [asr.faster_whisper] {f}"
    ) for f in _WHISPER_FILTERS},
}

#: Never used by the code; dropped with a note.
_DROPPED = {
    "OPENRECALL_SPEAKER_EMBED_BASE_URL": "remote speaker embedding by base_url was never "
                                         "implemented; use [asr] url (inference host)",
    "OPENRECALL_SPEAKER_EMBED_API_KEY": "see OPENRECALL_SPEAKER_EMBED_BASE_URL",
}


def _describe(dotted: str) -> str:
    *table, key = dotted.split(".")
    return f"[{'.'.join(table)}] {key}"


LEGACY_ENV: dict[str, str] = {
    **{name: _describe(path) for name, path in _RENAMES.items()},
    **_SPECIAL,
    **{name: f"(dropped) {why}" for name, why in _DROPPED.items()},
}


def check_legacy_env(env: Mapping[str, str]) -> None:
    found = sorted(name for name in env if name in LEGACY_ENV)
    if not found:
        return
    lines = "\n".join(f"  {name} -> {LEGACY_ENV[name]}" for name in found)
    raise ConfigError(
        "these environment variables are no longer read. Set the key in config.toml "
        "instead (or override it with OPENRECALL__<SECTION>__<KEY>):\n"
        f"{lines}\n"
        "To convert them automatically: python scripts/migrate_config.py --from-env")


def _stringify(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(_stringify(v) for v in value)
    return str(value)


def flatten_old_file(data: Mapping[str, Any]) -> dict[str, str]:
    """The pre-2026-10 rule: [section] key -> OPENRECALL_{SECTION}_{KEY}."""
    out: dict[str, str] = {}
    for section, table in data.items():
        if not isinstance(table, dict):
            out[section] = _stringify(table)
            continue
        for key, value in table.items():
            if not isinstance(value, dict):
                out[f"OPENRECALL_{section.upper()}_{key.upper()}"] = _stringify(value)
    return out


def check_legacy_file(data: Mapping[str, Any]) -> None:
    """Old-layout keys are those whose old flattened name is legacy AND whose
    new location differs from where they sit now."""
    moved = []
    for section, table in data.items():
        if not isinstance(table, dict):
            continue
        for key, value in table.items():
            if isinstance(value, dict):
                continue
            name = f"OPENRECALL_{section.upper()}_{key.upper()}"
            if name not in LEGACY_ENV:
                continue
            if _RENAMES.get(name) == f"{section}.{key}":
                continue  # same place in both layouts (e.g. [asr] mode)
            moved.append(f"  [{section}] {key} -> {LEGACY_ENV[name]}")
    if moved:
        raise ConfigError(
            "config.toml uses the old layout; these keys have moved:\n"
            + "\n".join(moved)
            + "\nTo convert the file: python scripts/migrate_config.py --from-file config.toml")


def _set(data: dict, dotted: str, value: Any) -> None:
    node = data
    *parents, last = dotted.split(".")
    for key in parents:
        node = node.setdefault(key, {})
    node[last] = value


_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")


def _truthy(raw: str) -> bool:
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(
        f"OPENRECALL_SPEAKER_ENABLED={raw!r} is not a boolean "
        f"(use one of: {', '.join(_TRUE + _FALSE)})")


def migrate_legacy(flat: Mapping[str, str]) -> tuple[dict, list[str]]:
    """Old names -> new nested config data, plus notes about anything dropped."""
    data: dict = {}
    notes: list[str] = []
    backend = flat.get("OPENRECALL_ASR_BACKEND", "").strip().lower()
    whisper_table = "faster_whisper" if backend == "faster_whisper" else "whisper_mlx"

    for name, raw in flat.items():
        if name in _RENAMES:
            value: Any = raw
            if name in _NORMALIZED:
                value = raw.strip().lower()
            elif name == "OPENRECALL_INFERENCE_URL":
                value = raw.strip()
            _set(data, _RENAMES[name], value)
        elif name == "OPENRECALL_ASR_BACKEND":
            if backend:
                _set(data, "asr.module", "whisper_mlx" if backend == "whisper" else backend)
        elif name in ("OPENRECALL_SPEAKER_ENABLED", "OPENRECALL_SPEAKER_EMBED_MODEL"):
            enabled = _truthy(flat.get("OPENRECALL_SPEAKER_ENABLED", "false"))
            model = flat.get("OPENRECALL_SPEAKER_EMBED_MODEL", "").strip() or "resemblyzer"
            _set(data, "speaker.module", model if enabled else "none")
        elif name == "OPENRECALL_DENOISE_ENABLED":
            on = raw.strip().lower() not in ("0", "", "false")
            _set(data, "denoise.module", "noisereduce" if on else "none")
        elif name == "OPENRECALL_VLM_MODEL":
            model = raw.strip()
            if model == "dummy":
                _set(data, "vision.module", "fake")
            elif model:
                _set(data, "vision.module", "openai_compatible")
                _set(data, "vision.openai_compatible.model", model)
        elif name == "OPENRECALL_COMMAND_PHRASES":
            phrases = {}
            for pair in raw.split(";"):
                if ":" in pair:
                    ctype, phrase = pair.split(":", 1)
                    phrases[phrase.strip().lower()] = ctype.strip()
            _set(data, "command.phrases", phrases)
        elif name == "OPENRECALL_AGENT_BACKEND":
            if raw.strip():
                _set(data, "agent.module", raw.strip().lower())
        elif name.startswith("OPENRECALL_WHISPER_"):
            field = name[len("OPENRECALL_WHISPER_"):].lower()
            if field == "hallucination_phrases":
                value = [p.strip() for p in raw.split(",") if p.strip()]
            elif field == "vad_mode":
                if not raw.strip():
                    continue
                value = raw.strip()
            else:
                value = raw
            # For parakeet backend, vad_mode and vad_aggressiveness go to asr.parakeet.*
            target_table = whisper_table
            if backend == "parakeet" and field in ("vad_mode", "vad_aggressiveness"):
                target_table = "parakeet"
            _set(data, f"asr.{target_table}.{field}", value)
        elif name in _DROPPED:
            notes.append(f"{name} dropped: {_DROPPED[name]}")
    return data, notes


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(str(value))  # a JSON string literal is a valid TOML basic string


_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def _key(key: str) -> str:
    return key if _BARE_KEY.match(key) else json.dumps(key)


def dump_toml(data: Mapping[str, Any]) -> str:
    """Minimal TOML writer for migrate_config.py (scalars, lists, nested tables)."""
    lines: list[str] = []

    def emit(table: Mapping[str, Any], prefix: str) -> None:
        scalars = {k: v for k, v in table.items() if not isinstance(v, dict)}
        tables = {k: v for k, v in table.items() if isinstance(v, dict)}
        if prefix and (scalars or not tables):
            lines.append(f"\n[{prefix}]")
        for key, value in scalars.items():
            lines.append(f"{_key(key)} = {_toml_value(value)}")
        for key, sub in tables.items():
            name = _key(key)
            emit(sub, f"{prefix}.{name}" if prefix else name)

    emit(data, "")
    return "\n".join(lines).lstrip("\n") + "\n"
