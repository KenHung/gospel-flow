"""Environment-driven configuration and pricing helpers."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = WEB_DIR / "data"
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

USD_TO_HKD = 7.8
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.8-flash": (1.50, 7.50),  # standard rate (intro $0.75/$3.75 through 2026-12-31)
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3-flash": (0.50, 3.00),
    "gemini-3.1-pro": (2.00, 12.00),
}
DEFAULT_PRICING = (0.50, 3.00)


def estimate_cost_hkd(model: str, in_tok: int, out_tok: int) -> float:
    low = model.lower()
    in_r, out_r = next(
        (v for k, v in MODEL_PRICING_USD_PER_1M.items() if low.startswith(k)),
        DEFAULT_PRICING,
    )
    return ((in_tok * in_r + out_tok * out_r) / 1_000_000.0) * USD_TO_HKD


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    gcp_project: str = field(
        default_factory=lambda: os.environ.get("GCP_PROJECT")
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or "needgod-flow"
    )
    vertex_location: str = field(default_factory=lambda: _env("VERTEX_LOCATION", "asia-northeast1"))
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "vertex").lower())
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "gemini-3.8-flash"))
    llm_thinking_level: str | None = field(
        default_factory=lambda: _env("LLM_THINKING_LEVEL", "LOW").strip().upper() or None
    )
    llm_temperature: float = field(default_factory=lambda: float(_env("LLM_TEMPERATURE", "0.7")))
    llm_max_output_tokens: int = field(default_factory=lambda: int(_env("LLM_MAX_OUTPUT_TOKENS", "4096")))
    llm_timeout_seconds: int = field(default_factory=lambda: int(_env("LLM_TIMEOUT_SECONDS", "60")))
    agy_model: str = field(default_factory=lambda: _env("AGY_MODEL", "gemini-4-hydrogen-low"))
    store_backend: str = field(
        default_factory=lambda: _env("STORE_BACKEND", "firestore" if os.environ.get("K_SERVICE") else "memory").lower()
    )
    firestore_database: str = field(default_factory=lambda: _env("FIRESTORE_DATABASE", "(default)"))
    allowed_origins: list[str] = field(
        default_factory=lambda: [
            x.strip()
            for x in _env(
                "ALLOWED_ORIGINS",
                "https://kenhung.github.io,http://127.0.0.1:8000,http://localhost:8000",
            ).split(",")
            if x.strip()
        ]
    )
    rate_limit_per_min: int = field(default_factory=lambda: int(_env("RATE_LIMIT_PER_MIN", "25")))
    max_turns_per_session: int = field(default_factory=lambda: int(_env("MAX_TURNS_PER_SESSION", "60")))
    max_input_chars: int = field(default_factory=lambda: int(_env("MAX_INPUT_CHARS", "1000")))
    daily_budget_hkd: float = field(default_factory=lambda: float(_env("DAILY_BUDGET_HKD", "20.0")))
    serve_static: bool = field(
        default_factory=lambda: _env("SERVE_STATIC", "false" if os.environ.get("K_SERVICE") else "true").lower()
        in ("1", "true", "yes")
    )
