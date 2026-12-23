import pymupdf

from app.seed import REPORT


def test_library_distinguishes_empty_index_from_sample(client, monkeypatch):
    headers = {"X-Session-Id": "library"}
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text(
            (30, 30), "An annual letter to shareholders without any financial tables."
        )
        letter = pdf.tobytes()
    for name, data in [("apple-10k.pdf", letter), ("renamed.pdf", REPORT.read_bytes())]:
        response = client.post(
            "/documents", headers=headers, files={"file": (name, data)}
        )
        assert response.status_code == 202
        assert response.json()["has_facts"] is None
    reports = client.get("/documents", headers=headers).json()
    assert {d["filename"]: (d["has_facts"], d["is_sample"]) for d in reports} == {
        "apple-10k.pdf": (False, False),
        "renamed.pdf": (True, True),
    }
    assert client.get("/documents", headers={"X-Session-Id": "other"}).json() == []
