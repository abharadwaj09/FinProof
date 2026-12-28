import httpx

from evaluation.financebench.gemini_diagnostic import classify, main


def test_permission_reason_does_not_expose_metadata():
    response = httpx.Response(
        403,
        json={
            "error": {
                "status": "PERMISSION_DENIED",
                "message": "Secret details",
                "details": [
                    {
                        "reason": "API_KEY_SERVICE_BLOCKED",
                        "metadata": {"project": "hidden"},
                    }
                ],
            }
        },
    )
    assert classify(response) == {
        "http_status": 403,
        "status": "PERMISSION_DENIED",
        "reason": "API_KEY_SERVICE_BLOCKED",
    }


def test_diagnostic_one_call_and_safe_failure(monkeypatch, capsys):
    monkeypatch.setenv("LLM_API_KEY", "test-secret")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash")
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        return httpx.Response(
            403,
            json={
                "error": {
                    "status": "PERMISSION_DENIED",
                    "message": "Your project has been denied access; test-secret",
                }
            },
        )

    monkeypatch.setattr(httpx, "post", fake)
    assert main() == 1
    out = capsys.readouterr().out
    assert len(calls) == 1 and "PROJECT_DENIED" in out and "test-secret" not in out
