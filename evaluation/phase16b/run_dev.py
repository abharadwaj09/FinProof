"""Evaluate Phase 16B developer-visible benchmark fixtures (isolated local DB)."""

import json
import os
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
QS_PATH = Path(__file__).resolve().parent / "dev_questions.jsonl"


def evaluate_dev(out_path: Path | None = None) -> dict:
    qs = [
        json.loads(line)
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rows_out = []
    with TemporaryDirectory() as tmp:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{tmp}/eval16b.db",
            UPLOAD_DIR=tmp,
            STORAGE_BACKEND="local",
            PYTHON_DOTENV_DISABLED="1",
            SEED_ON_START="false",
            LLM_API_KEY="",
            LLM_PROVIDER="",
            LLM_MODEL="",
            MAX_UPLOAD_BYTES="20000000",
        )
        cfg = Config(str(ROOT / "backend/alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend/migrations"))
        command.upgrade(cfg, "head")
        with TestClient(create_app()) as client:
            h = {"X-Session-Id": "eval16b"}
            docs = {}
            for f, comp in [
                ("apple-10k", "Apple Inc."),
                ("jnj-2024", "Johnson & Johnson"),
                ("microsoft-2025", "Microsoft Corporation"),
                ("infosys-2025", "Infosys Limited"),
            ]:
                with open(ROOT / "datasets/reports" / f"{f}.pdf", "rb") as fp:
                    r = client.post(
                        "/documents",
                        headers=h,
                        files={"file": (f"{f}.pdf", fp.read(), "application/pdf")},
                        data={"company": comp},
                    )
                assert r.status_code == 202, r.text
                docs[f] = r.json()["document_id"]

            for q in qs:
                res = client.post(
                    "/ask",
                    headers=h,
                    json={"document_id": docs[q["filing"]], "question": q["question"]},
                ).json()
                ok_status = res["status"] == q["expected_status"]
                ok_val = True
                if q.get("expected_value") is not None:
                    res_num = (res.get("result") or {}).get("value")
                    tol = Decimal(q.get("tolerance", "0"))
                    if res_num is None:
                        ok_val = False
                    else:
                        ok_val = (
                            abs(Decimal(res_num) - Decimal(q["expected_value"])) <= tol
                        )
                ok_quote = True
                if q.get("expected_quote_substr"):
                    hay = (
                        (res.get("narrative_answer") or "")
                        + " "
                        + res.get("answer", "")
                    ).lower()
                    ok_quote = q["expected_quote_substr"].lower() in hay

                # Check citation presence for verified numeric and narrative answers
                ok_cites = True
                if q["expected_status"] == "verified":
                    if q.get("expected_value") is not None:
                        ok_cites = (
                            len(res.get("citations") or [])
                            == len(res.get("operands") or [])
                            and len(res.get("citations") or []) > 0
                        )
                    if q.get("expected_quote_substr"):
                        claims = res.get("narrative_claims") or []
                        ok_cites = (
                            ok_cites
                            and bool(claims)
                            and all(c.get("verified") for c in claims)
                        )

                ok = ok_status and ok_val and ok_quote and ok_cites
                rows_out.append(
                    {
                        "id": q["id"],
                        "category": q["category"],
                        "filing": q["filing"],
                        "ok": ok,
                        "status": res["status"],
                        "value": (res.get("result") or {}).get("value"),
                        "unit": (res.get("result") or {}).get("unit"),
                        "formula": res.get("formula"),
                        "answer": res.get("answer"),
                        "narrative_status": res.get("narrative_status"),
                        "narrative_answer": res.get("narrative_answer"),
                        "citations_count": len(res.get("citations") or []),
                        "claims_count": len(res.get("narrative_claims") or []),
                    }
                )
            client.app.state.engine.dispose()

    num_rows = [q for q in qs if q.get("expected_value") is not None]
    ref_rows = [q for q in qs if q["expected_status"] == "insufficient_evidence"]
    nar_rows = [q for q in qs if q.get("expected_quote_substr")]
    passed_map = {r["id"]: r["ok"] for r in rows_out}
    summary = {
        "overall": f"{sum(r['ok'] for r in rows_out)}/{len(rows_out)}",
        "numerical": f"{sum(passed_map[q['id']] for q in num_rows)}/{len(num_rows)}",
        "refusals": f"{sum(passed_map[q['id']] for q in ref_rows)}/{len(ref_rows)}",
        "narrative_grounding": f"{sum(passed_map[q['id']] for q in nar_rows)}/{len(nar_rows)}",
        "results": rows_out,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run Phase 16B dev benchmark.")
    parser.add_argument("pos_out", nargs="?", help="Optional positional output path")
    parser.add_argument("--out", dest="opt_out", help="Optional --out JSON path")
    args = parser.parse_args()
    raw_out = args.opt_out or args.pos_out
    out_file = Path(raw_out) if raw_out else None
    report = evaluate_dev(out_file)
    for row in report["results"]:
        print(
            row["id"],
            row["category"],
            "ok=" + str(row["ok"]),
            "status=" + row["status"],
            "val=" + str(row["value"]),
            "nar=" + str(row["narrative_status"]),
        )
        if not row["ok"]:
            print("   FAIL ANSWER:", row["answer"])
            print("   FAIL NAR:", row["narrative_answer"])
    print("SUMMARY:", {k: v for k, v in report.items() if k != "results"})
