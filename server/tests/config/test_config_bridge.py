import pytest

from openrecall_server.agent.config import DEFAULT_COMMAND_PHRASES
from openrecall_server.config import AppConfig, ConfigError
from openrecall_server.config.bridge import (
    build_chat_model, build_text_embedder, build_vision_model, to_agent_config,
    to_speaker_config, to_vision_config, validate_conversions,
)


def cfg(data: dict) -> AppConfig:
    return AppConfig.model_validate(data)


def test_default_agent_config_equals_todays_default():
    from openrecall_server.agent.config import AgentConfig
    assert to_agent_config(AppConfig()) == AgentConfig()


def test_asr_module_names_map_to_backend_names():
    assert to_agent_config(cfg({"asr": {"module": "whisper_mlx"}})).asr.backend == "whisper"
    assert to_agent_config(cfg({"asr": {"module": "parakeet"}})).asr.backend == "parakeet"
    assert to_agent_config(
        cfg({"asr": {"module": "faster_whisper"}})).asr.backend == "faster_whisper"


def test_faster_whisper_settings_and_filters_carry_over():
    a = to_agent_config(cfg({"asr": {
        "module": "faster_whisper", "mode": "utterance", "url": "http://gpu:8767",
        "faster_whisper": {"model": "large-v3", "device": "cuda", "language": "ML",
                           "task": "translate", "no_speech_threshold": 0.5}}}))
    assert (a.asr.faster_whisper_model, a.asr.faster_whisper_device) == ("large-v3", "cuda")
    assert (a.asr.faster_whisper_language, a.asr.faster_whisper_task) == ("ml", "translate")
    assert a.asr.mode == "utterance"
    assert a.whisper.no_speech_threshold == 0.5
    assert a.inference.url == "http://gpu:8767"


def test_filters_come_from_the_selected_whisper_module_only():
    a = to_agent_config(cfg({"asr": {"module": "whisper_mlx",
                                     "faster_whisper": {"no_speech_threshold": 0.1}}}))
    assert a.whisper.no_speech_threshold == 0.6


def test_parakeet_uses_default_filters():
    a = to_agent_config(cfg({"asr": {"module": "parakeet", "parakeet": {"model": "m"}}}))
    assert a.asr.parakeet_model == "m"
    assert a.whisper == to_agent_config(AppConfig()).whisper


def test_command_phrases_default_and_override():
    assert to_agent_config(AppConfig()).command.phrases == DEFAULT_COMMAND_PHRASES
    a = to_agent_config(cfg({"command": {"phrases": {"Take A Photo": "capture_photo"}}}))
    assert a.command.phrases == {"take a photo": "capture_photo"}
    assert to_agent_config(cfg({"command": {"phrases": {}}})).command.phrases == {}


def test_command_llm_absent_reuses_shared_llm():
    c = to_agent_config(AppConfig()).command
    assert (c.llm_model, c.llm_base_url, c.llm_api_key) == (None, None, None)


def test_command_llm_present():
    c = to_agent_config(cfg({"command": {"llm": {"openai_compatible": {
        "model": "small", "base_url": "http://x/v1", "api_key": "k"}}}})).command
    assert (c.llm_model, c.llm_base_url, c.llm_api_key) == ("small", "http://x/v1", "k")


def test_agent_backend_and_hermes():
    a = to_agent_config(cfg({"agent": {"module": "hermes", "shadow": True,
                                       "hermes": {"timeout_s": 10}}}))
    assert (a.backend.backend, a.backend.shadow, a.hermes.timeout_s) == ("hermes", True, 10.0)


def test_guardrail_bounds_still_enforced():
    # Matches the section prefix, not the validator text: the validator's
    # wording changes in Task 8 (env names -> config keys).
    with pytest.raises(ConfigError, match=r"\[guardrails\]"):
        validate_conversions(cfg({"guardrails": {"confidence_autonomous": 0.5,
                                                 "confidence_confirm": 0.6}}))


def test_speaker_config():
    assert to_speaker_config(AppConfig()).enabled is False
    s = to_speaker_config(cfg({"speaker": {"module": "resemblyzer", "confirm_threshold": 0.8}}))
    assert (s.enabled, s.embed_model, s.confirm_threshold) == (True, "resemblyzer", 0.8)
    assert to_speaker_config(cfg({"speaker": {"module": "fake"}})).embed_model == "fake"


def test_speaker_bounds_still_enforced():
    with pytest.raises(ConfigError, match="speaker"):
        validate_conversions(cfg({"speaker": {"cluster_threshold": 0.9}}))


def test_vision_config_and_model():
    v = to_vision_config(cfg({"vision": {"keyframe_cap": 3}}))
    assert v.keyframe_cap == 3
    assert build_vision_model(AppConfig()) is None
    from openrecall_server.vision.model import DummyVisionModel
    assert isinstance(build_vision_model(cfg({"vision": {"module": "fake"}})), DummyVisionModel)
    m = build_vision_model(cfg({"vision": {"module": "openai_compatible",
                                           "openai_compatible": {"model": "llava"}}}))
    assert m.model == "llava"


def test_vision_openai_requires_model():
    with pytest.raises(ConfigError, match=r"\[vision.openai_compatible\] model"):
        build_vision_model(cfg({"vision": {"module": "openai_compatible"}}))


def test_chat_model_and_embedder():
    c = cfg({"llm": {"openai_compatible": {"model": "qwen", "api_key": "k",
                                           "temperature": 0.1}},
             "embed": {"openai_compatible": {"model": "nomic", "base_url": "http://e/v1/"}}})
    chat = build_chat_model(c.llm)
    assert (chat.model, chat.api_key, chat.temperature) == ("qwen", "k", 0.1)
    emb = build_text_embedder(c)
    assert (emb.model, emb.base_url) == ("nomic", "http://e/v1")


def test_chat_model_requires_model():
    with pytest.raises(ConfigError, match=r"\[llm.openai_compatible\] model is required"):
        build_chat_model(AppConfig().llm)
    with pytest.raises(ConfigError, match=r"\[embed.openai_compatible\] model is required"):
        build_text_embedder(AppConfig())


def test_command_llm_partial_override_inherits_from_shared_llm():
    # Regression: [command.llm] setting only model should NOT inherit shared LLM's base_url.
    # Old behaviour: llm_base_url is None unless explicitly set.
    c = to_agent_config(cfg({
        "llm": {"openai_compatible": {"model": "shared", "base_url": "http://remote/v1"}},
        "command": {"llm": {"openai_compatible": {"model": "small"}}}
    })).command
    assert c.llm_model == "small"
    assert c.llm_base_url is None  # NOT inherited from shared LLM


def test_parakeet_preserves_vad_settings():
    # Regression: parakeet module should preserve VAD settings (vad_mode, vad_aggressiveness).
    # Old behaviour: OPENRECALL_WHISPER_VAD_* was honoured for parakeet.
    a = to_agent_config(cfg({
        "asr": {"module": "parakeet", "parakeet": {"model": "m", "vad_mode": "webrtc", "vad_aggressiveness": 2}}
    }))
    assert a.whisper.vad_mode == "webrtc"
    assert a.whisper.vad_aggressiveness == 2
    assert a.asr.parakeet_model == "m"
