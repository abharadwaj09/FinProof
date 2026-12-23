import shutil

import pymupdf
import pytest

from evaluation.multi_company.freeze import pages, verify


@pytest.mark.skipif(not shutil.which("pdftotext"), reason="requires Poppler")
def test_independent_cell_evidence(tmp_path):
    file = tmp_path / "synthetic.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((30, 40), "USD in millions")
        for x, year, amount in [(180, "2022", "(120)"), (270, "2021", "100")]:
            page.insert_text((x, 70), year)
            page.insert_text((x, 100), amount)
        page.insert_text((30, 100), "Net income")
        doc.save(file)
    pdf = pages(file)
    source = {
        "page": 1,
        "cell": [170, 85, 240, 105],
        "header": [55, 75],
        "label_range": [20, 150],
        "label": "Net income",
        "year": "2022",
        "caption_box": [20, 22, 150, 45],
        "caption": "USD in millions",
        "unit": "USD millions",
    }
    row = {
        "operation": "lookup",
        "expected_status": "verified",
        "expected_value": "-120",
        "expected_unit": "USD millions",
        "sources": [source],
    }
    verify(row, pdf)
    prior = dict(source, cell=[260, 85, 330, 105], year="2021")
    verify(
        dict(
            row, operation="difference", expected_value="-220", sources=[source, prior]
        ),
        pdf,
    )
    for change in (
        {"year": "2021"},
        {"label": "Sales"},
        {"unit": "USD billions"},
        {"page": 2},
    ):
        with pytest.raises(ValueError):
            verify(dict(row, sources=[dict(source, **change)]), pdf)
    with pytest.raises(ValueError):
        verify(dict(row, expected_value="120"), pdf)
