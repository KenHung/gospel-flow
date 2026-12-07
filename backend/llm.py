"""LLM client supporting Vertex AI (google-genai), Gemini API, and local agy CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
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


def _parse_json_payload(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return json.loads(text)


class LLMClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._genai_client = None

    def model_label(self) -> str:
        if self.settings.llm_provider == "agy":
            return f"agy · {self.settings.agy_model}" if self.settings.agy_model else "agy"
        return f"{self.settings.llm_provider} · {self.settings.llm_model}"

    def _get_genai_client(self):
        if self._genai_client is None:
            from google import genai
            from google.genai import types

            http_options = types.HttpOptions(
                timeout=self.settings.llm_timeout_seconds * 1000
            )
            if self.settings.llm_provider == "vertex":
                self._genai_client = genai.Client(
                    vertexai=True,
                    project=self.settings.gcp_project,
                    location=self.settings.vertex_location,
                    http_options=http_options,
                )
            elif self.settings.llm_provider == "gemini":
                api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get(
                    "GOOGLE_API_KEY"
                )
                if not api_key:
                    raise RuntimeError("GEMINI_API_KEY is not set")
                self._genai_client = genai.Client(
                    api_key=api_key,
                    http_options=http_options,
                )
            else:
                raise RuntimeError(f"Unsupported LLM_PROVIDER: {self.settings.llm_provider}")
        return self._genai_client

    def generate_json(
        self,
        sys_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        *,
        temperature: float | None = None,
    ) -> LLMResult:
        if self.settings.llm_provider == "agy":
            return self._call_agy(sys_prompt, user_prompt, schema)
        return self._call_genai(
            sys_prompt,
            user_prompt,
            schema,
            temperature=temperature,
        )

    def _call_genai(
        self,
        sys_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        *,
        temperature: float | None = None,
    ) -> LLMResult:
        from google.genai import types

        client = self._get_genai_client()
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": sys_prompt,
            "response_mime_type": "application/json",
            "response_json_schema": schema,
            "temperature": (
                self.settings.llm_temperature if temperature is None else temperature
            ),
            "max_output_tokens": self.settings.llm_max_output_tokens,
        }
        if self.settings.llm_thinking_level is not None:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=self.settings.llm_thinking_level
            )
        elif self.settings.llm_thinking_budget is not None:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_budget=self.settings.llm_thinking_budget
            )

        last_exc: Exception | None = None
        for attempt in range(2):
            t0 = time.monotonic()
            resp = client.models.generate_content(
                model=self.settings.llm_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            latency_ms = int((time.monotonic() - t0) * 1000)

            raw = getattr(resp, "text", None) or ""
            if not raw:
                last_exc = RuntimeError("Empty response from Gemini model")
                continue
            try:
                data = _parse_json_payload(raw)
            except json.JSONDecodeError as exc:
                last_exc = exc
                if attempt == 0:
                    continue
                raise

            usage = getattr(resp, "usage_metadata", None)
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            thoughts_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
            billed_out_tok = out_tok + thoughts_tok

            return LLMResult(
                data=data,
                model=self.settings.llm_model,
                input_tokens=in_tok,
                output_tokens=billed_out_tok,
                latency_ms=latency_ms,
                estimated_cost_hkd=estimate_cost_hkd(
                    self.settings.llm_model, in_tok, billed_out_tok
                ),
            )
        raise last_exc or RuntimeError("LLM generation failed")

    def _call_agy(
        self,
        sys_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> LLMResult:
        agy = shutil.which("agy")
        if not agy:
            raise RuntimeError("agy CLI not found")
        prompt = (
            f"{sys_prompt}\n\nPure text generator: do not use tools or read files.\n\n"
            f"{user_prompt}"
        )
        cmd = [
            agy,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(schema),
            "--disable-slash-commands",
            *(["--model", self.settings.agy_model] if self.settings.agy_model else []),
        ]
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory() as cwd:
            p = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.settings.llm_timeout_seconds,
                cwd=cwd,
            )
        latency_ms = int((time.monotonic() - t0) * 1000)
        try:
            out = json.loads(p.stdout)
            data = out.get("structured_output") or json.loads(out["response"])
        except Exception as exc:
            raise RuntimeError(
                "agy failed: " + (p.stderr or p.stdout)[-300:]
            ) from exc
        return LLMResult(
            data=data,
            model=self.settings.agy_model or "agy",
            latency_ms=latency_ms,
        )
