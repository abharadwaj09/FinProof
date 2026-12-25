"""Cross-document financial planning, compatibility checks, and independent semantic verification."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.metrics import normalize, taxonomy
from app.models import DisclosureItem, Document, Fact
from app.question_parser.disclosure_plan import _FOOTNOTE_METRICS
from app.question_parser.rules import NAMES, PHRASE, YEAR
from app.question_parser.scope import _LANGUAGE, _SUFFIX, company_names
from app.restatement import (
    collect_restatement_disclosures,
    is_restatement_question,
    resolve_restatement_pair,
    restatement_status_of,
    wants_original_basis,
)
from app.verification.checks import Check

_KNOWN_PRIMARY = set().union(*taxonomy.values())

_CONFLICTING_UNIT = re.compile(r"\b(?:usd|dollars?|inr|rupees?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class CrossDocOperand:
    fact_id: str
    fact: Fact
    doc: Document
    role: str


@dataclass(frozen=True)
class CrossDocPlan:
    mode: str  # "numeric" | "narrative" | "refusal"
    family: str
    operation: str  # "multi_hop" | "difference" | "percent_change" | "lookup"
    formula: str | None = None
    operands: tuple[CrossDocOperand, ...] = ()
    metrics: tuple[str, ...] = ()
    periods: tuple[str, ...] = ()
    label: str = ""
    definition_note: str | None = None
    clarification: str | None = None
    compatibility_notes: tuple[str, ...] = ()
    target_docs: tuple[Document, ...] = ()
    allow_restated: bool = False
    restatement_notices: tuple[str, ...] = ()
    restatement_disclosure_ids: tuple[str, ...] = ()


def _doc_aliases(doc: Document) -> set[str]:
    names = set(company_names(doc.company))
    norm_co = normalize(doc.company)
    if norm_co:
        names.add(norm_co)
    if "johnson" in norm_co:
        names.update({"johnson", "johnson johnson", "jnj", "j j"})
    if "exxon" in norm_co:
        names.update({"exxon", "exxonmobil", "exxon mobil"})
    if "jpmorgan" in norm_co or "jp morgan" in norm_co:
        names.update({"jpmorgan", "jp morgan", "jpmorgan chase", "jpm"})
    if "microsoft" in norm_co:
        names.update({"microsoft", "msft"})
    if "apple" in norm_co:
        names.update({"apple", "aapl"})
    if "walmart" in norm_co:
        names.update({"walmart", "wmt"})
    if "infosys" in norm_co:
        names.update({"infosys", "infy"})
    # Strip corporate suffixes to allow partial company names for synthetics (e.g. "Synth Corp" -> "synth")
    stripped = _SUFFIX.sub("", norm_co).strip()
    if stripped and len(stripped) >= 3:
        names.add(stripped)
        first = stripped.split()[0]
        if len(first) >= 4 and first not in {
            "inc",
            "corp",
            "company",
            "limited",
            "group",
        }:
            names.add(first)
    return {a for a in names if a}


def _find_company_mentions(
    question: str, docs: list[Document]
) -> list[tuple[int, str, list[Document]]]:
    """Return [(char_pos, alias, matching_docs)] ordered by first appearance in question."""
    text = normalize(question)
    alias_to_docs: dict[str, list[Document]] = {}
    for d in docs:
        for al in _doc_aliases(d):
            alias_to_docs.setdefault(al, [])
            if d not in alias_to_docs[al]:
                alias_to_docs[al].append(d)

    # Sort longest aliases first so "synth corp" beats "synth", "johnson johnson" beats "johnson"
    sorted_aliases = sorted(alias_to_docs, key=len, reverse=True)
    occupied: list[tuple[int, int]] = []
    hits: list[tuple[int, str, list[Document]]] = []
    for al in sorted_aliases:
        pat = re.compile(rf"\b{re.escape(al)}\b")
        for m in pat.finditer(text):
            start, end = m.span()
            if any(not (end <= s or start >= e) for s, e in occupied):
                continue
            occupied.append((start, end))
            hits.append((start, al, alias_to_docs[al]))
    hits.sort(key=lambda item: item[0])
    return hits


def _detect_unselected_company(question: str, docs: list[Document]) -> str | None:
    """Detect capitalized proper company references not matching any selected document."""
    known_tokens: set[str] = set()
    for d in docs:
        for al in _doc_aliases(d):
            known_tokens.update(al.split())

    # Known benchmark/external company names that must never fall back silently
    external_companies = {
        "apple",
        "microsoft",
        "walmart",
        "johnson",
        "exxonmobil",
        "exxon",
        "jpmorgan",
        "infosys",
        "alphabet",
        "google",
        "tesla",
        "amazon",
        "meta",
        "nvidia",
        "netflix",
        "samsung",
        "oracle",
        "adobe",
        "ibm",
        "intel",
        "boeing",
    }
    norm_q = normalize(question)
    for tok in external_companies:
        if re.search(rf"\b{tok}\b", norm_q) and tok not in known_tokens:
            return tok.title()

    for m in re.finditer(
        r"\b([A-Z][A-Za-z0-9&]{2,})(?:\s+(?:Inc|Corp|Corporation|Co|Limited|Ltd|LLC))?\b",
        question,
    ):
        raw = m.group(1)
        if re.fullmatch(r"FY\d{4}", raw, re.IGNORECASE):
            continue
        low = raw.lower()
        if low in known_tokens or low in _LANGUAGE:
            continue
        if low in {
            "what",
            "which",
            "when",
            "where",
            "compare",
            "between",
            "relative",
            "how",
            "both",
            "two",
            "all",
            "note",
            "notes",
            "combined",
            "total",
            "net",
            "gross",
            "operating",
            "current",
            "ratio",
            "margin",
            "growth",
            "percentage",
            "percent",
            "difference",
            "cash",
            "assets",
            "equity",
            "revenue",
            "revenues",
            "sales",
            "income",
            "inventories",
            "finished",
            "goods",
            "research",
            "development",
            "foreign",
            "us",
            "gaap",
            "ifrs",
            "usd",
            "inr",
            "points",
            "filings",
            "filing",
        }:
            continue
        # Only treat as external entity if explicitly possessive or preceded by entity preposition
        prefix = question[: m.start()]
        suffix = question[m.end() :]
        if suffix.startswith(("'s", "’s")) or re.search(
            r"\b(?:of|between|and|with|than|to)\s+$", prefix, re.IGNORECASE
        ):
            return raw
    return None


def _all_known_facts(
    doc: Document,
    facts_by_doc: dict[str, list[Fact]],
    disclosures_by_doc: dict[str, list[DisclosureItem]],
) -> list[Fact]:
    from app.disclosures import FootnoteFactProxy

    out: list[Fact] = [
        f for f in facts_by_doc.get(doc.document_id, []) if f.metric_normalized
    ]
    period_ends = {
        f.period: f.period_end_date
        for f in out
        if f.period and f.period_end_date is not None
    }
    seen_disc: set[tuple[str, str, str]] = set()
    for item in disclosures_by_doc.get(doc.document_id, []):
        if (
            item.evidence_type != "footnote_table_cell"
            or item.numeric_value is None
            or not item.metric_key
            or not item.period
        ):
            continue
        proxy = FootnoteFactProxy(
            item,
            doc.company,
            reporting_basis=doc.accounting_basis or "unspecified",
            period_end_date=period_ends.get(item.period) or doc.fiscal_period_end,
        )
        key = (item.metric_key, item.period, item.disclosure_id)
        if key not in seen_disc:
            seen_disc.add(key)
            out.append(proxy)  # type: ignore[arg-type]
    return out


def _detect_metrics(question: str) -> list[str]:
    text = normalize(question)
    found: list[tuple[int, int, str]] = []
    occupied: list[tuple[int, int]] = []

    # Check footnote metrics first when explicitly named (prevent "finished goods inventories"
    # from also matching the shorter substring "inventories" -> "inventory").
    for pat, metric, _ in _FOOTNOTE_METRICS:
        for m in pat.finditer(text):
            start, end = m.span()
            if "inventor" in metric:
                tail_m = re.match(r"\s+inventor(?:y|ies)\b", text[end:])
                if tail_m:
                    end += tail_m.end()
            elif "revenue" in metric:
                tail_m = re.match(r"\s+(?:net\s+sales|revenues?|sales)\b", text[end:])
                if tail_m:
                    end += tail_m.end()
            occupied.append((start, end))
            found.append((start, end, metric))

    # Check primary metric phrases on unoccupied spans
    for m in PHRASE.finditer(text):
        start, end = m.span()
        if any(not (end <= s or start >= e) for s, e in occupied):
            continue
        occupied.append((start, end))
        found.append((start, end, NAMES[m[0]]))

    # Explicit semantic ratios / margins
    if re.search(r"\bcurrent ratio\b", text):
        found.append(
            (
                text.find("current ratio"),
                text.find("current ratio") + 13,
                "__current_ratio__",
            )
        )
    if re.search(
        r"\bcash[- ]to[- ]total[- ]assets(?:\s+ratio)?\b|\bcash to assets\b", text
    ):
        found.append((0, 1, "__cash_to_assets__"))
    if re.search(r"\bdebt[- ]to[- ]equity\b", text):
        found.append((0, 1, "__debt_to_equity__"))
    found.sort(key=lambda x: x[0])
    out: list[str] = []
    for _, _, m in found:
        if m not in out:
            out.append(m)
    return out


def _resolve_metric_for_doc(
    metric: str,
    period: str,
    doc: Document,
    doc_facts: list[Fact],
    question_norm: str,
) -> tuple[Fact | None, str | None]:
    # Prefer net_sales_excluding_other_income ONLY when question says "net sales" and metric is revenue
    candidates_metric = [metric]
    if metric == "revenue":
        if "net sales" in question_norm:
            candidates_metric = [
                "net_sales_excluding_other_income",
                "revenue",
                "revenue_from_operations",
                "sales_and_other_operating_revenue",
            ]
        elif "revenue from operations" in question_norm:
            candidates_metric = ["revenue_from_operations", "revenue"]
        else:
            candidates_metric = [
                "revenue",
                "revenue_from_operations",
                "sales_and_other_operating_revenue",
            ]
    elif metric == "net_income":
        candidates_metric = ["net_income", "profit_for_the_year"]

    matches: list[Fact] = []
    for cand_m in candidates_metric:
        rows = [
            f for f in doc_facts if f.metric_normalized == cand_m and f.period == period
        ]
        if rows:
            matches = rows
            break
    if not matches:
        return None, f"No {metric.replace('_', ' ')} for {period} in {doc.company}."
    if len(matches) > 1:
        # Prefer primary statement fact over footnote if unambiguous, or consolidated over company
        primary = [
            f for f in matches if getattr(f, "source_kind", "statement") == "statement"
        ]
        if len(primary) == 1:
            matches = primary
        else:
            consolidated = [f for f in matches if f.scope == "consolidated"]
            if len(consolidated) == 1:
                matches = consolidated
            else:
                vals = {f.value * f.scale for f in matches}
                if len(vals) == 1:
                    matches = [matches[0]]
                else:
                    return (
                        None,
                        f"Multiple conflicting {metric.replace('_', ' ')} facts for {period} in {doc.company}.",
                    )
    return matches[0], None


def _resolve_metric_across_same_company_filings(
    metric: str,
    period: str,
    company_docs: list[Document],
    facts_by_doc: dict[str, list[Fact]],
    disclosures_by_doc: dict[str, list[DisclosureItem]],
    question_norm: str,
    *,
    prefer_comparable_restatement: bool = False,
) -> tuple[Fact | None, Document | None, str | None, str | None, tuple[str, ...]]:
    found: list[tuple[Fact, Document]] = []
    for d in company_docs:
        dfacts = _all_known_facts(d, facts_by_doc, disclosures_by_doc)
        f, err = _resolve_metric_for_doc(metric, period, d, dfacts, question_norm)
        if f is not None:
            found.append((f, d))
        elif err and "Multiple conflicting" in err:
            return None, None, err, None, ()
    if not found:
        return (
            None,
            None,
            f"No {metric.replace('_', ' ')} for {period} across selected filings.",
            None,
            (),
        )
    if len(found) > 1:
        scaled_vals = {f.value * f.scale for f, _ in found}
        if len(scaled_vals) > 1:
            restated_hits = [
                (f, d) for f, d in found if restatement_status_of(f) == "restated"
            ]
            orig_hits = [
                (f, d) for f, d in found if restatement_status_of(f) != "restated"
            ]
            if prefer_comparable_restatement and len(restated_hits) == 1 and orig_hits:
                if wants_original_basis(question_norm):
                    return (
                        None,
                        None,
                        f"Cannot mix pre-restatement {period} figures with post-restatement growth figures without a comparable original series.",
                        None,
                        (),
                    )
                rf, rd = restated_hits[0]
                of, od = orig_hits[0]
                notes = collect_restatement_disclosures(
                    disclosures_by_doc, metric=metric, period=period
                )
                notice = (
                    f"Restatement adjustment applied for {period}: using restated "
                    f"{rf.raw_text} ({rd.filename}) instead of originally reported "
                    f"{of.raw_text} ({od.filename})."
                )
                return rf, rd, None, notice, tuple(n.disclosure_id for n in notes[:2])
            samples = ", ".join(f"{f.raw_text} ({d.filename})" for f, d in found)
            return (
                None,
                None,
                f"Conflicting {metric.replace('_', ' ')} values for {period} across selected filings: {samples}. Select a single filing or specify which filing to use.",
                None,
                (),
            )
    return found[0][0], found[0][1], None, None, ()


def _fiscal_year_end_notes(
    docs_and_facts: list[tuple[Document, Fact]],
) -> tuple[str, ...]:
    seen: list[tuple[str, str, str]] = []
    for doc, fact in docs_and_facts:
        end_dt = fact.period_end_date or doc.fiscal_period_end
        if end_dt is not None:
            item = (doc.company, fact.period, end_dt.isoformat())
            if item not in seen:
                seen.append(item)
    if (
        (len({(dt[5:]) for _, _, dt in seen}) > 1 or len({dt for _, _, dt in seen}) > 1)
        and len({d.document_id for d, _ in docs_and_facts}) > 1
        and len(seen) >= 2
    ):
        parts = [f"{co} {per} ended {dt}" for co, per, dt in seen]
        return (f"Fiscal year-end dates: {'; '.join(parts)}.",)
    return ()


def _compatibility_error(ops: list[CrossDocOperand], operation_kind: str) -> str | None:
    facts = [o.fact for o in ops]
    bases = {f.reporting_basis for f in facts}
    if len(bases) != 1 or any(
        b in {"unspecified", "disclosed", None, ""} for b in bases
    ):
        return (
            "Incompatible or unspecified accounting basis across selected filings "
            f"({', '.join(sorted(b or 'unspecified' for b in bases))})."
        )
    scopes = {f.scope for f in facts}
    if len(scopes) != 1:
        return (
            "Cannot compare figures across incompatible reporting scopes "
            f"({', '.join(sorted(scopes))})."
        )
    if operation_kind in {"abs_diff", "sum", "pct_diff"}:
        currencies = {f.currency for f in facts if f.currency}
        if len(currencies) > 1:
            return (
                "Incompatible reporting currencies "
                f"({', '.join(sorted(currencies))}); foreign-exchange conversion is unavailable."
            )
    return None


def plan_cross_document(
    question: str,
    docs: list[Document],
    facts_by_doc: dict[str, list[Fact]],
    disclosures_by_doc: dict[str, list[DisclosureItem]],
) -> CrossDocPlan:
    """Plan deterministic multi-document comparison or refuse unsafe/ambiguous queries."""
    from app.narrative import requests_narrative

    q_norm = normalize(question)

    # 1. Refuse explicit external/unselected company references before anything else.
    unselected = _detect_unselected_company(question, docs)
    if unselected:
        return CrossDocPlan(
            mode="refusal",
            family="cross_doc_refusal",
            operation="lookup",
            clarification=f"{unselected} is not among the selected documents. Add or select its filing first.",
        )

    mentions = _find_company_mentions(question, docs)
    # Collapse consecutive identical doc mentions if same company appears multiple times
    distinct_doc_groups: list[list[Document]] = []
    for _, _, mdocs in mentions:
        if not distinct_doc_groups or [
            d.document_id for d in distinct_doc_groups[-1]
        ] != [d.document_id for d in mdocs]:
            distinct_doc_groups.append(mdocs)

    distinct_companies = {d.company.strip().casefold() for d in docs}
    periods = ["FY" + y for y in YEAR.findall(q_norm)]
    metrics = _detect_metrics(question)

    # 2. Check cross-document narrative request ("Compare what Apple and Microsoft disclosed about ...")
    if requests_narrative(question) and (
        not metrics
        or "research_and_development" in metrics
        or "revenue" in metrics
        or len(metrics) <= 1
    ):
        # Target explicitly mentioned docs if present, else all selected docs
        targets: list[Document] = []
        for grp in distinct_doc_groups:
            for d in grp:
                if d not in targets:
                    targets.append(d)
        if not targets:
            targets = list(docs)
        return CrossDocPlan(
            mode="narrative",
            family="cross_doc_narrative",
            operation="lookup",
            metrics=tuple(metrics[:4]),
            periods=tuple(dict.fromkeys(periods)),
            label="Cross-document disclosure comparison",
            target_docs=tuple(targets),
        )

    # 3. Handle explicit same-company comparison across multiple selected filings
    same_company_docs = len(distinct_companies) == 1
    if same_company_docs and len(docs) >= 2:
        unique_periods = list(dict.fromkeys(periods))
        if (
            is_restatement_question(question)
            and len(unique_periods) == 1
            and len(metrics) == 1
            and not any(m.startswith("__") for m in metrics)
        ):
            p = unique_periods[0]
            f_orig, d_orig, f_rest, d_rest, r_notes, r_err = resolve_restatement_pair(
                metrics[0], p, docs, facts_by_doc, disclosures_by_doc, q_norm
            )
            if (
                r_err
                or f_orig is None
                or d_orig is None
                or f_rest is None
                or d_rest is None
            ):
                return CrossDocPlan(
                    mode="refusal",
                    family="restatement_diff",
                    operation="lookup",
                    clarification=r_err
                    or f"Incomplete restatement evidence for {metrics[0].replace('_', ' ')} in {p}.",
                )
            ops = [
                CrossDocOperand(f_rest.fact_id, f_rest, d_rest, "restated"),
                CrossDocOperand(f_orig.fact_id, f_orig, d_orig, "original"),
            ]
            compat_err = _compatibility_error(ops, "abs_diff")
            if compat_err:
                return CrossDocPlan(
                    mode="refusal",
                    family="restatement_diff",
                    operation="difference",
                    clarification=compat_err,
                )
            r_notice = (
                f"Restatement comparison ({p}): originally reported {f_orig.raw_text} "
                f"({d_orig.filename}) vs restated {f_rest.raw_text} ({d_rest.filename})."
            )
            return CrossDocPlan(
                mode="numeric",
                family="restatement_diff",
                operation="difference",
                formula=f"subtract({f_rest.fact_id},{f_orig.fact_id})",
                operands=tuple(ops),
                metrics=(metrics[0],),
                periods=(p,),
                label=f"{docs[0].company} {metrics[0].replace('_', ' ')} restatement adjustment ({p})",
                definition_note=f"Restated minus originally reported {metrics[0].replace('_', ' ')} ({p})",
                compatibility_notes=(
                    *_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
                    r_notice,
                ),
                allow_restated=True,
                restatement_notices=(r_notice,),
                restatement_disclosure_ids=tuple(n.disclosure_id for n in r_notes[:2]),
            )

        if (
            len(unique_periods) == 1
            and len(metrics) == 1
            and not any(m.startswith("__") for m in metrics)
        ):
            # Single-period lookup across multiple filings of same company -> check conflict!
            fact, doc, err, _, _ = _resolve_metric_across_same_company_filings(
                metrics[0],
                unique_periods[0],
                docs,
                facts_by_doc,
                disclosures_by_doc,
                q_norm,
            )
            if err:
                return CrossDocPlan(
                    mode="refusal",
                    family="same_company_conflict",
                    operation="lookup",
                    clarification=err,
                )
            assert fact is not None and doc is not None
            return CrossDocPlan(
                mode="numeric",
                family="same_company_lookup",
                operation="lookup",
                formula=None,
                operands=(CrossDocOperand(fact.fact_id, fact, doc, "lookup"),),
                metrics=(metrics[0],),
                periods=(unique_periods[0],),
                label=f"{doc.company} {metrics[0].replace('_', ' ')} ({unique_periods[0]})",
            )

        if len(unique_periods) == 2 and metrics:
            p1, p2 = unique_periods[0], unique_periods[1]
            is_margin = bool(re.search(r"\b(?:operating|gross|net)\s+margin\b", q_norm))
            is_growth = bool(re.search(r"\b(?:growth|percent(?:age)?)\b", q_norm))
            if is_margin and metrics[0] in {
                "gross_profit",
                "operating_income",
                "net_income",
            }:
                num_m = metrics[0]
                f_n1, d_n1, e1, rn1, rd1 = _resolve_metric_across_same_company_filings(
                    num_m,
                    p1,
                    docs,
                    facts_by_doc,
                    disclosures_by_doc,
                    q_norm,
                    prefer_comparable_restatement=True,
                )
                f_r1, d_r1, e2, rn2, rd2 = _resolve_metric_across_same_company_filings(
                    "revenue",
                    p1,
                    docs,
                    facts_by_doc,
                    disclosures_by_doc,
                    q_norm,
                    prefer_comparable_restatement=True,
                )
                f_n2, d_n2, e3, rn3, rd3 = _resolve_metric_across_same_company_filings(
                    num_m,
                    p2,
                    docs,
                    facts_by_doc,
                    disclosures_by_doc,
                    q_norm,
                    prefer_comparable_restatement=True,
                )
                f_r2, d_r2, e4, rn4, rd4 = _resolve_metric_across_same_company_filings(
                    "revenue",
                    p2,
                    docs,
                    facts_by_doc,
                    disclosures_by_doc,
                    q_norm,
                    prefer_comparable_restatement=True,
                )
                for err in (e1, e2, e3, e4):
                    if err:
                        return CrossDocPlan(
                            mode="refusal",
                            family="same_company_margin_pp",
                            operation="multi_hop",
                            clarification=err,
                        )
                assert (
                    f_n1 and f_r1 and f_n2 and f_r2 and d_n1 and d_r1 and d_n2 and d_r2
                )
                ops = [
                    CrossDocOperand(f_n1.fact_id, f_n1, d_n1, "numerator_1"),
                    CrossDocOperand(f_r1.fact_id, f_r1, d_r1, "denominator_1"),
                    CrossDocOperand(f_n2.fact_id, f_n2, d_n2, "numerator_2"),
                    CrossDocOperand(f_r2.fact_id, f_r2, d_r2, "denominator_2"),
                ]
                compat_err = _compatibility_error(ops, "margin_pp")
                if compat_err:
                    return CrossDocPlan(
                        mode="refusal",
                        family="same_company_margin_pp",
                        operation="multi_hop",
                        clarification=compat_err,
                    )
                r_notices = tuple(n for n in (rn1, rn2, rn3, rn4) if n)
                r_dids = tuple(dict.fromkeys([*rd1, *rd2, *rd3, *rd4]))
                return CrossDocPlan(
                    mode="numeric",
                    family="same_company_margin_pp",
                    operation="multi_hop",
                    formula=f"subtract(margin({f_n1.fact_id},{f_r1.fact_id}),margin({f_n2.fact_id},{f_r2.fact_id}))",
                    operands=tuple(ops),
                    metrics=(num_m, "revenue"),
                    periods=(p1, p2),
                    label=f"{docs[0].company} {num_m.replace('_', ' ')} margin change ({p1} vs {p2})",
                    definition_note="Margin difference expressed in percentage points across separate filings",
                    compatibility_notes=(
                        *_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
                        *r_notices,
                    ),
                    allow_restated=any(
                        restatement_status_of(o.fact) == "restated" for o in ops
                    ),
                    restatement_notices=r_notices,
                    restatement_disclosure_ids=r_dids,
                )

            f1, d1, e1, rn1, rd1 = _resolve_metric_across_same_company_filings(
                metrics[0],
                p1,
                docs,
                facts_by_doc,
                disclosures_by_doc,
                q_norm,
                prefer_comparable_restatement=True,
            )
            f2, d2, e2, rn2, rd2 = _resolve_metric_across_same_company_filings(
                metrics[0],
                p2,
                docs,
                facts_by_doc,
                disclosures_by_doc,
                q_norm,
                prefer_comparable_restatement=True,
            )
            for err in (e1, e2):
                if err:
                    return CrossDocPlan(
                        mode="refusal",
                        family="same_company_compare",
                        operation="multi_hop",
                        clarification=err,
                    )
            assert f1 and d1 and f2 and d2
            r_notices = tuple(n for n in (rn1, rn2) if n)
            r_dids = tuple(dict.fromkeys([*rd1, *rd2]))
            # If growth (from p_old to p_new), percent_change(new, old)
            if is_growth:
                new_f, new_d, old_f, old_d = (
                    (f1, d1, f2, d2) if p1 > p2 else (f2, d2, f1, d1)
                )
                ops = [
                    CrossDocOperand(new_f.fact_id, new_f, new_d, "new"),
                    CrossDocOperand(old_f.fact_id, old_f, old_d, "old"),
                ]
                compat_err = _compatibility_error(ops, "pct_diff")
                if compat_err:
                    return CrossDocPlan(
                        mode="refusal",
                        family="same_company_growth",
                        operation="percent_change",
                        clarification=compat_err,
                    )
                return CrossDocPlan(
                    mode="numeric",
                    family="same_company_growth",
                    operation="percent_change",
                    formula=f"percent_change({new_f.fact_id},{old_f.fact_id})",
                    operands=tuple(ops),
                    metrics=(metrics[0],),
                    periods=(new_f.period, old_f.period),
                    label=f"{docs[0].company} {metrics[0].replace('_', ' ')} growth ({old_f.period} to {new_f.period})",
                    compatibility_notes=(
                        *_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
                        *r_notices,
                    ),
                    allow_restated=any(
                        restatement_status_of(o.fact) == "restated" for o in ops
                    ),
                    restatement_notices=r_notices,
                    restatement_disclosure_ids=r_dids,
                )
            # Otherwise difference: left p1 - right p2
            ops = [
                CrossDocOperand(f1.fact_id, f1, d1, "left"),
                CrossDocOperand(f2.fact_id, f2, d2, "right"),
            ]
            compat_err = _compatibility_error(ops, "abs_diff")
            if compat_err:
                return CrossDocPlan(
                    mode="refusal",
                    family="same_company_diff",
                    operation="difference",
                    clarification=compat_err,
                )
            return CrossDocPlan(
                mode="numeric",
                family="same_company_diff",
                operation="difference",
                formula=f"subtract({f1.fact_id},{f2.fact_id})",
                operands=tuple(ops),
                metrics=(metrics[0],),
                periods=(p1, p2),
                label=f"{docs[0].company} {metrics[0].replace('_', ' ')} difference ({p1} vs {p2})",
                compatibility_notes=(
                    *_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
                    *r_notices,
                ),
                allow_restated=any(
                    restatement_status_of(o.fact) == "restated" for o in ops
                ),
                restatement_notices=r_notices,
                restatement_disclosure_ids=r_dids,
            )

    # 4. Pair companies and fiscal periods for cross-company / multi-doc comparison
    # Extract (doc, period) pairs in mention order using substring segments around mentions
    if len(distinct_doc_groups) == 1:
        only_group = distinct_doc_groups[0]
        if len(only_group) == 1 and not re.search(
            r"\b(?:both|each|across|two)\s+(?:filings?|reports?|documents?|companies)\b",
            q_norm,
        ):
            return CrossDocPlan(
                mode="delegate_single",
                family="single_doc_targeted",
                operation="lookup",
                target_docs=(only_group[0],),
            )
    if len(distinct_doc_groups) < 2:
        return CrossDocPlan(
            mode="refusal",
            family="cross_doc_ambiguous",
            operation="lookup",
            clarification="Specify which companies and fiscal years to compare across the selected filings.",
        )

    # Pair each of the first 2 distinct company groups with the fiscal period right near/inside its span
    doc_a_cands = distinct_doc_groups[0]
    doc_b_cands = distinct_doc_groups[1]
    if len(doc_a_cands) != 1 or len(doc_b_cands) != 1:
        return CrossDocPlan(
            mode="refusal",
            family="cross_doc_ambiguous",
            operation="lookup",
            clarification="Multiple filings match the same company; specify distinct filings or companies.",
        )
    doc_a, doc_b = doc_a_cands[0], doc_b_cands[0]

    # Match periods closest to each company mention
    m_positions = [
        (pos, mdocs)
        for pos, _, mdocs in mentions
        if mdocs in (doc_a_cands, doc_b_cands)
    ]
    pos_a = next((pos for pos, md in m_positions if md == doc_a_cands), 0)
    pos_b = next((pos for pos, md in m_positions if md == doc_b_cands), len(q_norm))

    year_hits = [("FY" + m.group(1), m.start()) for m in YEAR.finditer(q_norm)]
    if len(year_hits) >= 2:
        # Assign years occurring between pos_a and pos_b to A if near A, else closest
        p_a = min(year_hits, key=lambda yh: abs(yh[1] - pos_a))[0]
        remaining = [
            yh
            for yh in year_hits
            if yh[0] != p_a
            or yh[1] != min(year_hits, key=lambda yh2: abs(yh2[1] - pos_a))[1]
        ]
        p_b = min(remaining, key=lambda yh: abs(yh[1] - pos_b))[0]
    elif len(year_hits) == 1:
        # Allow a single shared period (e.g. FY2024 vs FY2024 across JNJ and ExxonMobil) ONLY if both docs contain that period!
        only_p = year_hits[0][0]
        p_a = p_b = only_p
    else:
        return CrossDocPlan(
            mode="refusal",
            family="cross_doc_missing_period",
            operation="lookup",
            clarification="Specify the fiscal year for each company you want to compare.",
        )

    if not metrics:
        return CrossDocPlan(
            mode="refusal",
            family="cross_doc_unsupported",
            operation="lookup",
            clarification="Specify a supported financial metric, margin, ratio, or growth comparison across the selected filings.",
        )

    dfacts_a = _all_known_facts(doc_a, facts_by_doc, disclosures_by_doc)
    dfacts_b = _all_known_facts(doc_b, facts_by_doc, disclosures_by_doc)

    # Check currency refusal if INR filing asked in USD
    for _, dfacts in ((doc_a, dfacts_a), (doc_b, dfacts_b)):
        if (
            any(f.currency == "INR" for f in dfacts)
            and _CONFLICTING_UNIT.search(q_norm)
            and "usd" in q_norm
            and not re.search(r"\b(?:ratio|margin)\b", q_norm)
        ):
            return CrossDocPlan(
                mode="refusal",
                family="currency_mismatch",
                operation="lookup",
                clarification="Selected filings report in incompatible currencies (USD vs INR); currency conversion is unavailable.",
            )

    # 4a. Ratio comparison (current ratio, cash-to-total-assets, debt-to-equity)
    if metrics[0] in {"__current_ratio__", "__cash_to_assets__", "__debt_to_equity__"}:
        kind = metrics[0]
        if kind == "__current_ratio__":
            num_m, den_m, ratio_label = (
                "current_assets",
                "current_liabilities",
                "current ratio",
            )
        elif kind == "__cash_to_assets__":
            num_m, den_m, ratio_label = (
                "cash",
                "total_assets",
                "cash-to-total-assets ratio",
            )
        else:
            num_m, den_m, ratio_label = "total_debt", "equity", "debt-to-equity ratio"

        fa_n, ea1 = _resolve_metric_for_doc(num_m, p_a, doc_a, dfacts_a, q_norm)
        fa_d, ea2 = _resolve_metric_for_doc(den_m, p_a, doc_a, dfacts_a, q_norm)
        fb_n, eb1 = _resolve_metric_for_doc(num_m, p_b, doc_b, dfacts_b, q_norm)
        fb_d, eb2 = _resolve_metric_for_doc(den_m, p_b, doc_b, dfacts_b, q_norm)
        for err in (ea1, ea2, eb1, eb2):
            if err:
                return CrossDocPlan(
                    mode="refusal",
                    family="cross_doc_ratio_diff",
                    operation="multi_hop",
                    clarification=err,
                )
        assert fa_n and fa_d and fb_n and fb_d
        ops = [
            CrossDocOperand(fa_n.fact_id, fa_n, doc_a, "num_a"),
            CrossDocOperand(fa_d.fact_id, fa_d, doc_a, "den_a"),
            CrossDocOperand(fb_n.fact_id, fb_n, doc_b, "num_b"),
            CrossDocOperand(fb_d.fact_id, fb_d, doc_b, "den_b"),
        ]
        compat_err = _compatibility_error(ops, "ratio_diff")
        if compat_err:
            return CrossDocPlan(
                mode="refusal",
                family="cross_doc_ratio_diff",
                operation="multi_hop",
                clarification=compat_err,
            )
        return CrossDocPlan(
            mode="numeric",
            family="cross_doc_ratio_diff",
            operation="multi_hop",
            formula=f"subtract(ratio({fa_n.fact_id},{fa_d.fact_id}),ratio({fb_n.fact_id},{fb_d.fact_id}))",
            operands=tuple(ops),
            metrics=(num_m, den_m),
            periods=(p_a, p_b),
            label=f"{doc_a.company} ({p_a}) vs {doc_b.company} ({p_b}) {ratio_label} difference",
            definition_note=f"Ratio comparison ({num_m.replace('_', ' ')} divided by {den_m.replace('_', ' ')})",
            compatibility_notes=_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
        )

    # 4b. Margin / Expense-share comparison (in percentage points)
    is_margin = bool(re.search(r"\b(?:operating|gross|net)\s+margin\b", q_norm))
    is_pct_of_rev = bool(
        re.search(
            r"\b(?:as a percentage of|as a percent of|percent of)\s+revenue\b", q_norm
        )
    )
    if is_margin or is_pct_of_rev:
        num_m = metrics[0]
        if num_m in {
            "gross_profit",
            "operating_income",
            "net_income",
            "research_and_development",
            "selling_general_administrative",
            "operating_expenses",
        }:
            fa_n, ea1 = _resolve_metric_for_doc(num_m, p_a, doc_a, dfacts_a, q_norm)
            fa_d, ea2 = _resolve_metric_for_doc("revenue", p_a, doc_a, dfacts_a, q_norm)
            fb_n, eb1 = _resolve_metric_for_doc(num_m, p_b, doc_b, dfacts_b, q_norm)
            fb_d, eb2 = _resolve_metric_for_doc("revenue", p_b, doc_b, dfacts_b, q_norm)
            for err in (ea1, ea2, eb1, eb2):
                if err:
                    return CrossDocPlan(
                        mode="refusal",
                        family="cross_doc_margin_pp",
                        operation="multi_hop",
                        clarification=err,
                    )
            assert fa_n and fa_d and fb_n and fb_d
            ops = [
                CrossDocOperand(fa_n.fact_id, fa_n, doc_a, "num_a"),
                CrossDocOperand(fa_d.fact_id, fa_d, doc_a, "den_a"),
                CrossDocOperand(fb_n.fact_id, fb_n, doc_b, "num_b"),
                CrossDocOperand(fb_d.fact_id, fb_d, doc_b, "den_b"),
            ]
            compat_err = _compatibility_error(ops, "margin_pp")
            if compat_err:
                return CrossDocPlan(
                    mode="refusal",
                    family="cross_doc_margin_pp",
                    operation="multi_hop",
                    clarification=compat_err,
                )
            margin_name = {
                "gross_profit": "gross margin",
                "operating_income": "operating margin",
                "net_income": "net margin",
            }.get(num_m, f"{num_m.replace('_', ' ')} share of revenue")
            return CrossDocPlan(
                mode="numeric",
                family="cross_doc_margin_pp",
                operation="multi_hop",
                formula=f"subtract(margin({fa_n.fact_id},{fa_d.fact_id}),margin({fb_n.fact_id},{fb_d.fact_id}))",
                operands=tuple(ops),
                metrics=(num_m, "revenue"),
                periods=(p_a, p_b),
                label=f"{doc_a.company} ({p_a}) vs {doc_b.company} ({p_b}) {margin_name} difference",
                definition_note=f"Cross-company {margin_name} difference expressed in percentage points (pp)",
                compatibility_notes=_fiscal_year_end_notes(
                    [(o.doc, o.fact) for o in ops]
                ),
            )

    # 4c. Revenue / metric growth comparison in percentage points
    if re.search(r"\b(?:growth|yoy)\b", q_norm):
        m_target = metrics[0]
        p_a_prev = f"FY{int(p_a[2:]) - 1}"
        p_b_prev = f"FY{int(p_b[2:]) - 1}"
        fa_new, ea1 = _resolve_metric_for_doc(m_target, p_a, doc_a, dfacts_a, q_norm)
        fa_old, ea2 = _resolve_metric_for_doc(
            m_target, p_a_prev, doc_a, dfacts_a, q_norm
        )
        fb_new, eb1 = _resolve_metric_for_doc(m_target, p_b, doc_b, dfacts_b, q_norm)
        fb_old, eb2 = _resolve_metric_for_doc(
            m_target, p_b_prev, doc_b, dfacts_b, q_norm
        )
        for err in (ea1, ea2, eb1, eb2):
            if err:
                return CrossDocPlan(
                    mode="refusal",
                    family="cross_doc_growth_pp",
                    operation="multi_hop",
                    clarification=err,
                )
        assert fa_new and fa_old and fb_new and fb_old
        ops = [
            CrossDocOperand(fa_new.fact_id, fa_new, doc_a, "cur_a"),
            CrossDocOperand(fa_old.fact_id, fa_old, doc_a, "prev_a"),
            CrossDocOperand(fb_new.fact_id, fb_new, doc_b, "cur_b"),
            CrossDocOperand(fb_old.fact_id, fb_old, doc_b, "prev_b"),
        ]
        compat_err = _compatibility_error(ops, "growth_pp")
        if compat_err:
            return CrossDocPlan(
                mode="refusal",
                family="cross_doc_growth_pp",
                operation="multi_hop",
                clarification=compat_err,
            )
        return CrossDocPlan(
            mode="numeric",
            family="cross_doc_growth_pp",
            operation="multi_hop",
            formula=f"subtract(percent_change({fa_new.fact_id},{fa_old.fact_id}),percent_change({fb_new.fact_id},{fb_old.fact_id}))",
            operands=tuple(ops),
            metrics=(m_target,),
            periods=(p_a, p_a_prev, p_b, p_b_prev),
            label=f"{doc_a.company} ({p_a}) vs {doc_b.company} ({p_b}) {m_target.replace('_', ' ')} growth difference",
            definition_note="YoY growth comparison expressed in percentage points (pp)",
            compatibility_notes=_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
        )

    # 4d. Percentage difference between two companies (requires explicit denominator!)
    is_pct_diff = bool(
        re.search(r"\b(?:percent(?:age)?|by what percentage|exceed)\b", q_norm)
    )
    if is_pct_diff:
        m_a = metrics[0]
        m_b = metrics[1] if len(metrics) > 1 else metrics[0]
        # Must explicitly state denominator ("relative to <Co>", "exceed <Co>", "than <Co>")
        rel_match = re.search(r"\brelative to\s+([a-z0-9 &]+)", q_norm) or re.search(
            r"\b(?:compared with|compared to|exceed|over)\s+([a-z0-9 &]+)", q_norm
        )
        denom_doc = None
        if rel_match:
            tail = rel_match.group(1)
            for al in _doc_aliases(doc_a):
                if re.search(rf"\b{re.escape(al)}\b", tail):
                    denom_doc = doc_a
                    break
            if denom_doc is None:
                for al in _doc_aliases(doc_b):
                    if re.search(rf"\b{re.escape(al)}\b", tail):
                        denom_doc = doc_b
                        break
        if denom_doc is None or (
            "percentage difference" in q_norm
            and "relative to" not in q_norm
            and "compared" not in q_norm
        ):
            return CrossDocPlan(
                mode="refusal",
                family="cross_doc_pct_diff",
                operation="percent_change",
                clarification=(
                    f"Specify which company's figure should be used as the percentage denominator "
                    f"({doc_a.company} or {doc_b.company})."
                ),
            )
        fa, ea = _resolve_metric_for_doc(m_a, p_a, doc_a, dfacts_a, q_norm)
        fb, eb = _resolve_metric_for_doc(m_b, p_b, doc_b, dfacts_b, q_norm)
        for err in (ea, eb):
            if err:
                return CrossDocPlan(
                    mode="refusal",
                    family="cross_doc_pct_diff",
                    operation="percent_change",
                    clarification=err,
                )
        assert fa and fb
        if denom_doc.document_id == doc_a.document_id:
            num_op = CrossDocOperand(fb.fact_id, fb, doc_b, "target")
            den_op = CrossDocOperand(fa.fact_id, fa, doc_a, "baseline")
        else:
            num_op = CrossDocOperand(fa.fact_id, fa, doc_a, "target")
            den_op = CrossDocOperand(fb.fact_id, fb, doc_b, "baseline")
        ops = [num_op, den_op]
        compat_err = _compatibility_error(ops, "pct_diff")
        if compat_err:
            return CrossDocPlan(
                mode="refusal",
                family="cross_doc_pct_diff",
                operation="percent_change",
                clarification=compat_err,
            )
        return CrossDocPlan(
            mode="numeric",
            family="cross_doc_pct_diff",
            operation="percent_change",
            formula=f"percent_change({num_op.fact_id},{den_op.fact_id})",
            operands=tuple(ops),
            metrics=(m_a, m_b) if m_a != m_b else (m_a,),
            periods=(num_op.fact.period, den_op.fact.period),
            label=f"Percentage difference ({num_op.doc.company} vs {den_op.doc.company}, relative to {den_op.doc.company})",
            definition_note=f"Percentage difference using {den_op.doc.company} {den_op.fact.period} as denominator",
            compatibility_notes=_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
        )

    # 4e. Combined sum across two companies (mixed compatible scales supported)
    if re.search(
        r"\b(?:combined|sum|total of|together|plus)\b", q_norm
    ) and not re.search(r"\b(?:difference|minus|higher|exceed|compare)\b", q_norm):
        m_a = metrics[0]
        m_b = metrics[1] if len(metrics) > 1 else metrics[0]
        fa, ea = _resolve_metric_for_doc(m_a, p_a, doc_a, dfacts_a, q_norm)
        fb, eb = _resolve_metric_for_doc(m_b, p_b, doc_b, dfacts_b, q_norm)
        for err in (ea, eb):
            if err:
                return CrossDocPlan(
                    mode="refusal",
                    family="cross_doc_sum",
                    operation="multi_hop",
                    clarification=err,
                )
        assert fa and fb
        ops = [
            CrossDocOperand(fa.fact_id, fa, doc_a, "left"),
            CrossDocOperand(fb.fact_id, fb, doc_b, "right"),
        ]
        compat_err = _compatibility_error(ops, "sum")
        if compat_err:
            return CrossDocPlan(
                mode="refusal",
                family="cross_doc_sum",
                operation="multi_hop",
                clarification=compat_err,
            )
        return CrossDocPlan(
            mode="numeric",
            family="cross_doc_sum",
            operation="multi_hop",
            formula=f"add({fa.fact_id},{fb.fact_id})",
            operands=tuple(ops),
            metrics=(m_a, m_b) if m_a != m_b else (m_a,),
            periods=(p_a, p_b),
            label=f"Combined {m_a.replace('_', ' ')} ({doc_a.company} {p_a} + {doc_b.company} {p_b})",
            compatibility_notes=_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
        )

    # 4f. Absolute monetary difference across two documents
    m_a = metrics[0]
    m_b = metrics[1] if len(metrics) > 1 else metrics[0]
    fa, ea = _resolve_metric_for_doc(m_a, p_a, doc_a, dfacts_a, q_norm)
    fb, eb = _resolve_metric_for_doc(m_b, p_b, doc_b, dfacts_b, q_norm)
    for err in (ea, eb):
        if err:
            return CrossDocPlan(
                mode="refusal",
                family="cross_doc_abs_diff",
                operation="difference",
                clarification=err,
            )
    assert fa and fb
    # Respect operand order in mention order (`doc_a` - `doc_b`)
    ops = [
        CrossDocOperand(fa.fact_id, fa, doc_a, "left"),
        CrossDocOperand(fb.fact_id, fb, doc_b, "right"),
    ]
    compat_err = _compatibility_error(ops, "abs_diff")
    if compat_err:
        return CrossDocPlan(
            mode="refusal",
            family="cross_doc_abs_diff",
            operation="difference",
            clarification=compat_err,
        )
    return CrossDocPlan(
        mode="numeric",
        family="cross_doc_abs_diff",
        operation="difference",
        formula=f"subtract({fa.fact_id},{fb.fact_id})",
        operands=tuple(ops),
        metrics=(m_a, m_b) if m_a != m_b else (m_a,),
        periods=(p_a, p_b),
        label=f"Difference in {m_a.replace('_', ' ')} ({doc_a.company} {p_a} − {doc_b.company} {p_b})",
        compatibility_notes=_fiscal_year_end_notes([(o.doc, o.fact) for o in ops]),
    )


def cross_doc_question_check(
    question: str,
    docs: list[Document],
    facts_by_doc: dict[str, list[Fact]],
    disclosures_by_doc: dict[str, list[DisclosureItem]],
    submitted_ids: tuple[str, ...],
    submitted_formula: str | None,
) -> Check:
    """Independent verifier proving the cross-doc AST and operands answer the exact question."""
    expected = plan_cross_document(question, docs, facts_by_doc, disclosures_by_doc)
    if expected.mode != "numeric":
        return Check(
            "scope",
            False,
            expected.clarification or "Cross-document plan could not be verified.",
        )
    exp_ids = tuple(dict.fromkeys(op.fact_id for op in expected.operands))
    if tuple(submitted_ids) != exp_ids or submitted_formula != expected.formula:
        return Check(
            "scope",
            False,
            "Submitted cross-document calculation does not match independent question semantics.",
        )
    authorized_ids = {d.document_id for d in docs}
    if any(op.doc.document_id not in authorized_ids for op in expected.operands):
        return Check(
            "scope",
            False,
            "Cross-document calculation referenced an unauthorized document.",
        )
    return Check(
        "scope",
        True,
        "Authorized documents, reporting basis, scope, currencies, periods and cross-document formula verified.",
    )
