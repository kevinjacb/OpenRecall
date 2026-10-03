import pytest

from openrecall_server.config import AppConfig, ConfigError
from openrecall_server.config.legacy import (
    LEGACY_ENV, check_legacy_env, check_legacy_file, dump_toml, flatten_old_file,
    migrate_legacy,
)


def test_legacy_env_var_stops_startup_and_names_the_new_key():
    with pytest.raises(ConfigError) as e:
        check_legacy_env({"OPENRECALL_FASTER_WHISPER_TASK": "translate"})
    msg = str(e.value)
    assert "OPENRECALL_FASTER_WHISPER_TASK" in msg
    assert "[asr.faster_whisper] task" in msg
    assert "migrate_config.py" in msg


def test_all_legacy_vars_reported_together():
    with pytest.raises(ConfigError) as e:
        check_legacy_env({"OPENRECALL_LLM_MODEL": "x", "OPENRECALL_ASR_BACKEND": "parakeet"})
    assert "OPENRECALL_LLM_MODEL" in str(e.value) and "OPENRECALL_ASR_BACKEND" in str(e.value)


@pytest.mark.parametrize("name", [
    "OPENRECALL_DB", "OPENRECALL_UID", "OPENRECALL_GID", "OPENRECALL_DATA", "OPENRECALL_TAG",
    "OPENRECALL_WS_PORT", "OPENRECALL_HTTP_PORT", "OPENRECALL_KEY_FILE",
    "OPENRECALL_TOKEN_FILE", "OPENRECALL_CONFIG", "OPENRECALL_ASR_MODEL",
    "OPENRECALL__ASR__MODULE",
])
def test_deploy_shell_vars_and_new_overrides_are_not_legacy(name):
    check_legacy_env({name: "x"})


def test_old_flat_file_layout_is_rejected_with_the_new_location():
    with pytest.raises(ConfigError) as e:
        check_legacy_file({"faster_whisper": {"model": "large-v3"},
                           "llm": {"model": "qwen2.5:7b"}})
    msg = str(e.value)
    assert "[faster_whisper] model" in msg and "[asr.faster_whisper] model" in msg
    assert "[llm] model" in msg and "[llm.openai_compatible] model" in msg


def test_new_layout_file_passes_the_legacy_check():
    check_legacy_file({"asr": {"module": "faster_whisper", "mode": "utterance",
                               "url": "http://gpu:8767", "timeout_s": 30,
                               "faster_whisper": {"model": "large-v3"}},
                       "llm": {"openai_compatible": {"model": "m"}},
                       "speaker": {"module": "fake", "confirm_threshold": 0.8},
                       "vision": {"keyframe_cap": 3},
                       "command": {"enabled": True, "cooldown_s": 2,
                                   "phrases": {"take a photo": "capture_photo"}},
                       "agent": {"module": "planner", "shadow": False},
                       "proactive": {"plan_timeout_s": 8},
                       "log": {"level": "INFO"},
                       "sentence": {"pause_ms": 900, "coalesce": True}})


def test_flatten_old_file():
    assert flatten_old_file({"asr": {"backend": "parakeet"}, "denoise": {"enabled": True}}) == {
        "OPENRECALL_ASR_BACKEND": "parakeet", "OPENRECALL_DENOISE_ENABLED": "true"}


def test_migrate_produces_a_valid_equivalent_config():
    data, notes = migrate_legacy({
        "OPENRECALL_ASR_BACKEND": "faster_whisper",
        "OPENRECALL_FASTER_WHISPER_MODEL": "large-v3",
        "OPENRECALL_FASTER_WHISPER_DEVICE": "cuda",
        "OPENRECALL_FASTER_WHISPER_LANGUAGE": "",
        "OPENRECALL_FASTER_WHISPER_TASK": "translate",
        "OPENRECALL_WHISPER_NO_SPEECH_THRESHOLD": "0.5",
        "OPENRECALL_WHISPER_HALLUCINATION_PHRASES": "thank you, bye",
        "OPENRECALL_INFERENCE_URL": "http://gpu:8767",
        "OPENRECALL_SPEAKER_ENABLED": "true",
        "OPENRECALL_SPEAKER_CONFIRM_THRESHOLD": "0.8",
        "OPENRECALL_DENOISE_ENABLED": "1",
        "OPENRECALL_LLM_MODEL": "qwen2.5:7b",
        "OPENRECALL_LLM_API_KEY": "sk",
        "OPENRECALL_VLM_MODEL": "dummy",
        "OPENRECALL_COMMAND_PHRASES": "capture_photo:take a photo;stop_video:stop video",
        "OPENRECALL_COMMAND_LLM_MODEL": "small",
        "OPENRECALL_AGENT_BACKEND": "planner",
        "OPENRECALL_HERMES_TIMEOUT_S": "30",
        "OPENRECALL_CONFIDENCE_AUTONOMOUS": "0.9",
        "OPENRECALL_SENTENCE_COALESCE": "0",
        "OPENRECALL_LOG_LEVEL": "debug",
    })
    cfg = AppConfig.model_validate(data)
    assert cfg.asr.module == "faster_whisper"
    fw = cfg.asr.faster_whisper
    assert (fw.model, fw.device, fw.language, fw.task) == ("large-v3", "cuda", "", "translate")
    assert fw.no_speech_threshold == 0.5
    assert fw.hallucination_phrases == ("thank you", "bye")
    assert cfg.asr.url == "http://gpu:8767"
    assert cfg.speaker.module == "resemblyzer" and cfg.speaker.confirm_threshold == 0.8
    assert cfg.denoise.module == "noisereduce"
    assert cfg.llm.openai_compatible.model == "qwen2.5:7b"
    assert cfg.vision.module == "fake"
    assert cfg.command.phrases == {"take a photo": "capture_photo", "stop video": "stop_video"}
    assert cfg.command.llm.openai_compatible.model == "small"
    assert cfg.agent.hermes.timeout_s == 30.0
    assert cfg.guardrails.confidence_autonomous == 0.9
    assert cfg.sentence.coalesce is False
    assert cfg.log.level == "DEBUG"
    assert notes == []


def test_migrate_whisper_filters_follow_the_selected_backend():
    data, _ = migrate_legacy({"OPENRECALL_WHISPER_NO_SPEECH_THRESHOLD": "0.4"})
    assert AppConfig.model_validate(data).asr.whisper_mlx.no_speech_threshold == 0.4


def test_migrate_notes_dropped_settings():
    _, notes = migrate_legacy({"OPENRECALL_SPEAKER_EMBED_BASE_URL": "http://x"})
    assert any("OPENRECALL_SPEAKER_EMBED_BASE_URL" in n for n in notes)


def test_every_legacy_name_is_migrated_or_noted():
    for name in LEGACY_ENV:
        data, notes = migrate_legacy({name: _sample_value(name)})
        assert data or notes, name
        AppConfig.model_validate(data)


def _sample_value(name: str) -> str:
    if name.endswith(("_ENABLED", "_COALESCE", "_SHADOW", "_PROVENANCE", "_WEARER",
                      "_CONDITION_ON_PREVIOUS_TEXT")):
        return "true"
    if name.endswith(("_MS", "_N", "_TURNS", "_WORDS", "_INFLIGHT", "_PER_MIN", "_GAP",
                      "_CAP", "_SIZE", "_AGGRESSIVENESS", "_WINDOW_S", "_TTL_S")):
        return "5"
    if name.endswith(("THRESHOLD", "_ALPHA", "_PCT", "_CONFIDENCE", "_S", "_AUTONOMOUS",
                      "_CONFIRM", "_TEMPERATURE")):
        return "0.5" if "LOGPROB" not in name else "-1.0"
    if name == "OPENRECALL_ASR_BACKEND":
        return "parakeet"
    if name == "OPENRECALL_ASR_MODE":
        return "utterance"
    if name == "OPENRECALL_FASTER_WHISPER_DEVICE":
        return "cpu"
    if name == "OPENRECALL_FASTER_WHISPER_TASK":
        return "translate"
    if name == "OPENRECALL_AGENT_BACKEND":
        return "planner"
    if name == "OPENRECALL_WHISPER_VAD_MODE":
        return "webrtc"
    if name == "OPENRECALL_LOG_LEVEL":
        return "INFO"
    if name == "OPENRECALL_COMMAND_PHRASES":
        return "capture_photo:take a photo"
    return "value"


def test_dump_toml_round_trips():
    import tomllib
    data, _ = migrate_legacy({"OPENRECALL_ASR_BACKEND": "parakeet",
                              "OPENRECALL_COMMAND_PHRASES": "capture_photo:take a photo",
                              "OPENRECALL_WHISPER_HALLUCINATION_PHRASES": "a,b"})
    assert tomllib.loads(dump_toml(data)) == data


def test_parakeet_vad_settings_migrate_to_parakeet_module():
    # Regression: OPENRECALL_WHISPER_VAD_* for parakeet backend should route to asr.parakeet.*
    # (not asr.whisper_mlx.* or asr.faster_whisper.*)
    data, _ = migrate_legacy({
        "OPENRECALL_ASR_BACKEND": "parakeet",
        "OPENRECALL_WHISPER_VAD_MODE": "webrtc",
        "OPENRECALL_WHISPER_VAD_AGGRESSIVENESS": "2",
    })
    cfg = AppConfig.model_validate(data)
    assert cfg.asr.parakeet.vad_mode == "webrtc"
    assert cfg.asr.parakeet.vad_aggressiveness == 2


def test_dump_toml_quotes_awkward_keys_round_trip():
    import tomllib

    from openrecall_server.config.legacy import dump_toml

    phrases = {"don't": "x", "ok.google": "y", "cheese!": "z"}
    text = dump_toml({"command": {"phrases": phrases}})
    assert tomllib.loads(text) == {"command": {"phrases": phrases}}


def test_migrate_normalizes_case_of_enum_values():
    from openrecall_server.config import AppConfig
    from openrecall_server.config.legacy import migrate_legacy

    data, _ = migrate_legacy({"OPENRECALL_FASTER_WHISPER_DEVICE": "CUDA",
                              "OPENRECALL_FASTER_WHISPER_TASK": "Translate",
                              "OPENRECALL_ASR_MODE": "Utterance",
                              "OPENRECALL_INFERENCE_URL": " http://h:1 "})
    cfg = AppConfig.model_validate(data)
    assert cfg.asr.faster_whisper.device == "cuda"
    assert cfg.asr.faster_whisper.task == "translate"
    assert cfg.asr.mode == "utterance"
    assert cfg.asr.url == "http://h:1"


def test_migrate_rejects_non_boolean_speaker_enabled():
    from openrecall_server.config import ConfigError
    from openrecall_server.config.legacy import migrate_legacy

    with pytest.raises(ConfigError, match="OPENRECALL_SPEAKER_ENABLED"):
        migrate_legacy({"OPENRECALL_SPEAKER_ENABLED": "maybe"})
