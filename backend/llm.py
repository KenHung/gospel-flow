"""Compact LLM client supporting Vertex AI, Gemini API, and local agy CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any

from backend.config import Settings, estimate_cost_hkd


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_hkd: float = 0.0


def _parse_json(raw: str) -> dict[str, Any]:
    s = raw.strip()
    if s.startswith("```"):
        lines = [ln for ln in s.splitlines() if not ln.strip().startswith("```")]
        s = "\n".join(lines).strip()
    return json.loads(s)


class LLMClient:
    def __init__(self, settings: Settings, credentials: Any = None):
        self.settings = settings
        self._credentials = credentials
        self._client = None
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None and hasattr(client, "close"):
            client.close()

    def model_label(self) -> str:
        s = self.settings
        if s.llm_provider == "agy":
            return f"agy · {s.agy_model}" if s.agy_model else "agy"
        return f"{s.llm_provider} · {s.llm_model}"

    def _genai(self):
        if self._client is not None:
            return self._client
        with self._lock:
            if self._client is None:
                from google import genai
                from google.genai import types

                opts = types.HttpOptions(
                    timeout=self.settings.llm_timeout_seconds * 1000,
                    retry_options=types.HttpRetryOptions(
                        attempts=3, initial_delay=1.0, max_delay=8.0
                    ),
                )
                if self.settings.llm_provider == "vertex":
                    self._client = genai.Client(
                        vertexai=True,
                        project=self.settings.gcp_project,
                        location=self.settings.vertex_location,
                        credentials=self._credentials,
                        http_options=opts,
                    )
                elif self.settings.llm_provider == "gemini":
                    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                    if not key:
                        raise RuntimeError("GEMINI_API_KEY is not set")
                    self._client = genai.Client(api_key=key, http_options=opts)
                else:
                    raise RuntimeError(f"Unsupported LLM_PROVIDER: {self.settings.llm_provider}")
            return self._client

    def generate_json(self, sys_prompt: str, user_prompt: str, schema: dict[str, Any]) -> LLMResult:
        if self.settings.llm_provider == "agy":
            return self._call_agy(sys_prompt, user_prompt, schema)
        from google.genai import types

        s = self.settings
        cfg = dict(
            system_instruction=sys_prompt,
            response_mime_type="application/json",
            response_json_schema=schema,
            temperature=s.llm_temperature,
            max_output_tokens=s.llm_max_output_tokens,
        )
        if s.llm_thinking_level:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level=s.llm_thinking_level)

        last_err: Exception | None = None
        for attempt in range(2):
            t0 = time.monotonic()
            resp = self._genai().models.generate_content(
                model=s.llm_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(**cfg),
            )
            ms = int((time.monotonic() - t0) * 1000)
            raw = getattr(resp, "text", None) or ""
            if not raw:
                last_err = RuntimeError("Empty response from Gemini model")
                continue
            try:
                data = _parse_json(raw)
            except json.JSONDecodeError as exc:
                last_err = exc
                if attempt == 0:
                    continue
                raise
            u = getattr(resp, "usage_metadata", None)
            in_t = int(getattr(u, "prompt_token_count", 0) or 0)
            out_t = int(getattr(u, "candidates_token_count", 0) or 0) + int(
                getattr(u, "thoughts_token_count", 0) or 0
            )
            return LLMResult(data, s.llm_model, in_t, out_t, ms, estimate_cost_hkd(s.llm_model, in_t, out_t))
        raise last_err or RuntimeError("LLM generation failed")

    def _call_agy(self, sys_prompt: str, user_prompt: str, schema: dict[str, Any]) -> LLMResult:
        agy = shutil.which("agy")
        if not agy:
            raise RuntimeError("agy CLI not found")
        prompt = f"{sys_prompt}\n\nPure text generator: do not use tools or read files.\n\n{user_prompt}"
        cmd = [
            agy, "-p", prompt, "--output-format", "json", "--json-schema", json.dumps(schema),
            "--disable-slash-commands", *(["--model", self.settings.agy_model] if self.settings.agy_model else []),
        ]
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory() as cwd:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.settings.llm_timeout_seconds, cwd=cwd)
        try:
            out = json.loads(p.stdout)
            data = out.get("structured_output") or json.loads(out["response"])
        except Exception as exc:
            raise RuntimeError("agy failed: " + (p.stderr or p.stdout)[-300:]) from exc
        return LLMResult(data, self.settings.agy_model or "agy", latency_ms=int((time.monotonic() - t0) * 1000))
