"""POST /media/videos takes keyframe tuning from build_app, not the environment."""
import io
from datetime import datetime, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

from openrecall_server.contracts.clock import FakeClock
from openrecall_server.http.app import build_app
from openrecall_server.media.blob import InMemoryBlobStore
from openrecall_server.memory.store import InMemoryAtomStore
from openrecall_server.sessions.index import SessionIndex
from openrecall_server.sessions.timeline import SessionTimelineIndex
from openrecall_server.settings.model import SettingsDocument
from openrecall_server.settings.store import InMemorySettingsStore
from openrecall_server.vision.config import VisionConfig
from openrecall_server.vision.pipeline import VisionPipeline

_AUTH = {"Authorization": "Bearer t"}
FIXED = datetime(2026, 6, 30, 12, 0, 0, tzinfo=timezone.utc)


class _AnyVision:
    def caption(self, image: bytes, *, media_type: str = "image/jpeg") -> str:
        return "a scene"


def _clip(segments):
    pytest.importorskip("PIL")
    from PIL import Image
    out = b""
    for color, n in segments:
        for _ in range(n):
            buf = io.BytesIO()
            Image.new("L", (8, 8), color).save(buf, format="JPEG")
            out += buf.getvalue()
    return out


async def test_keyframe_cap_comes_from_build_app():
    atoms = InMemoryAtomStore()
    blobs = InMemoryBlobStore()
    pipe = VisionPipeline(blobs, _AnyVision(), atoms, clock=lambda: FIXED)
    store = InMemorySettingsStore(
        SettingsDocument.model_validate({"capture": {"vision_enabled": True}}))
    app = build_app(token="t", get_pubkey=lambda: b"\x00" * 32, settings_store=store,
                    vision=pipe, vision_config=VisionConfig(keyframe_cap=1),
                    blob_store=blobs, session_timeline=SessionTimelineIndex(),
                    session_index=SessionIndex(), clock=FakeClock())
    clip = _clip([(60, 6), (200, 6), (0, 6)])  # 3 scenes by default
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/media/videos", data=clip,
                                 params={"rel_ts_ms": "1000"}, headers=_AUTH)
        body = await resp.json()
    assert resp.status == 201
    assert len(body["atoms"]) == 1


async def test_keyframe_env_var_no_longer_has_any_effect(monkeypatch):
    monkeypatch.setenv("OPENRECALL_VISION_KEYFRAME_CAP", "1")
    atoms = InMemoryAtomStore()
    blobs = InMemoryBlobStore()
    pipe = VisionPipeline(blobs, _AnyVision(), atoms, clock=lambda: FIXED)
    store = InMemorySettingsStore(
        SettingsDocument.model_validate({"capture": {"vision_enabled": True}}))
    app = build_app(token="t", get_pubkey=lambda: b"\x00" * 32, settings_store=store,
                    vision=pipe, blob_store=blobs, session_timeline=SessionTimelineIndex(),
                    session_index=SessionIndex(), clock=FakeClock())
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/media/videos", data=_clip([(60, 6), (200, 6), (0, 6)]),
                                 params={"rel_ts_ms": "1000"}, headers=_AUTH)
        body = await resp.json()
    assert len(body["atoms"]) == 3
