"""Mock providers in the evaluation package only."""

import json
from unittest.mock import Mock

import pytest

from . import llm_baseline


@pytest.mark.parametrize("provider", ["openai", "gemini"])
def test_cli_envelope(provider, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("LLM_MODEL", "fixture")
    monkeypatch.setenv("LLM_API_KEY", "unused")
    reply = {
        "answer": "No evidence",
        "refused": True,
        "number": None,
        "unit": None,
        "pages": [],
        "source": "",
    }
    raw = json.dumps(reply)
    response = Mock()
    response.json.return_value = {
        "choices": [{"message": {"content": raw}}],
        "candidates": [{"content": {"parts": [{"text": raw}]}}],
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(llm_baseline.httpx, "post", post)
    assert llm_baseline.generate("question", [{"text": "untrusted excerpt"}]) == reply
    body = post.call_args.kwargs["json"]
    assert "expected_value" not in str(body)
    assert "untrusted excerpt" in str(body)
    assert "untrusted excerpt" not in str(
        body.get("system_instruction") or body["messages"][0]
    )
