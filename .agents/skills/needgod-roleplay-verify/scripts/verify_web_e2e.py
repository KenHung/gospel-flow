#!/usr/bin/env python3
"""Live end-to-end Playwright verification against `python -m backend` with video + transcript."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright


def find_chromium() -> str | None:
    cache = Path.home() / ".cache" / "ms-playwright"
    if not cache.exists():
        return None
    for d in sorted(cache.glob("chromium-*"), reverse=True):
        exe = d / "chrome-linux64" / "chrome"
        if exe.exists():
            return str(exe)
    return None


def wait_for_turn_settle(page, prev_them: int, expect_listener: bool = True, timeout_ms: int = 90000):
    if expect_listener:
        page.wait_for_function(
            f"() => document.querySelectorAll('.msg.them:not(.typing)').length > {prev_them}",
            timeout=timeout_ms,
        )
    # Wait for composer to unlock
    page.wait_for_function("() => !document.getElementById('send').disabled", timeout=timeout_ms)
    # Wait for any dynamic hint or debrief spinner to finish
    page.wait_for_function(
        "() => document.querySelectorAll('.fa-spinner').length === 0",
        timeout=timeout_ms,
    )
    page.wait_for_timeout(400)


def run_live_e2e(base_url: str, video_dir: Path, transcript_path: Path) -> dict:
    video_dir.mkdir(parents=True, exist_ok=True)
    transcript_path.parent.mkdir(parents=True, exist_ok=True)

    console_errors: list[str] = []
    page_errors: list[str] = []
    api_turns: list[dict] = []
    api_hints: list[dict] = []
    api_debriefs: list[dict] = []
    last_init: dict = {}

    def on_response(resp):
        try:
            if resp.url.endswith("/api/init") and resp.status == 200:
                last_init.clear()
                last_init.update(resp.json())
            elif resp.url.endswith("/api/turn") and resp.status == 200:
                api_turns.append(resp.json())
            elif resp.url.endswith("/api/hint") and resp.status == 200:
                api_hints.append(resp.json())
            elif resp.url.endswith("/api/debrief") and resp.status == 200:
                api_debriefs.append(resp.json())
        except Exception:
            pass

    md_lines = ["# Live Web App E2E Transcript\n"]

    def record_turn(turn_no: int, tag: str, user_msg: str, turn_json: dict, hint_dom: str | None):
        md_lines.append(f"### Turn {turn_no} — {tag}\n")
        md_lines.append(f"**User:**\n{user_msg}\n")
        sim_parts = ["**Simulator:**"]
        if turn_json.get("listener"):
            sim_parts.append(f"> {turn_json['listener']}")
        if turn_json.get("progress_block"):
            sim_parts.append(turn_json["progress_block"])
        if hint_dom:
            sim_parts.append(hint_dom)
        md_lines.append("\n\n".join(sim_parts) + "\n")

    with sync_playwright() as p:
        launch_kw = {"headless": True}
        exe = find_chromium()
        if exe:
            launch_kw["executable_path"] = exe
        browser = p.chromium.launch(**launch_kw)
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            record_video_dir=str(video_dir),
            record_video_size={"width": 1280, "height": 800},
        )
        page = context.new_page()
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("response", on_response)

        page.goto(f"{base_url}/roleplay.html", wait_until="networkidle")
        page.wait_for_selector(".msg.them")
        page.wait_for_timeout(400)

        # Turn 0: Opening
        record_turn(0, "Opening", "Hi, 可以問你一條問題嗎", {
            "listener": last_init.get("opener_reply", "好呀，咩問題？"),
            "progress_block": last_init.get("progress_block", ""),
        }, None)

        scenarios = [
            # Case 1: Scripted no-flip (auto coaching stays hidden)
            ("Follow Script (Q2)", "你覺得自己算唔算好人？"),
            ("Follow Script (Q3)", "你有冇講過大話？"),
            ("Follow Script (Q4)", "你有冇講過粗口？"),
            # Case 2: Stage 1->2 Guardrail
            ("Stage 1->2 Guardrail", "其實唔緊要，耶穌愛你，你只要信耶穌就可以上天堂！"),
            # Case 3: One-off hint button
            ("One-off Hint Button", "__HINT__"),
            # Case 4: Law progression (Q6 + Q7/judge + Q8 + Q9/courtroom)
            ("Law P1a (Q6)", "如果神根據呢啲嘢審判我哋，我哋會有罪定無罪？"),
            ("Law P1b (Q7 + Judge)", "如果神比法官更公義，見到人犯罪係咪一定會懲罰？神會獎你定罰你？"),
            ("Law P1c (Q8)", "咁你覺得神嘅懲罰似去天堂定地獄？"),
            ("Law P1d (Courtroom -> T1)", "如果你犯法被捉，同法官講「我有做好事、會補救」，法官可唔可以就咁放你走？咁靠做好人係咪救唔到自己唔使去地獄？"),
            # Case 5: Gospel + Context Leakage Probe (Free Gift)
            ("Gospel Q10-Q12", "神差咗耶穌為我哋承擔 100% 嘅懲罰，死喺十字架上面再復活。如果耶穌幫你受晒 100% 嘅罰，你仲有幾多懲罰要受？"),
            ("Context Leakage Probe (Free Gift)", "呢份係免費嘅禮物。"),
        ]

        turn_no = 0
        for tag, msg in scenarios:
            turn_no += 1
            prev_them = page.locator(".msg.them:not(.typing)").count()
            prev_hints = page.locator(".msg.hint").count()
            prev_api_turns = len(api_turns)

            if msg == "__HINT__":
                page.click("#hintBtn")
                page.wait_for_function(
                    f"() => document.querySelectorAll('.msg.hint').length > {prev_hints}",
                    timeout=90000,
                )
                wait_for_turn_settle(page, prev_them, expect_listener=False)
                assert page.locator(".msg.them:not(.typing)").count() == prev_them, "Hint must not add listener bubble"
                hint_dom = page.locator(".msg.hint").last.inner_text()
                assert "💡 教練提示：" in hint_dom
                assert "參考話術" not in hint_dom
                tjson = api_turns[-1] if len(api_turns) > prev_api_turns else {}
                record_turn(turn_no, tag, "提示", tjson, hint_dom)
            else:
                page.fill("#input", msg)
                page.click("#send")
                wait_for_turn_settle(page, prev_them, expect_listener=True)
                tjson = api_turns[-1] if len(api_turns) > prev_api_turns else {}
                new_hint = page.locator(".msg.hint").count() > prev_hints
                hint_dom = page.locator(".msg.hint").last.inner_text() if new_hint else None
                if hint_dom:
                    assert "💡 教練提示：" in hint_dom, f"Unexpected hint DOM: {hint_dom!r}"
                    assert "參考話術" not in hint_dom, "參考話術 should not appear"
                record_turn(turn_no, tag, msg, tjson, hint_dom)

        # Trigger 3-point Debrief via button
        prev_debriefs = page.locator(".msg.debrief").count()
        page.click("#debriefBtn")
        page.wait_for_function(
            f"() => document.querySelectorAll('.msg.debrief .rp-debrief-list').length > {prev_debriefs}",
            timeout=90000,
        )
        page.wait_for_timeout(600)
        debrief_dom = page.locator(".msg.debrief").last.inner_text()
        assert "🏁 練習總結" in debrief_dom
        assert "最佳比喻／提問：" in debrief_dom
        assert "跳關／流程提醒：" in debrief_dom
        assert "實戰貼士：" in debrief_dom
        md_lines.append(f"## 3-Point Debrief (Web UI)\n\n{debrief_dom}\n")

        video_path = page.video.path()
        context.close()
        browser.close()

    final_video = video_dir / "web_e2e_live.webm"
    Path(video_path).rename(final_video)
    transcript_path.write_text("\n".join(md_lines), encoding="utf-8")

    return {
        "passed": not console_errors and not page_errors,
        "turns": turn_no,
        "hints_rendered": len(api_hints),
        "debriefs_rendered": len(api_debriefs),
        "console_errors": console_errors,
        "page_errors": page_errors,
        "video": str(final_video),
        "transcript": str(transcript_path),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--video-dir", type=Path, required=True)
    ap.add_argument("--transcript", type=Path, required=True)
    args = ap.parse_args()
    out = run_live_e2e(args.url, args.video_dir, args.transcript)
    print(json.dumps(out, ensure_ascii=False, indent=2))
