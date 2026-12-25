from decimal import Decimal

import pytest

from evaluation.finqa_qa import number, predict
from evaluation.finqa_run import counts, generate, grade, load

TABLE = [
    ["Measure", "2022", "2023"],
    ["Net sales", "100", "125"],
    ["Operating income", "20", "30"],
]


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("What was net sales growth in 2023?", "0.25"),
        ("What was operating income as a percentage of net sales in 2023?", "0.24"),
        ("How much did operating income increase between 2022 and 2023?", "10"),
        ("What were average sales from 2022 to 2023?", "112.5"),
        ("What were net sales in 2022?", "100"),
    ],
)
def test_operations(question, answer):
    p = predict(question, TABLE, [])
    assert Decimal(p["answer"]) == Decimal(answer)
    assert p["raw"]


def test_text_and_table_operands():
    p = predict(
        "What was inventory as a percentage of sales in 2023?",
        TABLE,
        ["In 2023 inventory was $25."],
    )
    assert p["raw"] == {"T0P0": "25", "R1C2": "125"}
    assert p["answer"] == "0.2"


def test_period_change_overrides_metric_wording():
    table = [["", "2023", "2022"], ["Weighted average shares", "100", "105"]]
    p = predict("Change in weighted average shares from 2022 to 2023?", table, [])
    assert p["answer"] == "-5"


def test_ambiguity_zero_base_and_missing_period():
    question = "Net sales growth 2023"
    assert predict(question, TABLE + [TABLE[1]], [])["refusal"] == "ambiguous label"
    assert (
        predict(question, [TABLE[0], ["Sales", "0", "10"]], [])["refusal"]
        == "division_by_zero"
    )
    assert "refusal" in predict("Net sales growth 2027", TABLE, [])
    assert number("2014") is None
    assert number("-100 ( 100 )")[0] == -100


def test_annotations_cannot_change_prediction():
    row = {
        "qa": {"question": "Net sales growth in 2023?"},
        "table": TABLE,
        "pre_text": [],
        "post_text": [],
    }
    expected = generate([row])
    row.update(id="fake", table_retrieved=["irrelevant"])
    row["qa"].update(answer="123", exe_ans=123, gold_inds=["bad"], program="invalid")
    assert generate([row]) == expected


def test_refusal_counts_against_accuracy_and_no_scale_oracle():
    row = {"id": "q", "qa": {"exe_ans": Decimal("0.33333")}}
    data = [
        grade(row, x)
        for x in [{"answer": "0.3333333"}, {"answer": "33.333"}, {"refusal": "unclear"}]
    ]
    assert counts(data) == {"total": 3, "correct": 1, "wrong": 1, "refused": 1}


def test_tampered_input_rejected(tmp_path):
    (tmp_path / "test.json").write_text("[]")
    with pytest.raises(ValueError, match="digest"):
        load(tmp_path, "test")
