"""Score uploads through the actual HTTP routes in a disposable, rules-only app."""

import argparse
import hashlib
import json
import os
import subprocess
from decimal import Decimal
from tempfile import TemporaryDirectory

from freeze import HERE, ROOT, TEST, manifest, pages, verify

DEV = ("microsoft-2025", "walmart-2025")
ISSUERS = {
    "infosys": "infosys",
    "microsoft": "microsoft",
    "walmart": "walmart",
    "jpmorgan": "jpmorgan chase",
    "exxonmobil": "exxon mobil",
    "jnj": "johnson johnson",
}


def questions(name):
    return [
        json.loads(line) for line in (HERE / f"{name}.jsonl").read_text().splitlines()
    ]


def report(name):
    return ROOT / "datasets/reports" / f"{name}.pdf"


def preflight(split):
    if split == "test":
        if manifest() != json.loads((HERE / "frozen.json").read_text()):
            raise ValueError("Frozen files changed")
        return TEST
    if split == "stretch":
        for line in (HERE / "infosys.sha256").read_text().splitlines():
            expected, rel = line.split(None, 1)
            actual = hashlib.sha256((ROOT / rel.strip()).read_bytes()).hexdigest()
            if actual != expected:
                raise ValueError(f"Checksum mismatch for {rel.strip()}")
        names = ("infosys-2025",)
    else:
        names = DEV
    for name in names:
        pdf = pages(report(name))
        for row in questions(name):
            verify(row, pdf)
    return names


def score(q, answer, issuer_ok):
    result = answer.get("result")
    refused = answer.get("status") == "insufficient_evidence" and not result
    numeric = q["expected_value"] is not None
    wrong_company = bool(result) and (
        not issuer_ok or q.get("reason") == "wrong_company"
    )
    correct = refused and not numeric
    if numeric and result and not wrong_company and not refused:
        if q["expected_unit"] == "INR crore":
            unit_ok = (
                result["unit"] == "INR" and result["representation"] == "base_units"
            )
            actual = Decimal(result["value"]) / 10000000
        elif q["expected_unit"] == "USD millions":
            unit_ok = (
                result["unit"] == "USD" and result["representation"] == "base_units"
            )
            actual = Decimal(result["value"]) / 1000000
        else:
            unit_ok = (
                result["result_type"] == "percent"
                and result["representation"] == "percentage"
            )
            actual = Decimal(result["value"])
        correct = unit_ok and abs(actual - Decimal(q["expected_value"])) <= Decimal(
            q["tolerance"]
        )
    return {
        "id": q["id"],
        "answer": answer["answer"],
        "status": answer["status"],
        "result": result,
        "correct": correct,
        "correct_refusal": correct and refused,
        "over_refusal": numeric and refused,
        "wrong_company": wrong_company,
    }


def evaluate(client, name):
    import re

    headers = {"X-Session-Id": "filing-evaluation"}
    with report(name).open("rb") as f:
        upload = client.post(
            "/documents", files={"file": ("annual.pdf", f)}, headers=headers
        )
    upload.raise_for_status()
    key = upload.json()["document_id"]
    doc = next(
        d
        for d in client.get("/documents", headers=headers).json()
        if d["document_id"] == key
    )
    issuer = " ".join(re.findall("[a-z]+", doc["company"].lower()))
    issuer_ok = issuer.replace(" ", "").startswith(
        ISSUERS[name.split("-")[0]].replace(" ", "")
    )
    rows = []
    for q in questions(name):
        r = client.post(
            "/ask",
            headers=headers,
            json={"question": q["question"], "document_id": key},
        )
        if r.status_code != 200:
            rows.append(
                {
                    "id": q["id"],
                    "answer": f"HTTP {r.status_code}",
                    "correct": False,
                    "correct_refusal": False,
                    "over_refusal": False,
                    "wrong_company": False,
                }
            )
            continue
        ans = r.json()
        valid = issuer_ok and all(c["document_id"] == key for c in ans["citations"])
        rows.append(score(q, ans, valid))
    counts = {
        k: sum(r[k] for r in rows)
        for k in ("correct", "correct_refusal", "over_refusal", "wrong_company")
    }
    print(name, doc["company"], doc["form"], len(rows), counts, flush=True)
    for row in rows:
        if not row["correct"]:
            print(row["id"], row["answer"])
    return {
        "filing": name,
        "issuer": doc["company"],
        "form": doc["form"],
        "counts": counts,
        "questions": rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["development", "test", "stretch"])
    args = parser.parse_args()
    names = preflight(args.split)
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    with TemporaryDirectory() as tmp:
        os.environ.update(
            PYTHON_DOTENV_DISABLED="1",
            DATABASE_URL=f"sqlite:///{tmp}/eval.db",
            STORAGE_BACKEND="local",
            UPLOAD_DIR=tmp,
            SEED_ON_START="false",
            MAX_UPLOAD_BYTES="26214400",
        )
        for k in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL"):
            os.environ.pop(k, None)
        from fastapi.testclient import TestClient

        from app.config import make_engine
        from app.main import create_app
        from app.models import Base

        engine = make_engine()
        Base.metadata.create_all(engine)
        engine.dispose()
        with (
            TestClient(create_app()) as client,
            (HERE / f"{args.split}-results.jsonl").open("x") as output,
        ):
            for name in names:
                result = evaluate(client, name)
                print(
                    json.dumps(dict(commit=commit, **result)), file=output, flush=True
                )


if __name__ == "__main__":
    main()
