"""Targeted tests for Gemini live-AI adapter, rate-limit handling, cross-doc trace, and legal excerpt integrity."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app
from app.question_parser.llm import (
    LLMParser,
    discover_gemini_models,
    expand_query_terms_with_llm,
    parse_cross_document_with_llm,
)
from app.question_parser.rules import Catalog
from tests.test_phase17 import _make_complex_table_and_restatement_pdf

ROOT = Path(__file__).resolve().parents[2]
APPLE_PDF = ROOT / "datasets" / "reports" / "apple-10k.pdf"


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.request = httpx.Request(
            "POST", "https://generativelanguage.googleapis.com"
        )

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=self.request,
                response=httpx.Response(self.status_code, request=self.request),
            )

    def json(self) -> dict:
        return self._payload


def test_gemini_model_discovery_and_rate_limit_fallback(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("LLM_API_KEY", "test-fake-key-never-logged")

    def fake_get(url, headers=None, timeout=None):
        assert headers["x-goog-api-key"] == "test-fake-key-never-logged"
        return _FakeResponse(
            200,
            {
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/embedding-001",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            },
        )

    monkeypatch.setattr(httpx, "get", fake_get)
    models = discover_gemini_models()
    assert models == ["gemini-2.5-flash"]

    # Simulate HTTP 429 rate limit -> fail closed cleanly without raising or exposing key
    def fake_post_429(url, headers=None, json=None, timeout=None):
        assert "thinkingConfig" in json["generationConfig"]
        return _FakeResponse(429, {"error": {"code": 429, "message": "quota exceeded"}})

    monkeypatch.setattr(httpx, "post", fake_post_429)
    parser = LLMParser()
    cat = Catalog(("revenue", "net_income"), ("FY2026", "FY2025"))
    out = parser.parse("What was revenue in FY2026?", cat)
    assert out.metrics == ["revenue"]
    assert parser.trace["parser"] == "rules"
    assert parser.trace["fallback"] == "rate_limited"
    assert parser.trace["error"] == "HTTP 429"
    assert "test-fake-key" not in str(parser.trace)


def test_gemini_unfamiliar_multihop_end_to_end_and_rejection(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'llm_e2e.db'}")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("SEED_ON_START", "false")
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    monkeypatch.setenv("ENABLE_RERANKER", "false")
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(APPLE_PDF.stat().st_size + 1024))
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("LLM_API_KEY", "test-fake-key-e2e")

    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    command.upgrade(cfg, "head")

    def fake_post(url, headers=None, json=None, timeout=None):
        body = json["contents"][0]["parts"][0]["text"]
        if "authorized_documents" in body:
            return _FakeResponse(
                200,
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json_dumps(
                                            {
                                                "document_ids": ["doc-evil"],
                                                "family": "cross_doc_abs_diff",
                                                "operation": "difference",
                                                "metrics": ["revenue"],
                                                "periods": ["FY2026"],
                                            }
                                        )
                                    }
                                ]
                            }
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 50,
                        "candidatesTokenCount": 20,
                    },
                },
            )
        if "terms" in body or "synonyms" in body:
            return _FakeResponse(
                200,
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": '{"terms": ["litigation", "rule 10b-5"]}'}
                                ]
                            }
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 18,
                        "candidatesTokenCount": 9,
                    },
                },
            )
        # Propose combined R&D + SG&A share of revenue in FY2026 for an unfamiliar paraphrase
        plan = {
            "intent": "calculation",
            "metrics": [
                "research_and_development",
                "selling_general_administrative",
                "revenue",
            ],
            "periods": ["FY2026"],
            "operation": "multi_hop",
            "family": "opex_share_of_revenue",
            "entity": None,
            "needs_clarification": False,
            "reason": None,
            "expression": {
                "op": "margin",
                "args": [
                    {
                        "op": "add",
                        "args": [
                            {"metric": "research_and_development", "period": "FY2026"},
                            {
                                "metric": "selling_general_administrative",
                                "period": "FY2026",
                            },
                        ],
                    },
                    {"metric": "revenue", "period": "FY2026"},
                ],
            },
        }
        return _FakeResponse(
            200,
            {
                "candidates": [{"content": {"parts": [{"text": json_dumps(plan)}]}}],
                "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 64},
            },
        )

    def json_dumps(obj):
        return json.dumps(obj)

    monkeypatch.setattr(httpx, "post", fake_post)

    # Query expansion works cleanly without touching answers
    terms = expand_query_terms_with_llm("antitrust headwinds")
    assert terms == ["litigation", "rule 10b-5"]

    # Cross-doc unauthorized document_id returned by LLM MUST be rejected fail-closed
    cd_trace = parse_cross_document_with_llm(
        "Compare revenue",
        [
            {
                "document_id": "doc-a",
                "company": "Apple",
                "metrics": ["revenue"],
                "periods": ["FY2026"],
            }
        ],
        "cross_doc_abs_diff",
    )
    assert cd_trace["parser"] == "rules"
    assert cd_trace["fallback"] == "invalid_or_unavailable_provider_response"

    with TestClient(create_app()) as client:
        h = {"X-Session-Id": "llm-e2e"}
        doc_id = client.post(
            "/documents",
            headers=h,
            files={
                "file": ("apple-10k.pdf", APPLE_PDF.read_bytes(), "application/pdf")
            },
            data={"company": "Apple Inc."},
        ).json()["document_id"]

        # Unfamiliar phrasing using LLM -> verified through independent question_check
        r = client.post(
            "/ask",
            headers=h,
            json={
                "document_id": doc_id,
                "question": "Sum R&D and SG&A and compute margin over revenue in FY2026.",
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "verified", body

        # Confirm LLM parser cannot spoof a bogus question whose metrics don't match text
        r_bad = client.post(
            "/ask",
            headers=h,
            json={
                "document_id": doc_id,
                "question": "What is the employee cafeteria budget in FY2026?",
            },
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["status"] == "insufficient_evidence"


def test_legal_qa_never_emits_truncated_or_unrelated_restatement_fragments(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'leg_clean.db'}")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("SEED_ON_START", "false")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("ENABLE_DENSE_RETRIEVAL", "false")
    monkeypatch.setenv("ENABLE_RERANKER", "false")

    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    command.upgrade(cfg, "head")

    with TestClient(create_app()) as client:
        h = {"X-Session-Id": "leg-clean"}
        zen_id = client.post(
            "/documents",
            headers=h,
            files={
                "file": (
                    "zenith-legal.pdf",
                    _make_complex_table_and_restatement_pdf(),
                    "application/pdf",
                )
            },
        ).json()["document_id"]
        res = client.post(
            "/ask",
            headers=h,
            json={
                "document_id": zen_id,
                "question": "What did Zenith Corp disclose under Item 3 Legal Proceedings and what exceptions or qualifiers apply?",
            },
        ).json()
        assert res["status"] == "verified"
        assert res["legal_disclaimer"]
        # Must NOT contain trailing incomplete "$" or Note 2 restatement pollution
        assert not res["answer"].rstrip().endswith('$"')
        assert "Note 2" not in res["answer"]
        assert "final judgment exceeds $100 million." in res["answer"]
