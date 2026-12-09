#!/usr/bin/env python3
"""Deterministic Playwright UI verification for roleplay.html with video recording."""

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


def make_state(
    *,
    persona: str = "moralist",
    persona_label: str = "阿明（覺得自己係好人，靠做好事上天堂）",
    premises: dict | None = None,
    prefulfilled: list[str] | None = None,
    testing: str = "pending",
    t3: bool = False,
    focus: str = "P1a",
    coach_mode: str = "auto",
    show_coaching: bool = False,
    coaching: dict | None = None,
    guardrail: str | None = None,
    debrief_ready: bool = False,
    newly_flipped: list[str] | None = None,
    newly_derived: list[str] | None = None,
    listener: str | None = None,
) -> dict:
    p = {
        "P0": True,
        "P1a": False,
        "P1b": False,
        "P1c": False,
        "P1d": False,
        "P2a": False,
        "P2b": False,
        "P2c": False,
    }
    if premises:
        p.update(premises)
    t1 = all(p[k] for k in ("P1a", "P1b", "P1c", "P1d"))
    t2a = t1 and p["P2a"] and p["P2b"]
    t2b = t2a and p["P2c"]
    return {
        "persona": persona,
        "persona_label": persona_label,
        "persona_card": {"label": persona_label, "premises": prefulfilled or ["P0"]},
        "premises": p,
        "conclusions": {"T1": t1, "T2a": t2a, "T2b": t2b, "T3": t3},
        "prefulfilled": prefulfilled if prefulfilled is not None else ["P0"],
        "testing": testing,
        "q17_passed": testing in ("q17_ok", "passed"),
        "q19_passed": testing in ("q19_ok", "passed"),
        "focus": focus,
        "asked": [],
        "objection": None,
        "coach_mode": coach_mode,
        "stuck_turns": 0,
        "default_opener": "Hi, 可以問你一條問題嗎",
        "opener": "Hi, 可以問你一條問題嗎",
        "opener_reply": "好呀，咩問題？",
        "show_coaching": show_coaching,
        "coaching": coaching,
        "guardrail": guardrail,
        "debrief_ready": debrief_ready,
        "newly_flipped": newly_flipped or [],
        "newly_derived": newly_derived or [],
        "reply_lint_warnings": [],
        "listener": listener,
    }


def run_ui_tests(base_url: str, video_dir: Path) -> dict:
    video_dir.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    page_errors: list[str] = []
    hint_calls = 0
    debrief_calls = 0
    fail_next_hint = False
    turn_idx = 0

    def handle_init(route):
        body = route.request.post_data_json or {}
        if body.get("persona") == "christian":
            all_p = {k: True for k in ("P0", "P1a", "P1b", "P1c", "P1d", "P2a", "P2b", "P2c")}
            resp = make_state(
                persona="christian",
                persona_label="阿欣（自稱基督徒，自細返教會）",
                premises=all_p,
                prefulfilled=list(all_p),
                focus="testing_q17",
            )
        else:
            resp = make_state()
        route.fulfill(status=200, content_type="application/json", body=json.dumps(resp, ensure_ascii=False))

    def handle_turn(route):
        nonlocal turn_idx
        body = route.request.post_data_json or {}
        if body.get("hint"):
            resp = make_state(
                show_coaching=True,
                coaching={
                    "reason": "hint",
                    "focus": "P1a",
                    "note": "目前焦點為 `P1a`，建議按順序先推進 `Q2`。",
                    "options": [{"id": "Q2", "kind": "question", "label": "Q2", "text": "你覺得自己算唔算好人？"}],
                },
                listener=None,
            )
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(resp, ensure_ascii=False))

        turn_idx += 1
        if turn_idx == 1:
            # Stage 1->2 guardrail
            resp = make_state(
                show_coaching=True,
                guardrail="stage1_to_2",
                coaching={
                    "reason": "guardrail_stage1_to_2",
                    "focus": "P1a",
                    "note": "尚未建立 `P1a` 及推導 `T1`，不宜過早跳入福音。",
                    "options": [{"id": "Q2", "kind": "question", "label": "Q2", "text": "你覺得自己算唔算好人？"}],
                },
                listener="吓？我都覺得自己算好人，點解無端端要信耶穌？",
            )
        elif turn_idx == 2:
            # Fallback hint error test
            resp = make_state(
                show_coaching=True,
                coaching={
                    "reason": "stuck",
                    "focus": "P1a",
                    "note": "目前焦點為 `P1a`，建議問 `Q3`。",
                    "options": [{"id": "Q3", "kind": "question", "label": "Q3", "text": "你有冇講過大話？"}],
                },
                listener="我都冇做過壞事呀。",
            )
        else:
            # Debrief ready (T3 achieved)
            all_p = {k: True for k in ("P0", "P1a", "P1b", "P1c", "P1d", "P2a", "P2b", "P2c")}
            resp = make_state(
                premises=all_p,
                testing="passed",
                t3=True,
                focus="done",
                coach_mode="on",
                show_coaching=True,
                coaching={"reason": "coach_on", "focus": "done", "note": "已完成全部階段", "options": []},
                debrief_ready=True,
                newly_derived=["T3"],
                listener="原來係出於感恩，咁我明白點解要做好人啦！",
            )
        route.fulfill(status=200, content_type="application/json", body=json.dumps(resp, ensure_ascii=False))

    def handle_hint(route):
        nonlocal hint_calls, fail_next_hint
        hint_calls += 1
        if fail_next_hint:
            fail_next_hint = False
            return route.fulfill(status=500, content_type="application/json", body=json.dumps({"error": "simulated error"}))
        resp = {
            "diagnosis": "對方未承認自己有罪，先用 Q2 引導佢自我檢視。",
            "options": [
                {"ref": "Q2", "why": "了解對方對好人嘅標準", "say": "你覺得自己算唔算好人？"},
            ],
        }
        route.fulfill(status=200, content_type="application/json", body=json.dumps(resp, ensure_ascii=False))

    def handle_debrief(route):
        nonlocal debrief_calls
        debrief_calls += 1
        resp = {
            "best_analogies": "你用消防員火場救人比喻好清楚，幫對方明白行善係出於感恩。",
            "guardrail_notes": "中途曾試過過早講福音，之後成功返去律法階段建立知罪感。",
            "real_life_tip": "街頭佈道時每次只問一條短問題，留時間畀對方自己講出答案。",
        }
        route.fulfill(status=200, content_type="application/json", body=json.dumps(resp, ensure_ascii=False))

    results: list[str] = []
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

        page.route("**/api/init", handle_init)
        page.route("**/api/turn", handle_turn)
        page.route("**/api/hint", handle_hint)
        page.route("**/api/debrief", handle_debrief)

        # 1. Open page
        page.goto(f"{base_url}/roleplay.html", wait_until="networkidle")
        page.wait_for_selector(".msg.them")
        assert page.locator(".msg.hint").count() == 0, "auto mode should not show hint on init"
        results.append("1. Init render (auto mode hides coaching): PASS")

        # 2. Click 提示 button -> text-mode format & no 參考話術
        page.click("#hintBtn")
        page.wait_for_selector(".msg.hint .opt")
        hint_text = page.locator(".msg.hint").last.inner_text()
        assert "💡 教練提示：" in hint_text, f"Missing 💡 教練提示： in {hint_text!r}"
        assert "選項 A（Q2 · 了解對方對好人嘅標準）：「你覺得自己算唔算好人？」" in hint_text, f"Unexpected option format: {hint_text!r}"
        assert "參考話術" not in hint_text, "參考話術 drawer should be removed"
        assert page.locator(".rp-ref").count() == 0, ".rp-ref should not exist"
        results.append("2. Dynamic hint matches text-mode format (no 參考話術): PASS")

        # 3. Click option -> fills input
        page.locator(".msg.hint .opt").first.click()
        assert page.input_value("#input") == "你覺得自己算唔算好人？"
        results.append("3. Clicking hint option fills input: PASS")

        # 4. Guardrail turn -> readable Cantonese guardrail label (not raw stage1_to_2)
        page.fill("#input", "耶穌愛你，你信耶穌就上天堂！")
        page.click("#send")
        page.wait_for_selector(".rp-guard")
        guard_text = page.locator(".rp-guard").last.inner_text()
        assert "stage1_to_2" not in guard_text, f"Raw guardrail enum leaked: {guard_text!r}"
        assert "尚未完成律法階段" in guard_text
        results.append("4. Guardrail displays readable Cantonese text: PASS")

        # 5. Hint API error fallback -> still uses 💡 教練提示 format
        fail_next_hint = True
        page.fill("#input", "總之你有罪啦")
        page.click("#send")
        page.wait_for_timeout(400)
        fallback_text = page.locator(".msg.hint").last.inner_text()
        assert "💡 教練提示：" in fallback_text and "選項 A（Q3）：「你有冇講過大話？」" in fallback_text, fallback_text
        results.append("5. Hint error fallback renders 💡 教練提示 format: PASS")

        # 6. Debrief ready -> auto 3-point debrief & skips /api/hint
        hints_before = hint_calls
        page.fill("#input", "如果消防員救咗你，你會點？")
        page.click("#send")
        page.wait_for_selector(".msg.debrief .rp-debrief-list")
        page.wait_for_timeout(300)
        debrief_text = page.locator(".msg.debrief").last.inner_text()
        assert "🏁 練習總結" in debrief_text
        assert "最佳比喻／提問：" in debrief_text
        assert "跳關／流程提醒：" in debrief_text
        assert "實戰貼士：" in debrief_text
        assert hint_calls == hints_before, "Should NOT call /api/hint when debrief_ready is true"
        assert debrief_calls == 1
        results.append("6. Auto 3-point debrief on T3 (and skips /api/hint): PASS")

        # 7. Early debrief button
        page.click("#debriefBtn")
        page.wait_for_timeout(300)
        assert debrief_calls == 2
        assert page.locator(".msg.debrief").count() == 2
        results.append("7. Early debrief button triggers 3-point summary: PASS")

        # 8. Persona switch -> christian skip indicators
        page.select_option("#persona", "christian")
        page.wait_for_timeout(300)
        assert page.locator("#journey li.skip").count() == 2, "Law & Gospel should show skip"
        results.append("8. Christian persona skip indicators in side panel: PASS")

        unexpected_console = [e for e in console_errors if "status of 500" not in e]
        assert not unexpected_console, f"Console errors: {unexpected_console}"
        assert not page_errors, f"Page errors: {page_errors}"
        results.append("9. Zero browser console/page errors: PASS")

        video_path = page.video.path()
        context.close()
        browser.close()

    final_video = video_dir / "web_ui_mocked.webm"
    Path(video_path).rename(final_video)
    return {"passed": True, "checks": results, "video": str(final_video)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--video-dir", type=Path, required=True)
    args = ap.parse_args()
    out = run_ui_tests(args.url, args.video_dir)
    print(json.dumps(out, ensure_ascii=False, indent=2))
