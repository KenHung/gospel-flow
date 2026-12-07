#!/usr/bin/env python3
"""Entrypoint for the NeedGod roleplay backend (FastAPI + Uvicorn)."""

from __future__ import annotations

import os
import sys

import uvicorn

from backend.app import app  # noqa: F401
from backend.config import Settings


def main() -> None:
    cfg = Settings()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", "8000"))
    host = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("HOST", "127.0.0.1")
    print(
        f"http://{host}:{port}/roleplay.html  "
        f"(provider={cfg.llm_provider} model={cfg.llm_model} store={cfg.store_backend})",
        flush=True,
    )
    uvicorn.run("backend.app:app", host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
