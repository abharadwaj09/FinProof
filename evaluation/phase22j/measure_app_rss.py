"""Measure total realistic FastAPI backend RSS (startup + PDF ingest + /ask) via psutil."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

ROOT = Path(r"D:\FinProof\FinProof-phase22j")
WORKER = r"""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, r"D:\FinProof\FinProof-phase22j\backend")
sys.path.insert(0, r"D:\FinProof\FinProof-phase22j")
td = Path(tempfile.mkdtemp(prefix="finproof_rss_"))
os.environ["DATABASE_URL"] = f"sqlite:///{td}/rss.db"
os.environ["UPLOAD_DIR"] = str(td / "uploads")
os.environ["STORAGE_BACKEND"] = "local"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["SEED_ON_START"] = "false"
os.environ["LLM_PROVIDER"] = "none"
os.environ["LLM_API_KEY"] = ""
os.environ["ENABLE_DENSE_RETRIEVAL"] = sys.argv[1]
os.environ["ENABLE_RERANKER"] = "false"
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
cfg = Config(r"D:\FinProof\FinProof-phase22j\backend\alembic.ini")
cfg.set_main_option("script_location", r"D:\FinProof\FinProof-phase22j\backend\migrations")
command.upgrade(cfg, "head")
from app.main import create_app
pdf_path = Path(r"D:\FinProof\FinProof-phase22j\evaluation\phase22j\candidates\visa_ars.pdf")
with TestClient(create_app()) as c:
    h = {"X-Session-Id": "rss-test"}
    r = c.post("/documents", headers=h, files={"file": ("visa_ars.pdf", pdf_path.read_bytes(), "application/pdf")})
    did = r.json()["document_id"]
    for _ in range(400):
        st = c.get(f"/documents/{did}/status", headers=h).json()
        if st.get("stage") == "ready" or st.get("status") == "ready":
            break
        time.sleep(0.2)
    c.post("/ask", headers=h, json={"document_id": did, "question": "What was Visa network and processing expense in FY2026?"})
"""


def measure(dense: str) -> dict:
    t0 = time.perf_counter()
    p = subprocess.Popen(
        [r"D:\FinProof\FinProof\.venv\Scripts\python.exe", "-c", WORKER, dense],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    proc = psutil.Process(p.pid)
    peak = 0.0
    while p.poll() is None:
        try:
            rss = proc.memory_info().rss + sum(c.memory_info().rss for c in proc.children(recursive=True))
            peak = max(peak, rss / (1024 * 1024))
        except psutil.Error:
            pass
        time.sleep(0.05)
    _, err = p.communicate()
    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "enable_dense_retrieval": dense == "true",
        "exit_code": p.returncode,
        "peak_rss_mb": round(peak, 2),
        "elapsed_s": elapsed,
        "stderr_tail": err[-200:] if p.returncode != 0 else "",
    }


def main() -> int:
    out = {
        "default_sparse": measure("false"),
        "optional_dense_bge_small": measure("true"),
    }
    out_path = ROOT / "evaluation" / "phase22j" / "results_app_rss.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
