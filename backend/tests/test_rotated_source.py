"""PDF evidence boxes use unrotated page coordinates."""

from types import SimpleNamespace

import pymupdf
import pytest

from app.verification.checks import read_sources


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_source_near_bottom_of_rotated_page(tmp_path, rotation):
    path = tmp_path / "source.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=600)
        page.insert_text((40, 510), "123")
        page.set_rotation(rotation)
        doc.save(path)

    fact = SimpleNamespace(
        fact_id="cell",
        pdf_page_index=0,
        bbox=[30, 480, 90, 525],
        raw_text="123",
        extraction_method="",
    )
    assert read_sources(path, [fact]).errors == {}
    fact.bbox = [30, 480, 310, 525]
    assert read_sources(path, [fact]).errors == {"cell": "Invalid source box."}
