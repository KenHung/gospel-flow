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
  const TESTING = { pending: "⏳ 待檢驗", loop: "🔄 回圈重溫", q17_ok: "🟡 Q17 通過", q19_ok: "🟡 Q19 通過", passed: "✅ 通過檢驗" };

  let snap = null, cfg = {}, busy = false, fresh = [];

  const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  async function api(path, body) {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json();
    if (!r.ok) { const e = new Error(j.error || r.status); e.code = r.status; throw e; }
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

  function renderFocus(s, res) {
    const f = s.focus;
    let h = f ? `<div><b>${f}</b> ${PREMS[f] || CONCL[f] || ""}</div>` : '<div class="rp-muted">—</div>';
    if (res && res.stuck_turns) h += `<div class="rp-muted">卡咗 ${res.stuck_turns} 回合</div>`;
    if (s.objection) h += `<div class="rp-obj"><b>聽眾反對：</b>${esc(s.objection)}</div>`;
    if (res && res.guardrail) h += `<div class="rp-guard"><i class="fa-solid fa-triangle-exclamation"></i> 跳關警示：${esc(typeof res.guardrail === "string" ? res.guardrail : JSON.stringify(res.guardrail))}</div>`;
    $("focus").innerHTML = h;
  }

  let hintSeq = 0;
  async function loadDynamicHint(txt) {
    const seq = ++hintSeq;
    $("dynHint").innerHTML = '<div class="rp-muted"><i class="fa-solid fa-spinner fa-spin"></i> 根據對話生成建議中…</div>';
    try {
      const h = await api("/api/hint", { static: txt });
      if (seq !== hintSeq) return;
      $("dynHint").innerHTML = `<div class="rp-diag">${esc(h.diagnosis)}</div>` + h.options.map((o) =>
        `<button class="opt outline" data-ins="${esc(o.say).replace(/"/g, "&quot;")}" data-asked="${esc((o.ref || "").match(/^Q\d+[a-z]?$/) ? o.ref : "")}"><b>${esc(o.ref || "建議")} · ${esc(o.why)}</b>${esc(o.say)}</button>`).join("");
    } catch (e) {
      if (seq === hintSeq) $("dynHint").innerHTML = '<div class="rp-muted">（動態建議暫時未能生成，請參考下方劇本原文）</div>';
    }
  }

  function renderCoach(res) {
    const txt = res && res.show_coaching && res.coaching;
    $("coachCard").hidden = !txt;
    if (!txt) { hintSeq++; return; }
    if (cfg.llm) loadDynamicHint(txt); else $("dynHint").innerHTML = "";
    const lines = txt.split("\n");
    $("coachHead").innerHTML = esc(lines[0].replace(/\*\*/g, "").replace(/`/g, ""));
    $("coachOpts").innerHTML = lines.slice(1).map((l) => {
      const m = l.match(/^-\s*(選項\s*\w)：`([^]*)`\s*$/);
      if (!m) return "";
      const body = m[2];
      const q = body.match(/^([^：]*)：「([^]*)」$/);
      const insert = q ? q[2] : body;
      return `<button class="opt outline" data-ins="${esc(insert).replace(/"/g, "&quot;")}" data-asked="${esc(q ? q[1].split(/[\s（(]/)[0] : "")}"><b>${m[1]}${q ? " · " + esc(q[1]) : ""}</b>${esc(insert)}</button>`;
    }).join("");
  }

  function render(s, res) {
    snap = s;
    renderJourney(s); renderBeliefs(s); renderFocus(s, res); renderCoach(res);
    $("raw").textContent = s.progress_block.replace(/```(text)?/g, "").trim();
    $("coachMode").value = s.coach_mode;
  }

  /* ---------- turn ---------- */
  async function send(text, hint) {
    if (busy) return;
    busy = true; $("send").disabled = true;
    if (!hint) add("me", esc(text), "你");
    const typing = hint ? null : add("them typing", "<span></span><span></span><span></span>");
    try {
      const body = { text, hint: !!hint, coach: $("coachMode").value };
      if (cfg.llm === false) {
        body.listener = $("dirReply").value.trim();
        const list = (v) => v.split(/[,，\s]+/).filter(Boolean);
        body.judgments = { asked: list($("dirAsked").value), flip: list($("dirFlip").value),
          objection: $("dirObj").value || null, mismatch: $("dirMismatch").checked };
        if (!hint && !body.listener) throw new Error("請先喺導演模式填寫聽眾回覆");
      }
      const res = await api("/api/turn", body);
      if (typing) typing.remove();
      fresh = [...res.newly_flipped, ...res.newly_derived];
      if (res.listener) {
        const m = add("them", esc(res.listener), esc(label().split("（")[0]));
        const chips = [...res.newly_flipped.map((i) => `✨ ${i} ${PREMS[i]}`), ...res.newly_derived.map((i) => `🎉 ${i} ${CONCL[i]}`)];
        if (res.lint && res.lint.length) chips.push("⚠ 洩漏編號：" + res.lint.join(","));
        if (chips.length) m.insertAdjacentHTML("beforeend", `<div class="chips">${chips.map((c) => `<span class="chip ${c.startsWith("⚠") ? "warn" : ""}">${esc(c)}</span>`).join("")}</div>`);
      }
      if (res.debrief_ready) add("sys", "🏁 練習完成！可以重新開始或換個角色再試。");
      render(res.snapshot, res);
      ["dirReply", "dirAsked", "dirFlip"].forEach((i) => ($(i).value = ""));
      $("dirObj").value = ""; $("dirMismatch").checked = false;
    } catch (e) {
      if (typing) typing.remove();
      add("sys", "⚠ " + esc(e.message));
    } finally { busy = false; $("send").disabled = false; $("input").focus(); }
  }

  async function start(personaJson) {
    $("log").innerHTML = "";
    const body = { coach: $("coachMode").value };
    if (personaJson) body.persona_json = personaJson; else body.persona = $("persona").value;
    const r = await api("/api/init", body);
    add("sys", "你扮演佈道者，右邊係聽眾嘅內部狀態。可以用 <b>提示</b> 取得教練建議。");
    add("me", esc(r.opener), "你（開場白）");
    add("them", esc(r.opener_reply), esc(r.snapshot.persona_label.split("（")[0]));
    if (personaJson) {
      const c = personaJson;
      add("sys", `🎭 自訂聽眾：<b>${esc(c.label)}</b><br>已信前提：${(c.premises || []).join(", ") || "無"} · 難度：${esc(c.difficulty || "normal")}${c.tone ? " · 語氣：" + esc(c.tone) : ""}${c.notes ? "<br>要求：" + esc(c.notes) : ""}`);
    }
    fresh = []; render(r.snapshot, null);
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
    cfg = await api("/api/config");
    $("modeBadge").textContent = cfg.llm ? "AI 聽眾 · " + cfg.model : "導演模式";
    $("director").hidden = !!cfg.llm;
    const cat = await api("/api/catalog");
    $("qlist").innerHTML = Object.entries(cat.questions).map(([k, v]) => `<option value="${k}">${esc(v.slice(0, 40))}</option>`).join("");
    $("dirObj").insertAdjacentHTML("beforeend", Object.keys(cat.objections).map((o) => `<option>${esc(o)}</option>`).join(""));
    await start();
  }

  /* ---------- events ---------- */
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = $("input").value.trim();
    if (!t) return;
    $("input").value = ""; $("input").style.height = "";
    send(t);
  });
  $("input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); }
  });
  $("input").addEventListener("input", (e) => { e.target.style.height = "auto"; e.target.style.height = e.target.scrollHeight + "px"; });
  $("hintBtn").addEventListener("click", () => send("", true));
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
  $("coachCard").addEventListener("click", (e) => {
    const b = e.target.closest(".opt");
    if (!b) return;
    $("input").value = b.dataset.ins;
    if (cfg.llm === false && b.dataset.asked) $("dirAsked").value = b.dataset.asked;
    $("input").focus();
  });
  $("togglePanel").addEventListener("click", () => {
    if (window.matchMedia("(max-width: 900px)").matches) $("side").classList.toggle("open");
    else document.querySelector(".rp").classList.toggle("collapsed");
  });

  const setNav = () => document.documentElement.style.setProperty("--nav-h", document.querySelector(".site-nav").offsetHeight + "px");
  setNav(); window.addEventListener("resize", setNav);

  boot().catch((e) => add("sys", "⚠ 無法連接伺服器：" + esc(e.message) + "<br>請執行 <code>python3 roleplay_server.py</code>"));
})();
