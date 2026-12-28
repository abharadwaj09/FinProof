"""Single Groq access probe without emitting credentials or response content."""

import json
import os
import sys

import httpx


def main():
    key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "")
    if not key.strip() or model != "openai/gpt-oss-120b":
        print(json.dumps({"diagnostic": "missing_key_or_wrong_model", "requests": 0}))
        return 1
    try:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": "Bearer " + key},
            json={
                "model": model,
                "messages": [
                    {"role": "user", "content": "Return JSON with ok set to true."}
                ],
                "response_format": {"type": "json_object"},
                "reasoning_effort": "low",
                "include_reasoning": False,
                "max_completion_tokens": 512,
            },
            timeout=30,
        )
    except httpx.HTTPError:
        print(json.dumps({"diagnostic": "network_error", "requests": 1}))
        return 1
    if response.status_code != 200:
        print(
            json.dumps(
                {
                    "diagnostic": "blocked",
                    "requests": 1,
                    "http_status": response.status_code,
                }
            )
        )
        return 1
    try:
        valid = (
            json.loads(response.json()["choices"][0]["message"]["content"]).get("ok")
            is True
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        valid = False
    print(
        json.dumps(
            {
                "diagnostic": "success" if valid else "invalid_content",
                "requests": 1,
                "http_status": 200,
            }
        )
    )
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
