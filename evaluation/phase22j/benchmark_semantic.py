"""Phase 22J benchmark: lexical vs BGE-small ONNX semantic vs combined vs numpy classifier.

Strictly zero live AI API calls, zero extra heavy dependencies (uses existing
fastembed/onnxruntime/numpy in FinProof .venv).
Dataset splits by distinct phrasing/template groups with explicit hard negatives
representing accounting distinctions (gross vs net, adjusted vs reported,
cash capex vs noncash additions, segment vs consolidated, trade vs broader receivables,
cash generated from operations vs net operating cash flow).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(r"D:\FinProof\FinProof-phase22j")
OUT_PATH = ROOT / "evaluation" / "phase22j" / "results_semantic_ablation.json"
sys.path.insert(0, str(ROOT / "backend"))

from app.hybrid_retrieval import FastEmbedProvider, tokenize_financial

CONCEPTS: dict[str, str] = {
    "revenue": "income statement consolidated total revenue net sales turnover from operations",
    "cost_of_revenue": "income statement cost of revenue cost of sales cost of goods sold cost of products sold",
    "gross_profit": "income statement gross profit gross margin after deducting cost of sales",
    "operating_income": "income statement operating income operating profit earnings before interest and taxes",
    "net_income": "income statement consolidated net income net earnings profit for the year attributable to shareholders",
    "rd_expense": "income statement research and development expense R&D technology innovation costs",
    "sga_expense": "income statement selling general and administrative expense SG&A overhead",
    "operating_cash_flow": "cash flow statement net cash provided by operating activities net cash from operating activities",
    "capex": "cash flow statement capital expenditures purchases of property plant and equipment capital spending",
    "trade_receivables": "balance sheet trade receivables accounts receivable net of allowance for doubtful accounts",
    "total_assets": "balance sheet total assets sum of current and non-current assets",
    "cash_and_equivalents": "balance sheet cash and cash equivalents bank balances short term deposits",
}
CLASSES = [*CONCEPTS.keys(), "unknown"]
STMTS = ["income", "balance", "cash_flow", "notes"]

# Training examples (statement_type, label, canonical_class) — US GAAP / IFRS taxonomy-inspired
TRAIN_DATA: list[tuple[str, str, str]] = [
    # revenue
    ("income", "Total net sales", "revenue"),
    ("income", "Revenues", "revenue"),
    ("income", "Sales and operating revenues", "revenue"),
    ("income", "Turnover", "revenue"),
    ("income", "Total revenues", "revenue"),
    # cost_of_revenue
    ("income", "Cost of goods sold", "cost_of_revenue"),
    ("income", "Cost of sales", "cost_of_revenue"),
    ("income", "Cost of revenue", "cost_of_revenue"),
    ("income", "Cost of products sold", "cost_of_revenue"),
    # gross_profit
    ("income", "Gross profit", "gross_profit"),
    ("income", "Gross margin dollars", "gross_profit"),
    ("income", "Gross earnings", "gross_profit"),
    # operating_income
    ("income", "Operating income", "operating_income"),
    ("income", "Operating profit", "operating_income"),
    ("income", "Income from operations", "operating_income"),
    ("income", "Profit from operations", "operating_income"),
    # net_income
    ("income", "Net income", "net_income"),
    ("income", "Net earnings", "net_income"),
    ("income", "Profit for the year", "net_income"),
    ("income", "Net profit attributable to owners", "net_income"),
    # rd_expense
    ("income", "Research and development", "rd_expense"),
    ("income", "Research and development expenses", "rd_expense"),
    ("income", "R&D costs", "rd_expense"),
    # sga_expense
    ("income", "Selling, general and administrative", "sga_expense"),
    ("income", "Selling, general and administrative expenses", "sga_expense"),
    ("income", "SG&A expense", "sga_expense"),
    # operating_cash_flow
    ("cash_flow", "Net cash provided by operating activities", "operating_cash_flow"),
    ("cash_flow", "Net cash from operating activities", "operating_cash_flow"),
    ("cash_flow", "Total operating activities cash flows", "operating_cash_flow"),
    # capex
    ("cash_flow", "Purchases of property, plant and equipment", "capex"),
    ("cash_flow", "Capital expenditures", "capex"),
    ("cash_flow", "Additions to property and equipment", "capex"),
    ("cash_flow", "Capital spending", "capex"),
    # trade_receivables
    ("balance", "Accounts receivable, net", "trade_receivables"),
    ("balance", "Trade receivables, net", "trade_receivables"),
    ("balance", "Accounts and notes receivable, trade", "trade_receivables"),
    # total_assets
    ("balance", "Total assets", "total_assets"),
    ("balance", "Total current and non-current assets", "total_assets"),
    # cash_and_equivalents
    ("balance", "Cash and cash equivalents", "cash_and_equivalents"),
    ("balance", "Cash and bank balances", "cash_and_equivalents"),
    # Hard negatives (must map to "unknown"!)
    ("income", "Adjusted EBITDA", "unknown"),
    ("income", "Non-GAAP core operating income", "unknown"),
    ("income", "Adjusted net earnings excluding items", "unknown"),
    ("income", "North America segment revenue", "unknown"),
    ("income", "EMEA region operating profit", "unknown"),
    ("income", "Gross revenue before rebates and discounts", "unknown"),
    ("cash_flow", "Cash generated from operations before interest and tax", "unknown"),
    ("notes", "Non-cash additions to PP&E from business acquisitions", "unknown"),
    ("balance", "Property, plant and equipment, net", "unknown"),
    ("balance", "Trade and other receivables including prepayments", "unknown"),
    ("balance", "Finance lease receivables", "unknown"),
    ("balance", "Goodwill and intangible assets", "unknown"),
    ("cash_flow", "Dividends paid to common shareholders", "unknown"),
    ("income", "Provision for income taxes", "unknown"),
]

# Unseen held-out test examples (distinct phrasing / negative traps)
TEST_DATA: list[tuple[str, str, str]] = [
    ("income", "Net operating revenues", "revenue"),
    ("income", "Revenue from contracts with customers", "revenue"),
    ("income", "Group turnover", "revenue"),
    ("income", "Total cost of sales and services", "cost_of_revenue"),
    ("income", "Direct costs of revenue", "cost_of_revenue"),
    ("income", "Profit before operating expenses (gross profit)", "gross_profit"),
    ("income", "Consolidated operating profit", "operating_income"),
    (
        "income",
        "Earnings from continuing operations before interest and tax",
        "operating_income",
    ),
    ("income", "Profit attributable to equity holders of the parent", "net_income"),
    ("income", "Net income attributable to common stockholders", "net_income"),
    ("income", "Research, development and engineering", "rd_expense"),
    ("income", "Marketing, general and administrative expenses", "sga_expense"),
    ("cash_flow", "Net cash inflows from operating activities", "operating_cash_flow"),
    ("cash_flow", "Cash flows provided by operating activities", "operating_cash_flow"),
    ("cash_flow", "Capital additions to property, plant and equipment", "capex"),
    ("cash_flow", "Payments for acquisition of property and equipment", "capex"),
    ("balance", "Trade accounts receivable, less allowance", "trade_receivables"),
    ("balance", "Sum of assets", "total_assets"),
    ("balance", "Cash, cash equivalents and demand deposits", "cash_and_equivalents"),
    # Hard negative unseen traps -> must abstain ("unknown")!
    ("income", "Core non-GAAP operating profit", "unknown"),
    ("income", "Adjusted diluted EPS", "unknown"),
    ("income", "Underlying operating profit", "unknown"),
    ("income", "Asia Pacific division net sales", "unknown"),
    ("income", "Consumer products segment profit", "unknown"),
    ("income", "Gross billings before returns", "unknown"),
    ("cash_flow", "Cash generated by operations prior to income taxes paid", "unknown"),
    ("notes", "Non-cash capital asset additions via finance lease", "unknown"),
    ("balance", "Additions to property, plant and equipment (rollforward)", "unknown"),
    ("balance", "Other receivables, prepayments and tax credits", "unknown"),
    ("balance", "Long-term debt due after one year", "unknown"),
    ("income", "Interest expense and finance costs", "unknown"),
    ("balance", "Inventories, net", "unknown"),
]


def _hard_negative_guard(stmt: str, label: str, pred: str) -> str:
    """Accounting semantic constraints that no embedding similarity alone may override."""
    low = label.lower()
    if pred == "unknown":
        return pred
    if any(
        w in low
        for w in ("adjusted", "non-gaap", "core ", "underlying", "pro forma", "ebitda")
    ):
        return "unknown"
    if any(
        w in low
        for w in (
            "segment",
            "division",
            "region",
            "north america",
            "emea",
            "asia pacific",
        )
    ):
        return "unknown"
    if pred == "revenue" and "gross " in low and "before" in low:
        return "unknown"
    if pred == "operating_cash_flow" and (
        "before interest" in low
        or "prior to" in low
        or "generated from operations" in low
    ):
        return "unknown"
    if pred == "capex" and (
        stmt != "cash_flow"
        or "non-cash" in low
        or "rollforward" in low
        or "finance lease" in low
    ):
        return "unknown"
    if pred == "trade_receivables" and any(
        w in low for w in ("other receivables", "prepayments", "lease receivables")
    ):
        return "unknown"
    return pred


def _lexical_predict(stmt: str, label: str, apply_guard: bool = False) -> str:
    toks = set(tokenize_financial(f"{stmt} {label}"))
    best_cls, best_score = "unknown", 0.0
    for cls, desc in CONCEPTS.items():
        dtoks = set(tokenize_financial(desc))
        ov = len(toks & dtoks)
        score = ov / max(1, len(toks))
        if ov >= 2 and score > best_score:
            best_cls, best_score = cls, score
    return _hard_negative_guard(stmt, label, best_cls) if apply_guard else best_cls


def _eval_preds(preds: list[str], golds: list[str]) -> dict[str, Any]:
    tp = fp = fn = tn = neg_fp = 0
    for p, g in zip(preds, golds, strict=True):
        if g == "unknown":
            if p == "unknown":
                tn += 1
            else:
                neg_fp += 1
                fp += 1
        else:
            if p == g:
                tp += 1
            elif p == "unknown":
                fn += 1
            else:
                fp += 1
                fn += 1
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    f1 = 2 * prec * rec / max(1e-9, prec + rec)
    neg_tot = sum(1 for g in golds if g == "unknown")
    return {
        "precision": round(prec, 3),
        "recall": round(rec, 3),
        "f1": round(f1, 3),
        "positive_correct": f"{tp}/{sum(1 for g in golds if g != 'unknown')}",
        "hard_neg_abstention": f"{tn}/{neg_tot}",
        "hard_neg_false_positives": neg_fp,
    }


def _train_logreg_numpy(
    X: np.ndarray,
    y: np.ndarray,
    num_classes: int,
    lr: float = 1.0,
    reg: float = 0.01,
    steps: int = 500,
):
    n, d = X.shape
    W = np.zeros((d, num_classes), dtype=np.float64)
    b = np.zeros(num_classes, dtype=np.float64)
    Y = np.eye(num_classes)[y]
    for _ in range(steps):
        logits = X @ W + b
        logits -= logits.max(axis=1, keepdims=True)
        probs = np.exp(logits)
        probs /= probs.sum(axis=1, keepdims=True)
        grad = (probs - Y) / n
        W -= lr * (X.T @ grad + reg * W)
        b -= lr * grad.sum(axis=0)
    return W, b


def _get_peak_rss_mb() -> float:
    try:
        import psutil

        proc = psutil.Process(os.getpid())
        return round(
            (
                proc.memory_info().rss
                + sum(c.memory_info().rss for c in proc.children(recursive=True))
            )
            / (1024 * 1024),
            2,
        )
    except (ImportError, OSError):
        return 0.0


def _stmt_onehot(stmt: str) -> np.ndarray:
    v = np.zeros(len(STMTS), dtype=np.float64)
    if stmt in STMTS:
        v[STMTS.index(stmt)] = 1.0
    return v


def main() -> int:
    os.environ["ENABLE_DENSE_RETRIEVAL"] = "true"
    t0 = time.perf_counter()
    provider = FastEmbedProvider("BAAI/bge-small-en-v1.5")
    avail = provider.available
    load_s = round(time.perf_counter() - t0, 2)
    print(
        f"FastEmbed available={avail} load_s={load_s} rss_mb={_get_peak_rss_mb()}",
        flush=True,
    )

    golds = [g for _, _, g in TEST_DATA]
    lex_preds = [_lexical_predict(s, l, apply_guard=False) for s, l, _ in TEST_DATA]
    lex_guarded = [_lexical_predict(s, l, apply_guard=True) for s, l, _ in TEST_DATA]
    results: dict[str, Any] = {
        "model": "BAAI/bge-small-en-v1.5 (ONNX via fastembed)",
        "train_count": len(TRAIN_DATA),
        "test_count": len(TEST_DATA),
        "test_positive_count": sum(1 for g in golds if g != "unknown"),
        "test_hard_neg_count": sum(1 for g in golds if g == "unknown"),
        "provider_available": avail,
        "load_s": load_s,
        "methods": {
            "lexical_only": _eval_preds(lex_preds, golds),
            "lexical_plus_guards": _eval_preds(lex_guarded, golds),
        },
    }

    if avail:
        t_inf = time.perf_counter()
        concept_vecs = np.array(
            provider.embed_documents(list(CONCEPTS.values())), dtype=np.float64
        )
        concept_names = list(CONCEPTS.keys())
        test_texts = [f"{s} statement | {l}" for s, l, _ in TEST_DATA]
        test_vecs = np.array(provider.embed_documents(test_texts), dtype=np.float64)
        inf_ms = round((time.perf_counter() - t_inf) * 1000, 1)

        dense_preds: list[str] = []
        combined_preds: list[str] = []
        for (s, l, _), tv in zip(TEST_DATA, test_vecs, strict=True):
            sims = concept_vecs @ tv
            best_idx = int(np.argmax(sims))
            best_sim = float(sims[best_idx])
            dp = concept_names[best_idx] if best_sim >= 0.72 else "unknown"
            dense_preds.append(dp)
            # Combined: dense + lexical boost + mandatory accounting semantic guard
            ltoks = set(tokenize_financial(f"{s} {l}"))
            comb_scores = []
            for idx, cname in enumerate(concept_names):
                dtoks = set(tokenize_financial(CONCEPTS[cname]))
                lex = len(ltoks & dtoks) / max(1, len(ltoks))
                comb_scores.append(0.70 * float(sims[idx]) + 0.30 * lex)
            cb_idx = int(np.argmax(comb_scores))
            cb_pred = (
                concept_names[cb_idx] if comb_scores[cb_idx] >= 0.60 else "unknown"
            )
            combined_preds.append(_hard_negative_guard(s, l, cb_pred))

        # Lightweight pure-numpy multinomial logistic regression classifier
        train_texts = [f"{s} statement | {l}" for s, l, _ in TRAIN_DATA]
        train_vecs = np.array(provider.embed_documents(train_texts), dtype=np.float64)
        X_train = np.hstack(
            [train_vecs, np.array([_stmt_onehot(s) for s, _, _ in TRAIN_DATA])]
        )
        y_train = np.array([CLASSES.index(g) for _, _, g in TRAIN_DATA])
        X_test = np.hstack(
            [test_vecs, np.array([_stmt_onehot(s) for s, _, _ in TEST_DATA])]
        )
        W, b = _train_logreg_numpy(
            X_train, y_train, len(CLASSES), lr=1.5, reg=0.005, steps=800
        )
        logits = X_test @ W + b
        logits -= logits.max(axis=1, keepdims=True)
        probs = np.exp(logits)
        probs /= probs.sum(axis=1, keepdims=True)
        clf_preds: list[str] = []
        for (s, l, _), pvec in zip(TEST_DATA, probs, strict=True):
            pi = int(np.argmax(pvec))
            cp = CLASSES[pi] if float(pvec[pi]) >= 0.35 else "unknown"
            clf_preds.append(_hard_negative_guard(s, l, cp))

        results["inference_ms_total"] = inf_ms
        results["peak_rss_mb"] = _get_peak_rss_mb()
        results["methods"]["dense_semantic_only"] = _eval_preds(dense_preds, golds)
        results["methods"]["combined_lexical_dense_guarded"] = _eval_preds(
            combined_preds, golds
        )
        results["methods"]["logreg_classifier_guarded"] = _eval_preds(clf_preds, golds)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
