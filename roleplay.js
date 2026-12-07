(() => {
  const $ = (id) => document.getElementById(id);
  const darkMq = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)");
  const applyTheme = () => document.documentElement.setAttribute("data-theme", darkMq && darkMq.matches ? "dark" : "light");
  applyTheme();
  if (darkMq) darkMq.addEventListener("change", applyTheme);

  let PREMS = {}, CONCL = {}, LAW_IDS = [], GOSPEL_IDS = [], GROUPS = [];
  const STAGES = [
    { n: "開場", k: "open" }, { n: "律法", k: "law" }, { n: "福音", k: "gospel" },
    { n: "測驗", k: "test" }, { n: "栽培", k: "disciple" },
  ];
  const TESTING = { pending: "⏳ 待檢驗", loop: "🔄 重溫福音", q17_ok: "🟡 Q17 通過", q19_ok: "🟡 Q19 通過", passed: "✅ 通過檢驗" };
  const DIFF_LABEL = { easy: "容易", normal: "普通", hard: "困難" };

  let snap = null, busy = false, fresh = [];

  const USER_KEY = "needgod_user_id";
  const SESSION_KEY = "needgod_session_id";
  const isLocalHost = ["127.0.0.1", "localhost", ""].includes(window.location.hostname);
  const queryApi = new URLSearchParams(window.location.search).get("api");
  const metaApi = (document.querySelector('meta[name="needgod-api-base"]')?.getAttribute("content") || "").trim();
  const API_BASE = (queryApi !== null ? queryApi : (isLocalHost ? "" : metaApi)).replace(/\/+$/, "");

  function makeId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID().replace(/-/g, "");
    return Math.random().toString(36).slice(2) + Date.now().toString(36);
  }
  function getUserId() {
    try {
      let id = localStorage.getItem(USER_KEY);
      if (!id) { id = makeId(); localStorage.setItem(USER_KEY, id); }
      return id;
    } catch (_) { return "anonymous"; }
  }
  function getSessionId() {
    try { return localStorage.getItem(SESSION_KEY) || ""; } catch (_) { return ""; }
  }
  function setSessionId(sid) {
    try { if (sid) localStorage.setItem(SESSION_KEY, sid); else localStorage.removeItem(SESSION_KEY); } catch (_) {}
  }

  const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  async function api(path, body) {
    const isApi = path.startsWith("/api/");
    const url = isApi ? (API_BASE + path) : path;
    const headers = {};
    if (isApi) {
      headers["X-User-Id"] = getUserId();
      const sid = getSessionId();
      if (sid) headers["X-Session-Id"] = sid;
    }
    const opts = body ? { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(body) } : (isApi ? { headers } : {});
    const r = await fetch(url, opts);
    let j = {};
    try { j = await r.json(); } catch (_) {}
    if (!r.ok) { const e = new Error(j.error || j.detail || r.status); e.code = r.status; throw e; }
    return j;
  }

  /* ---------- chat ---------- */
  function add(cls, html, who) {
    const d = document.createElement("div");
    d.className = "msg " + cls;
    d.innerHTML = (who ? `<span class="who">${who}</span>` : "") + html;
    $("log").appendChild(d);
    $("log").scrollTop = $("log").scrollHeight;
    return d;
  }
  const label = () => (snap ? snap.persona_label : "聽眾");

  /* ---------- side panel ---------- */
  function stageOf(s) {
    const p = s.premises, c = s.conclusions;
    if (s.testing === "passed") return c.T3 ? 5 : 4;
    if (!p.P0) return 0;
    if (!c.T1) return 1;
    if (!c.T2b) return 2;
    return 3;
  }
  function skipped(s, ids) { return ids.every((i) => s.premises[i]) && ids.every((i) => s.prefulfilled.includes(i)); }

  function renderJourney(s) {
    const cur = stageOf(s), p = s.premises, c = s.conclusions;
    const done = [p.P0, c.T1, c.T2b, s.testing === "passed", c.T3];
    const skip = [false, skipped(s, LAW_IDS), skipped(s, GOSPEL_IDS), false, false];
    $("journey").innerHTML = STAGES.map((st, i) => {
      const cls = [done[i] ? "done" : "", skip[i] ? "skip" : "", i === cur ? "now" : ""].join(" ");
      const ico = skip[i] ? "⏭" : done[i] ? '<i class="fa-solid fa-check"></i>' : i;
      return `<li class="${cls}"><div class="dot">${ico}</div>${st.n}</li>`;
    }).join("");
  }

  function premRow(id, name, on, extra = "") {
    const isC = id.startsWith("T");
    const pre = !isC && snap.prefulfilled.includes(id);
    const cls = ["prem", on ? "on" : "", isC ? "concl" : "", pre ? "pre" : "", fresh.includes(id) ? "fresh" : "", snap.focus === id ? "focus" : ""].join(" ");
    const ico = on ? '<i class="fa-solid fa-circle-check"></i>' : isC ? '<i class="fa-solid fa-lock"></i>' : '<i class="fa-regular fa-circle"></i>';
    return `<div class="${cls}" title="${id}"><span class="id">${id}</span><span>${name}${pre ? ' <span class="tag">· 原本已信</span>' : ""}</span>${extra}<span class="ico">${ico}</span></div>`;
  }

  function renderBeliefs(s) {
    let h = "";
    for (const [title, ps, ts] of GROUPS) {
      h += `<div class="rp-group"><div class="rp-group-title">${title}</div>`;
      ps.forEach((id) => (h += premRow(id, PREMS[id], s.premises[id])));
      ts.forEach((id) => (h += premRow(id, "➔ " + CONCL[id], s.conclusions[id])));
      h += "</div>";
    }
    h += `<div class="rp-group"><div class="rp-group-title">🎯 測驗</div><div class="prem ${s.testing === "passed" ? "on" : ""}"><span class="id">Q17/19</span><span>${TESTING[s.testing] || s.testing}</span></div></div>`;
    $("beliefs").innerHTML = h;
  }

  const GUARD_LABEL = {
    stage1_to_2: "尚未完成律法階段（T1），不宜過早跳入福音",
    stage3_to_4: "尚未通過測驗階段（Q17 及 Q19），不宜過早進入栽培",
  };
  const fmtOpt = (letter, meta, say) =>
    `<button type="button" class="opt outline" data-ins="${esc(say).replace(/"/g, "&quot;")}"><b>選項 ${letter}（${esc(meta)}）</b>：「${esc(say)}」</button>`;

  let hintSeq = 0;
  async function loadDynamicHint(coaching, target) {
    const seq = ++hintSeq;
    try {
      const h = await api("/api/hint", { coaching });
      if (seq !== hintSeq || !target.isConnected) return;
      const opts = (h.options || []).map((o, i) => {
        const letter = "ABC"[i] || String(i + 1);
        const meta = [o.ref || "建議", o.why].filter(Boolean).join(" · ");
        return fmtOpt(letter, meta, o.say);
      }).join("");
      target.innerHTML = `<div class="rp-diag"><strong>💡 教練提示：</strong>${esc(h.diagnosis)}</div>${opts}`;
      $("log").scrollTop = $("log").scrollHeight;
    } catch (e) {
      if (seq !== hintSeq || !target.isConnected) return;
      const note = esc((coaching.note || "暫時未能生成即時建議").replace(/`/g, ""));
      const opts = (coaching.options || []).map((o, i) =>
        fmtOpt("ABC"[i] || String(i + 1), o.label, o.text)).join("");
      target.innerHTML = `<div class="rp-diag"><strong>💡 教練提示：</strong>${note}</div>${opts}`;
    }
  }

  function renderCoach(res) {
    const c = res && res.show_coaching && res.coaching;
    if (!c || res.debrief_ready || c.focus === "done") { hintSeq++; return; }
    const guardText = res && res.guardrail
      ? (GUARD_LABEL[res.guardrail] || (typeof res.guardrail === "string" ? res.guardrail : JSON.stringify(res.guardrail)))
      : "";
    const guard = guardText
      ? `<div class="rp-guard"><i class="fa-solid fa-triangle-exclamation"></i> 跳關警示：${esc(guardText)}</div>`
      : "";
    const html = `${guard}<div class="rp-dyn-hint"><div class="rp-diag"><strong>💡 教練提示：</strong><span class="rp-muted"><i class="fa-solid fa-spinner fa-spin"></i> 正在生成建議…</span></div></div>`;
    const box = add("hint", html);
    loadDynamicHint(c, box.querySelector(".rp-dyn-hint"));
  }

  function render(s, res) {
    snap = s;
    renderJourney(s); renderBeliefs(s); renderCoach(res);
    $("coachMode").value = s.coach_mode;
  }

  let debriefSeq = 0;
  async function loadDebrief() {
    const seq = ++debriefSeq;
    const box = add(
      "debrief",
      '<div class="rp-debrief-title"><strong>🏁 練習總結</strong></div><div class="rp-muted"><i class="fa-solid fa-spinner fa-spin"></i> 正在整理 3 點總結…</div>'
    );
    try {
      const d = await api("/api/debrief", {});
      if (seq !== debriefSeq || !box.isConnected) return;
      box.innerHTML =
        '<div class="rp-debrief-title"><strong>🏁 練習總結</strong></div>' +
        '<ul class="rp-debrief-list">' +
        `<li><b>最佳比喻／提問：</b>${esc(d.best_analogies || "")}</li>` +
        `<li><b>跳關／流程提醒：</b>${esc(d.guardrail_notes || "")}</li>` +
        `<li><b>實戰貼士：</b>${esc(d.real_life_tip || "")}</li>` +
        "</ul>";
      $("log").scrollTop = $("log").scrollHeight;
    } catch (e) {
      if (seq === debriefSeq && box.isConnected) {
        box.innerHTML = '<div class="rp-debrief-title"><strong>🏁 練習完成</strong></div><div class="rp-muted">（暫時未能生成 3 點總結，可重新開始或換個角色再試）</div>';
      }
    }
  }

  /* ---------- turn ---------- */
  async function send(text, hint) {
    if (busy) return;
    busy = true; $("send").disabled = true;
    if (!hint) add("me", esc(text), "你");
    const typing = hint ? null : add("them typing", "<span></span><span></span><span></span>");
    try {
      const res = await api("/api/turn", { text, hint: !!hint, coach: $("coachMode").value });
      if (typing) typing.remove();
      fresh = [...res.newly_flipped, ...res.newly_derived];
      if (res.listener) {
        const m = add("them", esc(res.listener), esc(label().split("（")[0]));
        const chips = [...res.newly_flipped.map((i) => `✨ ${i} ${PREMS[i]}`), ...res.newly_derived.map((i) => `🎉 ${i} ${CONCL[i]}`)];
        if (res.reply_lint_warnings && res.reply_lint_warnings.length) chips.push("⚠ 提及內部編號：" + res.reply_lint_warnings.join(","));
        if (chips.length) m.insertAdjacentHTML("beforeend", `<div class="chips">${chips.map((c) => `<span class="chip ${c.startsWith("⚠") ? "warn" : ""}">${esc(c)}</span>`).join("")}</div>`);
      }
      render(res, res);
      if (res.debrief_ready) loadDebrief();
    } catch (e) {
      if (typing) typing.remove();
      if (e.code === 404) {
        setSessionId("");
        add("sys", "⚠ 對話已過期或找不到紀錄，請按 <b>重新開始</b> 開始新一輪練習。");
      } else {
        add("sys", "⚠ " + esc(e.message));
      }
    } finally { busy = false; $("send").disabled = false; $("input").focus(); }
  }

  async function start(personaJson) {
    $("log").innerHTML = "";
    const body = { coach: $("coachMode").value };
    if (personaJson) body.persona_json = personaJson; else body.persona = $("persona").value;
    const r = await api("/api/init", body);
    if (r.session_id) setSessionId(r.session_id);
    add("sys", "你扮演佈道者，隨時可以按 <b>提示</b> 取得對話建議。");
    add("me", esc(r.opener), "你（開場白）");
    add("them", esc(r.opener_reply), esc(r.persona_label.split("（")[0]));
    if (personaJson) {
      const c = personaJson;
      add("sys", `🎭 自訂角色：<b>${esc(c.label)}</b><br>已信前提：${(c.premises || []).join(", ") || "無"} · 難度：${esc(DIFF_LABEL[c.difficulty] || c.difficulty || "普通")}${c.tone ? " · 語氣：" + esc(c.tone) : ""}${c.notes ? "<br>要求：" + esc(c.notes) : ""}`);
    }
    fresh = []; render(r, r);
  }

  async function restoreSession() {
    const sid = getSessionId();
    if (!sid) return false;
    try {
      const st = await api("/api/status");
      if (!st || !Array.isArray(st.history) || !st.history.length) return false;
      $("log").innerHTML = "";
      add("sys", "已自動恢復你上次嘅練習進度，可以繼續對話或按 <b>重新開始</b>。");
      const listenerName = esc((st.persona_label || "聽眾").split("（")[0]);
      st.history.forEach((h, idx) => {
        if (h.who === "user") add("me", esc(h.text), idx === 0 ? "你（開場白）" : "你");
        else add("them", esc(h.text), listenerName);
      });
      const builtIn = ["moralist", "atheist", "agnostic", "christian"];
      if (builtIn.includes(st.persona)) $("persona").value = st.persona;
      else if (st.persona_card) { customCard = st.persona_card; $("persona").value = "custom"; }
      fresh = [];
      render(st, null);
      return true;
    } catch (_) {
      setSessionId("");
      return false;
    }
  }

  async function boot() {
    const pdata = await api("./docs/premises.json");
    PREMS = Object.fromEntries(Object.entries(pdata.premises).map(([k, v]) => [k, v.label]));
    CONCL = Object.fromEntries(Object.entries(pdata.conclusions).map(([k, v]) => [k, v.label]));
    const byStage = (obj, st) => Object.keys(obj).filter((k) => obj[k].stage === st);
    LAW_IDS = byStage(pdata.premises, 1);
    GOSPEL_IDS = byStage(pdata.premises, 2);
    GROUPS = [
      ["🌍 創造主", byStage(pdata.premises, 0), []],
      ["⚖️ 律法", LAW_IDS, byStage(pdata.conclusions, 1)],
      ["✝️ 福音", GOSPEL_IDS, byStage(pdata.conclusions, 2)],
      ["🌱 栽培", [], byStage(pdata.conclusions, 4)],
    ];
    if (!(await restoreSession())) await start();
  }

  function resizeInput(el) {
    el.style.height = "auto";
    const maxH = parseFloat(getComputedStyle(el).maxHeight) || 128;
    const border = el.offsetHeight - el.clientHeight;
    const next = el.scrollHeight + border;
    el.style.height = Math.min(next, maxH) + "px";
    el.style.overflowY = next > maxH ? "auto" : "hidden";
  }

  /* ---------- events ---------- */
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = $("input").value.trim();
    if (!t) return;
    $("input").value = ""; $("input").style.height = ""; $("input").style.overflowY = "hidden";
    send(t);
  });
  $("input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
  });
  $("input").addEventListener("input", (e) => resizeInput(e.target));
  $("hintBtn").addEventListener("click", () => send("", true));
  $("debriefBtn").addEventListener("click", () => { if (!busy) loadDebrief(); });
  let customCard = null;
  $("restart").addEventListener("click", () => start($("persona").value === "custom" ? customCard : null));
  $("persona").addEventListener("change", () => {
    if ($("persona").value === "custom") $("customDlg").showModal(); else start();
  });
  const closeCustom = () => { $("customDlg").close(); if (!customCard) $("persona").value = "moralist"; };
  $("customClose").addEventListener("click", closeCustom);
  $("customCancel").addEventListener("click", closeCustom);
  $("customGo").addEventListener("click", async () => {
    const text = $("customText").value.trim();
    if (!text) return;
    const b = $("customGo"); b.disabled = true; b.setAttribute("aria-busy", "true");
    try {
      const r = await api("/api/persona", { text, difficulty: $("customDiff").value });
      customCard = r.card;
      $("customDlg").close();
      await start(customCard);
    } catch (e) { alert("無法建立角色：" + e.message); }
    finally { b.disabled = false; b.removeAttribute("aria-busy"); }
  });
  $("editCustom").addEventListener("click", () => { $("persona").value = "custom"; $("customDlg").showModal(); });
  $("log").addEventListener("click", (e) => {
    const b = e.target.closest(".opt");
    if (!b) return;
    const inp = $("input");
    inp.value = b.dataset.ins;
    resizeInput(inp);
    inp.focus();
  });
  const setDrawer = (open) => {
    $("side").classList.toggle("open", open);
    $("sideBackdrop").classList.toggle("open", open);
  };
  $("togglePanel").addEventListener("click", () => {
    if (window.matchMedia("(max-width: 900px)").matches) setDrawer(!$("side").classList.contains("open"));
    else document.querySelector(".rp").classList.toggle("collapsed");
  });
  $("closePanel").addEventListener("click", () => setDrawer(false));
  $("sideBackdrop").addEventListener("click", () => setDrawer(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setDrawer(false); });

  const setNav = () => document.documentElement.style.setProperty("--nav-h", document.querySelector(".site-nav").offsetHeight + "px");
  setNav(); window.addEventListener("resize", setNav);

  boot().catch((e) => add("sys", "⚠ 無法連接伺服器：" + esc(e.message) + (isLocalHost ? "<br>請執行 <code>uv run python roleplay_server.py</code>" : "<br>請稍後再試或檢查網絡連線。")));
})();
