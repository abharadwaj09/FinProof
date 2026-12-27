import pymupdf

from app import pipeline


def make_text_pdf(page_count: int) -> bytes:
    with pymupdf.open() as pdf:
        for number in range(page_count):
            page = pdf.new_page()
            page.insert_text(
                (20, 30),
                f"Example annual report with financial results on page {number + 1}",
            )
        return pdf.tobytes()


def test_upload_rejects_pdf_above_configured_page_limit(client, monkeypatch):
    monkeypatch.setenv("MAX_PDF_PAGES", "5")
    data = make_text_pdf(6)
    response = client.post(
        "/documents",
        headers={"X-Session-Id": "page-limit-review"},
        files={"file": ("long-report.pdf", data, "application/pdf")},
    )

    assert response.status_code == 413
    assert response.json()["code"] == "too_many_pages"
    assert response.json()["message"] == "Upload a PDF with at most 5 pages."
    assert not list(pipeline.upload_dir().iterdir())
    assert (
        client.get("/documents", headers={"X-Session-Id": "page-limit-review"}).json()
        == []
    )
