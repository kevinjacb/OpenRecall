"""Tests for SpeakerConfig — validated at construction."""
from __future__ import annotations

import pytest

from openrecall_server.ingest.speaker_config import SpeakerConfig


def test_defaults_when_disabled_and_unset():
    cfg = SpeakerConfig()
    assert cfg.enabled is False
    assert cfg.confirm_threshold == 0.78
    assert cfg.tentative_threshold == 0.70
    assert cfg.cluster_threshold == 0.65
    assert cfg.corroborate_n == 3
    assert cfg.ring_buffer_n == 100
    assert cfg.ema_alpha == 0.05
    assert cfg.name_nudge_turns == 8


def test_cluster_must_be_below_tentative():
    # RC5: the inversion that caused "all voices tagged You" was
    # cluster_threshold (0.65) >= tentative_threshold (0.55). A distinct voice
    # at cosine 0.6 was >= tentative -> tentatively absorbed into the wearer.
    # The defaults now keep cluster (0.65) < tentative (0.70) < confirm (0.78);
    # reject any config that inverts this.
    with pytest.raises(ValueError, match="cluster_threshold"):
        SpeakerConfig(enabled=True, tentative_threshold=0.60, cluster_threshold=0.65)


def test_confirm_must_exceed_tentative():
    with pytest.raises(ValueError, match="confirm_threshold"):
        SpeakerConfig(enabled=True, confirm_threshold=0.5, tentative_threshold=0.6)


def test_thresholds_must_be_in_unit_interval():
    with pytest.raises(ValueError):
        SpeakerConfig(confirm_threshold=1.5)
