"""Check one deployment without logging inputs, URLs or response bodies."""

import argparse
import re
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pymupdf


def sample():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text(
            (36, 72),
            "FinProof temporary upload for deployment verification.\n"
            "This test checks the private storage round trip and deletion.\n"
            + uuid4().hex,
        )
        return pdf.tobytes()


def smoke(api, frontend):
    outcomes = []

    def check(label, operation):
        try:
            passed = bool(operation())
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            ValueError,
            KeyError,
            TypeError,
            OSError,
            RuntimeError,
        ):
            passed = False
        print("PASS" if passed else "FAIL", label, flush=True)
        outcomes.append(passed)
        return passed

    def health(path):
        response = api.get(path)
        return response.status_code == 200 and response.json().get("status") == "ok"

    def browser():
        response = httpx.get(frontend.rstrip("/") + "/library", timeout=75)
        return response.status_code == 200 and "FinProof" in response.text

    def margin():
        demo = api.get("/documents/demo").raise_for_status().json()
        result = (
            api.post(
                "/ask",
                json={
                    "document_id": demo["document_id"],
                    "question": "What was Apple's operating margin for FY2026?",
                },
            )
            .raise_for_status()
            .json()
        )
        return result["status"] == "verified" and re.search(
            r"(?<![\d.])33\.01%", result["answer"]
        )

    check("GET /health", lambda: health("/health"))
    check("GET /health/ready", lambda: health("/health/ready"))
    check("Frontend Library", browser)
    check("Apple FY2026 operating margin 33.01%", margin)
    path = None
    name = "smoke-" + uuid4().hex + ".pdf"
    data = sample()

    def upload():
        nonlocal path
        response = api.post(
            "/documents", files={"file": (name, data, "application/pdf")}
        )
        path = "/documents/" + response.raise_for_status().json()["document_id"]
        return response.status_code == 202

    def read():
        deadline = monotonic() + 60
        while path and monotonic() < deadline:
            stage = api.get(path + "/status").raise_for_status().json()["stage"]
            if stage == "ready":
                return api.get(path + "/pdf").raise_for_status().content == data
            if stage == "failed":
                break
            sleep(1)
        return False

    def cleanup():
        nonlocal path
        if not path:
            # Recover the ID if acceptance succeeded but the response was lost.
            docs = api.get("/documents").raise_for_status().json()
            doc = next((item for item in docs if item["filename"] == name), None)
            if not doc:
                return True
            path = "/documents/" + doc["document_id"]
        return api.delete(path).status_code == 204

    try:
        check("Upload temporary PDF", upload)
        check("Read back identical PDF", read)
    finally:
        check("Clean up temporary PDF", cleanup)
        check(
            "Confirm removal",
            lambda: (
                (
                    api.get(path + "/pdf").status_code == 404
                    and api.get(path + "/status").status_code == 404
                )
                if path
                else not api.get("/documents").raise_for_status().json()
            ),
        )
    return int(not all(outcomes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend")
    parser.add_argument("frontend")
    args = parser.parse_args()
    try:
        with httpx.Client(
            base_url=args.backend, headers={"X-Session-Id": uuid4().hex}, timeout=75
        ) as api:
            return smoke(api, args.frontend)
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        RuntimeError,
    ):
        print("FAIL deployment check")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
