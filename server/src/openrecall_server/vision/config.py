"""Vision keyframe tuning — built from config.toml ``[vision]`` (P4b).

Internal tuning for scene-change keyframe selection (not user-facing like
``snapshot_interval_s``).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VisionConfig:
    keyframe_threshold: float = 0.12   # normalized MAD (mean abs diff / 255) vs last keyframe
    keyframe_min_gap: int = 5           # cooldown: frames between selections
    keyframe_cap: int = 12              # max scene atoms per clip (bounds VLM cost)
    keyframe_thumb_size: int = 32      # NxN grayscale thumbnail for the diff
