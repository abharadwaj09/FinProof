import shutil

import pymupdf
import pytest


@pytest.mark.skipif(not shutil.which("ocrmypdf"), reason="Requires local OCRmyPDF")
def test_convert_scan_to_separate_searchable_file(tmp_path):
    from scripts.ocr_report import convert

    source = tmp_path / "scan.pdf"
    output = tmp_path / "copy.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text(
            (50, 100), "Annual report and consolidated statements", fontsize=21
        )
        pixels = page.get_pixmap(dpi=180)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_image(page.rect, pixmap=pixels)
        pdf.save(source)
    original = source.read_bytes()
    convert(source, output)
    with pymupdf.open(output) as pdf:
        assert "annual report" in pdf[0].get_text().lower()
    with pytest.raises(ValueError):
        convert(source, output)
    assert source.read_bytes() == original


def test_probes_restrict_concurrency_to_loopback():
    from scripts.check_service import check

    with pytest.raises(SystemExit):
        check("https://example.invalid", 2, 1)
