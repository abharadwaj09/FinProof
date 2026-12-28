import hashlib

import httpx
import pytest

from evaluation.financebench.locked_inputs import fetch_locked


def test_locked_download_accepts_exact_bytes(tmp_path):
    data = b"%PDF-example"
    dest = tmp_path / "test.pdf"
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=data))
    ) as client:
        fetch_locked(
            client,
            "https://example.test/test.pdf",
            dest,
            hashlib.sha256(data).hexdigest(),
            len(data),
        )
    assert dest.read_bytes() == data
    assert not dest.with_suffix(".pdf.part").exists()


@pytest.mark.parametrize("size,digest", [(3, None), (None, "0" * 64)])
def test_locked_download_rejects_changed_bytes(tmp_path, size, digest):
    data = b"%PDF-example"
    dest = tmp_path / "test.pdf"
    with (
        httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=data))
        ) as client,
        pytest.raises(ValueError, match="locked size|hash or size mismatch"),
    ):
        fetch_locked(
            client,
            "https://example.test/test.pdf",
            dest,
            digest or hashlib.sha256(data).hexdigest(),
            size,
        )
    assert not dest.exists()
    assert not dest.with_suffix(".pdf.part").exists()
