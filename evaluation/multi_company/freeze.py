"""Independent preflight for US test filings. Does not import FinProof."""

import argparse
import hashlib
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
TEST = ("jpmorgan-2024", "exxonmobil-2024", "jnj-2024")


def pages(pdf):
    # Poppler coordinates are in points from the upper left, pages start at 1.
    output = subprocess.run(
        ["pdftotext", "-bbox", "-enc", "UTF-8", str(pdf), "-"],
        capture_output=True,
        check=True,
        timeout=120,
    ).stdout
    output = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b" ", output)
    return list(ElementTree.fromstring(output).iterfind(".//{*}page"))


def read(page, box):
    left, top, right, bottom = box
    words = []
    for w in page.iterfind(".//{*}word"):
        x = (float(w.attrib["xMin"]) + float(w.attrib["xMax"])) / 2
        y = (float(w.attrib["yMin"]) + float(w.attrib["yMax"])) / 2
        if left <= x < right and top <= y < bottom:
            words.append(w.text or "")
    if not words:
        raise ValueError("Empty evidence box")
    return " ".join(words)


def amount(source, pdf):
    number = source["page"]
    if not 1 <= number <= len(pdf):
        raise ValueError("Page outside PDF")
    page = pdf[number - 1]
    x0, y0, x1, y1 = source["cell"]
    left, right = source["label_range"]
    if right > x0 or source["header"][1] > y0:
        raise ValueError("Invalid header or label coordinates")
    label = read(page, [left, y0, right, y1])
    header = read(page, [x0, source["header"][0], x1, source["header"][1]])
    if label != source["label"] or re.findall(r"\b(?:19|20)\d{2}\b", header) != [
        source["year"]
    ]:
        raise ValueError("Row or fiscal column mismatch")
    if read(page, source["caption_box"]) != source["caption"]:
        raise ValueError("Caption mismatch")
    caption = source["caption"].lower()
    unit = source["unit"]
    if unit == "INR crore":
        if "₹" not in caption or "crore" not in caption:
            raise ValueError("Missing rupee scale")
    elif unit == "USD per share":
        if "per share" not in source["label"].lower() and "per share" not in caption:
            raise ValueError("Missing per-share evidence")
    elif (
        unit not in {"USD millions", "USD thousands", "USD billions"}
        or unit.split()[1] not in caption
    ):
        raise ValueError("Unsupported or mismatched scale")
    raw = read(page, source["cell"]).replace("$", "").replace("−", "-").strip()
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    if unit == "INR crore" and re.fullmatch(r"-?\d{1,2}(?:,\d{2})+,\d{3}", raw):
        raw = raw.replace(",", "")
    if not re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", raw):
        raise ValueError("Expected one numeric cell")
    return Decimal(raw.replace(",", ""))


def verify(row, pdf):
    if row["expected_status"] == "insufficient_evidence":
        if (
            row["expected_value"] is not None
            or not row["note"].strip()
            or row["reason"]
            not in {"bank_inapplicable", "wrong_company", "absent", "ambiguous"}
        ):
            raise ValueError("Document the refusal and leave the value null")
        return
    if row["expected_status"] != "verified" or not isinstance(
        row["expected_value"], str
    ):
        raise ValueError("Provide a decimal string or an explicit refusal")
    values = [amount(src, pdf) for src in row["sources"]]
    units = {source["unit"] for source in row["sources"]}
    if len(units) != 1:
        raise ValueError("Sources must use matching units")
    match row["operation"], values:
        case "lookup", [actual]:
            pass
        case "difference", [a, b]:
            actual = a - b
        case "margin", [a, b]:
            actual = 100 * a / b
        case "growth", [a, b]:
            actual = 100 * (a - b) / b
        case _:
            raise ValueError("Unsupported operation or source count")
    if row["operation"] in {"margin", "growth"}:
        if row["expected_unit"] != "percent":
            raise ValueError("Expected percentage points")
        actual = actual.quantize(Decimal("0.01"))
    elif row["expected_unit"] not in units:
        raise ValueError("Mismatched statement unit")
    if Decimal(row["expected_value"]) != actual:
        raise ValueError(f"Expected value disagrees with source: {actual}")


def manifest():
    hashes = {}
    for name in TEST:
        report = ROOT / "datasets/reports" / f"{name}.pdf"
        key = HERE / f"{name}.jsonl"
        rows = [json.loads(line) for line in key.read_text().splitlines()]
        if (
            len(rows) < 10
            or len({r["id"] for r in rows}) != len(rows)
            or len({r["question"].strip().casefold() for r in rows}) != len(rows)
        ):
            raise ValueError(f"{name}: need ten or more unique questions and IDs")
        if not any(r["expected_status"] == "verified" for r in rows):
            raise ValueError(f"{name}: missing numerical questions")
        if name == "jpmorgan-2024" and not any(
            r.get("reason") == "bank_inapplicable"
            and r["expected_status"] == "insufficient_evidence"
            for r in rows
        ):
            raise ValueError("Mark bank-inapplicable metrics explicitly")
        pdf = pages(report)
        for row in rows:
            try:
                verify(row, pdf)
            except (ValueError, ArithmeticError, KeyError, TypeError) as exc:
                raise ValueError(f"{name} {row['id']}: {exc}") from exc
        for path in (report, key):
            hashes[path.relative_to(ROOT).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return hashes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    missing = [
        f"{name}.pdf"
        for name in TEST
        if not (ROOT / "datasets/reports" / f"{name}.pdf").is_file()
    ]
    if missing:
        raise SystemExit("BLOCKED — missing test PDFs: " + ", ".join(missing))
    hashes = manifest()
    target = HERE / "frozen.json"
    if args.freeze:
        with target.open("x") as file:
            file.write(json.dumps(hashes, indent=2, sort_keys=True) + "\n")
    elif hashes != json.loads(target.read_text()):
        raise SystemExit("Frozen PDF or question checksum mismatch")
    print("Verified all three filing and question checksums")


if __name__ == "__main__":
    main()
