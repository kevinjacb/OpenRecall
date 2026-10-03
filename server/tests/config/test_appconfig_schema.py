import pytest
from pydantic import ValidationError

from openrecall_server.config.schema import (
    AppConfig, FasterWhisperSettings, NoSettings, WhisperMlxSettings,
)


def test_defaults_match_todays_defaults():
    cfg = AppConfig()
    assert cfg.asr.module == "whisper_mlx"
    assert cfg.asr.mode == "auto"
    assert cfg.asr.url is None
    assert cfg.asr.faster_whisper.model == "large-v3-turbo"
    assert cfg.asr.faster_whisper.task == "transcribe"
    assert cfg.speaker.module == "none"
    assert cfg.denoise.module == "none"
    assert cfg.vision.module == "none"
    assert cfg.agent.module == "planner"
    assert cfg.llm.openai_compatible.base_url == "http://localhost:11434/v1"
    assert cfg.guardrails.confidence_autonomous == 0.85
    assert cfg.sentence.pause_ms == 1000
    assert cfg.proactive.plan_timeout_s == 8.0
    assert cfg.log.level == "INFO"


def test_settings_returns_the_selected_module_table():
    cfg = AppConfig.model_validate(
        {"asr": {"module": "faster_whisper",
                 "faster_whisper": {"model": "large-v3", "task": "translate"}}})
    s = cfg.asr.settings()
    assert isinstance(s, FasterWhisperSettings)
    assert (s.model, s.task) == ("large-v3", "translate")


def test_settings_defaults_when_table_absent():
    assert isinstance(AppConfig().asr.settings(), WhisperMlxSettings)
    assert isinstance(AppConfig().speaker.settings(), NoSettings)


def test_unknown_module_is_rejected():
    with pytest.raises(ValidationError) as e:
        AppConfig.model_validate({"asr": {"module": "seamless"}})
    assert e.value.errors()[0]["loc"] == ("asr", "module")


def test_unknown_key_in_module_table_is_rejected():
    with pytest.raises(ValidationError) as e:
        AppConfig.model_validate({"asr": {"faster_whisper": {"taks": "translate"}}})
    assert "taks" in str(e.value)


def test_unknown_section_is_rejected():
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"asrr": {}})


def test_bad_task_value_is_rejected():
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"asr": {"faster_whisper": {"task": "transalte"}}})


def test_blank_url_means_unset():
    assert AppConfig.model_validate({"asr": {"url": "  "}}).asr.url is None


def test_api_key_is_secret():
    cfg = AppConfig.model_validate(
        {"llm": {"openai_compatible": {"model": "m", "api_key": "sk-123"}}})
    assert "sk-123" not in repr(cfg)
    assert cfg.llm.openai_compatible.api_key.get_secret_value() == "sk-123"


def test_command_llm_is_optional_and_nested():
    assert AppConfig().command.llm is None
    cfg = AppConfig.model_validate(
        {"command": {"llm": {"openai_compatible": {"model": "small"}}}})
    assert cfg.command.llm.settings().model == "small"


def test_log_level_is_case_insensitive():
    assert AppConfig.model_validate({"log": {"level": "debug"}}).log.level == "DEBUG"


def test_config_is_frozen():
    cfg = AppConfig()
    with pytest.raises(ValidationError):
        cfg.asr.module = "parakeet"
