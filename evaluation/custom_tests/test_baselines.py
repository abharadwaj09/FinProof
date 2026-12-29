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


@pytest.mark.parametrize("number", ["-0.01", "0", "0.01"])
def test_grade_preserves_sign_and_requires_nonblank_quote(number):
    from .score import grade

    question = {
        "id": "small",
        "category": "numeric",
        "expected_value": "0.01",
        "expected_unit": "percent",
        "tolerance": "0.05",
        "source_page": 1,
    }
    reply = {
        "number": number,
        "unit": "%",
        "refused": False,
        "pages": [1],
        "evidence": [{"page": 1, "text": "Margin 0.01%"}],
        "source": " ",
    }
    result = grade(question, reply)
    assert result["numeric_correct"] == (number == "0.01")
    assert not result["citation_correct"]
    assert grade(question, {**reply, "source": "Margin 0.01%"})["citation_correct"]
