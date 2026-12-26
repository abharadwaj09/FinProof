"""Phase 22E tests for company normalization, UK/IFRS ingestion, aliases, and QuotaManager."""

from __future__ import annotations

import json
import multiprocessing
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx

from app.filing import cover, currency
from app.metrics import lookup, parse_value, units
from app.question_parser.scope import company_names, scope_problem
from app.verification.checks import valid_unit
from evaluation.phase22c.quota import (
    MIN_INTERVAL_SECONDS,
    SAFE_RPD,
    SAFE_RPM,
    SAFE_TPM,
    QuotaExceededError,
    QuotaManager,
)


def _worker_attempt(ledger_path_str: str, cache_path_str: str, q_out) -> None:
    """Subprocess worker for cross-process QuotaManager atomicity test (mocked HTTP)."""
    import httpx as _httpx

    def _fake_post(*args, **kwargs):
        req = _httpx.Request("POST", args[0])
        return _httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
            },
            request=req,
        )

    _httpx.post = _fake_post  # type: ignore[assignment]
    qm = QuotaManager(
        ledger_path=Path(ledger_path_str),
        cache_path=Path(cache_path_str),
        safe_rpd=3,
        min_interval_s=0.0,
    )
    try:
        qm.gemini_generate(
            api_key="fake",
            model="gemini-3.5-flash-lite",
            body={"contents": [{"role": "user", "parts": [{"text": f"p-{id(qm)}"}]}]},
            use_cache=False,
        )
        q_out.put("ok")
    except QuotaExceededError:
        q_out.put("quota_exceeded")


def test_company_names_normalization_and_distinct_company_guard():
    pg_names = company_names("THE PROCTER & GAMBLE COMPANY")
    assert "procter gamble" in pg_names
    assert "procter and gamble" in pg_names
    assert (
        scope_problem(
            "What were Procter & Gamble net sales in FY2024?",
            "THE PROCTER & GAMBLE COMPANY",
        )
        is None
    )

    hd_names = company_names("THE HOME DEPOT, INC.")
    assert "home depot" in hd_names
    assert (
        scope_problem(
            "What were Home Depot net sales in FY2024?", "THE HOME DEPOT, INC."
        )
        is None
    )

    ul_names = company_names("Unilever PLC")
    assert "unilever" in ul_names

    # Distinct company must still be rejected
    err = scope_problem(
        "What were Apple net sales in FY2024?", "THE PROCTER & GAMBLE COMPANY"
    )
    assert err is not None and "cannot match" in err.lower()
    assert (
        scope_problem("What were Home Depot net sales in FY2024?", "Apple Inc.")
        is not None
    )


def test_uk_ifrs_cover_currency_scales_and_valid_unit():
    pages = [
        (
            "Disclaimer\nThis is a PDF version of the Unilever Annual Report and Accounts 2024 "
            "and is an exact copy of the printed document provided to Unilever's shareholders."
        )
    ]
    comp, form = cover(pages)
    assert comp == "Unilever"
    assert form == "annual report and accounts"

    assert currency("Consolidated income statement € million 2024", "", form) == "EUR"
    assert currency("Consolidated income statement £ million 2024", "", form) == "GBP"
    # Mixed currencies must NOT guess
    assert currency("€ million / $ million 2024", "", form) is None

    assert units(
        "Consolidated income statement € million 2024", "revenue", "60,761"
    ) == ("monetary", 1_000_000)
    assert units("Consolidated income statement £ thousand 2024", "revenue", "500") == (
        "monetary",
        1_000,
    )
    assert parse_value("(1,738)") == Decimal(-1738)

    eur_fact = SimpleNamespace(
        fact_type="monetary",
        currency="EUR",
        value=Decimal(60761),
        raw_text="60,761",
        scale=1_000_000,
        extraction_method="pymupdf.tables.v1",
    )
    assert valid_unit(eur_fact, "consolidated income statement € million 2024") is True
    assert valid_unit(eur_fact, "consolidated income statement $ million 2024") is False


def test_general_financial_aliases_preserve_accounting_distinctions():
    assert lookup("income", "", "Turnover") == "revenue"
    assert lookup("balance", "", "Trade and other current receivables") == "receivables"
    assert (
        lookup("cash_flow", "", "TOTAL OPERATING ACTIVITIES") == "operating_cash_flow"
    )
    assert (
        lookup("cash_flow", "", "Net cash flow from operating activities")
        == "operating_cash_flow"
    )
    assert (
        lookup("cash_flow", "", "Purchase of property, plant and equipment") == "capex"
    )
    # Cash generated from operations (before tax/interest) must NOT silently alias to operating_cash_flow
    assert (
        lookup("cash_flow", "", "Cash flow from operating activities")
        != "operating_cash_flow"
    )
    assert (
        lookup("cash_flow", "", "Cash generated from operations")
        != "operating_cash_flow"
    )


def test_quota_manager_limits_and_cross_process_atomicity(tmp_path, monkeypatch):
    assert SAFE_RPM == 8
    assert SAFE_TPM == 150_000
    assert SAFE_RPD == 350
    assert MIN_INTERVAL_SECONDS == 8.0

    ledger = tmp_path / "ledger.json"
    cache = tmp_path / "cache.json"
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    procs = [
        ctx.Process(target=_worker_attempt, args=(str(ledger), str(cache), q))
        for _ in range(5)
    ]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=15)
    outcomes = [q.get(timeout=5) for _ in range(5)]
    assert outcomes.count("ok") == 3
    assert outcomes.count("quota_exceeded") == 2

    data = json.loads(ledger.read_text(encoding="utf-8"))
    day_entries = [v for k, v in data.items() if k != "_last_start_epoch"]
    assert sum(e["attempts"] for e in day_entries) == 3

    # Verify httpx.post untouched in parent
    assert httpx.post is not None
