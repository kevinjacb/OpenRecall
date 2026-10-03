"""Speaker-recognition policy, built from config.toml ``[speaker]``."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, model_validator


class SpeakerConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    embed_model: str = ""
    embed_base_url: str | None = None
    embed_api_key: str | None = None

    confirm_threshold: float = 0.78
    tentative_threshold: float = 0.70
    min_speech_ms: int = 500
    cluster_threshold: float = 0.65
    corroborate_n: int = 3
    corroborate_window_s: int = 30
    pending_ttl_s: int = 60
    ring_buffer_n: int = 100
    outlier_trim_pct: float = 0.1
    ema_alpha: float = 0.05
    coldstart_window_s: int = 120
    confirm_turns: int = 10
    name_nudge_turns: int = 8
    min_confidence: float = 0.5

    @model_validator(mode="after")
    def _validate_bounds(self) -> "SpeakerConfig":
        for name in (
            "confirm_threshold", "tentative_threshold", "cluster_threshold",
            "outlier_trim_pct", "ema_alpha", "min_confidence",
        ):
            v = getattr(self, name)
            if not (0.0 <= v <= 1.0):
                raise ValueError(f"{name}={v} must be in [0.0, 1.0]")
        if self.confirm_threshold <= self.tentative_threshold:
            raise ValueError(
                f"confirm_threshold ({self.confirm_threshold}) must be > "
                f"tentative_threshold ({self.tentative_threshold})"
            )
        if self.cluster_threshold >= self.tentative_threshold:
            raise ValueError(
                f"cluster_threshold ({self.cluster_threshold}) must be < "
                f"tentative_threshold ({self.tentative_threshold}); otherwise a "
                f"distinct voice in [cluster, tentative) is tentatively absorbed "
                f"into an existing speaker instead of clustering"
            )
        for name in (
            "min_speech_ms", "corroborate_n", "corroborate_window_s",
            "pending_ttl_s", "ring_buffer_n", "coldstart_window_s",
            "confirm_turns", "name_nudge_turns",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name}={getattr(self, name)} must be > 0")
        return self
