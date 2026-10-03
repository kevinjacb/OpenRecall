import argparse
import subprocess
import sys
from pathlib import Path

import pytest

from openrecall_server.config.cli import add_config_arguments, load_for_cli

SERVER = Path(__file__).resolve().parents[2]


def parse(argv):
    ap = argparse.ArgumentParser()
    add_config_arguments(ap)
    return ap.parse_args(argv)


def test_load_for_cli_returns_config(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[asr]\nmodule = "parakeet"\n')
    assert load_for_cli(parse(["--config", str(p)]), env={}).asr.module == "parakeet"


def test_load_for_cli_exits_2_on_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        load_for_cli(parse(["--config", str(tmp_path / "missing.toml")]), env={})
    assert e.value.code == 2
    assert "config file not found" in capsys.readouterr().err


def test_check_config_prints_and_exits_0(tmp_path, capsys):
    p = tmp_path / "c.toml"
    p.write_text("")
    with pytest.raises(SystemExit) as e:
        load_for_cli(parse(["--config", str(p), "--check-config"]), env={})
    assert e.value.code == 0
    assert "asr: module=whisper_mlx" in capsys.readouterr().out


def test_check_config_fails_on_conversion_errors(tmp_path, capsys):
    p = tmp_path / "c.toml"
    p.write_text("[guardrails]\nconfidence_autonomous = 0.1\n")
    with pytest.raises(SystemExit) as e:
        load_for_cli(parse(["--config", str(p), "--check-config"]), env={})
    assert e.value.code == 2


def test_migrate_config_from_env_round_trips(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "OPENRECALL_ASR_BACKEND": "faster_whisper",
           "OPENRECALL_FASTER_WHISPER_TASK": "translate", "OPENRECALL_LLM_MODEL": "qwen"}
    out = subprocess.run(
        [sys.executable, str(SERVER / "scripts/migrate_config.py"), "--from-env"],
        env={**env, "PYTHONPATH": str(SERVER / "src")}, capture_output=True, text=True,
        check=True).stdout
    p = tmp_path / "c.toml"
    p.write_text(out)
    cfg = load_for_cli(parse(["--config", str(p)]), env={})
    assert cfg.asr.faster_whisper.task == "translate"
    assert cfg.llm.openai_compatible.model == "qwen"


def test_require_llm_missing_model_exits_2(tmp_path, capsys):
    p = tmp_path / "c.toml"
    p.write_text("")
    with pytest.raises(SystemExit) as e:
        load_for_cli(parse(["--config", str(p)]), env={}, require=("llm",))
    assert e.value.code == 2
    assert "[llm.openai_compatible] model" in capsys.readouterr().err


def test_check_config_with_require_fails_on_missing_model(tmp_path, capsys):
    p = tmp_path / "c.toml"
    p.write_text("")
    with pytest.raises(SystemExit) as e:
        load_for_cli(parse(["--config", str(p), "--check-config"]), env={},
                     require=("llm", "embed"))
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "[llm.openai_compatible] model" in err and "[embed.openai_compatible] model" in err


def test_no_require_loads_without_models(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text("")
    assert load_for_cli(parse(["--config", str(p)]), env={}, require=()) is not None
