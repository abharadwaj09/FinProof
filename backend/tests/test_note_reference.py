from types import SimpleNamespace

import pymupdf
import pytest

from app.footnotes import Footnote
from app.verification.note_reference import verify_note_references


def _fixture_pdf(tmp_path, *, row="Cash (Note 4)", duplicate=False):
    path = tmp_path / "note-reference.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 100), row)
        page.insert_text((260, 100), "123")
        page.insert_text((350, 100), "456")
        page.insert_text((50, 120), "Other (Note 4)")
        page.insert_text((350, 120), "789")
        value = list(page.search_for("456")[0])
        page = pdf.new_page()
        page.insert_text((50, 70), "Note 4: Cash")
        page.insert_text((50, 90), "Original source details")
        heading = list(page.search_for("Note 4: Cash")[0])
        if duplicate:
            page = pdf.new_page()
            page.insert_text((50, 70), "Note 4: Debt")
        pdf.save(path)
    fact = SimpleNamespace(
        metric_raw="Cash (Note 4)", pdf_page_index=0, raw_text="456", bbox=value
    )
    note = Footnote(
        marker="Note 4",
        pdf_page_index=1,
        excerpt="Note 4: Cash\nStale index text",
        note_title="Cash",
        disclosure_id="d_heading",
        link_type="explicit_note_marker",
        relation_status="indexed_reference",
        bbox=heading,
    )
    return path, fact, note


def test_exact_reference_reopens_both_pdf_endpoints(tmp_path):
    path, fact, note = _fixture_pdf(tmp_path)
    result = verify_note_references(path, fact, [note])[0]
    assert result.relation_status == "source_reference_verified"
    assert result.reference_pdf_page_index == 0
    assert result.pdf_page_index == 1
    assert result.disclosure_id == "d_heading"
    with pymupdf.open(path) as pdf:
        assert (
            pdf[0].get_text(clip=pymupdf.Rect(result.reference_bbox)).strip()
            == "Cash (Note 4)"
        )
        assert pdf[1].get_text(clip=pymupdf.Rect(result.bbox)).strip() == "Note 4: Cash"
    assert result.excerpt == "Note 4: Cash\nOriginal source details"
    assert note.relation_status == "indexed_reference"


@pytest.mark.parametrize(
    "attack",
    ["wrong_row", "wrong_numeric_cell", "wrong_heading", "wrong_box", "wrong_page"],
)
def test_mismatched_source_never_promotes_indexed_link(tmp_path, attack):
    path, fact, note = _fixture_pdf(tmp_path)
    if attack == "wrong_row":
        fact.metric_raw = "Other (Note 4)"
    elif attack == "wrong_numeric_cell":
        fact.raw_text = "789"
    elif attack == "wrong_heading":
        note.note_title = "Debt"
        note.excerpt = "Note 4: Debt"
    elif attack == "wrong_box":
        note.bbox = [5, 5, 20, 20]
    elif attack == "wrong_page":
        note.pdf_page_index = 0
    result = verify_note_references(path, fact, [note])[0]
    assert result.relation_status == "indexed_reference"
    assert result.reference_bbox is None


def test_reopened_duplicate_heading_abstains_even_if_index_was_unique(tmp_path):
    path, fact, note = _fixture_pdf(tmp_path, duplicate=True)
    assert verify_note_references(path, fact, [note])[0] == note


def test_missing_source_and_topic_candidates_stay_unverified(tmp_path):
    path, fact, note = _fixture_pdf(tmp_path)
    assert verify_note_references(tmp_path / "missing.pdf", fact, [note]) == [note]
    candidate = note.model_copy(
        update={
            "relation_status": "topic_candidate",
            "link_type": "section_topic_match",
        }
    )
    assert verify_note_references(path, fact, [candidate]) == [candidate]


def test_unrelated_label_between_row_and_value_blocks_proof(tmp_path):
    path, fact, note = _fixture_pdf(tmp_path, row="Cash (Note 4) Unrelated")
    assert verify_note_references(path, fact, [note]) == [note]


def test_scan_budget_and_source_factory_fail_closed(tmp_path, monkeypatch):
    from app.verification import note_reference

    path, fact, note = _fixture_pdf(tmp_path)
    monkeypatch.setattr(note_reference, "MAX_REFERENCE_TEXT", 1)
    assert verify_note_references(path, fact, [note]) == [note]

    def unavailable():
        raise OSError("source unavailable")

    assert verify_note_references(unavailable, fact, [note]) == [note]
