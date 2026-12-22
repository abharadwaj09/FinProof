"""Run from a trusted computer after migrations. Never display provider errors."""

import os
import sys
from pathlib import Path


def main():
    required = ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SERVICE_KEY")
    missing = [key for key in required if not os.getenv(key, "").strip()]
    if missing:
        print("Missing environment variables: " + ", ".join(missing))
        return 1
    os.environ.update(
        PYTHON_DOTENV_DISABLED="1",
        STORAGE_BACKEND="supabase",
        SUPABASE_BUCKET="documents",
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    try:
        from app.seed import seed

        seed()
    except Exception:  # noqa: BLE001 - redact database and provider errors
        print(
            "Seed failed. Check the session pooler, schema and private documents bucket."
        )
        return 1
    print("Apple demo ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
