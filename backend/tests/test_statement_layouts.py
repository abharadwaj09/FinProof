from datetime import date
from types import SimpleNamespace

import pymupdf
import pytest

from app.extraction import extract, locate, periods


@pytest.fixture
def statement():
    with pymupdf.open() as doc:
        p = doc.new_page()
        p.insert_text((30, 35), "Consolidated statements")
        p.insert_text((30, 50), "of earnings")
        p.insert_text((30, 70), "December 29, 2024 and December 31, 2023")
        p.insert_text((30, 90), "(USD in millions)")
        # A vertical grid line runs through the word 'customers'.
        for x in (25, 90, 290, 390, 490):
            p.draw_line((x, 110), (x, 230))
        for y in range(110, 231, 30):
            p.draw_line((25, y), (490, y))
        for i, row in enumerate(
            [
                ("Metric", "2024", "2023"),
                ("Sales to customers", "120", "90"),
                ("Gross profit", "50", "30"),
                ("Net earnings", "20", "12"),
            ]
        ):
            for x, word in zip((30, 330, 430), row, strict=True):
                p.insert_text((x, 130 + i * 30), word)
        with pymupdf.open(stream=doc.tobytes(), filetype="pdf") as pdf:
            yield pdf[0]


def test_wrapped_title(statement):
    assert locate(statement.get_text()) == "income"
    assert locate("Consolidated statements\nof\u00a0earnings") == "income"
    assert locate("Notes to consolidated statements\nof earnings") is None


def test_numeric_alignment_beats_dated_caption(statement):
    cols = periods(statement)
    assert [(round(x), year, end) for x, _, year, end in cols] == [
        (342, "FY2024", date(2024, 12, 29)),
        (442, "FY2023", date(2023, 12, 31)),
    ]


def test_conflicting_aligned_headers_rejected(statement):
    statement.insert_text((330, 105), "2023")
    statement.insert_text((430, 105), "2024")
    assert periods(statement) == []


def test_fragmented_label_preserves_source_cells(statement):
    record, facts = extract(
        statement,
        statement.get_text(),
        "income",
        SimpleNamespace(document_id="doc", company="Example"),
    )
    sales = [f for f in facts if f.metric_normalized == "revenue"]
    assert [(f.metric_raw, f.period, f.raw_text) for f in sales] == [
        ("Sales to customers", "FY2024", "120"),
        ("Sales to customers", "FY2023", "90"),
    ]
    cells = [c for c in record["cells"] if c["row"] == sales[0].row]
    assert cells[0]["raw_text"] and cells[1]["raw_text"]
    assert cells[0]["bbox"][2] == cells[1]["bbox"][0]
    for f in sales:
        assert statement.get_textbox(f.bbox).strip() == f.raw_text
