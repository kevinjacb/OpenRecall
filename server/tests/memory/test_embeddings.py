"""Tests for the model-agnostic embedder's wire shape, config, and response parsing.

Like the chat model, the embedder talks to any OpenAI-compatible ``/embeddings``
endpoint (local Ollama/mlx, or cloud), chosen by [embed.openai_compatible] config. The HTTP
send is a thin shell; the pure parts — request shape, config, and parsing the batched
response back into per-input vectors in order — are tested here.
"""

import pytest

from openrecall_server.config.bridge import build_text_embedder
from openrecall_server.config.errors import ConfigError
from openrecall_server.config.schema import AppConfig
from openrecall_server.memory.embeddings import OpenAICompatibleEmbedder


def test_payload_carries_model_and_batched_input():
    e = OpenAICompatibleEmbedder(base_url="http://x/v1", model="nomic-embed")
    payload = e._payload(["a", "b"])
    assert payload == {"model": "nomic-embed", "input": ["a", "b"]}


def test_endpoint_and_auth_header():
    e = OpenAICompatibleEmbedder(base_url="http://x/v1/", model="m", api_key="sk-9")
    assert e._endpoint() == "http://x/v1/embeddings"
    assert e._headers()["Authorization"] == "Bearer sk-9"


def test_parse_returns_vectors_in_input_order():
    # OpenAI returns objects with an "index"; we must restore input order.
    body = {
        "data": [
            {"index": 1, "embedding": [0.0, 1.0]},
            {"index": 0, "embedding": [1.0, 0.0]},
        ]
    }
    assert OpenAICompatibleEmbedder._parse(body, n=2) == [[1.0, 0.0], [0.0, 1.0]]


def test_config_requires_a_model():
    with pytest.raises(ConfigError, match="model is required"):
        build_text_embedder(AppConfig())


def test_config_builds_the_embedder():
    cfg = AppConfig.model_validate({"embed": {"openai_compatible": {
        "base_url": "http://localhost:11434/v1", "model": "nomic-embed-text", "api_key": "k"}}})
    e = build_text_embedder(cfg)
    assert e.model == "nomic-embed-text"
    assert e._endpoint() == "http://localhost:11434/v1/embeddings"
    assert e._headers()["Authorization"] == "Bearer k"


def test_config_defaults_to_the_ollama_base_url():
    cfg = AppConfig.model_validate({"embed": {"openai_compatible": {"model": "m"}}})
    assert build_text_embedder(cfg).base_url == "http://localhost:11434/v1"
