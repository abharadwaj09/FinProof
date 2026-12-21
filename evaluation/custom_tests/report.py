"""Rebuild the recorded UI snapshot and error analysis from saved runs."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.benchmark import latest


def main():
    runs = latest()
    docs = ROOT / "docs"
    (docs / "apple_benchmark.json").write_text(
        json.dumps([r.model_dump() for r in runs], indent=2, ensure_ascii=False) + "\n"
    )
    lines = [
        "# Apple benchmark errors",
        "",
        "Generated from the latest saved file per system. See [methodology](benchmark.md).",
        "",
        "Scope-sensitive refusals include iPhone sales (printed pages 26 and 39) and CFO (printed page 63). Both are outside the primary statements.",
        "",
    ]
    for r in runs:
        lines.extend(
            [
                f"## {r.system} · {len(r.misses)} misses",
                "",
                r.timestamp,
                "",
                "| ID | Question | Answer | Expected | Reason |",
                "|---|---|---|---|---|",
            ]
        )
        for m in r.misses:
            expected = (
                f"{m.expected_value} {m.expected_unit}"
                if m.expected_value
                else "Clarify"
                if m.id == "profit"
                else "Refuse"
            )
            cells = [m.id, m.question, m.answer, expected, m.reason + " " + m.note]
            lines.append(
                "| "
                + " | ".join(
                    c.replace("|", "\\|").replace("\n", " ").strip() for c in cells
                )
                + " |"
            )
        lines.append("")
    (docs / "benchmark_errors.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
