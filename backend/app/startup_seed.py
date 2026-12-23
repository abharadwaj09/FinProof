"""Opt-in background work. Never include provider or exception data in output."""

import os
from threading import Thread

import pymupdf

from .seed import seed


def _run():
    print("demo seed started", flush=True)
    try:
        if hasattr(pymupdf, "no_recommend_layout"):
            pymupdf.no_recommend_layout()
        seed()
    except Exception:  # noqa: BLE001 - keep the API alive and redact provider errors
        print("demo seed failed", flush=True)
    else:
        print("demo seed done", flush=True)


def start_if_enabled():
    if os.getenv("SEED_ON_START", "").strip().lower() != "true":
        return None
    worker = Thread(target=_run, name="apple-demo-seed", daemon=True)
    worker.start()
    return worker
