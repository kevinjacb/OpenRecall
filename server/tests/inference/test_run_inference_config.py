import importlib.util
from pathlib import Path

from openrecall_server.config import AppConfig

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_inference.py"


def load_script():
    spec = importlib.util.spec_from_file_location("run_inference_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_backend_reads_faster_whisper_settings_from_config():
    mod = load_script()
    cfg = AppConfig.model_validate({"asr": {"module": "faster_whisper", "faster_whisper": {
        "model": "large-v3", "device": "cpu", "language": "ml", "task": "translate"}}})
    backend = mod.build_backend(cfg)
    assert type(backend).__name__ == "FasterWhisperStreamingBackend"
    assert backend._language == "ml"
    assert backend._task == "translate"


def test_build_embedder_uses_speaker_module():
    mod = load_script()
    cfg = AppConfig.model_validate({"speaker": {"module": "fake"}})
    assert type(mod.build_embedder(cfg)).__name__ == "FakeSpeakerEmbedder"
