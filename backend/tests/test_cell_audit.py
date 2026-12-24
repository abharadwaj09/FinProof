from decimal import Decimal
from types import SimpleNamespace
from xml.etree.ElementTree import fromstring

from evaluation.cell_audit import cell, check


def test_box_must_contain_the_operand_and_recompute_exactly():
    pdf = [
        fromstring(
            '<page><word xMin="1" xMax="5" yMin="1" yMax="4">4</word><word xMin="11" xMax="15" yMin="1" yMax="4">2</word></page>'
        )
    ]
    facts = {
        key: SimpleNamespace(value=Decimal(raw), raw_text=raw, scale=100)
        for key, raw in [("F1", "4"), ("F2", "2")]
    }
    refs = [
        {"fact_id": key, "pdf_page_index": 0, "bbox": [x, 0, x + 9, 5]}
        for x, key in zip((0, 10), facts, strict=True)
    ]
    formula = "subtract(F1,F2)"
    assert check(pdf, refs, facts, formula, "200") is None
    assert check(pdf, refs, facts, formula, "201")
    assert check(pdf, refs[:1], facts, formula, "200")
    assert check(pdf, refs[:1], facts, None, "400") is None
    refs[0]["bbox"] = refs[1]["bbox"]
    assert check(pdf, refs, facts, formula, "200")
    assert check(pdf, refs[:1], facts, None, "400")
    assert cell("(1,62,990)") == Decimal(-162990)
