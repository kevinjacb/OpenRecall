from pathlib import Path

import pytest

from openrecall_server.config import ConfigError
from openrecall_server.config.loader import (
    build_config, load_config, parse_override_value, resolve_config_path,
)


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(text)
    return p


def test_file_values_are_loaded(tmp_path):
    p = write(tmp_path, '[asr]\nmodule = "faster_whisper"\n'
                        '[asr.faster_whisper]\ntask = "translate"\n')
    loaded = load_config(str(p), {})
    assert loaded.config.asr.module == "faster_whisper"
    assert loaded.config.asr.faster_whisper.task == "translate"
    assert loaded.sources["asr.faster_whisper.task"] == "file"
    assert loaded.path == p


def test_env_override_beats_file(tmp_path):
    p = write(tmp_path, '[asr.faster_whisper]\ntask = "transcribe"\n')
    loaded = load_config(str(p), {"OPENRECALL__ASR__FASTER_WHISPER__TASK": "translate"})
    assert loaded.config.asr.faster_whisper.task == "translate"
    assert loaded.sources["asr.faster_whisper.task"] == (
        "env:OPENRECALL__ASR__FASTER_WHISPER__TASK")


def test_env_override_path_is_case_insensitive():
    loaded = build_config({}, {"OPENRECALL__Asr__Module": "parakeet"})
    assert loaded.config.asr.module == "parakeet"


def test_override_values_are_typed_by_the_field():
    loaded = build_config({}, {
        "OPENRECALL__SENTENCE__PAUSE_MS": "1500",
        "OPENRECALL__SENTENCE__COALESCE": "false",
        "OPENRECALL__GUARDRAILS__CONFIDENCE_CONFIRM": "0.5",
    })
    assert loaded.config.sentence.pause_ms == 1500
    assert loaded.config.sentence.coalesce is False
    assert loaded.config.guardrails.confidence_confirm == 0.5


def test_numeric_looking_secret_and_model_stay_strings():
    loaded = build_config({}, {
        "OPENRECALL__LLM__OPENAI_COMPATIBLE__API_KEY": "12345",
        "OPENRECALL__LLM__OPENAI_COMPATIBLE__MODEL": "7",
    })
    s = loaded.config.llm.openai_compatible
    assert s.api_key.get_secret_value() == "12345"
    assert s.model == "7"


def test_list_and_table_overrides_use_toml_syntax():
    loaded = build_config({}, {
        "OPENRECALL__ASR__WHISPER_MLX__HALLUCINATION_PHRASES": '["thank you", "bye"]',
        "OPENRECALL__COMMAND__PHRASES": '{ "take a photo" = "capture_photo" }',
    })
    assert loaded.config.asr.whisper_mlx.hallucination_phrases == ("thank you", "bye")
    assert loaded.config.command.phrases == {"take a photo": "capture_photo"}


def test_blank_url_override_means_in_process():
    loaded = build_config({"asr": {"url": "http://gpu:8767"}}, {"OPENRECALL__ASR__URL": ""})
    assert loaded.config.asr.url is None


def test_parse_override_value():
    assert parse_override_value("translate") == "translate"
    assert parse_override_value("12345") == "12345"
    assert parse_override_value("[1, 2]") == [1, 2]
    assert parse_override_value("{ a = 1 }") == {"a": 1}


def test_unknown_override_key_names_the_variable():
    with pytest.raises(ConfigError) as e:
        build_config({}, {"OPENRECALL__ASR__FASTER_WHISPER__TAKS": "translate"})
    msg = str(e.value)
    assert "asr.faster_whisper.taks" in msg
    assert "OPENRECALL__ASR__FASTER_WHISPER__TAKS" in msg


def test_every_problem_is_reported_at_once():
    with pytest.raises(ConfigError) as e:
        build_config({"asr": {"module": "nope"}, "sentence": {"pause_ms": -1}}, {})
    msg = str(e.value)
    assert "asr.module" in msg and "sentence.pause_ms" in msg


def test_override_into_a_scalar_is_an_error():
    with pytest.raises(ConfigError, match="not a table"):
        build_config({"log": {"level": "INFO"}}, {"OPENRECALL__LOG__LEVEL__X": "1"})


def test_empty_path_segment_is_an_error():
    with pytest.raises(ConfigError, match="empty"):
        build_config({}, {"OPENRECALL__ASR____MODULE": "x"})


def test_resolve_prefers_cli_then_env_then_cwd(tmp_path, monkeypatch):
    a = write(tmp_path, "")
    b = tmp_path / "other.toml"
    b.write_text("")
    assert resolve_config_path(str(a), {"OPENRECALL_CONFIG": str(b)}) == a
    assert resolve_config_path(None, {"OPENRECALL_CONFIG": str(b)}) == b
    monkeypatch.chdir(tmp_path)
    assert resolve_config_path(None, {}) == Path("config.toml")


def test_missing_file_is_an_error_naming_the_source(tmp_path):
    with pytest.raises(ConfigError) as e:
        resolve_config_path(None, {"OPENRECALL_CONFIG": str(tmp_path / "nope.toml")})
    assert "OPENRECALL_CONFIG" in str(e.value)
    assert "config.example.toml" in str(e.value)


def test_malformed_toml_is_an_error(tmp_path):
    p = write(tmp_path, "[asr\nmodule = 1")
    with pytest.raises(ConfigError, match=str(p)):
        load_config(str(p), {})


def test_unrelated_env_vars_are_ignored():
    loaded = build_config({}, {"PATH": "/bin", "OPENRECALL_DB": "/data/events.db"})
    assert loaded.config.asr.module == "whisper_mlx"


def test_unknown_key_value_is_not_echoed():
    with pytest.raises(ConfigError) as e:
        build_config({"llm": {"openai_compatible": {"apikey": "sk-SECRET"}}}, {})
    assert "sk-SECRET" not in str(e.value)
    assert "apikey" in str(e.value)


def test_invalid_value_under_secret_key_is_not_echoed():
    with pytest.raises(ConfigError) as e:
        build_config({"llm": {"openai_compatible": {"api_key": 12345}}}, {})
    assert "12345" not in str(e.value)
