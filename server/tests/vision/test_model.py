"""Tests for the model-agnostic vision captioner's wire shape and config.

Captioning uses the OpenAI-compatible multimodal chat format (a user message with a
text part and an image_url data-URL part), so any vision model works — local
(Qwen2.5-VL via mlx_vlm/Ollama) or cloud — chosen by [vision.openai_compatible] config. The HTTP
send is the only untested shell.
"""

import base64

import pytest

from openrecall_server.config.bridge import build_vision_model
from openrecall_server.config.errors import ConfigError
from openrecall_server.config.schema import AppConfig
from openrecall_server.vision.model import OpenAICompatibleVisionModel


def test_payload_has_text_and_image_url_parts():
    m = OpenAICompatibleVisionModel(base_url="http://x/v1", model="qwen2.5-vl")
    img = b"\xff\xd8\xff\xe0jpeg"

    payload = m._payload(img, media_type="image/jpeg", prompt="What is this?")

    assert payload["model"] == "qwen2.5-vl"
    (message,) = payload["messages"]
    assert message["role"] == "user"
    text_part, image_part = message["content"]
    assert text_part == {"type": "text", "text": "What is this?"}
    assert image_part["type"] == "image_url"
    expected_url = "data:image/jpeg;base64," + base64.b64encode(img).decode("ascii")
    assert image_part["image_url"]["url"] == expected_url


def test_endpoint_and_auth_header():
    m = OpenAICompatibleVisionModel(base_url="http://x/v1/", model="m", api_key="sk-7")
    assert m._endpoint() == "http://x/v1/chat/completions"
    assert m._headers()["Authorization"] == "Bearer sk-7"


def test_config_requires_a_model():
    with pytest.raises(ConfigError, match="model is required"):
        build_vision_model(AppConfig.model_validate({"vision": {"module": "openai_compatible"}}))


def test_config_builds_the_captioner():
    cfg = AppConfig.model_validate({"vision": {"module": "openai_compatible",
        "openai_compatible": {"base_url": "http://localhost:8080/v1",
                              "model": "qwen2.5-vl", "api_key": "k"}}})
    m = build_vision_model(cfg)
    assert m.model == "qwen2.5-vl"
    assert m._endpoint() == "http://localhost:8080/v1/chat/completions"
    assert m._headers()["Authorization"] == "Bearer k"


def test_config_defaults_to_the_ollama_base_url():
    cfg = AppConfig.model_validate({"vision": {"module": "openai_compatible",
        "openai_compatible": {"model": "m"}}})
    assert build_vision_model(cfg).base_url == "http://localhost:11434/v1"
