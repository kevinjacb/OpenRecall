"""VisionConfig — keyframe tuning knobs (P4b); bounds are enforced by [vision]."""
from __future__ import annotations

import pytest

from openrecall_server.config.schema import AppConfig
from openrecall_server.vision.config import VisionConfig


def test_defaults():
    cfg = VisionConfig()
    assert cfg.keyframe_threshold == pytest.approx(0.12)
    assert cfg.keyframe_min_gap == 5
    assert cfg.keyframe_cap == 12
    assert cfg.keyframe_thumb_size == 32


def test_negative_cap_raises():
    with pytest.raises(ValueError):
        AppConfig.model_validate({"vision": {"keyframe_cap": -1}})


def test_non_numeric_threshold_raises():
    with pytest.raises(ValueError):
        AppConfig.model_validate({"vision": {"keyframe_threshold": "not-a-number"}})
