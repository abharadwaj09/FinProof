"""Strictly rate-limited Gemini model comparison (Phase 22)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import httpx

from app.question_parser.llm import LLMParser, reset_circuit_breaker
from app.question_parser.rules import Catalog

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = Path(__file__).resolve().parent / "model_comparison.json"

MIN_INTERVAL_S = 5.5
_last_call = 0.0


def _load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _pace() -> None:
    global _last_call
    wait = MIN_INTERVAL_S - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def main() -> int:
    _load_env()
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        print("No LLM_API_KEY set; skipping live comparison.")
        return 0

    # Check exact available model IDs for gemini-4 / hydrogen / 3.8-flash
    r = httpx.get(
        "https://generativelanguage.googleapis.com/v1beta/models",
        headers={"x-goog-api-key": key},
        timeout=10.0,
    )
    all_models = []
    if r.status_code == 200:
        all_models = [
            m["name"].removeprefix("models/")
            for m in r.json().get("models", [])
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        ]
    hydrogen_matches = [
        m for m in all_models if "hydrogen" in m.lower() or "gemini-4" in m.lower()
    ]
    flash38_matches = [m for m in all_models if "3.8-flash" in m.lower()]
    print("Hydrogen / Gemini 4 matches:", hydrogen_matches, flush=True)
    print("Gemini 3.8 Flash matches:", flash38_matches, flush=True)

    catalog = Catalog(
        metrics=(
            "revenue",
            "operating_income",
            "research_and_development",
            "selling_general_administrative",
            "cash",
            "receivables",
            "current_liabilities",
        ),
        periods=("FY2024", "FY2023"),
    )
    cases = [
        {
            "id": "cmp-01",
            "question": "What was the company's top-line turnover in FY2024?",
            "expected_op": "lookup",
            "expected_metrics": {"revenue"},
            "expected_periods": {"FY2024"},
        },
        {
            "id": "cmp-02",
            "question": "What was the company's operating profit margin in FY2024?",
            "expected_op": "margin",
            "expected_metrics": {"operating_income", "revenue"},
            "expected_periods": {"FY2024"},
        },
        {
            "id": "cmp-03",
            "question": "By what percentage did operating profit grow from FY2023 to FY2024?",
            "expected_op": "percent_change",
            "expected_metrics": {"operating_income"},
            "expected_periods": {"FY2024", "FY2023"},
        },
        {
            "id": "cmp-04",
            "question": "What was the company's quick ratio in FY2024?",
            "expected_op": "multi_hop",
            "expected_metrics": {"cash", "receivables", "current_liabilities"},
            "expected_periods": {"FY2024"},
        },
    ]

    os.environ["LLM_PROVIDER"] = "gemini"
    os.environ["LLM_MIN_INTERVAL_SECONDS"] = str(MIN_INTERVAL_S)

    results: dict[str, dict] = {}
    total_requests = 0
    total_in = 0
    total_out = 0
    for model in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        reset_circuit_breaker()
        os.environ["LLM_MODEL"] = model
        rows = []
        ok_count = 0
        llm_accepted = 0
        latencies = []
        for c in cases:
            _pace()
            parser = LLMParser()
            parsed = parser.parse(c["question"], catalog)
            tr = parser.trace
            total_requests += 1 if tr.get("provider") == "gemini" else 0
            tin = int(tr.get("tokens_in") or 0)
            tout = int(tr.get("tokens_out") or 0)
            total_in += tin
            total_out += tout
            latencies.append(tr.get("parser_ms", 0))
            if tr.get("parser") == "llm":
                llm_accepted += 1
            op_ok = parsed.operation == c["expected_op"]
            met_ok = set(parsed.metrics) == c["expected_metrics"]
            per_ok = set(parsed.periods) == c["expected_periods"]
            all_ok = op_ok and met_ok and per_ok
            if all_ok:
                ok_count += 1
            rows.append(
                {
                    "id": c["id"],
                    "parser_used": tr.get("parser"),
                    "fallback": tr.get("fallback"),
                    "error": tr.get("error"),
                    "parser_ms": tr.get("parser_ms"),
                    "tokens_in": tin,
                    "tokens_out": tout,
                    "operation": parsed.operation,
                    "metrics": parsed.metrics,
                    "periods": parsed.periods,
                    "all_ok": all_ok,
                }
            )
            print(
                f"{model} {c['id']} parser={tr.get('parser')} ok={all_ok} ms={tr.get('parser_ms')} in={tin} out={tout} err={tr.get('error')}",
                flush=True,
            )
        results[model] = {
            "accuracy": f"{ok_count}/{len(cases)}",
            "llm_accepted": llm_accepted,
            "mean_ms": round(sum(latencies) / len(latencies), 1),
            "tokens_in": sum(r["tokens_in"] for r in rows),
            "tokens_out": sum(r["tokens_out"] for r in rows),
            "rows": rows,
        }

    # Optional single minimal access probe for gemini-3.8-flash (20 RPD quota)
    probe_38 = None
    if "gemini-3.8-flash" in all_models:
        _pace()
        total_requests += 1
        t0 = time.monotonic()
        resp = httpx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
            headers={"x-goog-api-key": key},
            json={
                "contents": [
                    {"role": "user", "parts": [{"text": 'Return JSON {"ok": true}'}]}
                ],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "maxOutputTokens": 32,
                    "temperature": 0,
                },
            },
            timeout=15.0,
        )
        ms = int((time.monotonic() - t0) * 1000)
        usage = resp.json().get("usageMetadata", {}) if resp.status_code == 200 else {}
        total_in += int(usage.get("promptTokenCount") or 0)
        total_out += int(usage.get("candidatesTokenCount") or 0)
        probe_38 = {
            "status": resp.status_code,
            "ms": ms,
            "usage": usage,
        }
        print("Probe gemini-3.8-flash:", probe_38, flush=True)

    payload = {
        "hydrogen_or_gemini4_models": hydrogen_matches,
        "gemini_38_flash_models": flash38_matches,
        "total_live_requests_in_script": total_requests,
        "total_tokens_in": total_in,
        "total_tokens_out": total_out,
        "models": results,
        "probe_gemini_3_8_flash": probe_38,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print("Saved", OUT_PATH, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
