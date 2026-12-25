# Phase 16C Evaluation & Retrieval Benchmark

## Independence & Filing Scope

- **Developer-visible benchmarks** (`dev_questions.jsonl` and `retrieval_eval.jsonl`) were authored exclusively against Phase 15–16B development filings under `datasets/reports/` (`apple-10k.pdf`, `microsoft-2025.pdf`, `walmart-2025.pdf`, `jnj-2024.pdf`, `exxonmobil-2024.pdf`, `jpmorgan-2024.pdf`, `infosys-2025.pdf`) plus deterministic synthetic multi-filing fixtures generated in `run_dev.py`.
- **Reserved blind evaluation filings** (`Coca-Cola`, `Caterpillar`, `Novartis`) were NOT inspected or used in any development or evaluation script.
- **Historical benchmarks** (Apple v1/v2, multi-company, cell replay audit, Phase 16A/16B suites) remain unchanged.

## Suites

1. `run_dev.py` (`dev_questions.jsonl`, 28 items):
   - Cross-company monetary differences, reversed differences, explicit-denominator percentage differences, margin comparisons in percentage points, ratio differences, YoY growth differences, cross-company footnote comparisons, cross-company narrative comparisons, same-company separate-filing comparisons, mixed reporting scales, and 10 compatibility/refusal scenarios (`USD` vs `INR`, `US GAAP` vs `IFRS`, consolidated vs standalone, unspecified basis, conflicting same-period filings, omitted percentage denominator, unselected company, missing period, ambiguous prompt).
2. `run_retrieval_eval.py` (`retrieval_eval.jsonl`, 16 queries):
   - Compares `structured`, `bm25`, `dense` (`BAAI/bge-small-en-v1.5` quantized ONNX), `hybrid` (BM25 + Dense RRF), `hybrid_rerank` (`Xenova/ms-marco-MiniLM-L-6-v2`), `structured_hybrid`, and `structured_hybrid_rerank` across `Recall@1`, `Recall@5`, `Recall@10`, `All-Required Recall`, `MRR`, `Wrong-Doc Rate`, `Wrong-Period Rate`, query latency, and peak working-set memory.
