"""One safe model-access probe; emit status and allowlisted error classifications only."""

import json
import os
import sys

import httpx

REASONS = {
    "API_KEY_INVALID",
    "API_KEY_SERVICE_BLOCKED",
    "API_KEY_IP_ADDRESS_BLOCKED",
    "API_KEY_HTTP_REFERRER_BLOCKED",
    "API_KEY_ANDROID_APP_BLOCKED",
    "API_KEY_IOS_APP_BLOCKED",
    "SERVICE_DISABLED",
    "CONSUMER_INVALID",
    "BILLING_DISABLED",
    "USER_PROJECT_DENIED",
    "PERMISSION_DENIED",
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
    "LOCATION_POLICY_VIOLATED",
    "RESOURCE_EXHAUSTED",
    "QUOTA_EXCEEDED",
    "API_KEY_NOT_FOUND",
    "API_KEY_BLOCKED",
    "PROJECT_DENIED",
}
STATUSES = {
    "PERMISSION_DENIED",
    "UNAUTHENTICATED",
    "INVALID_ARGUMENT",
    "NOT_FOUND",
    "RESOURCE_EXHAUSTED",
    "FAILED_PRECONDITION",
    "UNAVAILABLE",
    "INTERNAL",
}


def classify(response):
    report = {
        "http_status": response.status_code,
        "status": "UNKNOWN",
        "reason": "UNCLASSIFIED",
    }
    try:
        data = response.json()
        error = data.get("error", {})
        if not isinstance(error, dict):
            return report
        status = error.get("status")
        if isinstance(status, str) and status in STATUSES:
            report["status"] = status
        for detail in error.get("details", []):
            if isinstance(detail, dict) and detail.get("reason") in REASONS:
                report["reason"] = detail["reason"]
                return report
        message = str(error.get("message", "")).lower()
        for phrase, reason in (
            ("project has been denied access", "PROJECT_DENIED"),
            ("api key not valid", "API_KEY_INVALID"),
            ("api key was reported as leaked", "API_KEY_BLOCKED"),
            ("ip address", "API_KEY_IP_ADDRESS_BLOCKED"),
            ("referer", "API_KEY_HTTP_REFERRER_BLOCKED"),
            ("referrer", "API_KEY_HTTP_REFERRER_BLOCKED"),
            ("not been used in project", "SERVICE_DISABLED"),
            ("api has not been used", "SERVICE_DISABLED"),
            ("api key is not allowed", "API_KEY_SERVICE_BLOCKED"),
            ("user location", "LOCATION_POLICY_VIOLATED"),
            ("billing", "BILLING_DISABLED"),
        ):
            if phrase in message:
                report["reason"] = reason
                break
    except (ValueError, TypeError, AttributeError):
        pass
    return report


def main():
    key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "")
    if not key.strip() or model != "gemini-3.5-flash":
        print(json.dumps({"diagnostic": "missing_key_or_wrong_model", "requests": 0}))
        return 1
    try:
        response = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key},
            json={
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": "Return JSON with ok set to true."}],
                    }
                ],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "maxOutputTokens": 512,
                },
            },
            timeout=30,
        )
    except httpx.HTTPError:
        print(json.dumps({"diagnostic": "network_error", "requests": 1}))
        return 1
    if response.status_code != 200:
        print(
            json.dumps({"diagnostic": "blocked", "requests": 1, **classify(response)})
        )
        return 1
    try:
        parts = response.json()["candidates"][0]["content"]["parts"]
        valid = any(
            json.loads(p["text"]).get("ok") is True
            for p in parts
            if "text" in p and not p.get("thought")
        )
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        valid = False
    print(
        json.dumps(
            {
                "diagnostic": "success" if valid else "invalid_content",
                "http_status": 200,
                "requests": 1,
            }
        )
    )
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
