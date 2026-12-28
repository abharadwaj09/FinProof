"""Acquire the exact previously evaluated holdout inputs; never substitute PDFs."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from .download import DEFAULT_USER_AGENT

LOCK_PATH = Path(__file__).with_name("heldout-paired-input-lock.json")
DATA = Path(__file__).parent / "private_data"


def fetch_locked(client, url, dest, digest, size=None):
    if urlparse(url).scheme != "https":
        raise ValueError("Non-HTTPS locked input")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        hasher = hashlib.sha256()
        count = 0
        with client.stream("GET", url, follow_redirects=True) as response:
            response.raise_for_status()
            with part.open("wb") as target:
                for chunk in response.iter_bytes():
                    count += len(chunk)
                    if count > (size if size is not None else 25 * 1024 * 1024):
                        raise ValueError("Input exceeds locked size")
                    hasher.update(chunk)
                    target.write(chunk)
        if (size is not None and count != size) or hasher.hexdigest() != digest:
            raise ValueError("Locked input hash or size mismatch")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    base = f"https://raw.githubusercontent.com/patronus-ai/financebench/{lock['upstream_commit']}/data"
    with httpx.Client(headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=90) as client:
        for name, digest in (
            ("financebench_open_source.jsonl", lock["questions_sha256"]),
            (
                "financebench_document_information.jsonl",
                lock["document_information_sha256"],
            ),
        ):
            fetch_locked(client, f"{base}/{name}", args.data_dir / name, digest)
        for item in lock["documents"]:
            name = item["doc_name"]
            if Path(name).name != name:
                raise ValueError("Invalid locked document name")
            try:
                fetch_locked(
                    client,
                    item["url"],
                    args.data_dir / "pdfs" / f"{name}.pdf",
                    item["sha256"],
                    item["size_bytes"],
                )
            except (httpx.HTTPError, ValueError, OSError) as exc:
                print(f"BLOCKED: locked PDF {name}: {type(exc).__name__}")
                raise SystemExit(1) from None
            print(f"Locked PDF verified: {name}")
            time.sleep(1.5)
    print(
        f"Verified {len(lock['documents'])} frozen PDFs and both source JSONL hashes."
    )


if __name__ == "__main__":
    main()
