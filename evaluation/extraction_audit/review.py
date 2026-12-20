"""Render the same facts and crop order as the review CSV."""

import html


def clean(value):
    return html.escape(str(value)).replace("|", "&#124;").replace("\n", " ")


def label(row):
    return clean(row["metric_normalized"] or row["metric_raw"])


def review(summary, sample, ranked):
    total = summary["facts"]
    lines = [
        f"# Review of {clean(summary['document'])}",
        "",
        (
            "Human precision is **pending reviewer**. Copy [audit.csv](audit.csv) and edit only human_verdict. "
            "Use the original filing to verify the period, caption and row. PDF indexes start at zero."
        ),
        "",
        (
            f"Seed {summary['seed']}. Sampled {len(sample)} of {total} facts using proportional statement quotas. "
            f"The sample includes {summary['sample_unmapped']} unmapped facts. "
            "The raw review score describes this sample, which deliberately oversamples unmapped rows."
        ),
        "",
        "| Statement | Population | Sample |",
        "|---|---:|---:|",
    ]
    for key, n in summary["facts_by_statement"].items():
        lines.append(f"| {key} | {n} | {summary['sample_by_statement'].get(key, 0)} |")
    lines.extend(
        ["", "## Automated checks", "", "| Check | Passed | Rate |", "|---|---:|---:|"]
    )
    for check, n in {
        **summary["automated_pass_counts"],
        "All six": summary["automated_all_pass"],
    }.items():
        lines.append(f"| {check} | {n}/{total} | {n / total:.2%} |")
    lines.extend(
        [
            "",
            "## Applicable key metrics",
            "",
            "| Year | Present | Not applicable | Missing |",
            "|---|---:|---|---|",
        ]
    )
    for year, report in summary["key_metric_coverage"].items():
        lines.append(
            f"| {year} | {report['present']}/{report['total']} | {', '.join(report['not_applicable']) or '—'} | {', '.join(report['missing']) or '—'} |"
        )
    lines.extend(["", f"## Unmapped labels ({summary['unmapped_count']} facts)", ""])
    lines.extend(f"- {clean(name)}" for name in summary["unmapped"])
    lines.extend(
        [
            "",
            "## Review priorities",
            "",
            "Ranked by failed checks, then lower confidence and dash notation. A priority row may have passed every automated check.",
            "",
            "| PDF index | Section | Row | Metric or label | Period | Raw | Failed checks |",
            "|---:|---|---:|---|---|---:|---:|",
        ]
    )
    for r in ranked:
        lines.append(
            f"| {r['pdf_page_index']} | {clean(r['section'] or '—')} | {r['row']} | {label(r)} | {r['period']} | {clean(r['raw_text'])} | {r['failed_checks']} |"
        )
    lines.extend(
        [
            "",
            "## Review sample",
            "",
            "The rows follow audit.csv in order. Each crop shows the source cell.",
            "",
            "| Crop | PDF index | Statement | Section | Row, col | Label | Metric | Period | Value | Scale |",
            "|---|---:|---|---|---|---|---|---|---:|---:|",
        ]
    )
    for i, r in enumerate(sample, 1):
        lines.append(
            f"| ![{i:02}]({r['crop']}) | {r['pdf_page_index']} | {r['statement']} | {clean(r['section'] or '—')} | {r['row']}, {r['col']} | {clean(r['metric_raw'])} | {r['metric_normalized'] or 'Unmapped'} | {r['period']} | {r['value']} | {r['scale']} |"
        )
    return "\n".join(lines) + "\n"
