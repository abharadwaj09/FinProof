from .check_v2 import verify
from .compare import assess, counts


def test_multi_company_manifest_uses_posix_paths():
    import shutil

    from evaluation.multi_company import freeze

    if not shutil.which("pdftotext"):
        return
    keys = list(freeze.manifest())
    assert keys and all("\\" not in key and "/" in key for key in keys)


def test_holdout_preflight():
    rows = verify()
    assert len({r["id"] for r in rows}) == len(rows)
    assert sum(r["expected_value"] is not None for r in rows) >= 3


def test_refused_numeric_and_signed_explanation():
    q = {
        "expected_value": "-12",
        "expected_unit": "USD millions",
        "category": "trap",
        "question": "positive amount",
        "id": "sample",
        "source_page": 1,
        "note": "Explain the outflow.",
        "tolerance": "0",
    }
    answer = {
        "answer": "-12",
        "refused": False,
        "number": "-12",
        "unit": "USD millions",
    }
    missed = assess(q, answer)
    explained = assess(q, answer | {"answer": "-12 (outflow)"})
    refusal = {"refused": True, "answer": "No match"}
    assert (
        missed["value_match"] and not missed["numeric_correct"] and explained["correct"]
    )
    tally = counts(
        [
            missed,
            explained,
            assess(q, refusal),
            assess(q | {"expected_value": None}, refusal),
        ]
    )
    assert (
        tally["numeric"] == "1/3"
        and tally["over_refusal"] == "1/3"
        and tally["overall"] == "2/4"
    )
