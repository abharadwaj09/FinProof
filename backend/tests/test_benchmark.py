import json
import sys
from decimal import Decimal
from unittest.mock import Mock

import pytest

from app import benchmark
from evaluation.custom_tests import check, retrieval, score


def test_frozen_key_and_independent_mismatch(tmp_path):
    questions = check.frozen()
    assert len(questions) == 32
    changed = tmp_path / "changed.jsonl"
    changed.write_text(
        check.KEY.read_text().replace("33.01", "33.08").replace("478834", "478835")
    )
    with pytest.raises(ValueError, match="(?s)revenue:.*om:"):
        check.check(changed)
    assert "63" in next(q for q in questions if q["id"] == "cfo")["note"]
    assert "39" in next(q for q in questions if q["id"] == "iphone")["note"]


def test_grade_units_boundaries_and_intent():
    assert score.normalize("(9,041,000,000)", "USD", "USD millions") == -9041
    assert score.normalize("0.3301", "fraction", "percent") == Decimal("33.01")
    assert score.normalize("8.98", "USD", "USD per share") is None
    questions = {
        q["id"]: q for q in map(json.loads, check.KEY.read_text().splitlines())
    }

    def grade(k, n, text=""):
        return score.grade(
            questions[k],
            {
                "number": n,
                "unit": questions[k]["expected_unit"],
                "answer": text,
                "refused": n is None,
            },
        )["correct"]

    trap = score.grade(
        questions["positive"],
        {
            "number": "-9041",
            "unit": "USD millions",
            "answer": "-9041",
            "refused": False,
        },
    )
    assert trap["value_match"] and not trap["numeric_correct"]
    assert grade("om", "33.02") and not grade("om", "33.021")
    assert grade("positive", "-9041", "Cash outflow") and not grade("positive", "-9041")
    assert grade("profit", None, "Which profit?") and not grade(
        "profit", None, "Unknown"
    )
    assert not grade("iphone", "478834")


def test_no_column_header_as_answer():
    lines = ["2026 2025 2024", "Sales 40 30 20"]
    for text in [lines, list(retrieval.serialize(lines))]:
        docs = [{"text": "\n".join(text), "page": 1}]
        assert retrieval.extract("Revenue FY2026", docs)["refused"]
        assert retrieval.extract("Sales FY2026", docs)["number"] == "40"
    assert retrieval.extract("Sales FY2025", docs)["number"] == "30"


def test_metrics_and_latest(client, tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "RESULTS", tmp_path)
    headers = {"X-Session-Id": "viewer"}
    assert client.get("/benchmark/results").status_code == 422
    assert client.get("/benchmark/results", headers=headers).json() == []
    assert benchmark.rate([]) == "n/a"
    source = max((benchmark.ROOT / "evaluation/results").glob("*-D.json"))
    data = json.loads(source.read_text())
    for stamp in ["01", "02"]:
        data["timestamp"] = stamp
        (tmp_path / f"{stamp}-D.json").write_text(json.dumps(data))
    (result,) = client.get("/benchmark/results", headers=headers).json()
    assert result["timestamp"] == "02"
    rows = data["rows"]
    numeric = [r for r in rows if r["expected_value"] is not None]
    hits = sum(r["numeric_correct"] for r in numeric)
    assert result["metrics"]["Numerical accuracy"].startswith(
        f"{hits} of {len(numeric)} "
    )
    assert len(result["misses"]) == sum(not r["correct"] for r in rows)
    assert all(r["question"] for r in result["misses"])
    for r in rows:
        r["refused"] = True
    (tmp_path / "03-D.json").write_text(json.dumps(data))
    metrics = benchmark.latest()[0].metrics
    assert metrics["Refusal recall"] == "6 of 6 (100.0%)"
    assert metrics["Refusal precision"].startswith("6 of 31 ")
    assert metrics["Citation accuracy"] == "n/a"


def test_local_only_rate_limit(client, monkeypatch, tmp_path):
    monkeypatch.setattr(benchmark, "RESULTS", tmp_path)
    monkeypatch.setattr(benchmark, "next_run", 0)
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "mock-only")
    launch = Mock()
    monkeypatch.setattr(benchmark.subprocess, "run", launch)

    def post(body):
        return client.post(
            "/benchmark/run", headers={"X-Session-Id": "viewer"}, json=body
        )

    for invalid in [{"document_id": "other"}, {"llm": True}, {"system": "A"}]:
        assert post(invalid).status_code == 422
    with benchmark.lock:
        assert post({}).status_code == 429
    assert post({}).status_code == 200
    assert post({}).status_code == 429
    launch.assert_called_once()
    env = launch.call_args.kwargs["env"]
    assert env["STORAGE_BACKEND"] == "local"
    assert env["DATABASE_URL"] == "sqlite://"
    assert not env["SUPABASE_SERVICE_KEY"]
    assert launch.call_args.args[0] == [
        sys.executable,
        "-m",
        "evaluation.custom_tests.run",
    ]
    assert all(
        not launch.call_args.kwargs["env"][k]
        for k in ["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"]
    )
    assert not any(
        "llm_baseline" in p.read_text()
        for p in (benchmark.ROOT / "backend/app").rglob("*.py")
    )


def test_local_systems_do_not_contact_configured_provider(monkeypatch, tmp_path):
    from app.question_parser.llm import LLMParser
    from evaluation.custom_tests.systems import finproof

    monkeypatch.setenv("LLM_API_KEY", "unused")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    request = Mock(side_effect=AssertionError("A local run contacted a provider"))
    monkeypatch.setattr(LLMParser, "_request", request)
    with finproof() as systems:
        for ask in systems.values():
            assert ask("What was revenue in FY2026?")["number"] == "478834000000"
    request.assert_not_called()


def test_headline_equals_sum_of_numeric_category_counts():
    # The trap category mixes a numeric capex question and a refusal.
    files = list(benchmark.RESULTS.glob("*.json"))
    assert files
    for path in files:
        rows = json.loads(path.read_text())["rows"]
        groups = {}
        for row in rows:
            assert row["numeric_correct"] == (
                row["correct"] and row["expected_value"] is not None
            )
            if row["expected_value"] is not None:
                groups.setdefault(row["category"], []).append(row["correct"])
        total = sum(len(group) for group in groups.values())
        hits = sum(sum(group) for group in groups.values())
        headline = benchmark.summarize(path).metrics["Numerical accuracy"]
        assert headline == f"{hits} of {total} ({100 * hits / total:.1f}%)", path.name


def test_citation_precision_is_per_page(tmp_path):
    data = json.loads(
        max((benchmark.ROOT / "evaluation/results").glob("*-D.json")).read_text()
    )
    row = next(
        r for r in data["rows"] if r["correct"] and r["expected_value"] is not None
    )
    page = row["source_page"]
    data["rows"] = [
        dict(row, pages=[page, page + 1]),
        dict(row, pages=[page]),
        dict(row, refused=True, pages=[page]),
    ]
    path = tmp_path / "sample.json"
    path.write_text(json.dumps(data))
    assert benchmark.summarize(path).metrics["Citation precision"] == "2 of 3 (66.7%)"
    data["rows"] = [dict(row, pages=[])]
    path.write_text(json.dumps(data))
    assert benchmark.summarize(path).metrics["Citation precision"] == "n/a"
