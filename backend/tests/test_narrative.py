from decimal import Decimal

import pytest

from evaluation.narrative import extract
from evaluation.narrative_run import supplement


@pytest.mark.parametrize(
    "phrase",
    [
        "Sales were $2 million in 2022 and $1 million in 2021.",
        "Sales were $2 million and $1 million at December 31, 2022 and 2021, respectively.",
        "Sales for fiscal years 2022 and 2021 were $2 million and $1 million, respectively.",
        "Sales totaled $2 million for fiscal year 2022, compared with $1 million in fiscal 2021.",
    ],
)
def test_original_offsets_and_alignment(phrase):
    text = "Unrelated note; " + phrase
    items = extract(text, 7)
    assert [(x.value, x.year, x.scale) for x in items] == [
        (2, "2022", 1000000),
        (1, "2021", 1000000),
    ]
    for x in items:
        assert text[x.start : x.end] == x.raw
        assert text[x.year_start : x.year_start + 4] == x.year
        assert x.sentence == 7 and x.unit == "USD"
    assert len({x.key for x in items}) == 2


@pytest.mark.parametrize(
    "text",
    [
        "Cash was $10 and $20 in 2020 and 2021.",
        "Cash was $10 and $20 in 2020 and 2020, respectively.",
        "Cash was $10 and $20 in 2020, respectively.",
        "Cash was $10 in 2020 and inventory was $20 in 2021.",
        "Cash was $10 in 2020 and 20% in 2021.",
        "Cash was less than $10 in 2020 and $20 in 2021.",
        "Cash was $10 in the first quarter of 2020 and $20 in 2021.",
        "Cash was $10 in 2020 and $20 in 2021 and $30 in 2022 and 2023.",
    ],
)
def test_ambiguous_annual_series_rejected(text):
    assert not extract(text, 0)


def test_sign_and_percent():
    items = extract("Profit was ($1,250) in 2020 and $3 in 2021.", 1)
    assert items[0].value == -1250 and items[0].raw == "($1,250)"
    rates = extract("Yield was .16% ( .16 % ) in 2020 and 1.94% ( 1.94 % ) in 2021.", 0)
    assert [o.value for o in rates] == [Decimal("0.0016"), Decimal("0.0194")]


BASE = {"refusal": "no matching label", "hits": ["text_0"]}
TEXT = "Revenue was $1 billion in 2020 and $1,250 million in 2021."


def test_scale_and_arithmetic():
    assert (
        supplement("What was revenue growth 2020 to 2021?", [TEXT], BASE)["answer"]
        == "0.25"
    )
    assert (
        supplement("Revenue change 2020 to 2021 in millions?", [TEXT], BASE)["answer"]
        == "250"
    )
    assert supplement("Revenue change 2020 to 2021?", [TEXT], BASE) == BASE


def test_no_overrides_and_no_outside_hits():
    q = "Revenue growth from 2020 to 2021?"
    previous = {"answer": "5", "hits": ["text_0"]}
    assert supplement(q, [TEXT], previous) == previous
    assert supplement(q, ["", TEXT], BASE) == BASE
    assert (
        supplement(
            q, [TEXT, TEXT], {"refusal": "unclear", "hits": ["text_0", "text_1"]}
        )["refusal"]
        == "unclear"
    )
    assert (
        supplement("Interest expense growth from 2020 to 2021?", [TEXT], BASE) == BASE
    )


def test_missing_caption_is_not_a_scale():
    q = "Total debt for 2021 and 2022 in millions?"
    text = "Debt was $20 and $30 for 2021 and 2022, respectively."
    assert supplement(q, [text], BASE) == BASE
    mixed = "Debt was $20 in 2021 and $30 million in 2022."
    assert supplement("Debt growth from 2021 to 2022?", [mixed], BASE) == BASE
