"""AppConfig -> the typed objects consumers already take.

Keeps every consumer unchanged while config moves to one file. Plans B and C
replace these conversions slot by slot with module builds.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from pydantic import ValidationError

from .errors import ConfigError
from .schema import AppConfig, LlmSection, OpenAIEndpoint, WhisperFilters

_ASR_BACKEND = {"whisper_mlx": "whisper", "faster_whisper": "faster_whisper",
                "parakeet": "parakeet"}


@contextmanager
def _section(name: str) -> Iterator[None]:
    try:
        yield
    except (ValidationError, ValueError) as e:
        raise ConfigError(f"[{name}]: {e}") from None


def _secret(value) -> str | None:
    return value.get_secret_value() if value is not None else None


def to_agent_config(cfg: AppConfig):
    from openrecall_server.agent.config import (
        DEFAULT_COMMAND_PHRASES, AgentConfig, AsrConfig, BackendConfig,
        CommandDetectorConfig, GuardrailsConfig, HermesConfig, InferenceConfig,
        WhisperConfig,
    )

    asr = cfg.asr
    selected = asr.settings()
    with _section("asr"):
        if isinstance(selected, WhisperFilters):
            whisper = WhisperConfig(**selected.model_dump(include=set(WhisperFilters.model_fields)))
        elif asr.module == "parakeet":
            # Parakeet: preserve only vad_mode and vad_aggressiveness from parakeet settings
            whisper = WhisperConfig(vad_mode=asr.parakeet.vad_mode, vad_aggressiveness=asr.parakeet.vad_aggressiveness)
        else:
            whisper = WhisperConfig()
        fw = asr.faster_whisper
        asr_cfg = AsrConfig(
            backend=_ASR_BACKEND[asr.module],
            parakeet_model=asr.parakeet.model,
            faster_whisper_model=fw.model,
            faster_whisper_device=fw.device,
            faster_whisper_compute_type=fw.compute_type,
            faster_whisper_language=fw.language.strip().lower(),
            faster_whisper_task=fw.task,
            mode=asr.mode,
        )
        inference = InferenceConfig(url=asr.url, timeout_s=asr.timeout_s)
    with _section("guardrails"):
        guardrails = GuardrailsConfig(**cfg.guardrails.model_dump())
    cmd = cfg.command
    llm = cmd.llm.settings() if cmd.llm is not None else None
    with _section("command"):
        # llm_base_url is only set if explicitly configured; otherwise None (fallback to shared LLM)
        llm_base_url = (llm.base_url if "base_url" in cmd.llm.openai_compatible.model_fields_set else None) if llm else None
        command = CommandDetectorConfig(
            enabled=cmd.enabled,
            require_wearer=cmd.require_wearer,
            confidence_threshold=cmd.confidence_threshold,
            cooldown_s=cmd.cooldown_s,
            max_inflight=cmd.max_inflight,
            llm_model=(llm.model or None) if llm else None,
            llm_base_url=llm_base_url,
            llm_api_key=_secret(llm.api_key) if llm else None,
            phrases=({p.lower(): t for p, t in cmd.phrases.items()}
                     if cmd.phrases is not None else dict(DEFAULT_COMMAND_PHRASES)),
        )
    agent = cfg.agent
    hermes = agent.settings() if agent.module != "planner" else agent.hermes
    with _section("agent"):
        backend = BackendConfig(backend=agent.module, shadow=agent.shadow)
        hermes_cfg = HermesConfig(**hermes.model_dump())
    return AgentConfig(guardrails=guardrails, whisper=whisper, asr=asr_cfg, command=command,
                       backend=backend, hermes=hermes_cfg, inference=inference)


def to_speaker_config(cfg: AppConfig):
    from openrecall_server.ingest.speaker_config import SpeakerConfig

    sp = cfg.speaker
    policy = sp.model_dump(exclude={"module", "none", "resemblyzer", "fake"})
    with _section("speaker"):
        return SpeakerConfig(enabled=sp.module != "none",
                             embed_model="" if sp.module == "none" else sp.module, **policy)


def to_vision_config(cfg: AppConfig):
    from openrecall_server.vision.config import VisionConfig

    v = cfg.vision
    return VisionConfig(keyframe_threshold=v.keyframe_threshold,
                        keyframe_min_gap=v.keyframe_min_gap, keyframe_cap=v.keyframe_cap,
                        keyframe_thumb_size=v.keyframe_thumb_size)


def _require_model(s: OpenAIEndpoint, where: str, example: str) -> None:
    if not s.model.strip():
        raise ConfigError(
            f"[{where}.openai_compatible] model is required (e.g. model = \"{example}\")")


def build_chat_model(section: LlmSection, where: str = "llm"):
    from openrecall_server.memory.llm import OpenAICompatibleChatModel

    s = section.settings()
    _require_model(s, where, "qwen2.5:7b")
    return OpenAICompatibleChatModel(base_url=s.base_url, model=s.model,
                                     api_key=_secret(s.api_key), temperature=s.temperature)


def build_text_embedder(cfg: AppConfig):
    from openrecall_server.memory.embeddings import OpenAICompatibleEmbedder

    s = cfg.embed.settings()
    _require_model(s, "embed", "nomic-embed-text")
    return OpenAICompatibleEmbedder(base_url=s.base_url, model=s.model,
                                    api_key=_secret(s.api_key))


def build_vision_model(cfg: AppConfig):
    if cfg.vision.module == "none":
        return None
    from openrecall_server.vision.model import DummyVisionModel, OpenAICompatibleVisionModel

    if cfg.vision.module == "fake":
        return DummyVisionModel()
    s = cfg.vision.openai_compatible
    _require_model(s, "vision", "llava")
    return OpenAICompatibleVisionModel(base_url=s.base_url, model=s.model,
                                       api_key=_secret(s.api_key))


def validate_conversions(cfg: AppConfig) -> None:
    """Run every model-free conversion, reporting all failures together."""
    problems = []
    for convert in (to_agent_config, to_speaker_config, to_vision_config):
        try:
            convert(cfg)
        except ConfigError as e:
            problems.append(str(e))
    if problems:
        raise ConfigError("\n".join(problems))
