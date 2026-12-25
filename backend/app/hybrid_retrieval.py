"""Production structured-first sparse + dense hybrid retrieval with RRF and optional reranking."""

from __future__ import annotations

import logging
import math
import os
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from hashlib import sha256
from threading import Lock
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import DisclosureItem, Document, EvidenceEmbedding, Fact

logger = logging.getLogger(__name__)

_DEFAULT_EMBED_MODEL = "BAAI/bge-small-en-v1.5"
_DEFAULT_RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "are",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "with",
        "from",
        "into",
        "that",
        "this",
        "these",
        "those",
        "did",
        "does",
        "about",
        "how",
        "why",
        "between",
        "compare",
        "compared",
        "versus",
        "vs",
        "reported",
        "fiscal",
        "year",
    }
)

_SYNONYM_EXPANSIONS: list[tuple[re.Pattern[str], tuple[str, ...]]] = [
    (
        re.compile(
            r"\b(?:net sales|sales to customers|revenue from operations|total revenue)\b"
        ),
        ("revenue", "sales"),
    ),
    (
        re.compile(r"\b(?:net earnings|profit for the year)\b"),
        ("net", "income", "earnings"),
    ),
    (re.compile(r"\br\s*&\s*d\b"), ("research", "development")),
    (re.compile(r"\bsg\s*&\s*a\b"), ("selling", "general", "administrative")),
    (re.compile(r"\bcapex\b"), ("capital", "expenditures", "property", "equipment")),
    (re.compile(r"\bfcf\b"), ("free", "cash", "flow")),
    (
        re.compile(r"\boperating cash flow\b"),
        ("cash", "generated", "operating", "activities"),
    ),
    (re.compile(r"\bincome taxes\b|\btax provision\b"), ("income", "tax", "taxes")),
]


def tokenize_financial(text: str) -> list[str]:
    """Tokenize financial prose & tables with controlled metric synonym expansion."""
    low = text.lower()
    raw_tokens = [
        t
        for t in re.findall(r"[a-z]+|\d+(?:\.\d+)?", low)
        if len(t) > 1 and t not in _STOP_WORDS
    ]
    expanded = list(raw_tokens)
    for pattern, extra in _SYNONYM_EXPANSIONS:
        if pattern.search(low):
            expanded.extend(extra)
    return expanded


@dataclass(frozen=True)
class Candidate:
    evidence_id: str
    evidence_kind: str  # "fact" | "disclosure"
    document_id: str
    company: str
    period: str | None
    currency: str | None
    scope: str | None
    reporting_basis: str | None
    source_section: str | None
    note_number: str | None
    metric: str | None
    text: str
    pdf_page_index: int
    printed_page_number: int | None
    payload: Any = field(repr=False, compare=False)


@dataclass(frozen=True)
class RetrievalResult:
    candidate: Candidate
    score: float
    sparse_rank: int | None
    dense_rank: int | None
    rerank_score: float | None = None


class EmbeddingProvider(Protocol):
    model_version: str
    available: bool

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class RerankerProvider(Protocol):
    model_version: str
    available: bool

    def rerank(self, query: str, texts: list[str]) -> list[float]: ...


class UnavailableEmbeddingProvider:
    model_version = "unavailable"
    available = False

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return []

    def embed_query(self, text: str) -> list[float]:
        return []


class FastEmbedProvider:
    """Lazy, fault-tolerant ONNX embedding provider using fastembed."""

    def __init__(self, model_name: str | None = None) -> None:
        self.model_version = model_name or os.getenv(
            "EMBEDDING_MODEL", _DEFAULT_EMBED_MODEL
        )
        self._lock = Lock()
        self._model = None
        self._failed = False

    @property
    def available(self) -> bool:
        if os.getenv("ENABLE_DENSE_RETRIEVAL", "true").strip().lower() in {
            "0",
            "false",
            "no",
            "off",
        }:
            return False
        return self._ensure_model() is not None

    def _ensure_model(self):
        if self._failed:
            return None
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None or self._failed:
                return self._model
            try:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(self.model_version)
                return self._model
            except Exception:  # noqa: BLE001 - degrade gracefully if offline/uninstalled
                logger.warning(
                    "Dense embedding provider %s unavailable; falling back to sparse BM25.",
                    self.model_version,
                )
                self._failed = True
                return None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._ensure_model()
        if model is None:
            return []
        try:
            return [
                _l2_normalize([float(x) for x in vec])
                for vec in model.embed(texts, batch_size=32)
            ]
        except Exception:  # noqa: BLE001
            self._failed = True
            return []

    def embed_query(self, text: str) -> list[float]:
        vecs = self.embed_documents([text])
        return vecs[0] if vecs else []


class FastEmbedReranker:
    """Bounded optional cross-encoder reranker."""

    def __init__(self, model_name: str | None = None) -> None:
        self.model_version = model_name or os.getenv(
            "RERANKER_MODEL", _DEFAULT_RERANK_MODEL
        )
        self._lock = Lock()
        self._model = None
        self._failed = False

    @property
    def available(self) -> bool:
        if os.getenv("ENABLE_RERANKER", "false").strip().lower() not in {
            "1",
            "true",
            "yes",
            "on",
        }:
            return False
        return self._ensure_model() is not None

    def _ensure_model(self):
        if self._failed:
            return None
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None or self._failed:
                return self._model
            try:
                from fastembed.rerank.cross_encoder import TextCrossEncoder

                self._model = TextCrossEncoder(self.model_version)
                return self._model
            except Exception:  # noqa: BLE001
                logger.warning("Reranker %s unavailable.", self.model_version)
                self._failed = True
                return None

    def rerank(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        model = self._ensure_model()
        if model is None:
            return [0.0] * len(texts)
        try:
            return [float(s) for s in model.rerank(query, texts)]
        except Exception:  # noqa: BLE001
            self._failed = True
            return [0.0] * len(texts)


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        return vec
    return [x / norm for x in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True))


def build_fact_candidate(doc: Document, fact: Fact) -> Candidate:
    section = fact.statement or "statement"
    metric = fact.metric_normalized or fact.metric_raw
    text = (
        f"{doc.company} | {fact.period} | {section} | {fact.metric_raw} | "
        f"{metric.replace('_', ' ')} | {fact.raw_text} {fact.currency or ''}"
    ).strip()
    return Candidate(
        evidence_id=fact.fact_id,
        evidence_kind="fact",
        document_id=doc.document_id,
        company=doc.company,
        period=fact.period,
        currency=fact.currency,
        scope=fact.scope,
        reporting_basis=fact.reporting_basis,
        source_section=fact.statement,
        note_number=None,
        metric=fact.metric_normalized,
        text=text,
        pdf_page_index=fact.pdf_page_index,
        printed_page_number=fact.printed_page_number,
        payload=fact,
    )


def build_disclosure_candidate(doc: Document, item: DisclosureItem) -> Candidate:
    parts = [
        doc.company,
        item.period or "",
        item.source_section or "",
        f"Note {item.note_number}" if item.note_number else "",
        item.note_title or "",
        item.subsection_title or "",
        item.row_label or "",
        item.metric_key.replace("_", " ") if item.metric_key else "",
        item.text,
    ]
    text = " | ".join(p for p in parts if p)
    return Candidate(
        evidence_id=item.disclosure_id,
        evidence_kind="disclosure",
        document_id=doc.document_id,
        company=doc.company,
        period=item.period,
        currency=item.currency or doc.currency,
        scope=item.scope or doc.reporting_scope,
        reporting_basis=doc.accounting_basis,
        source_section=item.source_section,
        note_number=item.note_number,
        metric=item.metric_key,
        text=text,
        pdf_page_index=item.pdf_page_index,
        printed_page_number=item.printed_page_number,
        payload=item,
    )


def filter_candidates(
    candidates: list[Candidate],
    authorized_document_ids: set[str],
    *,
    document_ids: set[str] | None = None,
    periods: set[str] | None = None,
    note_numbers: set[str] | None = None,
    source_sections: set[str] | None = None,
    evidence_kinds: set[str] | None = None,
    metrics: set[str] | None = None,
) -> list[Candidate]:
    """Structured metadata pre-filter enforcing strict document authorization."""
    allowed = (
        authorized_document_ids
        if document_ids is None
        else (authorized_document_ids & document_ids)
    )
    out: list[Candidate] = []
    for c in candidates:
        if c.document_id not in allowed:
            continue
        if evidence_kinds and c.evidence_kind not in evidence_kinds:
            continue
        if source_sections and c.source_section not in source_sections:
            continue
        if note_numbers and c.note_number not in note_numbers:
            continue
        if periods and c.period and c.period not in periods:
            continue
        if metrics and c.metric not in metrics:
            continue
        out.append(c)
    return out


def _bm25_scores(query: str, candidates: list[Candidate]) -> dict[str, float]:
    if not candidates:
        return {}
    q_tokens = tokenize_financial(query)
    if not q_tokens:
        return {c.evidence_id: 0.0 for c in candidates}
    doc_tfs = [Counter(tokenize_financial(c.text)) for c in candidates]
    n_docs = len(candidates)
    avg_len = sum(sum(tf.values()) for tf in doc_tfs) / max(1, n_docs)
    df: Counter[str] = Counter()
    for tf in doc_tfs:
        for tok in tf:
            df[tok] += 1
    q_set = set(q_tokens)
    k1 = 1.5
    b = 0.75
    scores: dict[str, float] = {}
    for cand, tf in zip(candidates, doc_tfs, strict=True):
        dl = sum(tf.values())
        if dl == 0:
            scores[cand.evidence_id] = 0.0
            continue
        s = 0.0
        for tok in q_set:
            if tok not in tf:
                continue
            idf = math.log(1.0 + (n_docs - df[tok] + 0.5) / (df[tok] + 0.5))
            f = tf[tok]
            s += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avg_len))
        scores[cand.evidence_id] = s
    return scores


def rrf_fuse(
    sparse_order: list[str],
    dense_order: list[str],
    *,
    k: int = 60,
    sparse_weight: float = 1.0,
    dense_weight: float = 1.0,
) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion over sparse & dense rankings, deterministic tie-breaking."""
    scores: dict[str, float] = Counter()
    for rank, eid in enumerate(sparse_order, start=1):
        scores[eid] += sparse_weight / (k + rank)
    for rank, eid in enumerate(dense_order, start=1):
        scores[eid] += dense_weight / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


class VectorIndex:
    """Bounded per-document vector cache synchronized with EvidenceEmbedding."""

    def __init__(self, max_docs: int = 32) -> None:
        self._max_docs = max(1, max_docs)
        self._lock = Lock()
        self._cache: OrderedDict[
            tuple[str, str], tuple[dict[str, str], dict[str, list[float]]]
        ] = OrderedDict()

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def remove_document(self, document_id: str) -> None:
        with self._lock:
            stale = [k for k in self._cache if k[0] == document_id]
            for k in stale:
                self._cache.pop(k, None)

    def document_vectors(
        self,
        document_id: str,
        candidates: list[Candidate],
        provider: EmbeddingProvider,
        db: Session | None = None,
    ) -> dict[str, list[float]]:
        if not candidates or not provider.available:
            return {}
        model_ver = provider.model_version
        cur_sigs = {
            c.evidence_id: f"{len(c.text)}:{sha256(c.text.encode()).hexdigest()[:12]}"
            for c in candidates
        }
        cache_key = (document_id, model_ver)
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                cached_sigs, cached_vecs = cached
                if all(cached_sigs.get(eid) == s for eid, s in cur_sigs.items()):
                    self._cache.move_to_end(cache_key)
                    return {
                        eid: cached_vecs[eid] for eid in cur_sigs if eid in cached_vecs
                    }

        vectors: dict[str, list[float]] = {}
        needed: list[Candidate] = []
        existing_count = 0
        if db is not None:
            rows = list(
                db.scalars(
                    select(EvidenceEmbedding).where(
                        EvidenceEmbedding.document_id == document_id,
                        EvidenceEmbedding.model_version == model_ver,
                    )
                )
            )
            by_id = {r.evidence_id: r.vector for r in rows}
            existing_count = len(by_id)
            for c in candidates:
                if c.evidence_id in by_id:
                    vectors[c.evidence_id] = by_id[c.evidence_id]
                else:
                    needed.append(c)
        else:
            needed = list(candidates)

        if needed:
            # Cap embedding count cleanly to protect memory/latency on huge filings;
            # prioritize facts, narrative disclosures, and semantically labelled footnote cells.
            max_items = int(os.getenv("HYBRID_MAX_VECTORS_PER_DOC", "500"))
            budget = max(0, max_items - existing_count)

            def _priority(c: Candidate) -> tuple[int, int]:
                if c.evidence_kind == "fact":
                    return (0 if c.metric else 1, len(c.text))
                pl = getattr(c, "payload", None)
                etype = getattr(pl, "evidence_type", "")
                if etype in {"mda_narrative", "footnote_narrative", "policy_narrative"}:
                    return (0, -len(c.text))
                if c.metric:
                    return (1, -len(c.text))
                return (2 if getattr(pl, "row_label", None) else 3, -len(c.text))

            target = sorted(needed, key=_priority)[:budget]
            embedded = (
                provider.embed_documents([c.text for c in target]) if target else []
            )
            if len(embedded) == len(target):
                for c, vec in zip(target, embedded, strict=True):
                    vectors[c.evidence_id] = vec
                if db is not None and target:
                    for c in target:
                        eid = f"{document_id}/{c.evidence_id}/{model_ver}"
                        db.merge(
                            EvidenceEmbedding(
                                embedding_id=eid,
                                document_id=document_id,
                                evidence_id=c.evidence_id,
                                evidence_kind=c.evidence_kind,
                                model_version=model_ver,
                                vector=vectors[c.evidence_id],
                            )
                        )
                    db.flush()

        with self._lock:
            prev_sigs, prev_vecs = self._cache.get(cache_key, ({}, {}))
            merged_sigs = {**prev_sigs, **cur_sigs}
            merged_vecs = {**prev_vecs, **vectors}
            self._cache[cache_key] = (merged_sigs, merged_vecs)
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self._max_docs:
                self._cache.popitem(last=False)
        return vectors


_DEFAULT_PROVIDER = FastEmbedProvider()
_DEFAULT_RERANKER = FastEmbedReranker()
_DEFAULT_INDEX = VectorIndex()


def get_vector_index() -> VectorIndex:
    return _DEFAULT_INDEX


def get_embedding_provider() -> EmbeddingProvider:
    return _DEFAULT_PROVIDER


def get_reranker() -> RerankerProvider:
    return _DEFAULT_RERANKER


def extract_query_filters(
    query: str, docs: list[Document]
) -> dict[str, set[str] | None]:
    """Derive deterministic structured metadata filters from an explicit query."""
    from .question_parser.cross_doc import _doc_aliases

    q_low = " ".join(re.findall(r"[a-z0-9.]+", query.lower()))
    years = {"FY" + y for y in re.findall(r"\b(?:fy\s*)?(20\d\d)\b", q_low)}
    notes = set(re.findall(r"\bnote\s+(\d+(?:\.\d+){0,2})\b", q_low))
    doc_ids: set[str] = set()
    for d in docs:
        for al in _doc_aliases(d):
            if re.search(rf"\b{re.escape(al)}\b", q_low):
                doc_ids.add(d.document_id)
                break
    return {
        "document_ids": doc_ids or None,
        "periods": years or None,
        "note_numbers": notes or None,
    }


def hybrid_search(
    query: str,
    candidates: list[Candidate],
    authorized_document_ids: set[str],
    *,
    mode: str = "hybrid",  # "structured" | "bm25" | "dense" | "hybrid" | "hybrid_rerank"
    document_ids: set[str] | None = None,
    periods: set[str] | None = None,
    note_numbers: set[str] | None = None,
    source_sections: set[str] | None = None,
    evidence_kinds: set[str] | None = None,
    metrics: set[str] | None = None,
    top_k: int = 8,
    db: Session | None = None,
    provider: EmbeddingProvider | None = None,
    reranker: RerankerProvider | None = None,
    vector_index: VectorIndex | None = None,
) -> list[RetrievalResult]:
    """Run structured filtering -> sparse BM25 + optional dense RRF -> optional rerank."""
    pool = filter_candidates(
        candidates,
        authorized_document_ids,
        document_ids=document_ids,
        periods=periods,
        note_numbers=note_numbers,
        source_sections=source_sections,
        evidence_kinds=evidence_kinds,
        metrics=metrics,
    )
    if not pool:
        return []
    if mode == "structured":
        return [
            RetrievalResult(candidate=c, score=1.0, sparse_rank=i + 1, dense_rank=None)
            for i, c in enumerate(pool[:top_k])
        ]

    by_id = {c.evidence_id: c for c in pool}
    sparse_scores = _bm25_scores(query, pool)
    sparse_order = sorted(by_id, key=lambda eid: (-sparse_scores[eid], eid))
    sparse_rank_map = {eid: idx + 1 for idx, eid in enumerate(sparse_order)}

    if mode == "bm25":
        return [
            RetrievalResult(
                candidate=by_id[eid],
                score=sparse_scores[eid],
                sparse_rank=sparse_rank_map[eid],
                dense_rank=None,
            )
            for eid in sparse_order[:top_k]
        ]

    emb = provider or _DEFAULT_PROVIDER
    idx_store = vector_index or _DEFAULT_INDEX
    dense_scores: dict[str, float] = {}
    if emb.available:
        q_vec = emb.embed_query(query)
        if q_vec:
            docs_grouped: dict[str, list[Candidate]] = {}
            for c in pool:
                docs_grouped.setdefault(c.document_id, []).append(c)
            all_vecs: dict[str, list[float]] = {}
            for did, doc_cands in docs_grouped.items():
                all_vecs.update(idx_store.document_vectors(did, doc_cands, emb, db=db))
            for eid, vec in all_vecs.items():
                if eid in by_id:
                    dense_scores[eid] = _cosine(q_vec, vec)

    dense_order = (
        sorted(dense_scores, key=lambda eid: (-dense_scores[eid], eid))
        if dense_scores
        else []
    )
    dense_rank_map = {eid: idx + 1 for idx, eid in enumerate(dense_order)}

    if mode == "dense":
        if not dense_order:
            return []
        return [
            RetrievalResult(
                candidate=by_id[eid],
                score=dense_scores[eid],
                sparse_rank=sparse_rank_map.get(eid),
                dense_rank=dense_rank_map[eid],
            )
            for eid in dense_order[:top_k]
        ]

    fused = (
        rrf_fuse(sparse_order, dense_order)
        if dense_order
        else [(eid, sparse_scores[eid]) for eid in sparse_order]
    )
    results = [
        RetrievalResult(
            candidate=by_id[eid],
            score=score,
            sparse_rank=sparse_rank_map.get(eid),
            dense_rank=dense_rank_map.get(eid),
        )
        for eid, score in fused
    ]

    if mode == "hybrid_rerank":
        rr = reranker or _DEFAULT_RERANKER
        if rr.available and len(results) > 1:
            rerank_n = min(len(results), max(top_k * 2, 12), 16)
            head = results[:rerank_n]
            rr_scores = rr.rerank(query, [r.candidate.text for r in head])
            rescored = sorted(
                zip(head, rr_scores, strict=True),
                key=lambda pair: (
                    -pair[1],
                    -pair[0].score,
                    pair[0].candidate.evidence_id,
                ),
            )
            results = [
                RetrievalResult(
                    candidate=r.candidate,
                    score=r.score,
                    sparse_rank=r.sparse_rank,
                    dense_rank=r.dense_rank,
                    rerank_score=s,
                )
                for r, s in rescored
            ] + results[rerank_n:]

    return results[:top_k]
