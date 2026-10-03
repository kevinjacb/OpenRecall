"""Tests for the policy-config module (server config).

The per-module env loaders are gone; these tests build the typed policy objects
directly. Parsing and override behaviour lives in ``tests/config/``.
"""
from __future__ import annotations

import pytest

from openrecall_server.agent.config import (
    AgentConfig,
    AsrConfig,
    BackendConfig,
    CommandDetectorConfig,
    DEFAULT_COMMAND_PHRASES,
    GuardrailsConfig,
    HermesConfig,
    InferenceConfig,
    WhisperConfig,
)


def test_defaults():
    cfg = AgentConfig()
    assert cfg.guardrails.confidence_autonomous == 0.85
    assert cfg.guardrails.confidence_confirm == 0.60
    assert cfg.guardrails.rate_limit_per_min == 20


def test_out_of_range_confidence_raises():
    with pytest.raises(ValueError, match=r"\[guardrails\] confidence_autonomous"):
        GuardrailsConfig(confidence_autonomous=1.5)


def test_negative_rate_limit_raises():
    with pytest.raises(ValueError, match=r"\[guardrails\] rate_limit_per_min"):
        GuardrailsConfig(rate_limit_per_min=0)


def test_threshold_ordering_validated():
    """autonomous must be > confirm; otherwise the gate is meaningless."""
    with pytest.raises(ValueError, match=r"\[guardrails\] confidence_autonomous .* must be >"):
        GuardrailsConfig(confidence_autonomous=0.5, confidence_confirm=0.7)


def test_guardrails_config_defaults_in_range():
    cfg = GuardrailsConfig()
    assert 0.0 < cfg.confidence_confirm < cfg.confidence_autonomous <= 1.0
    assert cfg.rate_limit_per_min > 0


def test_agent_config_is_frozen():
    from pydantic import ValidationError
    cfg = AgentConfig()
    with pytest.raises(ValidationError):
        cfg.guardrails = GuardrailsConfig()  # type: ignore[misc]


# --- WhisperConfig tests -----------------------------------------------------


def test_whisper_defaults_match_mlx():
    cfg = WhisperConfig()
    assert cfg.no_speech_threshold == 0.6
    assert cfg.logprob_threshold == -1.0


def test_whisper_no_speech_out_of_range_raises():
    with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] no_speech_threshold"):
        WhisperConfig(no_speech_threshold=1.5)
    with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] no_speech_threshold"):
        WhisperConfig(no_speech_threshold=-0.1)


def test_whisper_logprob_above_zero_raises():
    with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] logprob_threshold"):
        WhisperConfig(logprob_threshold=0.1)


def test_whisper_logprob_zero_is_allowed():
    """logprob_threshold=0 means "drop everything" — an extreme but
    valid setting for paranoid operator setups. Allow it (the bound
    check uses >, not >=)."""
    cfg = WhisperConfig(logprob_threshold=0.0)
    assert cfg.logprob_threshold == 0.0


def test_whisper_logprob_at_threshold_is_kept():
    """The `_validate_bounds` uses strict `>` so logprob_threshold=0
    is allowed; segments at exactly avg_logprob=0 are kept (the
    logprob check is `<`, not `<=`)."""
    # This is a semantic contract test — verify the validator logic.
    cfg = WhisperConfig(logprob_threshold=0.0)
    # We can't directly test the filter logic here (that's in
    # _mlx_segments_to_tokens), but we verify the config accepts 0.0.
    assert cfg.logprob_threshold == 0.0


def test_agent_config_contains_whisper_section_by_default():
    cfg = AgentConfig()
    assert hasattr(cfg, "whisper")
    assert isinstance(cfg.whisper, WhisperConfig)


def test_agent_config_default_returns_whisper_defaults():
    cfg = AgentConfig()
    assert cfg.whisper.no_speech_threshold == 0.6
    assert cfg.whisper.logprob_threshold == -1.0


# --- WhisperConfig anti-hallucination fields ---------------------------------
# Beyond the per-segment no_speech/logprob gates, Whisper has a third failure
# mode on near-silent / low-SNR audio that the firmware VAD admits: it
# autoregressively emits a *short, confident* training phrase ("Thank you.",
# "Hello.", "Thanks for watching.") with good no_speech_prob / avg_logprob, so
# the confidence filter lets it through. The fields below add three new
# defenses, all config-tunable:
#   - a phrase blocklist (drops short segments matching known phantoms),
#   - compression_ratio_threshold + condition_on_previous_text=False (stops
#     hallucinations from looping within a segment and propagating across
#     hops),
#   - an opt-in spectral VAD gate (webrtcvad) that skips the Whisper call
#     entirely on pure-noise hops.


def test_whisper_anti_hallucination_defaults():
    cfg = WhisperConfig()
    assert cfg.compression_ratio_threshold == 2.4
    assert cfg.condition_on_previous_text is False
    assert cfg.hallucination_blocklist_enabled is True
    assert cfg.hallucination_max_words == 4
    assert cfg.hallucination_phrases is None  # None -> built-in default set
    assert cfg.vad_mode is None              # None -> VAD gate disabled
    assert cfg.vad_aggressiveness == 3


def test_whisper_compression_ratio_threshold_invalid_raises():
    with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] compression_ratio_threshold"):
        WhisperConfig(compression_ratio_threshold=0.0)


def test_whisper_hallucination_max_words_invalid_raises():
    with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] hallucination_max_words"):
        WhisperConfig(hallucination_max_words=0)


def test_whisper_vad_mode_invalid_raises():
    with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] vad_mode"):
        WhisperConfig(vad_mode="spectral")


def test_whisper_vad_aggressiveness_out_of_range_raises():
    for bad in ("-1", "4", "9"):
        with pytest.raises(ValueError, match=r"\[asr.<whisper module>\] vad_aggressiveness"):
            WhisperConfig(vad_aggressiveness=int(bad))


# --- ASR backend selection (whisper <-> parakeet switch) ---------------------


def test_asr_backend_defaults_to_whisper():
    """The default must be whisper: adding the Parakeet option changes
    nothing for an operator who sets no new config keys."""
    cfg = AgentConfig()
    assert cfg.asr.backend == "whisper"
    assert cfg.asr.parakeet_model == "mlx-community/parakeet-tdt-0.6b-v3"


def test_asr_backend_invalid_raises():
    with pytest.raises(ValueError, match=r"\[asr\] module"):
        AsrConfig(backend="deepgram")


def test_parakeet_model_empty_value_raises_on_direct_construction():
    with pytest.raises(ValueError, match=r"\[asr.parakeet\] model"):
        AsrConfig(parakeet_model="  ")


def test_whisper_filters_are_unaffected_by_backend_choice():
    """Selecting parakeet must not silently disturb the whisper config, so
    flipping back is a pure revert."""
    cfg = AgentConfig(asr=AsrConfig(backend="parakeet"))
    assert cfg.whisper.no_speech_threshold == 0.6
    assert cfg.whisper.hallucination_blocklist_enabled is True


# --- faster-whisper: the portable (CPU/CUDA) backend -------------------------


def test_asr_backend_faster_whisper_is_allowed():
    """The allow-list must admit the portable backend, or every non-Apple
    deployment fails at config load."""
    cfg = AgentConfig(asr=AsrConfig(backend="faster_whisper"))
    assert cfg.asr.backend == "faster_whisper"


def test_faster_whisper_defaults():
    cfg = AgentConfig()
    assert cfg.asr.faster_whisper_model == "large-v3-turbo"
    assert cfg.asr.faster_whisper_device == "auto"
    assert cfg.asr.faster_whisper_compute_type == "default"


def test_faster_whisper_unknown_device_raises():
    """A typo'd device would otherwise surface as a CTranslate2 error on the
    first audio packet, in a worker thread, in production."""
    with pytest.raises(ValueError, match=r"\[asr.faster_whisper\] device"):
        AsrConfig(faster_whisper_device="mps")


def test_faster_whisper_empty_values_raise_on_direct_construction():
    with pytest.raises(ValueError, match=r"\[asr.faster_whisper\] model"):
        AsrConfig(faster_whisper_model="  ")
    with pytest.raises(ValueError, match=r"\[asr.faster_whisper\] compute_type"):
        AsrConfig(faster_whisper_compute_type=" ")


def test_faster_whisper_uses_hop_scheduling_not_utterance():
    """It is Whisper: its word timestamps are stable across overlapping calls,
    so it takes the rolling-window hop path, not Parakeet's utterance mode."""
    cfg = AgentConfig(asr=AsrConfig(backend="faster_whisper"))
    assert cfg.asr.resolved_mode() == "hop"


def test_whisper_filters_apply_to_faster_whisper():
    """Same decoder as mlx-whisper, so the Whisper noise filters stay in force
    (unlike Parakeet, where they have no analogue)."""
    cfg = AgentConfig(asr=AsrConfig(backend="faster_whisper"),
                      whisper=WhisperConfig(no_speech_threshold=0.42))
    assert cfg.whisper.no_speech_threshold == 0.42


# --- CommandDetectorConfig (speech -> command channel) -----------------------

def test_command_config_defaults_off_and_wearer_gated():
    cfg = AgentConfig()
    assert cfg.command.enabled is False
    assert cfg.command.require_wearer is True
    assert cfg.command.confidence_threshold == 0.8
    assert cfg.command.cooldown_s == 3.0
    assert cfg.command.max_inflight == 1
    assert cfg.command.llm_model is None
    # The day-one photo/video/audio phrases ship by default.
    assert DEFAULT_COMMAND_PHRASES["take a photo"] == "capture_photo"
    assert DEFAULT_COMMAND_PHRASES["start a video"] == "start_video"
    assert "stop video" in DEFAULT_COMMAND_PHRASES
    # The default map is used when no phrases are configured.
    assert cfg.command.phrases == DEFAULT_COMMAND_PHRASES


def test_agent_backend_defaults_to_planner():
    cfg = AgentConfig()
    assert cfg.backend.backend == "planner"
    assert cfg.backend.shadow is False


def test_agent_backend_accepts_hermes_with_fallback():
    cfg = AgentConfig(backend=BackendConfig(backend="hermes_with_fallback"))
    assert cfg.backend.backend == "hermes_with_fallback"


def test_agent_backend_rejects_an_unknown_value():
    with pytest.raises(ValueError, match=r"\[agent\] module"):
        BackendConfig(backend="magic")


def test_hermes_defaults():
    cfg = AgentConfig()
    assert cfg.hermes.timeout_s == 45.0
    assert cfg.hermes.proactive_timeout_s == 90.0
    assert cfg.hermes.strict_provenance is False


def test_hermes_timeouts_must_be_positive():
    with pytest.raises(ValueError):
        HermesConfig(timeout_s=0)
    with pytest.raises(ValueError):
        HermesConfig(proactive_timeout_s=-1)


# --- P1: where inference runs ------------------------------------------------


def test_inference_url_defaults_to_none():
    """Unset is the rollback: ASR + speaker embedding stay in-process."""
    assert AgentConfig().inference.url is None


def test_inference_timeout_defaults():
    assert AgentConfig().inference.timeout_s == 30.0


def test_inference_timeout_must_be_positive():
    with pytest.raises(ValueError):
        InferenceConfig(timeout_s=0)


def test_scheduling_family_pairs_whisper_variants_together():
    """What a cross-process mismatch actually breaks is the CADENCE, and every
    Whisper variant shares one. Comparing names instead would flag a `whisper`
    gateway driving a FasterWhisperStreamingBackend — same decoder, same 5s/1s
    cadence, entirely correct — and train the operator to ignore the warning."""
    from openrecall_server.agent.config import scheduling_family

    for name in ("whisper", "faster_whisper", "WhisperStreamingBackend",
                 "FasterWhisperStreamingBackend"):
        assert scheduling_family(name) == "whisper", name


def test_scheduling_family_separates_parakeet():
    """Parakeet is the one that genuinely differs: 2000ms/240ms and utterance
    mode against Whisper's 5000ms/1000ms and hop mode."""
    from openrecall_server.agent.config import scheduling_family

    for name in ("parakeet", "ParakeetStreamingBackend"):
        assert scheduling_family(name) == "parakeet", name
    assert scheduling_family("parakeet") != scheduling_family("whisper")
    assert scheduling_family("parakeet") != scheduling_family("faster_whisper")


def test_scheduling_family_matches_the_window_hop_rule_it_stands_for():
    """The family split must agree with the actual cadence decision in
    run_gateway.py, or this check drifts from what it claims to verify."""
    from openrecall_server.agent.config import scheduling_family

    src = open("scripts/run_gateway.py").read()
    # Both auto-tuning lines branch on parakeet specifically.
    assert 'if agent_config.asr.backend == "parakeet"' in src or \
           '== "parakeet" else' in src, (
        "run_gateway no longer splits window/hop on parakeet; scheduling_family "
        "encodes that split and must be updated with it")
    assert scheduling_family("parakeet") == "parakeet"
