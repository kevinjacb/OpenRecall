"""The typed shape of config.toml — the single source of every runtime setting.

Layout (spec §5.2): a *slot* section names which module fills it
(``[asr] module = "faster_whisper"``) and holds one table per module
(``[asr.faster_whisper]``). Only the selected module's table is used, but every
table present is type-checked, so a typo surfaces before the switch.

Plan A declares the module tables as static fields. Plan B replaces them with
tables generated from the module registry; the TOML layout does not change.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class NoSettings(Section):
    """A module with no settings of its own."""


class SlotSection(Section):
    """A section whose ``module`` field picks one of its module tables."""

    module: str

    def settings(self) -> Section:
        """The selected module's settings (its defaults when the table is absent)."""
        return getattr(self, self.module)


def _blank_to_none(value):
    if isinstance(value, str) and not value.strip():
        return None
    return value


# --- asr ----------------------------------------------------------------------

class WhisperFilters(Section):
    """Whisper's hallucination / noise filters (shared by both Whisper modules)."""

    no_speech_threshold: float = 0.6
    logprob_threshold: float = -1.0
    compression_ratio_threshold: float = 2.4
    condition_on_previous_text: bool = False
    hallucination_blocklist_enabled: bool = True
    hallucination_max_words: int = 4
    #: Absent = the backend's built-in phrase set; [] = no phrases.
    hallucination_phrases: tuple[str, ...] | None = None
    vad_mode: Literal["webrtc"] | None = None
    vad_aggressiveness: int = 3


class WhisperMlxSettings(WhisperFilters):
    #: mlx-whisper repo id; absent = the backend's DEFAULT_MODEL.
    model: str | None = None


class FasterWhisperSettings(WhisperFilters):
    model: str = "large-v3-turbo"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    compute_type: str = "default"
    #: Source language code ("ml", "en", …); "" = detect.
    language: str = ""
    #: "translate" emits English whatever was spoken.
    task: Literal["transcribe", "translate"] = "transcribe"


class ParakeetSettings(Section):
    model: str = "mlx-community/parakeet-tdt-0.6b-v3"
    vad_mode: Literal["webrtc"] | None = None
    vad_aggressiveness: int = 3


class AsrSection(SlotSection):
    module: Literal["whisper_mlx", "faster_whisper", "parakeet"] = "whisper_mlx"
    mode: Literal["auto", "hop", "utterance"] = "auto"
    #: Set -> transcription (and speaker embedding) run on the inference host.
    url: str | None = None
    timeout_s: float = Field(default=30.0, gt=0)
    whisper_mlx: WhisperMlxSettings = Field(default_factory=WhisperMlxSettings)
    faster_whisper: FasterWhisperSettings = Field(default_factory=FasterWhisperSettings)
    parakeet: ParakeetSettings = Field(default_factory=ParakeetSettings)

    _url = field_validator("url", mode="before")(_blank_to_none)


# --- speaker / denoise ----------------------------------------------------------

class SpeakerSection(SlotSection):
    module: Literal["none", "resemblyzer", "fake"] = "none"
    none: NoSettings = Field(default_factory=NoSettings)
    resemblyzer: NoSettings = Field(default_factory=NoSettings)
    fake: NoSettings = Field(default_factory=NoSettings)
    # Identification policy (not module settings: they apply to any embedder).
    confirm_threshold: float = 0.78
    tentative_threshold: float = 0.70
    min_speech_ms: int = 500
    cluster_threshold: float = 0.65
    corroborate_n: int = 3
    corroborate_window_s: int = 30
    pending_ttl_s: int = 60
    ring_buffer_n: int = 100
    outlier_trim_pct: float = 0.1
    ema_alpha: float = 0.05
    coldstart_window_s: int = 120
    confirm_turns: int = 10
    name_nudge_turns: int = 8
    min_confidence: float = 0.5


class DenoiseSection(SlotSection):
    module: Literal["none", "noisereduce"] = "none"
    none: NoSettings = Field(default_factory=NoSettings)
    noisereduce: NoSettings = Field(default_factory=NoSettings)


# --- llm / embed / vision -------------------------------------------------------

class OpenAIEndpoint(Section):
    base_url: str = "http://localhost:11434/v1"
    #: Required by whatever uses it; the bridge raises ConfigError when empty.
    model: str = ""
    api_key: SecretStr | None = None

    _key = field_validator("api_key", mode="before")(_blank_to_none)


class OpenAIChatSettings(OpenAIEndpoint):
    temperature: float = 0.2


class LlmSection(SlotSection):
    module: Literal["openai_compatible"] = "openai_compatible"
    openai_compatible: OpenAIChatSettings = Field(default_factory=OpenAIChatSettings)


class EmbedSection(SlotSection):
    module: Literal["openai_compatible"] = "openai_compatible"
    openai_compatible: OpenAIEndpoint = Field(default_factory=OpenAIEndpoint)


class VisionSection(SlotSection):
    module: Literal["none", "openai_compatible", "fake"] = "none"
    none: NoSettings = Field(default_factory=NoSettings)
    openai_compatible: OpenAIEndpoint = Field(default_factory=OpenAIEndpoint)
    fake: NoSettings = Field(default_factory=NoSettings)
    keyframe_threshold: float = Field(default=0.12, ge=0.0)
    keyframe_min_gap: int = Field(default=5, ge=0)
    keyframe_cap: int = Field(default=12, ge=1)
    keyframe_thumb_size: int = Field(default=32, ge=4)


# --- agent ----------------------------------------------------------------------

class HermesSettings(Section):
    timeout_s: float = Field(default=45.0, gt=0)
    proactive_timeout_s: float = Field(default=90.0, gt=0)
    strict_provenance: bool = False


class AgentSection(SlotSection):
    module: Literal["planner", "hermes", "hermes_with_fallback"] = "planner"
    shadow: bool = False
    planner: NoSettings = Field(default_factory=NoSettings)
    hermes: HermesSettings = Field(default_factory=HermesSettings)
    hermes_with_fallback: HermesSettings = Field(default_factory=HermesSettings)


# --- non-slot sections ----------------------------------------------------------

class CommandSection(Section):
    enabled: bool = False
    require_wearer: bool = True
    confidence_threshold: float = Field(default=0.8, ge=0.0, le=1.0)
    cooldown_s: float = Field(default=3.0, ge=0.0)
    max_inflight: int = Field(default=1, ge=1)
    #: phrase -> command type. Absent = the built-in set; {} = no phrases.
    phrases: dict[str, str] | None = None
    #: Stage-2 confirmation LLM. Absent = reuse [llm].
    llm: LlmSection | None = None


class GuardrailsSection(Section):
    confidence_autonomous: float = 0.85
    confidence_confirm: float = 0.60
    rate_limit_per_min: int = 20


class SentenceSection(Section):
    coalesce: bool = True
    pause_ms: int = Field(default=1000, gt=0)


class ProactiveSection(Section):
    plan_timeout_s: float = Field(default=8.0, gt=0)


class LogSection(Section):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @field_validator("level", mode="before")
    @classmethod
    def _upper(cls, v):
        return v.strip().upper() if isinstance(v, str) else v


class AppConfig(Section):
    asr: AsrSection = Field(default_factory=AsrSection)
    speaker: SpeakerSection = Field(default_factory=SpeakerSection)
    denoise: DenoiseSection = Field(default_factory=DenoiseSection)
    llm: LlmSection = Field(default_factory=LlmSection)
    embed: EmbedSection = Field(default_factory=EmbedSection)
    vision: VisionSection = Field(default_factory=VisionSection)
    agent: AgentSection = Field(default_factory=AgentSection)
    command: CommandSection = Field(default_factory=CommandSection)
    guardrails: GuardrailsSection = Field(default_factory=GuardrailsSection)
    sentence: SentenceSection = Field(default_factory=SentenceSection)
    proactive: ProactiveSection = Field(default_factory=ProactiveSection)
    log: LogSection = Field(default_factory=LogSection)


#: Slot sections, in the order --check-config reports them.
SLOT_SECTIONS = ("asr", "speaker", "denoise", "llm", "embed", "vision", "agent")
