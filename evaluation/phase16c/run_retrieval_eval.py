"""Evaluate structured-only vs BM25 vs Dense vs Hybrid RRF vs Hybrid+Rerank retrieval."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hybrid_retrieval import (
    Candidate,
    FastEmbedProvider,
    FastEmbedReranker,
    VectorIndex,
    build_disclosure_candidate,
    build_fact_candidate,
    extract_query_filters,
    hybrid_search,
)
from app.main import create_app
from app.models import DisclosureItem, Document, Fact

ROOT = Path(__file__).resolve().parents[2]
QS_PATH = Path(__file__).resolve().parent / "retrieval_eval.jsonl"


def _peak_working_set_mb() -> float | None:
    if os.name != "nt":
        return None

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.wintypes.DWORD),
            ("PageFaultCount", ctypes.wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    k32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    k32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
        ctypes.wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL
    if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
        return round(pmc.PeakWorkingSetSize / (1024 * 1024), 1)
    return None


def _matches_target(
    cand: Candidate, target: dict, doc_by_filing: dict[str, str]
) -> bool:
    if cand.document_id != doc_by_filing[target["filing"]]:
        return False
    if target.get("pages") and cand.pdf_page_index not in target["pages"]:
        return False
    if target.get("period") and cand.period != target["period"]:
        return False
    if target.get("metric") and cand.metric != target["metric"]:
        return False
    return not (
        target.get("substr") and target["substr"].lower() not in cand.text.lower()
    )


def evaluate_retrieval(out_path: Path | None = None) -> dict:
    qs = [
        json.loads(line)
        for line in QS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    needed = sorted({f for q in qs for f in q["filings"]})
    modes = [
        "structured",
        "bm25",
        "dense",
        "hybrid",
        "hybrid_rerank",
        "structured_hybrid",
        "structured_hybrid_rerank",
    ]

    with TemporaryDirectory() as tmp:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{tmp}/ret16c.db",
            UPLOAD_DIR=tmp,
            STORAGE_BACKEND="local",
            PYTHON_DOTENV_DISABLED="1",
            SEED_ON_START="false",
            LLM_API_KEY="",
            MAX_UPLOAD_BYTES="25000000",
            ENABLE_DENSE_RETRIEVAL="true",
            ENABLE_RERANKER="true",
        )
        cfg = Config(str(ROOT / "backend/alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "backend/migrations"))
        command.upgrade(cfg, "head")

        provider = FastEmbedProvider()
        reranker = FastEmbedReranker()
        v_index = VectorIndex(max_docs=16)

        with TestClient(create_app()) as client:
            h = {"X-Session-Id": "ret16c"}
            docs: dict[str, str] = {}
            for f in needed:
                data = (ROOT / "datasets/reports" / f"{f}.pdf").read_bytes()
                r = client.post(
                    "/documents",
                    headers=h,
                    files={"file": (f"{f}.pdf", data, "application/pdf")},
                    data={"company": f},
                )
                assert r.status_code == 202, (f, r.text)
                docs[f] = r.json()["document_id"]

            cands_by_doc: dict[str, list[Candidate]] = {}
            with Session(client.app.state.engine) as db:
                for did in docs.values():
                    d = db.get(Document, did)
                    assert d is not None
                    fs = list(
                        db.scalars(
                            select(Fact)
                            .where(Fact.document_id == did)
                            .order_by(Fact.fact_id)
                        )
                    )
                    ds = list(
                        db.scalars(
                            select(DisclosureItem)
                            .where(DisclosureItem.document_id == did)
                            .order_by(
                                DisclosureItem.pdf_page_index,
                                DisclosureItem.disclosure_id,
                            )
                        )
                    )
                    cands_by_doc[did] = [build_fact_candidate(d, f) for f in fs] + [
                        build_disclosure_candidate(d, it) for it in ds
                    ]

                t_idx0 = time.perf_counter()
                dense_ok = provider.available
                if dense_ok:
                    for did, cands in cands_by_doc.items():
                        v_index.document_vectors(did, cands, provider, db=db)
                index_ms = round((time.perf_counter() - t_idx0) * 1000, 1)

                rerank_ok = reranker.available
                if rerank_ok:
                    _ = reranker.rerank("warmup", ["sample passage"])

                docs_list = [db.get(Document, did) for did in docs.values()]
                docs_list = [d for d in docs_list if d is not None]
                mode_reports = {}
                for mode in modes:
                    if (
                        mode
                        in {
                            "dense",
                            "hybrid",
                            "hybrid_rerank",
                            "structured_hybrid",
                            "structured_hybrid_rerank",
                        }
                        and not dense_ok
                    ):
                        mode_reports[mode] = {
                            "available": False,
                            "reason": "Embedding provider unavailable",
                        }
                        continue
                    if (
                        mode in {"hybrid_rerank", "structured_hybrid_rerank"}
                        and not rerank_ok
                    ):
                        mode_reports[mode] = {
                            "available": False,
                            "reason": "Reranker unavailable",
                        }
                        continue

                    r1 = r5 = r10 = all_req5 = all_req10 = 0
                    mrr_sum = 0.0
                    wrong_doc_hits = wrong_period_hits = total_top5 = 0
                    q_times: list[float] = []

                    for q in qs:
                        auth_ids = {docs[f] for f in q["filings"]}
                        auth_docs = [d for d in docs_list if d.document_id in auth_ids]
                        pool = [c for did in auth_ids for c in cands_by_doc[did]]
                        targets = q.get("targets") or [
                            {
                                "filing": q["target_filing"],
                                "pages": q.get("target_pages"),
                                "period": q.get("target_period"),
                                "metric": q.get("target_metric"),
                                "substr": q.get("target_substr"),
                            }
                        ]
                        allowed_target_docs = {docs[t["filing"]] for t in targets}
                        wanted_periods = {
                            t["period"] for t in targets if t.get("period")
                        }

                        search_mode = mode
                        filters = {
                            "document_ids": None,
                            "periods": None,
                            "note_numbers": None,
                        }
                        if mode == "structured":
                            filters = extract_query_filters(q["query"], auth_docs)
                        elif mode == "structured_hybrid":
                            search_mode = "hybrid"
                            filters = extract_query_filters(q["query"], auth_docs)
                        elif mode == "structured_hybrid_rerank":
                            search_mode = "hybrid_rerank"
                            filters = extract_query_filters(q["query"], auth_docs)

                        t0 = time.perf_counter()
                        hits = hybrid_search(
                            q["query"],
                            pool,
                            auth_ids,
                            mode=search_mode,
                            document_ids=filters["document_ids"],
                            periods=filters["periods"],
                            note_numbers=filters["note_numbers"],
                            top_k=10,
                            db=db,
                            provider=provider,
                            reranker=reranker,
                            vector_index=v_index,
                        )
                        q_times.append((time.perf_counter() - t0) * 1000)

                        # Any target match in top 1 / 5 / 10
                        first_rank = None
                        for rank_i, hres in enumerate(hits, start=1):
                            if any(
                                _matches_target(hres.candidate, t, docs)
                                for t in targets
                            ):
                                first_rank = rank_i
                                break
                        if first_rank is not None:
                            mrr_sum += 1.0 / first_rank
                            if first_rank <= 1:
                                r1 += 1
                            if first_rank <= 5:
                                r5 += 1
                            if first_rank <= 10:
                                r10 += 1

                        if all(
                            any(
                                _matches_target(hres.candidate, t, docs)
                                for hres in hits[:5]
                            )
                            for t in targets
                        ):
                            all_req5 += 1
                        if all(
                            any(
                                _matches_target(hres.candidate, t, docs)
                                for hres in hits[:10]
                            )
                            for t in targets
                        ):
                            all_req10 += 1

                        for hres in hits[:5]:
                            total_top5 += 1
                            if hres.candidate.document_id not in allowed_target_docs:
                                wrong_doc_hits += 1
                            if (
                                wanted_periods
                                and hres.candidate.period
                                and hres.candidate.period not in wanted_periods
                            ):
                                wrong_period_hits += 1

                    n = len(qs)
                    mode_reports[mode] = {
                        "available": True,
                        "queries": n,
                        "recall_at_1": round(r1 / n, 4),
                        "recall_at_5": round(r5 / n, 4),
                        "recall_at_10": round(r10 / n, 4),
                        "all_required_recall_at_5": round(all_req5 / n, 4),
                        "all_required_recall_at_10": round(all_req10 / n, 4),
                        "mrr": round(mrr_sum / n, 4),
                        "wrong_doc_rate_top5": round(
                            wrong_doc_hits / max(1, total_top5), 4
                        ),
                        "wrong_period_rate_top5": round(
                            wrong_period_hits / max(1, total_top5), 4
                        ),
                        "avg_query_ms": round(sum(q_times) / n, 2),
                    }

            client.app.state.engine.dispose()

    summary = {
        "embedding_model": provider.model_version
        if provider.available
        else "unavailable",
        "reranker_model": reranker.model_version
        if reranker.available
        else "unavailable",
        "vector_index_build_ms": index_ms,
        "peak_working_set_mb": _peak_working_set_mb(),
        "modes": mode_reports,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Run Phase 16C retrieval ablation benchmark."
    )
    parser.add_argument("--out", help="Optional --out JSON path")
    args = parser.parse_args()
    rep = evaluate_retrieval(Path(args.out) if args.out else None)
    print(json.dumps(rep, indent=2), flush=True)
