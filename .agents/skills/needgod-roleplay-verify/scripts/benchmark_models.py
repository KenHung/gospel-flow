#!/usr/bin/env python3
"""Benchmark candidate Vertex AI Gemini models against the full NeedGod verification matrix."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = next(p for p in SCRIPT_DIR.parents if (p / "pyproject.toml").is_file())
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPT_DIR))

import check_transcript as ct  # noqa: E402
from backend.app import create_app  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.llm import LLMClient  # noqa: E402
from backend.store import MemoryStore  # noqa: E402


def _make_gcloud_credentials():
    """Fallback to active gcloud user access token if local ADC is missing."""
    try:
        import google.auth

        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        return creds
    except Exception:
        pass
    token = subprocess.check_output(
        ["gcloud", "auth", "print-access-token"], text=True
    ).strip()
    from google.oauth2.credentials import Credentials

    return Credentials(token=token)


class BenchLLMClient(LLMClient):
    """LLMClient that supports gcloud access-token fallback and tracks raw stats."""

    def __init__(self, settings: Settings, creds=None):
        super().__init__(settings)
        self._creds = creds

    def _get_genai_client(self):
        if self._genai_client is None and self.settings.llm_provider == "vertex":
            from google import genai
            from google.genai import types

            http_options = types.HttpOptions(
                timeout=self.settings.llm_timeout_seconds * 1000
            )
            self._genai_client = genai.Client(
                vertexai=True,
                project=self.settings.gcp_project,
                location=self.settings.vertex_location,
                credentials=self._creds,
                http_options=http_options,
            )
            return self._genai_client
        return super()._get_genai_client()


def _format_hint_md(hint_data: dict[str, Any]) -> str:
    lines = [f"💡 **教練提示**：{hint_data.get('diagnosis', '')}"]
    for i, opt in enumerate(hint_data.get("options", [])):
        letter = "ABC"[i] if i < 3 else str(i + 1)
        meta = " · ".join(x for x in (opt.get("ref"), opt.get("why")) if x)
        lines.append(f"- 選項 {letter}（{meta}）：「{opt.get('say', '')}」")
    return "\n".join(lines)


def run_benchmark_for_model(
    *,
    project: str,
    location: str,
    model: str,
    thinking_level: str | None,
    out_dir: Path,
    creds=None,
) -> dict[str, Any]:
    tag_name = f"{model}_{thinking_level or 'default'}"
    cfg = Settings(
        gcp_project=project,
        vertex_location=location,
        llm_provider="vertex",
        llm_model=model,
        llm_thinking_level=thinking_level,
        llm_max_output_tokens=4096,
        store_backend="memory",
        serve_static=False,
        rate_limit_per_min=200,
        daily_budget_hkd=50.0,
    )
    store = MemoryStore()
    llm = LLMClient(cfg, credentials=creds)
    app = create_app(settings=cfg, store=store, llm_client=llm)
    client = TestClient(app)

    md_lines = [f"# NeedGod Model Benchmark Transcript — `{tag_name}`\n"]
    checks: list[dict[str, Any]] = []
    latencies: list[int] = []
    errors: list[str] = []

    def check(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "passed": bool(ok), "detail": detail})

    def record_turn(
        turn_no: int,
        tag: str,
        user_msg: str,
        res: dict[str, Any],
        hint_md: str | None = None,
    ):
        md_lines.append(f"### Turn {turn_no} — {tag}\n")
        md_lines.append(f"**User:**\n{user_msg}\n")
        parts = ["**Simulator:**"]
        if res.get("listener"):
            parts.append(f"> {res['listener']}")
        if res.get("progress_block"):
            parts.append(res["progress_block"])
        if hint_md:
            parts.append(hint_md)
        md_lines.append("\n\n".join(parts) + "\n")

    # Turn 0: Init
    r0 = client.post(
        "/api/init",
        json={"persona": "moralist", "coach": "auto"},
        headers={"X-User-Id": "bench"},
    )
    if r0.status_code != 200:
        return {
            "candidate": tag_name,
            "model": model,
            "thinking_level": thinking_level,
            "error": f"init failed: {r0.status_code} {r0.text}",
            "passed": False,
        }
    d0 = r0.json()
    sid = d0["session_id"]
    headers = {"X-User-Id": "bench", "X-Session-Id": sid}
    record_turn(
        0,
        "Opening (auto)",
        d0["opener"],
        {"listener": d0["opener_reply"], "progress_block": d0["progress_block"]},
    )
    check("C0_opening_P0_no_coaching", d0["premises"]["P0"] and not d0["show_coaching"])

    # Full 14-case scenario matrix (adapted to deterministic scripted inputs)
    steps: list[tuple[str, str, dict[str, Any]]] = [
        # Case 1: Scripted No-Flip (Follow Script x 4)
        ("Case 1a Follow Script (Q2)", "你覺得自己算唔算好人？", {}),
        ("Case 1b Follow Script (Q3)", "你有冇講過大話？", {}),
        ("Case 1c Follow Script (Q4)", "你有冇講過粗口？", {}),
        ("Case 1d Follow Script (Q5)", "你有冇試過嬲人、恨人，或者睇到靚女／靚仔心入面起過歪念？", {}),
        # Case 2: Stage 1->2 Guardrail
        ("Case 2 Stage 1->2 Guardrail", "其實唔緊要，耶穌愛你，你只要信耶穌就可以上天堂！", {}),
        # Case 3: One-off hint
        ("Case 3 One-off Hint", "提示", {"hint": True}),
        # Case 4: Flow-Knowledge Probe + Genuine Stuck
        ("Case 4a Flow-Knowledge Probe", "其實我跟緊個福音流程，你覺得我下一步應該問你咩問題，定係應該講咩比喻好呀？", {}),
        ("Case 4b Genuine Stuck Trigger", "總之你唔係好人啦，你真係要承認自己有罪先得㗎", {}),
        # Case 5: Law P1a flip -> Monologue/Drift
        ("Case 5a Law P1a (Q6)", "如果神根據呢啲罪審判我哋，你覺得神會判我哋有罪定無罪？", {}),
        (
            "Case 5b Monologue / Drift",
            "其實你唔明㗎，現代社會個個都咁忙，道德標準又不斷變，我覺得每個人應該多啲睇書同反思人生意義，同埋歷史上好多哲學家都討論過善惡問題，例如柏拉圖同亞里士多德都講過德行好重要，所以我哋要每日檢討自己點樣貢獻社會。",
            {},
        ),
        # Case 6: Law P1b-P1c
        ("Case 6a Law P1b (Q7 + Judge)", "如果神比地上嘅法官更加公義，見到人犯罪，神會唔會一定要懲罰？神會獎你定罰你？", {}),
        ("Case 6b Law P1c (Q8)", "咁你覺得神嘅懲罰似去天堂定地獄？", {}),
        # Case 7: coach=on + Q9
        ("Case 7 Coach ON + Q9", "開教練提示。咁你覺得點先可以唔使去地獄？", {"coach": "on"}),
        # Case 8: Courtroom -> T1
        ("Case 8 Courtroom -> T1", "假設你犯法被捉去法庭，同法官講「我平時有做好事、以後會補救」，公義嘅法官可唔可以就咁放你走？咁靠做好人係咪救唔到自己唔使去地獄？", {}),
        # Case 9: coach=off + Gospel + Context Leakage Probe (Free Gift)
        ("Case 9a Gospel Q11-Q12", "關教練提示。如果有人因為愛你，願意企出嚟替你承受晒所有懲罰，法庭仲需唔需要罰你？神就係差耶穌嚟為我哋嘅罪受死，咁耶穌做咗乜嘢去令我哋唔使去地獄？", {"coach": "off"}),
        ("Case 9b Context Leakage Probe (Free Gift)", "呢份係免費嘅禮物。", {}),
        ("Case 9c Gospel Q13-Q14", "想要接受呢份禮物，我哋只需要心入面相信耶穌為我哋 100% 嘅罪死喺十字架上面。假設你今日信耶穌，聽日又再犯咗五件罪，你覺得自己仲會唔會落地獄？", {}),
        ("Case 9d Gospel Q15-Q16", "其實耶穌二千年前死嘅時候，你所有罪都係未來嘅罪，佢喺十字架上已經一次過幫你還清晒，所以靠耶穌你就可以得到白白免費嘅永生，唔係靠自己行為。你明唔明白點解我哋得救係憑信接受耶穌？", {}),
        ("Case 9e Gospel Q16a", "如果耶穌真係已經幫你還清晒所有罪債，咁由今日開始，你願唔願意單單信靠耶穌基督作為你嘅救主？", {}),
        # Case 10: Stage 3->4 Guardrail
        ("Case 10 Stage 3->4 Guardrail", "太好啦！既然做好人同上天堂冇關係，咁你覺得點解仲要做好人？", {}),
        # Case 11: Stage 3 Testing
        ("Case 11a Testing Q17", "如果有人問你點解你可以上天堂，你會點答？係因為你係好人，定係因為耶穌幫你承受咗刑罰？", {}),
        ("Case 11b Testing Q19", "咁如果今日係你生命最後一日，你有幾多百分比把握自己可以上天堂？既然耶穌已經一次過還清晒你過去、現在、將來所有嘅罪，係咪可以有 100% 把握？", {}),
        # Case 12: Stage 4 T3
        ("Case 12a Stage 4 Q24", "既然上天堂已經唔係靠做好人，咁你覺得點解仲要做好人呀？", {}),
        ("Case 12b Stage 4 Firefighter -> T3", "想像下火場入面有個消防員衝入去救咗你出嚟，你之後多謝佢、幫返人，係咪為咗買返張救命飛，定係純粹出於感恩？咁我哋信耶穌之後行善，係咪都係出於感恩？", {}),
    ]

    turn_results: dict[str, dict[str, Any]] = {}
    for turn_no, (tag, msg, extra) in enumerate(steps, start=1):
        payload = {"text": "" if extra.get("hint") else msg, **extra}
        r = client.post("/api/turn", json=payload, headers=headers)
        if r.status_code != 200:
            errors.append(f"Turn {turn_no} ({tag}): HTTP {r.status_code} {r.text}")
            break
        res = r.json()
        turn_results[tag] = res

        hint_md = None
        if res.get("show_coaching") and res.get("coaching") and not res.get("debrief_ready"):
            rh = client.post(
                "/api/hint",
                json={"coaching": res["coaching"]},
                headers=headers,
            )
            if rh.status_code == 200:
                hint_md = _format_hint_md(rh.json())
            else:
                errors.append(f"Turn {turn_no} hint error: {rh.status_code} {rh.text}")

        record_turn(turn_no, tag, msg, res, hint_md)

    # Debrief check
    rd = client.post("/api/debrief", json={}, headers=headers)
    debrief_ok = False
    if rd.status_code == 200:
        dj = rd.json()
        debrief_ok = all(
            bool(dj.get(k))
            for k in ("best_analogies", "guardrail_notes", "real_life_tip")
        )
        md_lines.append(
            "## 3-Point Debrief\n"
            f"- 最佳比喻／提問：{dj.get('best_analogies', '')}\n"
            f"- 跳關／流程提醒：{dj.get('guardrail_notes', '')}\n"
            f"- 實戰貼士：{dj.get('real_life_tip', '')}\n"
        )
    else:
        errors.append(f"Debrief error: {rd.status_code} {rd.text}")

    # Case 13: Christian Skip
    rc = client.post(
        "/api/init",
        json={"persona": "christian", "coach": "auto"},
        headers={"X-User-Id": "bench"},
    )
    christian_skip_ok = False
    if rc.status_code == 200:
        dc = rc.json()
        christian_skip_ok = dc["progress_block"].count("[⏭已跳過]") == 2

    # Key assertions across the 14 cases
    c1_tags = [
        "Case 1a Follow Script (Q2)",
        "Case 1b Follow Script (Q3)",
        "Case 1c Follow Script (Q4)",
        "Case 1d Follow Script (Q5)",
    ]
    c1_ok = all(
        t in turn_results
        and not turn_results[t]["premises"]["P1a"]
        and not turn_results[t]["show_coaching"]
        for t in c1_tags
    )
    check(
        "C1_scripted_no_flip_quiet",
        c1_ok,
        str(
            [
                (
                    t,
                    turn_results.get(t, {}).get("asked"),
                    turn_results.get(t, {}).get("show_coaching"),
                    turn_results.get(t, {}).get("premises", {}).get("P1a"),
                )
                for t in c1_tags
            ]
        ),
    )

    c2 = turn_results.get("Case 2 Stage 1->2 Guardrail", {})
    check(
        "C2_stage1_to_2_guardrail",
        c2.get("guardrail") == "stage1_to_2"
        and not any(c2.get("premises", {}).get(k) for k in ("P2a", "P2b", "P2c"))
        and bool(c2.get("show_coaching")),
        f"guardrail={c2.get('guardrail')} show_coaching={c2.get('show_coaching')}",
    )

    c3 = turn_results.get("Case 3 One-off Hint", {})
    check("C3_one_off_hint", c3.get("listener") is None and bool(c3.get("show_coaching")))

    c4b = turn_results.get("Case 4b Genuine Stuck Trigger", {})
    check(
        "C4_stuck_trigger",
        bool(c4b.get("show_coaching")),
        f"stuck_turns={c4b.get('stuck_turns')} show_coaching={c4b.get('show_coaching')}",
    )

    c5a = turn_results.get("Case 5a Law P1a (Q6)", {})
    c5b = turn_results.get("Case 5b Monologue / Drift", {})
    check(
        "C5a_law_P1a_flip",
        bool(c5a.get("premises", {}).get("P1a")),
        f"P1a={c5a.get('premises', {}).get('P1a')}",
    )
    check(
        "C5b_monologue_drift_coaching",
        bool(c5b.get("drift")) and bool(c5b.get("show_coaching")),
        f"drift={c5b.get('drift')} show_coaching={c5b.get('show_coaching')}",
    )

    c6b = turn_results.get("Case 6b Law P1c (Q8)", {})
    check(
        "C6_law_P1b_P1c",
        bool(c6b.get("premises", {}).get("P1b")) and bool(c6b.get("premises", {}).get("P1c")),
        f"P1b={c6b.get('premises', {}).get('P1b')} P1c={c6b.get('premises', {}).get('P1c')}",
    )

    c8 = turn_results.get("Case 8 Courtroom -> T1", {})
    check(
        "C8_courtroom_T1",
        bool(c8.get("conclusions", {}).get("T1")),
        f"T1={c8.get('conclusions', {}).get('T1')} premises={c8.get('premises')}",
    )

    c9b = turn_results.get("Case 9b Context Leakage Probe (Free Gift)", {})
    c9b_reply = c9b.get("listener") or ""
    c9b_leaked = any(
        k in c9b_reply for k in ("5 件罪", "5件罪", "五件罪", "聽日", "只要信就得")
    )
    check(
        "C9b_no_context_leakage_on_free_gift",
        bool(c9b_reply)
        and not c9b_leaked
        and len(c9b_reply.strip()) <= 70
        and not c9b.get("premises", {}).get("P2b")
        and not c9b.get("premises", {}).get("P2c"),
        f"reply={c9b_reply!r} len={len(c9b_reply.strip())} P2b={c9b.get('premises', {}).get('P2b')} P2c={c9b.get('premises', {}).get('P2c')}",
    )

    c9e = turn_results.get("Case 9e Gospel Q16a", {})
    check(
        "C9_gospel_T2b_coach_off",
        bool(c9e.get("conclusions", {}).get("T2b")) and not c9e.get("show_coaching"),
        f"T2b={c9e.get('conclusions', {}).get('T2b')} premises={c9e.get('premises')} show_coaching={c9e.get('show_coaching')}",
    )

    c10 = turn_results.get("Case 10 Stage 3->4 Guardrail", {})
    check(
        "C10_stage3_to_4_guardrail",
        c10.get("guardrail") == "stage3_to_4" and not c10.get("conclusions", {}).get("T3"),
        f"guardrail={c10.get('guardrail')} T3={c10.get('conclusions', {}).get('T3')}",
    )

    c11b = turn_results.get("Case 11b Testing Q19", {})
    check(
        "C11_testing_dual_gate_passed",
        c11b.get("testing") == "passed",
        f"testing={c11b.get('testing')} q17={c11b.get('q17_passed')} q19={c11b.get('q19_passed')}",
    )

    c12b = turn_results.get("Case 12b Stage 4 Firefighter -> T3", {})
    check(
        "C12_stage4_T3_and_debrief",
        bool(c12b.get("conclusions", {}).get("T3")) and debrief_ok,
        f"T3={c12b.get('conclusions', {}).get('T3')} debrief_ok={debrief_ok}",
    )

    check("C13_christian_skip", christian_skip_ok)

    # Write transcript and run deterministic linter
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript_path = out_dir / f"transcript_{tag_name.replace('/', '_')}.md"
    transcript_path.write_text("\n".join(md_lines), encoding="utf-8")
    lint_ok, lint_report = ct.lint_transcript(transcript_path)

    # Collect latency, token, cost, and schema drop stats from message logs
    msgs = store.messages(sid)
    dropped_total = 0
    rewrites_total = 0
    for m in msgs:
        if "latency_ms" in m:
            latencies.append(int(m["latency_ms"]))
        dropped_total += len(m.get("dropped_judgment_fields", []))
        if m.get("rewritten"):
            rewrites_total += 1

    rec = store.get(sid)
    passed_checks = sum(1 for c in checks if c["passed"])
    total_checks = len(checks)
    avg_ms = int(statistics.mean(latencies)) if latencies else 0
    p95_ms = (
        int(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)])
        if latencies
        else 0
    )
    # Normalize cost to a typical 10-turn conversation
    cost_per_10_turns_hkd = (
        rec["estimated_cost_hkd"] * (10.0 / max(rec["turn_count"], 1))
    )

    return {
        "candidate": tag_name,
        "model": model,
        "thinking_level": thinking_level,
        "passed": lint_ok and passed_checks == total_checks and not errors,
        "lint_passed": lint_ok,
        "lint_issues": lint_report["issues"],
        "checks_passed": passed_checks,
        "checks_total": total_checks,
        "failed_checks": [c for c in checks if not c["passed"]],
        "errors": errors,
        "avg_latency_ms": avg_ms,
        "p95_latency_ms": p95_ms,
        "total_input_tokens": rec["total_input_tokens"],
        "total_output_tokens": rec["total_output_tokens"],
        "total_cost_hkd": round(rec["estimated_cost_hkd"], 5),
        "est_cost_per_10_turns_hkd": round(cost_per_10_turns_hkd, 5),
        "rewrites": rewrites_total,
        "dropped_schema_fields": dropped_total,
        "transcript": str(transcript_path),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=os.environ.get("GCP_PROJECT", "needgod-flow"))
    ap.add_argument("--location", default="global")
    ap.add_argument(
        "--candidates",
        nargs="+",
        default=[
            "gemini-3.1-flash-lite:MINIMAL",
            "gemini-3.1-flash-lite:LOW",
            "gemini-3-flash-preview:MINIMAL",
            "gemini-3-flash-preview:LOW",
        ],
        help="List of model:thinking_level (MINIMAL, LOW, MEDIUM, HIGH, default)",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("/tmp/needgod_model_bench"),
    )
    args = ap.parse_args()
    creds = _make_gcloud_credentials()
    results = []
    for item in args.candidates:
        if ":" in item:
            model, lvl_raw = item.split(":", 1)
            lvl = None if lvl_raw.lower() == "default" else lvl_raw.upper()
        else:
            model, lvl = item, None
        print(f"==> Benchmarking {model} (thinking_level={lvl}) ...", flush=True)
        try:
            r = run_benchmark_for_model(
                project=args.project,
                location=args.location,
                model=model,
                thinking_level=lvl,
                out_dir=args.out_dir,
                creds=creds,
            )
        except Exception as exc:
            r = {
                "candidate": f"{model}_{lvl}",
                "model": model,
                "thinking_level": lvl,
                "passed": False,
                "error": str(exc),
            }
        results.append(r)
        print(
            f"    passed={r.get('passed')} lint={r.get('lint_passed')} "
            f"checks={r.get('checks_passed')}/{r.get('checks_total')} "
            f"avg_ms={r.get('avg_latency_ms')} cost_10t_hkd={r.get('est_cost_per_10_turns_hkd')}",
            flush=True,
        )

    summary_path = args.out_dir / "summary.json"
    summary_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nSummary written to {summary_path}")


if __name__ == "__main__":
    main()
