"""Create a separate searchable derivative locally. Always compare against the scan."""

import argparse
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf


def convert(source: Path, target: Path):
    if target.exists() or target.suffix.lower() != ".pdf":
        raise ValueError("Choose a new .pdf output path.")
    with pymupdf.open(source) as doc:
        if not doc.is_pdf or doc.needs_pass or not doc.page_count:
            raise ValueError("Expected an unencrypted, nonempty report.")
        pages = doc.page_count
    with TemporaryDirectory() as tmp:
        copy = Path(tmp) / "searchable.pdf"
        subprocess.run(
            [
                "ocrmypdf",
                "--skip-text",
                "--output-type",
                "pdf",
                "--jobs",
                "2",
                "--optimize",
                "0",
                str(source.resolve()),
                str(copy),
            ],
            check=True,
            timeout=1800,
            capture_output=True,
        )
        with pymupdf.open(copy) as doc:
            if doc.page_count != pages or not any(
                page.get_text().strip() for page in doc
            ):
                raise ValueError("No readable text or page count changed.")
        with copy.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        convert(args.source, args.output)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit(
            "Conversion failed. Check the input, new output path and local OCRmyPDF installation."
        ) from None
    print(
        "Searchable copy created. Verify every amount and period against the original scan."
    )
