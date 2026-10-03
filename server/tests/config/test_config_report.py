from openrecall_server.config import build_config
from openrecall_server.config.report import render


def test_render_shows_values_sources_and_slots():
    loaded = build_config({"asr": {"module": "faster_whisper"}},
                          {"OPENRECALL__ASR__FASTER_WHISPER__TASK": "translate"})
    out = render(loaded)
    assert "asr: module=faster_whisper" in out
    assert 'asr.module = "faster_whisper"  [file]' in out
    assert ('asr.faster_whisper.task = "translate"  '
            '[env:OPENRECALL__ASR__FASTER_WHISPER__TASK]') in out
    assert "sentence.pause_ms = 1000  [default]" in out


def test_render_redacts_secrets():
    loaded = build_config({"llm": {"openai_compatible": {"model": "m", "api_key": "sk-live"}}}, {})
    out = render(loaded)
    assert "sk-live" not in out
    assert "**********" in out
