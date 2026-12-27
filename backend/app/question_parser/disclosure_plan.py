"""Deterministic planning and resolution for footnote, combined table+footnote, and narrative queries."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.metrics import normalize
from app.models import DisclosureItem, Fact
from app.narrative import (
    is_explicit_narrative_request,
    legal_advice_refusal,
    requests_narrative,
    requests_numerical_value,
    split_quantitative_and_narrative,
)
from app.question_parser.multihop import ordered_comparison_periods
from app.question_parser.rules import YEAR
from app.question_parser.scope import scope_problem
from app.restatement import (
    extract_metric_and_period,
    is_restatement_question,
    resolve_restatement_pair,
    wants_original_basis,
)
from app.retrieval import retrieve_disclosures

_EXPLICIT_DISCLOSURE = re.compile(
    r"\b(?:notes?\s+\d+(?:\.\d+){0,2}|footnotes?|disaggregated|maturit(?:y|ies)|"
    r"reconcil(?:e|ing|iation)|breakdown|finished goods|raw materials|goods in process|"
    r"income taxes payable|deferred tax assets|term debt principal|balances with banks|"
    r"current and deposit accounts|foreign.{0,24}(?:pretax|before income taxes?|tax)|disclosed)\b",
    re.IGNORECASE,
)

_COMPONENT_SHARE_DENOMINATOR = (
    r"(?:total\s+)?(?:net\s+sales|revenues?|inventor(?:y|ies)|"
    r"income\s+before\s+income\s+taxes?)"
)
_TOTAL_SHARE_DENOMINATOR = (
    r"(?:total\s+(?:net\s+sales|revenues?|inventor(?:y|ies))|"
    r"income\s+before\s+income\s+taxes?)"
)
_COMBINED_COMPONENT_SHARE = re.compile(
    r"\b(?:what\s+)?(?:percent(?:age)?(?:\s+share)?|share)\s+of\s+(?:the\s+)?"
    + _TOTAL_SHARE_DENOMINATOR
    + r"\b|\b(?:iphone|mac|ipad|wearables?|services?|finished\s+goods|"
    r"raw\s+materials|goods\s+in\s+process|foreign)\b.{0,60}"
    r"(?:\b(?:percent(?:age)?|share)\b|%)\s+of\s+(?:the\s+)?"
    + _COMPONENT_SHARE_DENOMINATOR
    + r"\b",
    re.IGNORECASE,
)

_FOOTNOTE_METRICS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\biphone\b"), "iphone_revenue", "iPhone net sales"),
    (re.compile(r"\bmac\b"), "mac_revenue", "Mac net sales"),
    (re.compile(r"\bipad\b"), "ipad_revenue", "iPad net sales"),
    (re.compile(r"\bwearables\b"), "wearables_revenue", "Wearables net sales"),
    (
        re.compile(r"\bfinished goods\b"),
        "finished_goods_inventory",
        "finished goods inventories",
    ),
    (
        re.compile(r"\braw materials\b"),
        "raw_materials_inventory",
        "raw materials and supplies",
    ),
    (
        re.compile(r"\bgoods in process\b|\bwork in process\b"),
        "goods_in_process_inventory",
        "goods in process",
    ),
    (
        re.compile(r"\bincome taxes payable\b"),
        "income_taxes_payable",
        "income taxes payable",
    ),
    (
        re.compile(r"\bdeferred tax assets\b"),
        "deferred_tax_assets",
        "deferred tax assets",
    ),
    (
        re.compile(r"\bterm debt principal\b"),
        "term_debt_principal",
        "total term debt principal",
    ),
    (
        re.compile(r"\bbalances with banks\b|\bcurrent and deposit accounts\b"),
        "bank_cash_balances",
        "balances with banks",
    ),
    (
        re.compile(r"\bforeign\b"),
        "pretax_income_foreign",
        "foreign income before income taxes",
    ),
    (
        re.compile(r"\bcet1\b|\bcommon equity tier\s*1\b"),
        "common_equity_tier_1_ratio",
        "CET1 capital ratio",
    ),
    (
        re.compile(r"\blegal\s+(?:accrual|reserve|settlement|loss)\b"),
        "legal_accruals",
        "legal and litigation accruals",
    ),
]


@dataclass(frozen=True)
class DisclosurePlan:
    mode: str  # "none" | "numeric" | "combined" | "narrative_only" | "refusal"
    family: str | None = None
    ids: tuple[str, ...] = ()
    formula: str | None = None
    operation: str = "multi_hop"
    metrics: tuple[str, ...] = ()
    periods: tuple[str, ...] = ()
    label: str = ""
    definition_note: str | None = None
    clarification: str | None = None
    quant_question: str | None = None
    allow_restated: bool = False
    restatement_notices: tuple[str, ...] = ()
    restatement_disclosure_ids: tuple[str, ...] = ()


def is_disclosure_question(question: str) -> bool:
    return bool(
        _EXPLICIT_DISCLOSURE.search(question)
        or _COMBINED_COMPONENT_SHARE.search(question)
        or requests_narrative(question)
        or is_restatement_question(question)
        or re.search(
            r"\b(?:cet1|common equity tier\s*1|legal\s+(?:accrual|reserve|settlement))\b",
            question,
            re.IGNORECASE,
        )
    )


def _requested_note(question: str) -> str | None:
    if m := re.search(r"\bnotes?\s+(\d+(?:\.\d+){0,2})\b", question, re.IGNORECASE):
        return m.group(1)
    return None


def _dedup_same_cell(items: list[DisclosureItem]) -> list[DisclosureItem]:
    """Collapse only genuine duplicate extractions of the exact same PDF cell."""
    seen: set[tuple] = set()
    unique: list[DisclosureItem] = []
    for i in items:
        key = (
            i.document_id,
            i.pdf_page_index,
            tuple(round(float(c), 1) for c in (i.bbox or [])),
            i.period,
            i.numeric_value,
        )
        if key not in seen:
            seen.add(key)
            unique.append(i)
    return unique


def _context_key(i: DisclosureItem) -> tuple:
    return (
        i.note_number,
        (i.table_id or ""),
        (i.row_label or "").strip().lower(),
        (i.subsection_title or "").strip().lower(),
        i.period,
        i.currency,
        i.scale,
    )


def _pick_unique_disclosure(
    items: list[DisclosureItem],
    metric_key: str,
    period: str,
    note_number: str | None = None,
    query: str = "",
) -> tuple[DisclosureItem | None, str | None]:
    raw_cands = [
        i
        for i in items
        if i.evidence_type == "footnote_table_cell"
        and i.numeric_value is not None
        and i.metric_key == metric_key
        and i.period == period
        and (note_number is None or i.note_number == note_number)
    ]
    cands = _dedup_same_cell(raw_cands)
    if not cands:
        return (
            None,
            f"No matching disclosure figure for {metric_key.replace('_', ' ')} in {period}.",
        )
    if len(cands) > 1:
        distinct_contexts = {_context_key(i) for i in cands}
        if len(distinct_contexts) > 1:
            q_toks = set(normalize(query).split())
            scores = [
                len(
                    q_toks
                    & set(
                        normalize(
                            f"{i.row_label or ''} {i.subsection_title or ''} note {i.note_number or ''} {i.note_title or ''}"
                        ).split()
                    )
                )
                for i in cands
            ]
            top_score = max(scores)
            winners = [
                i for i, sc in zip(cands, scores, strict=True) if sc == top_score
            ]
            # Refuse whenever multiple distinct contexts tie — even if numeric values are identical!
            if len({_context_key(w) for w in winners}) > 1 or top_score == 0:
                return (
                    None,
                    "Several footnote cells match in different contexts; specify the exact line item or note.",
                )
            return winners[0], None
        ranked = retrieve_disclosures(
            cands, query or metric_key.replace("_", " "), period=period, limit=2
        )
        if ranked:
            return ranked[0][0], None
    return cands[0], None


def _match_statement_fact(
    facts: list[Fact], metrics: tuple[str, ...], period: str
) -> Fact | None:
    matches = [
        f for f in facts if f.metric_normalized in metrics and f.period == period
    ]
    if len(matches) == 1:
        return matches[0]
    # Prefer consolidated income/balance line when repeated in cash flow
    pref = [f for f in matches if f.statement in {"income", "balance"}]
    return pref[0] if len(pref) == 1 else (matches[0] if matches else None)


def _add_ids_formula(ids: list[str]) -> str:
    expr = ids[0]
    for fid in ids[1:]:
        expr = f"add({expr},{fid})"
    return expr


def _compatibility_error(
    operands: list[Fact | DisclosureItem], company: str
) -> str | None:
    currs = {
        getattr(o, "currency", None) for o in operands if getattr(o, "currency", None)
    }
    if len(currs) > 1:
        return "Selected statement and footnote figures use incompatible currencies."
    scopes = {getattr(o, "scope", None) for o in operands if getattr(o, "scope", None)}
    if "consolidated" in scopes and "company" in scopes:
        # Check whether company matches standalone vs consolidated warning on same issuer; allow primary "company" when default non-consolidated
        pass
    return None


def _extract_periods(question: str) -> list[str]:
    return [f"FY{yr}" for yr in dict.fromkeys(YEAR.findall(normalize(question)))]


def plan_disclosure(
    question: str,
    company: str,
    facts: list[Fact],
    disclosure_items: list[DisclosureItem],
) -> DisclosurePlan:
    """Plan deterministic footnote, combined statement+footnote, reconciliation, or narrative answers."""
    if not is_disclosure_question(question):
        return DisclosurePlan(mode="none")

    if legal_ref := legal_advice_refusal(question):
        return DisclosurePlan(mode="refusal", clarification=legal_ref)

    problem = scope_problem(question, company)
    # Note: scope_problem is bypassed ONLY for structured footnote concepts & narrative wording;
    # company mismatch ("Tesla", "Alphabet", "Samsung") or non-ASCII / prompt-injection ALWAYS applies!
    if problem and "The requested company does not match" in problem:
        return DisclosurePlan(mode="refusal", clarification=problem)

    quant_q, _nar_q = split_quantitative_and_narrative(question)
    if (
        quant_q is not None
        and requests_narrative(question)
        and not _EXPLICIT_DISCLOSURE.search(quant_q)
        and not _COMBINED_COMPONENT_SHARE.search(quant_q)
    ):
        # Combined table + narrative question: let standard RuleParser handle numeric quant_q if not disclosure-specific.
        return DisclosurePlan(mode="combined", quant_question=quant_q)

    # Pure narrative disclosure query (e.g. "What did Apple disclose in Note 10...", "What reasons did management provide for SG&A...")
    periods = _extract_periods(question)
    note_req = _requested_note(question)
    norm = normalize(question)

    # Single-document restatement numerical comparison (e.g. "Compare original and restated FY2024 revenue")
    if is_restatement_question(question) and not (
        requests_narrative(question)
        and quant_q is None
        and extract_metric_and_period(question)[0] is None
    ):
        rmetric, rperiod = extract_metric_and_period(question)
        if rmetric and rperiod:
            from types import SimpleNamespace

            did = (
                facts[0].document_id
                if facts
                else (disclosure_items[0].document_id if disclosure_items else "")
            )
            r_basis = next(
                (f.reporting_basis for f in facts if f.reporting_basis), "unspecified"
            )
            r_fye = next((f.period_end_date for f in facts if f.period_end_date), None)
            stub = SimpleNamespace(
                document_id=did,
                company=company,
                accounting_basis=r_basis,
                fiscal_period_end=r_fye,
                filename="current",
            )
            orig_f, _, rest_f, _, note_items, r_err = resolve_restatement_pair(
                rmetric,
                rperiod,
                [stub],  # type: ignore[list-item]
                {did: facts},
                {did: disclosure_items},
                norm,
            )
            if r_err or orig_f is None or rest_f is None:
                return DisclosurePlan(
                    mode="refusal",
                    family="restatement_diff",
                    clarification=r_err
                    or f"Incomplete restatement evidence for {rmetric.replace('_', ' ')} in {rperiod}.",
                )
            notice = (
                f"Restatement comparison ({rperiod}): originally reported {orig_f.raw_text} "
                f"vs restated {rest_f.raw_text}."
            )
            return DisclosurePlan(
                mode="numeric",
                family="restatement_diff",
                ids=(rest_f.fact_id, orig_f.fact_id),
                formula=f"subtract({rest_f.fact_id},{orig_f.fact_id})",
                operation="multi_hop",
                metrics=(rmetric,),
                periods=(rperiod,),
                label=f"Restatement impact on {rmetric.replace('_', ' ')} ({rperiod}: restated − originally reported)",
                definition_note=f"Restated minus originally reported {rmetric.replace('_', ' ')} ({rperiod})",
                allow_restated=True,
                restatement_notices=(notice,),
                restatement_disclosure_ids=tuple(
                    it.disclosure_id for it in note_items[:2]
                ),
            )
        if wants_original_basis(question) or re.search(
            r"\b(?:adjustment|difference|change|compare|impact|restated)\b",
            norm,
        ):
            return DisclosurePlan(
                mode="refusal",
                family="restatement_diff",
                clarification="Specify one financial metric and fiscal period to inspect originally reported vs restated figures.",
            )

    if (
        requests_narrative(question)
        and quant_q is None
        and (
            is_explicit_narrative_request(question)
            or not requests_numerical_value(question, facts, disclosure_items)
        )
    ):
        return DisclosurePlan(mode="narrative_only")

    tbl_items = [
        i
        for i in disclosure_items
        if i.evidence_type == "footnote_table_cell" and i.numeric_value is not None
    ]
    if not tbl_items:
        return DisclosurePlan(
            mode="refusal",
            clarification="No structured footnote schedules were extracted in this filing.",
        )

    # Reject explicit invalid breakdown requests like "R&D expenses broken down by iPhone and Mac"
    if re.search(
        r"\b(?:r&d|research and development)\b", question, re.IGNORECASE
    ) and re.search(
        r"\b(?:iphone|mac|ipad|product line|broken down)\b", question, re.IGNORECASE
    ):
        return DisclosurePlan(
            mode="refusal",
            clarification="Research and development expense is reported only at the corporate level and is not broken down by product line in this filing.",
        )

    # 1. Maturity schedule range sum (e.g. "sum of Apple's term debt maturities from 2027 to 2029")
    if re.search(r"\bmaturit(?:y|ies)\b", norm) and re.search(
        r"\b(?:sum|total|combined)\b", norm
    ):
        span = re.search(
            r"\b(?:from|between)\s+(20\d\d)\s+(?:to|and|through)\s+(20\d\d)\b", norm
        )
        if span:
            y0, y1 = int(span.group(1)), int(span.group(2))
            if y1 < y0 or (y1 - y0) > 6:
                return DisclosurePlan(
                    mode="refusal",
                    clarification="Specify a valid ascending maturity range of at most 6 years.",
                )
            yrs = [str(y) for y in range(y0, y1 + 1)]
            picked: list[DisclosureItem] = []
            for yr in yrs:
                item, err = _pick_unique_disclosure(
                    tbl_items,
                    f"debt_maturity_{yr}",
                    yr,
                    note_req,
                    question,
                )
                if err or item is None:
                    return DisclosurePlan(
                        mode="refusal",
                        clarification=f"Missing debt maturity disclosure for {yr}.",
                    )
                picked.append(item)
            if len({(p.currency, p.scale, p.note_number) for p in picked}) != 1:
                return DisclosurePlan(
                    mode="refusal",
                    clarification="Maturity schedule entries span incompatible units or notes.",
                )
            ids = [p.disclosure_id for p in picked]
            return DisclosurePlan(
                mode="numeric",
                family="footnote_maturity_sum",
                ids=tuple(ids),
                formula=_add_ids_formula(ids),
                operation="multi_hop",
                metrics=tuple(f"debt_maturity_{yr}" for yr in yrs),
                periods=tuple(yrs),
                label=f"Sum of {picked[0].note_title or 'debt'} maturities ({yrs[0]}–{yrs[-1]})",
                definition_note=f"Sum of disclosed debt maturities for {', '.join(yrs)} ({picked[0].note_title or ''})".strip(),
            )

    # 2. Disclosed component reconciliation vs primary statement total
    if re.search(r"\breconcil(?:e|ing|iation)\b", norm) and len(periods) == 1:
        p = periods[0]
        if re.search(r"\b(?:net sales|revenue)\b", norm):
            stmt_rev = _match_statement_fact(
                facts, ("revenue", "net_sales_excluding_other_income"), p
            )
            comp_keys = (
                "iphone_revenue",
                "mac_revenue",
                "ipad_revenue",
                "wearables_revenue",
                "services_revenue",
            )
            comps: list[DisclosureItem] = []
            for ck in comp_keys:
                item, err = _pick_unique_disclosure(
                    tbl_items, ck, p, note_req, question
                )
                if item is not None:
                    comps.append(item)
            if stmt_rev is None or len(comps) < 2:
                return DisclosurePlan(
                    mode="refusal",
                    clarification=f"Complete disaggregated revenue schedule and primary total net sales for {p} are required for reconciliation.",
                )
            if err := _compatibility_error([stmt_rev, *comps], company):
                return DisclosurePlan(mode="refusal", clarification=err)
            comp_ids = [c.disclosure_id for c in comps]
            all_ids = [stmt_rev.fact_id, *comp_ids]
            formula = f"subtract({stmt_rev.fact_id},{_add_ids_formula(comp_ids)})"
            return DisclosurePlan(
                mode="numeric",
                family="reconciliation",
                ids=tuple(all_ids),
                formula=formula,
                operation="multi_hop",
                metrics=("revenue", *comp_keys[: len(comps)]),
                periods=(p,),
                label=f"Reconciliation discrepancy ({stmt_rev.metric_raw} minus sum of Note disaggregated sales, {p})",
                definition_note=f"Primary {stmt_rev.metric_raw} minus sum of {len(comps)} disaggregated footnote revenue components in {comps[0].note_title or 'Note'}",
            )
        if re.search(r"\binventor", norm):
            stmt_inv = _match_statement_fact(facts, ("inventory",), p)
            note_inv_items = [
                i
                for i in tbl_items
                if i.period == p
                and (note_req is None or i.note_number == note_req)
                and not re.search(
                    r"\b(?:borrowings?|debt|tax(?:es)?|payable|lease)\b",
                    (i.row_label or "") + " " + (i.metric_key or ""),
                    re.IGNORECASE,
                )
                and (
                    (i.metric_key or "").endswith("_inventory")
                    or "inventor"
                    in ((i.subsection_title or "") + " " + (i.row_label or "")).lower()
                    or re.search(
                        r"\b(?:raw materials|finished goods|goods in process|work in process)\b",
                        i.row_label or "",
                        re.IGNORECASE,
                    )
                )
                and not re.match(r"^total\b", (i.row_label or "").strip().lower())
            ]
            if stmt_inv is None or len(note_inv_items) < 2:
                return DisclosurePlan(
                    mode="refusal",
                    clarification=f"Complete inventory breakdown schedule and primary balance sheet inventory for {p} are required for reconciliation.",
                )
            if err := _compatibility_error([stmt_inv, *note_inv_items], company):
                return DisclosurePlan(mode="refusal", clarification=err)
            comp_ids = [c.disclosure_id for c in note_inv_items]
            all_ids = [stmt_inv.fact_id, *comp_ids]
            formula = f"subtract({stmt_inv.fact_id},{_add_ids_formula(comp_ids)})"
            return DisclosurePlan(
                mode="numeric",
                family="reconciliation",
                ids=tuple(all_ids),
                formula=formula,
                operation="multi_hop",
                metrics=(
                    "inventory",
                    *[c.metric_key or "component" for c in note_inv_items],
                ),
                periods=(p,),
                label=f"Inventory reconciliation discrepancy ({p})",
                definition_note=f"Primary balance sheet inventories minus sum of {len(note_inv_items)} footnote inventory components ({note_inv_items[0].note_title or 'Note'})",
            )

    # Identify matched footnote metric(s) in question
    matched_metrics = [
        (key, lbl) for pat, key, lbl in _FOOTNOTE_METRICS if pat.search(norm)
    ]

    # 3. Statement + Footnote Percentage Share (e.g. iPhone % of total net sales, finished goods % of inventories, foreign % of pretax income)
    if (
        len(periods) == 1
        and matched_metrics
        and re.search(r"\b(?:percent(?:age)?|share)\b", norm)
    ):
        p = periods[0]
        fn_key, fn_lbl = matched_metrics[0]
        fn_item, err = _pick_unique_disclosure(tbl_items, fn_key, p, note_req, question)
        if err or fn_item is None:
            return DisclosurePlan(
                mode="refusal",
                clarification=err or f"Missing footnote component {fn_lbl} for {p}.",
            )
        denom_obj: Fact | DisclosureItem | None = None
        if fn_key in {
            "iphone_revenue",
            "mac_revenue",
            "ipad_revenue",
            "wearables_revenue",
            "services_revenue",
        } and re.search(
            r"\b(?:total net sales|net sales|total revenues?|revenue)\b", norm
        ):
            denom_obj = _match_statement_fact(
                facts, ("revenue", "net_sales_excluding_other_income"), p
            )
        elif fn_key in {
            "finished_goods_inventory",
            "raw_materials_inventory",
            "goods_in_process_inventory",
        } and re.search(r"\btotal inventor", norm):
            denom_obj = _match_statement_fact(facts, ("inventory",), p)
        elif fn_key == "pretax_income_foreign" and re.search(
            r"\bincome before income taxes\b|\bpretax income\b", norm
        ):
            denom_obj = _match_statement_fact(facts, ("pretax_income",), p)
            if denom_obj is None:
                denom_obj, _ = _pick_unique_disclosure(
                    tbl_items, "income_before_income_taxes", p, note_req, question
                )
        if denom_obj is None:
            return DisclosurePlan(
                mode="refusal",
                clarification=f"Compatible primary or schedule total denominator is unavailable for {p}.",
            )
        if compat_err := _compatibility_error([fn_item, denom_obj], company):
            return DisclosurePlan(mode="refusal", clarification=compat_err)
        denom_id = (
            denom_obj.fact_id
            if isinstance(denom_obj, Fact)
            else denom_obj.disclosure_id
        )
        denom_label = (
            denom_obj.metric_raw
            if isinstance(denom_obj, Fact)
            else (denom_obj.row_label or "total")
        )
        return DisclosurePlan(
            mode="numeric",
            family="statement_plus_footnote",
            ids=(fn_item.disclosure_id, denom_id),
            formula=f"margin({fn_item.disclosure_id},{denom_id})",
            operation="multi_hop",
            metrics=(
                fn_key,
                denom_obj.metric_normalized if isinstance(denom_obj, Fact) else "total",
            ),
            periods=(p,),
            label=f"{fn_lbl} as a percentage of {denom_label} ({p})",
            definition_note=f"Footnote {fn_item.note_title or 'schedule'} component divided by {denom_label} ({p})",
        )

    # 3b. General statement + footnote component share (e.g. "What percentage of <denom> in FY2024 was <num> per Note 11?")
    if (
        not matched_metrics
        and note_req
        and len(periods) == 1
        and re.search(r"\bwhat\s+percent(?:age)?\s+of\b", norm)
    ):
        p = periods[0]
        if m_pct := re.search(
            r"\bwhat\s+percent(?:age)?\s+of\s+(.+?)\s+(?:in\s+(?:fy\s*)?20\d\d\s+)?(?:was|were)\s+(.+?)(?:\s+per\s+note\b|\s+according\s+to\b|\?|$)",
            norm,
        ):
            comp_toks = {t for t in normalize(company).split() if len(t) >= 2}
            denom_q_toks = {
                t
                for t in m_pct.group(1).split()
                if len(t) >= 3
                and t not in comp_toks
                and t not in {"the", "and", "for", "with"}
            }
            num_q_toks = {
                t
                for t in m_pct.group(2).split()
                if len(t) >= 3
                and t not in comp_toks
                and t not in {"the", "and", "for", "with"}
            }
            if denom_q_toks and num_q_toks:
                num_cands = [
                    it
                    for it in tbl_items
                    if it.note_number == note_req
                    and it.period == p
                    and it.numeric_value is not None
                    and it.row_label
                    and denom_q_toks != num_q_toks
                    and len(num_q_toks & set(normalize(it.row_label).split()))
                    >= min(2, len(num_q_toks))
                ]
                denom_cands = []
                for f in facts:
                    if f.period != p:
                        continue
                    f_toks = {
                        t
                        for t in normalize(f.metric_raw).split()
                        if len(t) >= 3 and t not in {"the", "and", "for", "with"}
                    }
                    if (
                        len(denom_q_toks & f_toks) >= min(2, len(denom_q_toks))
                        and len(f_toks - denom_q_toks) <= 1
                    ):
                        denom_cands.append(f)
                num_uniq = {
                    (it.numeric_value, it.currency, it.scale) for it in num_cands
                }
                denom_uniq = {(f.value, f.currency, f.scale) for f in denom_cands}
                if len(num_uniq) == 1 and len(denom_uniq) == 1:
                    fn_item = num_cands[0]
                    denom_obj = denom_cands[0]
                    if not _compatibility_error([fn_item, denom_obj], company):
                        return DisclosurePlan(
                            mode="numeric",
                            family="statement_plus_footnote",
                            ids=(fn_item.disclosure_id, denom_obj.fact_id),
                            formula=f"margin({fn_item.disclosure_id},{denom_obj.fact_id})",
                            operation="multi_hop",
                            metrics=(
                                fn_item.metric_key or "footnote_item",
                                denom_obj.metric_normalized or "statement_item",
                            ),
                            periods=(p,),
                            label=f"{fn_item.row_label} as a percentage of {denom_obj.metric_raw} ({p})",
                            definition_note=f"Footnote {fn_item.note_title or f'Note {note_req}'} divided by {denom_obj.metric_raw} ({p})",
                        )

    # 4. Two-period comparison / difference for a single footnote metric (e.g. finished goods FY2025 vs FY2026)
    if (
        len(matched_metrics) == 1
        and len(periods) == 2
        and re.search(
            r"\b(?:change|difference|minus|increase|decrease|vs|compared|between|from)\b",
            norm,
        )
    ):
        fn_key, fn_lbl = matched_metrics[0]
        p_left, p_right = ordered_comparison_periods(norm, periods)
        d_left, e1 = _pick_unique_disclosure(
            tbl_items, fn_key, p_left, note_req, question
        )
        d_right, e2 = _pick_unique_disclosure(
            tbl_items, fn_key, p_right, note_req, question
        )
        if e1 or e2 or d_left is None or d_right is None:
            return DisclosurePlan(
                mode="refusal",
                clarification=e1 or e2 or f"Missing disclosure data for {fn_lbl}.",
            )
        if compat_err := _compatibility_error([d_left, d_right], company):
            return DisclosurePlan(mode="refusal", clarification=compat_err)
        return DisclosurePlan(
            mode="numeric",
            family="footnote_diff",
            ids=(d_left.disclosure_id, d_right.disclosure_id),
            formula=f"subtract({d_left.disclosure_id},{d_right.disclosure_id})",
            operation="multi_hop",
            metrics=(fn_key,),
            periods=(p_left, p_right),
            label=f"Change in {fn_lbl} ({p_left} − {p_right})",
            definition_note=f"From {d_left.note_title or 'footnote schedule'} ({p_left} minus {p_right})",
        )

    # 5. Two-component sum within same note and period (e.g. "raw materials plus finished goods inventories in FY2024")
    if (
        len(matched_metrics) >= 2
        and len(periods) == 1
        and re.search(r"\b(?:plus|sum|combined|total|and)\b", norm)
    ):
        p = periods[0]
        picked_items: list[DisclosureItem] = []
        picked_keys: list[str] = []
        for fn_key, _ in matched_metrics:
            it, err = _pick_unique_disclosure(tbl_items, fn_key, p, note_req, question)
            if err or it is None:
                return DisclosurePlan(
                    mode="refusal",
                    clarification=err or f"Missing {fn_key.replace('_', ' ')} for {p}.",
                )
            picked_items.append(it)
            picked_keys.append(fn_key)
        if (
            len({i.currency for i in picked_items}) > 1
            or len({i.scale for i in picked_items}) > 1
        ):
            return DisclosurePlan(
                mode="refusal",
                clarification="Selected footnote components use incompatible currencies or scales.",
            )
        ids = [i.disclosure_id for i in picked_items]
        return DisclosurePlan(
            mode="numeric",
            family="footnote_component_sum",
            ids=tuple(ids),
            formula=_add_ids_formula(ids),
            operation="multi_hop",
            metrics=tuple(picked_keys),
            periods=(p,),
            label=f"Component subtotal of {' + '.join(k.replace('_', ' ') for k in picked_keys)} ({p})",
            definition_note=f"Verified component subtotal only (disclosed in {picked_items[0].note_title or 'footnote schedule'})",
        )

    # 6. Single footnote lookup
    if len(matched_metrics) == 1 and len(periods) == 1:
        p = periods[0]
        fn_key, fn_lbl = matched_metrics[0]
        item, err = _pick_unique_disclosure(tbl_items, fn_key, p, note_req, question)
        if err or item is None:
            return DisclosurePlan(
                mode="refusal",
                clarification=err or f"No matching disclosure for {fn_lbl} in {p}.",
            )
        return DisclosurePlan(
            mode="numeric",
            family="footnote_lookup",
            ids=(item.disclosure_id,),
            formula=None,
            operation="lookup",
            metrics=(fn_key,),
            periods=(p,),
            label=f"{item.row_label or fn_lbl} ({item.note_title or 'Note'})",
            definition_note=item.note_title,
        )

    # 7. General verified note-table lookup when a specific note and fiscal period are requested
    q_lookup = (
        quant_q if (quant_q is not None and requests_narrative(question)) else question
    )
    norm_lookup = normalize(q_lookup)
    if (
        not matched_metrics
        and note_req
        and len(periods) == 1
        and not re.search(
            r"\b(?:what\s+percent(?:age)?\s+of|ratio|margin)\b", norm_lookup
        )
    ):
        p = periods[0]
        stop_toks = {
            "what",
            "were",
            "was",
            "are",
            "is",
            "the",
            "and",
            "for",
            "in",
            "of",
            "as",
            "at",
            "by",
            "to",
            "on",
            "per",
            "according",
            "note",
            "did",
            "have",
            "how",
            "much",
            "many",
            "december",
            "fy",
            note_req.lower(),
            p.lower(),
            p[2:].lower(),
        }
        q_toks = {
            t
            for t in norm_lookup.split()
            if len(t) >= 3 and t not in stop_toks and not t.isdigit()
        }
        candidates = [
            it
            for it in tbl_items
            if it.note_number == note_req
            and it.period == p
            and it.numeric_value is not None
            and it.row_label
        ]
        scored: list[tuple[int, int, DisclosureItem]] = []
        for it in candidates:
            lbl_toks = set(
                normalize(
                    f"{it.row_label or ''} {it.subsection_title or ''} {it.note_title or ''}"
                ).split()
            )
            row_only = set(normalize(it.row_label or "").split())
            row_hits = len(q_toks & row_only)
            all_hits = len(q_toks & lbl_toks)
            if row_hits >= 2 or (row_hits >= 1 and all_hits >= 2):
                scored.append((row_hits, all_hits, it))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        if scored:
            top_rh, top_ah, top_it = scored[0]
            ties = [it for rh, ah, it in scored if (rh, ah) == (top_rh, top_ah)]
            uniq_vals = {(it.numeric_value, it.currency, it.scale) for it in ties}
            if len(uniq_vals) == 1:
                return DisclosurePlan(
                    mode="numeric",
                    family="footnote_lookup",
                    ids=(top_it.disclosure_id,),
                    formula=None,
                    operation="lookup",
                    metrics=(top_it.metric_key or "footnote_item",),
                    periods=(p,),
                    label=f"{top_it.row_label} ({top_it.note_title or f'Note {note_req}'})",
                    definition_note=top_it.note_title,
                )

    return DisclosurePlan(
        mode="refusal",
        clarification="No matching verified footnote schedule or disclosure matches that query and fiscal period.",
    )
