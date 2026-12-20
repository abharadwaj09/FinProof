import pytest

from evaluation.extraction_audit.score import score


def test_weighting_and_error_details():
    facts = [
        {
            "fact_id": str(i),
            "period": "FY2025",
            "statement": "income" if i < 80 else "balance",
            "metric_normalized": "revenue" if i < 80 else "equity" if i < 90 else None,
            "metric_raw": "Original",
            "printed_page_number": "17",
        }
        for i in range(100)
    ]
    sample = [
        {"fact_id": str(i), "human_verdict": "correct" if i < 80 else "wrong_metric"}
        for i in [*range(30), *range(80, 100)]
    ]
    result = score(facts, sample)
    assert result["sample_precision"] == {"n": 50, "correct": 30, "precision": 0.6}
    assert result["weighted_precision"]["precision"] == pytest.approx(0.8)
    assert result["by_mapping"]["mapped"]["precision"] == pytest.approx(80 / 90)
    assert result["by_mapping"]["unmapped"]["n"] == 10
    assert result["by_error"]["wrong_metric"]["count"] == 20
    assert result["wrong_facts"][0]["metric_raw"] == "Original"
    assert result["wrong_facts"][0]["printed_page_number"] == "17"
    sample[-1]["human_verdict"] = ""
    assert score(facts, sample)["weighted_precision"] == "pending reviewer"


def test_missing_stratum_blocks_population_estimate():
    facts = [
        {
            "fact_id": str(i),
            "period": "FY2024",
            "statement": "income",
            "metric_normalized": "revenue" if i < 50 else None,
        }
        for i in range(51)
    ]
    sample = [{"fact_id": str(i), "human_verdict": "correct"} for i in range(50)]
    result = score(facts, sample)
    assert result["weighted_precision"]["precision"] is None
    assert result["weighted_precision"]["unsampled"] == ["income/unmapped"]
