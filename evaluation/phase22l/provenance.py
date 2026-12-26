"""Evaluation provenance recorder for reproducible Phase 22L artifacts."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def collect_provenance(
    repo_root: Path,
    script_path: Path,
    dataset_paths: list[Path],
    doc_paths: dict[str, Path],
) -> dict[str, Any]:
    """Capture exact git commit, working-tree cleanliness, diff hash, script/dataset/doc hashes."""
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo_root, text=True
    ).strip()
    porcelain = subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=repo_root, text=True
    ).strip()
    clean = porcelain == ""
    diff_hash = None
    if not clean:
        diff_bytes = subprocess.check_output(["git", "diff", "HEAD"], cwd=repo_root)
        diff_hash = _sha256_bytes(diff_bytes)

    return {
        "git_commit": commit,
        "working_tree_clean": clean,
        "diff_sha256": diff_hash,
        "script_path": str(script_path.name),
        "script_sha256": _sha256_bytes(script_path.read_bytes()),
        "dataset_hashes": {
            p.name: _sha256_bytes(p.read_bytes()) for p in dataset_paths if p.exists()
        },
        "document_hashes": {
            k: _sha256_bytes(p.read_bytes()) for k, p in doc_paths.items() if p.exists()
        },
        "effective_config": {
            "LLM_PROVIDER": os.environ.get("LLM_PROVIDER", ""),
            "ENABLE_DENSE_RETRIEVAL": os.environ.get("ENABLE_DENSE_RETRIEVAL", ""),
            "ENABLE_RERANKER": os.environ.get("ENABLE_RERANKER", ""),
            "PYTHON_DOTENV_DISABLED": os.environ.get("PYTHON_DOTENV_DISABLED", ""),
        },
    }
