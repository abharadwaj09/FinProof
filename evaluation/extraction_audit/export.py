"""Offline review kit for one registered PDF. Never overwrite a review."""

import argparse
import csv
import json
import random
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pymupdf
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import make_engine
from app.extraction import index_statements
from app.metrics import DASHES, parse_value
from app.models import Document, Fact
from app.pipeline import session_key
from app.seed import REPORT
from app.storage import pdf_source
from evaluation.extraction_audit.review import review
from evaluation.extraction_audit.score import coverage

SEED = 202602
CHECKS = (
    "raw_present",
    "bbox_inside",
    "value_matches",
    "sign_matches",
    "scale_matches",
    "no_conflict",
)


def expected_scale(text, kind):
    if kind in {"per_share", "percent", "ratio"}:
        return 1
    caption = " ".join(text.lower().splitlines()[:8])
    if kind == "count" and "shares" in caption:
        caption = caption.split("shares", 1)[1]
    found = re.search(r"in\s+(thousands|millions|billions)\b", caption)
    if not found:
        return None
    return {"thousands": 1000, "millions": 1000000, "billions": 1000000000}[found[1]]


def metric_key(f):
    activity = f.section if f.statement == "cash_flow" else None
    return (
        f.statement,
        activity,
        f.metric_normalized or f.metric_raw,
        f.period,
        f.scope,
    )


def check(f, page, values):
    text = page.get_text()
    box = pymupdf.Rect(f.bbox)
    raw = f.raw_text.strip()
    negative = (raw.startswith("(") and raw.endswith(")")) or (
        raw.startswith(("-", "−")) and raw not in DASHES
    )
    return {
        "raw_present": bool(raw) and " ".join(raw.split()) in " ".join(text.split()),
        "bbox_inside": not box.is_empty and page.rect.contains(box),
        "value_matches": parse_value(raw) == f.value,
        "sign_matches": negative == (f.value < 0),
        "scale_matches": expected_scale(text, f.fact_type) == f.scale,
        "no_conflict": len(values[metric_key(f)]) == 1,
    }


def write_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def stratified(rows, size=50, minimum=10):
    """Largest-remainder quotas, then reserve unmapped slots before filling."""
    rng = random.Random(SEED)
    groups = defaultdict(list)
    for row in rows:
        groups[row["statement"]].append(row)
    size = min(size, len(rows))
    quotas = {key: size * len(group) // len(rows) for key, group in groups.items()}
    order = sorted(groups, key=lambda k: -(size * len(groups[k]) % len(rows)))
    for key in order[: size - sum(quotas.values())]:
        quotas[key] += 1
    # Reserve only as many per group as fit that statement's quota.
    candidates = []
    for key, group in groups.items():
        unmapped = [r for r in group if not r["metric_normalized"]]
        candidates.extend(rng.sample(unmapped, min(quotas[key], len(unmapped))))
    selected = rng.sample(candidates, min(minimum, len(candidates)))
    used = {r["fact_id"] for r in selected}
    reserved = Counter(r["statement"] for r in selected)
    for key, group in groups.items():
        remaining = [r for r in group if r["fact_id"] not in used]
        selected.extend(rng.sample(remaining, quotas[key] - reserved[key]))
    rng.shuffle(selected)
    return selected


def export(pdf, doc, facts, out):
    if not facts:
        raise ValueError(
            "No facts extracted. Inspect statement locations and table geometry."
        )
    if doc.statements is None or any(not f.statement for f in facts):
        raise ValueError("Reindex legacy facts with --reindex before auditing.")
    out.mkdir(parents=True, exist_ok=False)
    (out / "crops").mkdir()
    values = defaultdict(set)
    for f in facts:
        values[metric_key(f)].add(f.value * Decimal(f.scale))
    rows = []
    for f in facts:
        row = {c.name: getattr(f, c.name) for c in Fact.__table__.columns}
        row.update(check(f, pdf[f.pdf_page_index], values))
        row["failed_checks"] = sum(not row[key] for key in CHECKS)
        rows.append(row)
    write_csv(out / "facts.csv", rows)
    sample = []
    for n, row in enumerate(stratified(rows), 1):
        file = f"crops/{n:02}.png"
        page = pdf[row["pdf_page_index"]]
        page.get_pixmap(clip=pymupdf.Rect(row["bbox"]), dpi=288).save(out / file)
        sample.append({**row, "crop": file, "human_verdict": ""})
    write_csv(out / "audit.csv", sample)
    ranked = sorted(
        rows,
        key=lambda r: (
            -r["failed_checks"],
            r["extraction_confidence"],
            r["raw_text"].strip() not in DASHES,
        ),
    )
    write_csv(out / "suspicious.csv", ranked[:10])
    summary = {
        "document": doc.filename,
        "sha256": doc.sha256,
        "facts": len(rows),
        "statements": [
            {
                k: s[k]
                for k in (
                    "statement",
                    "pdf_page_index",
                    "printed_page_number",
                    "periods",
                )
            }
            for s in doc.statements
        ],
        "automated_pass_counts": {k: sum(row[k] for row in rows) for k in CHECKS},
        "automated_all_pass": sum(row["failed_checks"] == 0 for row in rows),
        "unmapped": sorted(
            {f.metric_raw for f in facts if f.metric_normalized is None}
        ),
        "key_metric_coverage": coverage(rows, doc.statements),
        "facts_by_statement": Counter(r["statement"] for r in rows),
        "sample_by_statement": Counter(r["statement"] for r in sample),
        "unmapped_count": sum(not r["metric_normalized"] for r in rows),
        "sample_unmapped": sum(not r["metric_normalized"] for r in sample),
        "seed": SEED,
        "sample": len(sample),
        "human_precision": "pending reviewer",
    }
    report = json.dumps(summary, ensure_ascii=False, indent=2)
    (out / "summary.json").write_text(report + "\n")
    (out / "README.md").write_text(
        review(summary, sample, ranked[:10]), encoding="utf-8"
    )
    print(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--document-id", help="Defaults to the seeded Apple demo")
    parser.add_argument(
        "--reindex", action="store_true", help="Re-extract a ready document in place"
    )
    args = parser.parse_args()
    engine = make_engine()
    with Session(engine) as db:
        if args.document_id:
            doc = db.get(Document, args.document_id)
        else:
            doc = db.scalars(
                select(Document).filter_by(
                    session_hash=session_key("demo"), filename=REPORT.name
                )
            ).one_or_none()
        if not doc or doc.status != "ready":
            parser.error("Choose a ready document or run make seed-demo")
        key = doc.document_id
        with pdf_source(key) as path, pymupdf.open(path) as pdf:
            if args.reindex:
                db.commit()
                index_statements(engine, key, pdf, [p.get_text() for p in pdf])
                db.expire_all()
            facts = db.scalars(
                select(Fact)
                .filter_by(document_id=key)
                .order_by(
                    Fact.pdf_page_index, Fact.table_id, Fact.row, Fact.col, Fact.fact_id
                )
            ).all()
            export(pdf, doc, facts, args.output)


if __name__ == "__main__":
    main()
