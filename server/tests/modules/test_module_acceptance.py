"""G1: a new module is one folder plus a config line. Nothing else is edited."""
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

from openrecall_server.modules.framework import (
    Selection, build_modules, discover, plan_modules,
)

SERVER = Path(__file__).resolve().parents[2]


def _selections_from_toml(text: str, slots: list[str]) -> list[Selection]:
    data = tomllib.loads(text)
    out = []
    for slot in slots:
        section = data.get(slot, {})
        name = section.get("module")
        if name:
            out.append(Selection(slot, name, section.get(name, {})))
    return out


def test_a_new_asr_module_is_one_folder_and_one_config_line(tmp_path, monkeypatch):
    folder = tmp_path / "newmods" / "asr" / "echo"
    folder.mkdir(parents=True)
    (tmp_path / "newmods" / "__init__.py").write_text("")
    (tmp_path / "newmods" / "asr" / "__init__.py").write_text("")
    (folder / "__init__.py").write_text(textwrap.dedent("""
        from pydantic import BaseModel, ConfigDict
        from openrecall_server.modules.framework import ModuleSpec

        class EchoSettings(BaseModel):
            model_config = ConfigDict(frozen=True, extra="forbid")
            text: str = "hello"

        class EchoAsr:
            def __init__(self, text):
                self.text = text
            def transcribe(self, pcm, sample_rate):
                return self.text

        MODULE = ModuleSpec(
            slot="asr", name="echo", settings=EchoSettings,
            build=lambda s, ctx: EchoAsr(s.text),
            capabilities=lambda s: {"word_timestamps": False},
        )
    """))
    monkeypatch.syspath_prepend(str(tmp_path))

    config = '[asr]\nmodule = "echo"\n[asr.echo]\ntext = "namaskaram"\n'
    registry = discover("newmods")
    planned = plan_modules(registry, _selections_from_toml(config, registry.slots()))
    built = build_modules(planned, tmp_path)
    assert built.get("asr").transcribe(b"", 16000) == "namaskaram"
    assert planned[0].capabilities == {"word_timestamps": False}


def test_every_real_module_imports_without_its_extra():
    """Heavy dependencies may only be imported inside build()."""
    code = textwrap.dedent("""
        import sys
        from openrecall_server.modules.framework import discover
        reg = discover()
        bad = []
        for slot in reg.slots():
            for name in reg.names(slot):
                spec = reg.get(slot, name)
                bad += [f"{slot}/{name} imported {r}" for r in spec.requires
                        if r in sys.modules]
        assert not bad, bad
    """)
    subprocess.run([sys.executable, "-c", code], check=True,
                   env={"PYTHONPATH": str(SERVER / "src"), "PATH": "/usr/bin:/bin"})
