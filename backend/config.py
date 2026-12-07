"""Environment-driven configuration for the NeedGod roleplay backend."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / ".agents/skills/needgod-roleplay-sim"
REF_DIR = SKILL_DIR / "references"

# Approximate Vertex AI pricing (USD per 1M tokens) converted to HKD (~7.8 HKD/USD)
# Used for conservative app-level daily budget tracking.
USD_TO_HKD = 7.8
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3-flash": (0.50, 3.00),
    "gemini-3.1-pro": (2.00, 12.00),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
}
DEFAULT_PRICING_USD_PER_1M = (0.50, 3.00)


def estimate_cost_hkd(model: str, input_tokens: int, output_tokens: int) -> float:
    key = model.lower()
    in_rate, out_rate = DEFAULT_PRICING_USD_PER_1M
    for prefix, rates in MODEL_PRICING_USD_PER_1M.items():
        if key.startswith(prefix):
            in_rate, out_rate = rates
            break
    usd = (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000.0
    return usd * USD_TO_HKD


def _split_csv(val: str) -> list[str]:
    return [x.strip() for x in val.split(",") if x.strip()]


@dataclass
class Settings:
    gcp_project: str = field(
        default_factory=lambda: os.environ.get("GCP_PROJECT")
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or "needgod-flow"
    )
    vertex_location: str = field(
        default_factory=lambda: os.environ.get("VERTEX_LOCATION", "global")
    )
    llm_provider: str = field(
        default_factory=lambda: os.environ.get(
            "LLM_PROVIDER",
            "vertex" if os.environ.get("K_SERVICE") else "vertex",
        ).lower()
    )
    llm_model: str = field(
        default_factory=lambda: os.environ.get("LLM_MODEL", "gemini-3-flash-preview")
    )
    llm_thinking_level: str | None = field(
        default_factory=lambda: (
            v.upper()
            if (v := os.environ.get("LLM_THINKING_LEVEL", "LOW").strip())
            else None
        )
    )
    llm_thinking_budget: int | None = field(
        default_factory=lambda: (
            int(v)
            if (v := os.environ.get("LLM_THINKING_BUDGET", "").strip())
            else None
        )
    )
    llm_temperature: float = field(
        default_factory=lambda: float(os.environ.get("LLM_TEMPERATURE", "0.7"))
    )
    llm_max_output_tokens: int = field(
        default_factory=lambda: int(os.environ.get("LLM_MAX_OUTPUT_TOKENS", "4096"))
    )
    llm_timeout_seconds: int = field(
        default_factory=lambda: int(os.environ.get("LLM_TIMEOUT_SECONDS", "60"))
    )
    agy_model: str = field(
        default_factory=lambda: os.environ.get("AGY_MODEL", "gemini-4-hydrogen-low")
    )
    store_backend: str = field(
        default_factory=lambda: os.environ.get(
            "STORE_BACKEND",
            "firestore" if os.environ.get("K_SERVICE") else "memory",
        ).lower()
    )
    firestore_database: str = field(
        default_factory=lambda: os.environ.get("FIRESTORE_DATABASE", "(default)")
    )
    allowed_origins: list[str] = field(
        default_factory=lambda: _split_csv(
            os.environ.get(
                "ALLOWED_ORIGINS",
                "https://kenhung.github.io,http://127.0.0.1:8000,http://localhost:8000",
            )
        )
    )
    rate_limit_per_min: int = field(
        default_factory=lambda: int(os.environ.get("RATE_LIMIT_PER_MIN", "25"))
    )
    rate_limit_per_day: int = field(
        default_factory=lambda: int(os.environ.get("RATE_LIMIT_PER_DAY", "300"))
    )
    max_turns_per_session: int = field(
        default_factory=lambda: int(os.environ.get("MAX_TURNS_PER_SESSION", "60"))
    )
    max_input_chars: int = field(
        default_factory=lambda: int(os.environ.get("MAX_INPUT_CHARS", "1000"))
    )
    daily_budget_hkd: float = field(
        default_factory=lambda: float(os.environ.get("DAILY_BUDGET_HKD", "3.0"))
    )
    serve_static: bool = field(
        default_factory=lambda: os.environ.get(
            "SERVE_STATIC", "false" if os.environ.get("K_SERVICE") else "true"
        ).lower()
        in ("1", "true", "yes")
    )
