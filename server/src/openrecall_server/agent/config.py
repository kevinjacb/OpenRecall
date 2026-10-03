"""Server policy config — typed policy objects, built from config.toml by
``openrecall_server.config.bridge``, validated at startup.

The :class:`AgentConfig` and :class:`GuardrailsConfig` are the single
seam for "what numbers does the agent use?" — every consumer (the
:class:`Planner`, :class:`Guardrails`, the audit logger) reads them
from this module rather than hardcoded literals.

The bridge builds these once at startup; the
returned object is frozen, so once the gateway is running, no caller
can mutate the policy mid-process. A regression in this module is a
test failure: the E2E test pins the default values from the spec.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


# --- canonical default values (per the spec) --------------------------------
DEFAULT_CONFIDENCE_AUTONOMOUS = 0.85
DEFAULT_CONFIDENCE_CONFIRM = 0.60
DEFAULT_RATE_LIMIT_PER_MIN = 20

# The only supported spectral-VAD backend today. ``vad_mode`` is None (off)
# by default because webrtcvad is an optional, install-separately dependency
# and at high aggressiveness it can drop quiet real speech — both reasons to
# leave it opt-in rather than always-on.
_VAD_MODES = ("webrtc",)

# --- ASR backend selection --------------------------------------------------
# Which streaming transcription backend the gateway builds. ``whisper`` (the
# default) is the existing mlx-whisper path — unchanged behavior. ``parakeet``
# switches to NVIDIA Parakeet-TDT via parakeet-mlx, whose transducer decoder
# emits a "blank" symbol on silence and so structurally avoids the
# autoregressive hallucinations ("Thank you.", "Hello.") that Whisper
# produces on near-silent / low-SNR audio. The switch is one config key so an
# operator can flip back trivially (set ``[asr] module`` back to whisper_mlx).
#
# ``faster_whisper`` is the portable one: Whisper via faster-whisper /
# CTranslate2, which runs the same code on CPU and on CUDA (selected by
# ``faster_whisper_device``). Both MLX backends above are Apple-Silicon-only,
# so this is the backend for every non-Apple deployment profile.
_ASR_BACKENDS = ("whisper", "parakeet", "faster_whisper")
# CTranslate2's device names. "auto" = CUDA when a GPU is visible, else CPU.
_FASTER_WHISPER_DEVICES = ("auto", "cpu", "cuda")
#: Whisper's two decode tasks. "translate" always targets ENGLISH — it is not a
#: general translator — which is exactly what a system whose memory extraction,
#: retrieval and agent all reason in English wants from non-English speech.
_FASTER_WHISPER_TASKS = ("transcribe", "translate")

# Transcription scheduling mode. "utterance": buffer speech and transcribe
# each utterance once when the wearer pauses — no overlapping re-transcription
# (real-device evidence 2026-08-29: Parakeet's token timestamps shift between
# overlapping rolling-window calls, defeating the streaming dedup and
# interleaving duplicate fragments; the same audio batch-transcribes cleanly).
# "hop": the original rolling-window streaming path. "auto": utterance for
# parakeet, hop for whisper (whisper's word timestamps are stable enough for
# the streaming dedup, and its filters are tuned for that path).
_ASR_MODES = ("auto", "utterance", "hop")

# --- reasoning backend (Phase 2) ---------------------------------------------
# Which reasoning layer serves POST /agent and the proactive path. "planner"
# (the default) is the pre-Hermes behaviour, so it is the rollback switch: one
# value restores the original path with no code change. "hermes" and
# "hermes_with_fallback" select the out-of-process agent; Phase 2 ships no
# real transport for either, so the gateway refuses to start rather than
# silently downgrading to the old planner (see scripts/run_gateway.py).
_AGENT_BACKENDS = ("planner", "hermes", "hermes_with_fallback")

# --- inference location (P1) --------------------------------------------------
# Where ASR and speaker embedding actually run. Unset -> in-process, which is
# the pre-P1 behaviour and therefore the rollback.

# --- command detector --------------------------------------------------------

# Day-one voice vocabulary: phrase -> device command type. Stage 1 matches
# these phrases (lowercased substring) against a rolling recent-text buffer.
# Bare common words ("stop", "start") are deliberately NOT keys — they appear
# constantly in speech and would defeat the filter.
DEFAULT_COMMAND_PHRASES: dict[str, str] = {
    "take a photo": "capture_photo",
    "take a picture": "capture_photo",
    "snap a photo": "capture_photo",
    "snap a pic": "capture_photo",
    "capture a photo": "capture_photo",
    "record a video": "record_video",
    "start a video": "start_video",
    "start video": "start_video",
    "stop video": "stop_video",
    "stop the video": "stop_video",
    "start audio": "start_audio",
    "start recording audio": "start_audio",
    "stop audio": "stop_audio",
    "flush snapshots": "flush_snapshots",
}


class GuardrailsConfig(BaseModel):
    """The three policy numbers the agent's :class:`Guardrails` consume."""

    # NOTE: bounds are checked in ``_validate_bounds`` so the error
    # message names the config key the operator set, not pydantic's
    # generic "Input should be less than or equal to 1.0".
    model_config = ConfigDict(frozen=True)
    confidence_autonomous: float = DEFAULT_CONFIDENCE_AUTONOMOUS
    confidence_confirm: float = DEFAULT_CONFIDENCE_CONFIRM
    rate_limit_per_min: int = DEFAULT_RATE_LIMIT_PER_MIN

    @model_validator(mode="after")
    def _validate_bounds(self) -> "GuardrailsConfig":
        if not (0.0 <= self.confidence_autonomous <= 1.0):
            raise ValueError(
                f"[guardrails] confidence_autonomous={self.confidence_autonomous} "
                f"must be in [0.0, 1.0]"
            )
        if not (0.0 <= self.confidence_confirm <= 1.0):
            raise ValueError(
                f"[guardrails] confidence_confirm={self.confidence_confirm} "
                f"must be in [0.0, 1.0]"
            )
        if self.confidence_autonomous <= self.confidence_confirm:
            raise ValueError(
                f"[guardrails] confidence_autonomous ({self.confidence_autonomous}) must be > "
                f"[guardrails] confidence_confirm ({self.confidence_confirm}); otherwise the gate is meaningless."
            )
        if self.rate_limit_per_min <= 0:
            raise ValueError(
                f"[guardrails] rate_limit_per_min={self.rate_limit_per_min} must be > 0"
            )
        return self


class WhisperConfig(BaseModel):
    """Server-side noise filtering for the streaming transcriber.

    These thresholds drop hallucinated transcripts on quiet inputs
    (low-SNR rooms, low-quality mics). They're the second line of
    defense after the firmware's VAD — and the binding one for
    the XIAO onboard-mic era until the INMP144s arrive.

    A segment is dropped if either
    ``no_speech_prob > no_speech_threshold`` (mlx thinks the audio
    is silence) or ``avg_logprob < logprob_threshold`` (mlx is
    uncertain about what it heard). Both defaults match mlx-whisper's
    built-in defaults.

    Whisper has a *third* failure mode the confidence gates above do
    not catch: on near-silent / low-SNR audio it autoregressively emits
    a short, confident training phrase — "Thank you.", "Hello.",
    "Thanks for watching." — with good ``no_speech_prob`` /
    ``avg_logprob``, so it passes the filter and gets stored. The
    fields below add three defenses, all config-tunable:

    - ``hallucination_blocklist`` (+ ``hallucination_max_words`` /
      ``hallucination_phrases``): drop a *short* segment whose text
      matches a known phantom phrase. Gated on word count so a real
      sentence that happens to contain "thank you" is kept.
    - ``compression_ratio_threshold`` (+ ``condition_on_previous_text``):
      pass through to mlx-whisper's own gzip-ratio fallback, and stop
      a hop's hallucinated output from being fed back as the next
      hop's prompt (the mlx default of ``True`` propagates phantoms
      across the rolling window).
    - ``vad_mode`` (+ ``vad_aggressiveness``): an opt-in spectral VAD
      (webrtcvad) that skips the Whisper call entirely on pure-noise
      hops. Off by default — webrtcvad is an optional dependency and
      can drop quiet real speech at high aggressiveness.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    no_speech_threshold: float = 0.6
    logprob_threshold: float = -1.0
    compression_ratio_threshold: float = 2.4
    condition_on_previous_text: bool = False
    hallucination_blocklist_enabled: bool = True
    hallucination_max_words: int = 4
    # ``None`` means "use the backend's built-in default phrase set";
    # an explicit tuple (possibly empty) overrides it.
    hallucination_phrases: tuple[str, ...] | None = None
    vad_mode: str | None = None
    vad_aggressiveness: int = 3

    @model_validator(mode="after")
    def _validate_bounds(self) -> "WhisperConfig":
        if not (0.0 <= self.no_speech_threshold <= 1.0):
            raise ValueError(
                f"[asr.<whisper module>] no_speech_threshold={self.no_speech_threshold} "
                f"must be in [0.0, 1.0]"
            )
        if self.logprob_threshold > 0.0:
            # avg_logprob is bounded above by 0; the threshold is a
            # "minimum acceptable" so it must be <= 0.
            raise ValueError(
                f"[asr.<whisper module>] logprob_threshold={self.logprob_threshold} "
                f"must be <= 0.0"
            )
        if self.compression_ratio_threshold <= 0.0:
            raise ValueError(
                f"[asr.<whisper module>] compression_ratio_threshold="
                f"{self.compression_ratio_threshold} must be > 0.0"
            )
        if self.hallucination_max_words < 1:
            raise ValueError(
                f"[asr.<whisper module>] hallucination_max_words="
                f"{self.hallucination_max_words} must be >= 1"
            )
        if self.vad_mode is not None and self.vad_mode not in _VAD_MODES:
            raise ValueError(
                f"[asr.<whisper module>] vad_mode={self.vad_mode!r} must be one of "
                f"{list(_VAD_MODES)} or unset"
            )
        if not (0 <= self.vad_aggressiveness <= 3):
            raise ValueError(
                f"[asr.<whisper module>] vad_aggressiveness={self.vad_aggressiveness} "
                f"must be in [0, 3]"
            )
        return self


class AsrConfig(BaseModel):
    """Which streaming ASR backend the gateway builds, plus backend-specific
    model overrides.

    ``backend`` selects the transcription engine:

    - ``"whisper"`` (the default): the existing mlx-whisper path
      (:class:`WhisperStreamingBackend`). Selecting this leaves the system
      exactly as it was before the Parakeet option existed — every
      Whisper-specific noise filter in :class:`WhisperConfig` applies.
    - ``"parakeet"``: NVIDIA Parakeet-TDT via parakeet-mlx
      (:class:`ParakeetStreamingBackend`). The TDT transducer emits a "blank"
      symbol during silence, so it structurally avoids the autoregressive
      near-silence hallucinations that Whisper's blocklist/dedup only patch
      over; the Whisper-specific no_speech/logprob/compression/blocklist
      filters do not apply (they operate on mlx-whisper segment metadata
      that Parakeet does not produce). The backend-agnostic cross-hop dedup
      and the optional webrtcvad gate in :class:`StreamingTranscriber` still
      protect it.

    - ``"faster_whisper"``: Whisper via faster-whisper / CTranslate2
      (:class:`FasterWhisperStreamingBackend`). The same decoder as
      ``"whisper"`` — so every Whisper-specific filter in
      :class:`WhisperConfig` applies unchanged — but it runs on plain CPU and
      on CUDA instead of requiring Apple Silicon, which is what makes a
      non-Apple deployment possible. ``faster_whisper_device`` picks
      cpu/cuda/auto and ``faster_whisper_compute_type`` the CTranslate2
      quantization ("int8" on CPU, "float16" on CUDA).

    ``parakeet_model`` is the HuggingFace repo id for the Parakeet backend
    (ignored when ``backend="whisper"``). ``faster_whisper_model`` is the
    Whisper size alias / CT2 model id for the faster-whisper backend (ignored
    by the other two).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: str = "whisper"
    parakeet_model: str = "mlx-community/parakeet-tdt-0.6b-v3"
    faster_whisper_model: str = "large-v3-turbo"
    faster_whisper_device: str = "auto"
    faster_whisper_compute_type: str = "default"
    #: Source language code ("ml", "en", …). Empty = detect it.
    #:
    #: Detection is per *decode call*, so in hop mode it re-runs on every
    #: rolling window and can flip mid-sentence. Utterance mode decides once
    #: per utterance, which is far steadier for code-switched speech — set
    #: `[asr] mode = "utterance"` if the wearer mixes languages.
    faster_whisper_language: str = ""
    #: "transcribe" (default) keeps the spoken language; "translate" emits
    #: English whatever was spoken.
    faster_whisper_task: str = "transcribe"
    # Transcription scheduling: "auto" resolves per backend (utterance for
    # parakeet, hop for whisper) — see _ASR_MODES and resolved_mode().
    mode: str = "auto"

    @model_validator(mode="after")
    def _validate_backend(self) -> "AsrConfig":
        if self.backend not in _ASR_BACKENDS:
            raise ValueError(
                f"[asr] module={self.backend!r} must be one of "
                f"{list(_ASR_BACKENDS)}"
            )
        if self.mode not in _ASR_MODES:
            raise ValueError(
                f"[asr] mode={self.mode!r} must be one of {list(_ASR_MODES)}"
            )
        if not self.parakeet_model.strip():
            raise ValueError(
                f"[asr.parakeet] model={self.parakeet_model!r} must be a "
                f"non-empty HuggingFace repo id"
            )
        if not self.faster_whisper_model.strip():
            raise ValueError(
                f"[asr.faster_whisper] model={self.faster_whisper_model!r} must "
                f"be a non-empty Whisper size alias or CTranslate2 model id"
            )
        if self.faster_whisper_device not in _FASTER_WHISPER_DEVICES:
            raise ValueError(
                f"[asr.faster_whisper] device={self.faster_whisper_device!r} "
                f"must be one of {list(_FASTER_WHISPER_DEVICES)}"
            )
        if not self.faster_whisper_compute_type.strip():
            raise ValueError(
                f"[asr.faster_whisper] compute_type="
                f"{self.faster_whisper_compute_type!r} must be a non-empty "
                f"CTranslate2 compute type (e.g. 'int8', 'float16', 'default')"
            )
        if self.faster_whisper_task not in _FASTER_WHISPER_TASKS:
            raise ValueError(
                f"[asr.faster_whisper] task={self.faster_whisper_task!r} must "
                f"be one of {list(_FASTER_WHISPER_TASKS)}"
            )
        return self

    def resolved_mode(self) -> str:
        """The effective scheduling mode: "utterance" or "hop"."""
        if self.mode != "auto":
            return self.mode
        return "utterance" if self.backend == "parakeet" else "hop"


def scheduling_family(name: str) -> str:
    """Which transcription cadence a backend name implies.

    The gateway picks window/hop and hop-vs-utterance mode from this, and those
    are the settings a cross-process mismatch actually breaks. Parakeet is a
    transducer tuned for a 240 ms hop; every Whisper variant (mlx-whisper,
    faster-whisper) wants a 5 s window and a 1 s hop regardless of which runtime
    executes it.

    Accepts either a config name (``"faster_whisper"``) or the class name the
    inference service reports from ``/info``
    (``"FasterWhisperStreamingBackend"``), so the two processes can be compared
    directly. Comparing names instead of families would flag ``whisper``
    driving a ``FasterWhisperStreamingBackend`` — same decoder, same cadence,
    entirely correct — and train the operator to ignore the warning.
    """
    return "parakeet" if "parakeet" in name.lower() else "whisper"


class CommandDetectorConfig(BaseModel):
    """Configuration for the speech -> command channel: detecting device
    commands ("take a photo", "start a video") from the rolling transcript
    and forwarding them to the firmware.

    The detector is OFF by default (``enabled=False``); an operator opts in
    via ``[command] enabled = true``. ``require_wearer``
    gates command execution on the wearer being an enrolled speaker so a
    bystander cannot trigger capture — on by default, relax only if you
    accept that risk.

    ``phrases`` is the phrase -> command-type map the Stage-1 substring
    matcher scans the recent-text buffer against. When
    ``[command.phrases]`` is unset the :data:`DEFAULT_COMMAND_PHRASES`
    ship; an empty string is a deliberate "no phrases" override (-> {}).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    enabled: bool = False
    require_wearer: bool = True
    confidence_threshold: float = Field(default=0.8, ge=0.0, le=1.0)
    cooldown_s: float = Field(default=3.0, ge=0.0)
    max_inflight: int = Field(default=1, ge=1)
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    phrases: dict[str, str] = Field(
        default_factory=lambda: dict(DEFAULT_COMMAND_PHRASES)
    )


class BackendConfig(BaseModel):
    """Which reasoning layer serves POST /agent and the proactive path.

    Defaults to "planner" — the pre-Hermes behaviour — so this is the rollback
    switch: one value restores the old path with no code change.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: str = "planner"
    shadow: bool = False

    @model_validator(mode="after")
    def _validate(self) -> "BackendConfig":
        if self.backend not in _AGENT_BACKENDS:
            raise ValueError(
                f"[agent] module={self.backend!r} must be one of "
                f"{list(_AGENT_BACKENDS)}")
        return self


class HermesConfig(BaseModel):
    """Timeouts and provenance policy for the out-of-process agent."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    timeout_s: float = Field(default=45.0, gt=0)
    proactive_timeout_s: float = Field(default=90.0, gt=0)
    strict_provenance: bool = False


class InferenceConfig(BaseModel):
    """Where ASR and speaker embedding run.

    ``None`` (the default) keeps them in-process, exactly as before — so
    leaving ``[asr] url`` unset is both the default and the rollback. A URL points them
    at the inference service (``scripts/run_inference.py``), which is what the
    gateway needs when it runs somewhere it cannot reach the accelerator: any
    container on macOS, since Docker there has no Metal access.

    ``timeout_s`` is the per-request budget for those HTTP calls. A request
    that overruns it surfaces as ``InferenceUnavailable``, which the inference
    worker treats like a backend that produced nothing: the frame's transcript
    is lost, capture and the recording are not.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    url: str | None = None
    timeout_s: float = Field(default=30.0, gt=0)


class AgentConfig(BaseModel):
    """The full server config — guardrails + whisper noise filtering + ASR
    backend selection + command-detector policy. Future policy (extraction
    interval, etc.) lives here."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)
    whisper: WhisperConfig = Field(default_factory=WhisperConfig)
    asr: AsrConfig = Field(default_factory=AsrConfig)
    command: CommandDetectorConfig = Field(default_factory=CommandDetectorConfig)
    backend: BackendConfig = Field(default_factory=BackendConfig)
    hermes: HermesConfig = Field(default_factory=HermesConfig)
    inference: InferenceConfig = Field(default_factory=InferenceConfig)
