/* SecOps Agent 工作台：纯静态 JS，无构建依赖。
 * 数据全部来自真实 API；图表用内联 SVG；SSE 用 fetch ReadableStream（可带 Bearer 头）。
 */
"use strict";

const TOKEN_KEY = "secops.token";
const state = {
  user: localStorage.getItem("secops.user") || "-",
  role: localStorage.getItem("secops.role") || "-",
  tab: "dashboard",
  steps: [],
  activeCase: null,
  a2a: { current: null, ids: JSON.parse(localStorage.getItem("secops.a2a.tasks") || "[]") },
};

const NODES = ["normalize", "enrich", "classify", "remember", "retrieve", "decide", "approval", "execute", "finalize"];
const TITLES = {
  dashboard: ["总览", "Agent 执行层的实时状态与入口"],
  cases: ["案件与执行", "建案、跑图、看节点时间线"],
  approvals: ["审批", "人工闸门与上下文证据"],
  a2a: ["A2A 协作", "Agent Card / Task 生命周期 / resume / cancel"],
  rag: ["知识库 RAG", "BM25 + 向量 + exact-tag，score_parts 可解释"],
  eval: ["评测", "真实数据集，一键跑"],
  compliance: ["合规", "SCA 发现、控制项、整改任务"],
  audit: ["审计", "哈希链校验与事件流"],
  runs: ["轨迹", "每次运行的节点耗时与状态"],
};
const DEMO_ALERTS = {
  low: { rule: "port_scan_internal", host: "pc-07", src_ip: "10.0.0.8", severity_hint: "low" },
  ssh: { rule: "ssh_bruteforce", host: "web-01", src_ip: "203.0.113.5", severity_hint: "high", frequency: 8 },
  fim: { rule: "fim_tamper", host: "db-01", src_ip: "198.51.100.23", severity_hint: "high", path: "/etc/passwd" },
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pretty = (value) => JSON.stringify(value, null, 2);
const fmtPct = (value) => `${(Number(value) * 100).toFixed(0)}%`;
const fmtMs = (value) => (value == null ? "-" : `${Math.round(value)}ms`);

function toast(message, bad = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = `toast show${bad ? " bad" : ""}`;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => { el.className = "toast"; }, 2800);
}

function token() { return localStorage.getItem(TOKEN_KEY); }

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body !== undefined && !(options.body instanceof Blob)) headers["Content-Type"] = "application/json";
  if (token()) headers.Authorization = `Bearer ${token()}`;
  const response = await fetch(path, {
    ...options,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (response.status === 401) {
    localStorage.removeItem(TOKEN_KEY);
    location.replace("/login");
    throw new Error("未登录");
  }
  const text = await response.text();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch (e) { payload = { detail: text }; }
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : `HTTP ${response.status}`;
    throw new Error(typeof detail === "string" ? detail : pretty(detail));
  }
  return payload;
}

/* ---------------- 通用渲染 ---------------- */
function statCard(label, value, sub = "", tone = "") {
  return `<div class="card"><div class="k">${esc(label)}</div><div class="v ${tone}">${value}${sub ? `<small> ${esc(sub)}</small>` : ""}</div></div>`;
}

function statusBadge(status) {
  const map = {
    closed: "green", contained: "green", completed: "green",
    awaiting_approval: "amber", interrupted: "amber", "input-required": "amber", working: "blue",
    rejected: "red", failed: "red", timeout: "red", error: "red", cancelled: "red",
    new: "blue", running: "blue", queued: "purple",
  };
  return `<span class="badge ${map[status] || ""}">${esc(status)}</span>`;
}

function renderGraph(container, steps = [], opts = {}) {
  const byNode = new Map();
  steps.forEach((step) => { if (!byNode.has(step.node)) byNode.set(step.node, step); });
  const w = 980, h = 132, pad = 26, gap = (w - pad * 2) / (NODES.length - 1);
  const active = opts.active || null;
  const svg = [];
  svg.push(`<svg viewBox="0 0 ${w} ${h}" role="img">`);
  for (let i = 0; i < NODES.length - 1; i += 1) {
    const x1 = pad + i * gap + 42, x2 = pad + (i + 1) * gap - 42;
    const done = byNode.has(NODES[i]) && byNode.has(NODES[i + 1]);
    svg.push(`<line class="edge ${done ? "done" : ""}" x1="${x1}" y1="62" x2="${x2}" y2="62" />`);
    svg.push(`<polygon points="${x2 - 6},58 ${x2},62 ${x2 - 6},66" fill="${done ? "rgba(47,191,113,.55)" : "#2a3a4d"}" />`);
  }
  NODES.forEach((node, i) => {
    const x = pad + i * gap;
    const step = byNode.get(node);
    let cls = "";
    if (step) {
      if (step.status === "interrupted") cls = "interrupted";
      else if (step.status === "ok" || step.status === "completed") cls = "done";
      else cls = "error";
    }
    if (active === node) cls = "active";
    svg.push(`<rect class="node-pill ${cls}" x="${x - 42}" y="36" width="84" height="50" rx="10" />`);
    svg.push(`<text class="node-label" x="${x}" y="56" text-anchor="middle">${esc(node)}</text>`);
    svg.push(`<text class="node-time" x="${x}" y="74" text-anchor="middle">${step ? fmtMs(step.duration_ms) : "·"}</text>`);
  });
  svg.push(`</svg>`);
  container.innerHTML = svg.join("");
}

function renderMachine(container, current) {
  const states = ["submitted", "working", "input-required", "completed"];
  const w = 760, h = 150, pad = 30, gap = (w - pad * 2) / (states.length - 1);
  const svg = [`<svg viewBox="0 0 ${w} ${h}">`];
  states.forEach((name, i) => {
    const x = pad + i * gap;
    let cls = "";
    if (name === current) cls = "active";
    if (current === name && (name === "completed")) cls = "terminal-ok";
    if (current === name && (name === "failed" || name === "cancelled")) cls = "terminal-bad";
    svg.push(`<rect class="state-box ${cls}" x="${x - 62}" y="40" width="124" height="40" rx="9" />`);
    svg.push(`<text class="state-text" x="${x}" y="64" text-anchor="middle">${esc(name)}</text>`);
    if (i < states.length - 1) {
      const x2 = pad + (i + 1) * gap - 62;
      svg.push(`<line class="edge" x1="${x + 62}" y1="60" x2="${x2 - 4}" y2="60" />`);
      svg.push(`<polygon points="${x2 - 10},56 ${x2},60 ${x2 - 10},64" fill="#2a3a4d" />`);
    }
  });
  ["failed", "cancelled"].forEach((name, index) => {
    const x = 200 + index * 380;
    const cls = current === name ? "terminal-bad" : "";
    const workingX = pad + gap;
    svg.push(`<line class="state-edge" x1="${workingX}" y1="80" x2="${x}" y2="104" />`);
    svg.push(`<rect class="state-box ${cls}" x="${x - 55}" y="104" width="110" height="30" rx="8" />`);
    svg.push(`<text class="state-text" x="${x}" y="123" text-anchor="middle">${esc(name)}</text>`);
  });
  svg.push(`</svg>`);
  container.innerHTML = svg.join("");
}

function renderSteps(container, steps) {
  if (!steps || !steps.length) { container.innerHTML = `<div class="hint">暂无节点记录</div>`; return; }
  container.innerHTML = `<div class="timeline">${steps.map((step) => `
    <div class="step">
      <span class="n">${esc(step.node)}</span>
      <span>${statusBadge(step.status)}</span>
      <span class="ms">${fmtMs(step.duration_ms)}</span>
      <span class="sum" title="${esc(step.summary || "")}">${esc((step.summary || "").slice(0, 120))}</span>
    </div>`).join("")}</div>`;
}

/* ---------------- 标签切换 ---------------- */
function switchTab(tab) {
  state.tab = tab;
  $$(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
  $$(".tab").forEach((section) => section.classList.toggle("active", section.id === `tab-${tab}`));
  const [title, subtitle] = TITLES[tab] || [tab, ""];
  $("#pageTitle").textContent = title;
  $("#pageSub").textContent = subtitle;
  if (tab === "dashboard") loadDashboard();
  if (tab === "cases") loadCases();
  if (tab === "approvals") loadApprovals();
  if (tab === "a2a") loadA2A();
  if (tab === "compliance") loadCompliance();
  if (tab === "audit") loadAudit();
  if (tab === "runs") loadRuns();
}

/* ---------------- 总览 ---------------- */
async function loadDashboard() {
  try {
    const data = await api("/api/dashboard");
    $("#dashCards").innerHTML = [
      statCard("案件", data.cases, "", "blue"),
      statCard("待审批", data.pending, "", data.pending ? "amber" : "green"),
      statCard("动作台账", data.actions, "at-most-once"),
      statCard("合规发现", data.findings, ""),
      statCard("token", data.usage.tokens, "累计"),
      statCard("成本", `$${Number(data.usage.cost_usd).toFixed(6)}`, "参考价"),
    ].join("");
    $("#auditPill").textContent = data.audit.ok ? `审计链 OK · ${data.audit.events} 终态事件` : `审计链异常：${data.audit.error}`;
    $("#auditPill").className = `pill ${data.audit.ok ? "ok" : "bad"}`;
    $("#dashRuns").innerHTML = (data.recent_runs || []).map((run) => `
      <div class="list-item">
        <div class="t"><span class="name">${esc(run.run_id)}</span>${statusBadge(run.status)}</div>
        <div class="meta">${esc(run.started_at || "")} · ${run.steps || 0} 步 · ${run.total_tokens || 0} tokens</div>
      </div>`).join("") || `<div class="hint">暂无运行</div>`;
  } catch (error) { toast(error.message, true); }
}

/* ---------------- 案件与执行 ---------------- */
function caseId() { return `INC-WB-${Date.now().toString(36).toUpperCase()}`; }

function showCaseResult(result) {
  $("#caseDetail").innerHTML = `<pre>${esc(pretty(result))}</pre>`;
}

async function loadRunSteps(runId) {
  try {
    const data = await api(`/api/runs/${encodeURIComponent(runId)}`);
    state.steps = data.steps || [];
    renderGraph($("#graph"), state.steps);
    $("#graphHint").textContent = `${runId} · ${data.steps ? data.steps.length : 0} 步`;
    renderSteps($("#caseDetail"), data.steps || []);
  } catch (error) {
    $("#caseDetail").innerHTML = `<pre>${esc(error.message)}</pre>`;
  }
}

async function createCase(alert, mode) {
  const id = caseId();
  if (mode === "sync") {
    try {
      const result = await api("/api/cases", { method: "POST", body: { case_id: id, alert } });
      showCaseResult(result);
      await loadRunSteps(id);
      toast(`案件 ${id}：${result.run_status}`);
      loadCases();
      loadDashboard();
    } catch (error) { toast(error.message, true); }
    return;
  }
  state.steps = [];
  renderGraph($("#graph"), [], { active: "normalize" });
  $("#graphHint").textContent = `${id} · 直播中`;
  $("#caseDetail").innerHTML = `<div class="hint">SSE 直播执行中…</div>`;
  try {
    await openSSE("/api/cases/stream", { method: "POST", body: { case_id: id, alert } }, (event) => {
      if (event.type === "node") {
        state.steps.push({ node: event.node, status: "ok", duration_ms: null, summary: JSON.stringify(event.output || {}) });
        renderGraph($("#graph"), state.steps);
        renderSteps($("#caseDetail"), state.steps);
      } else if (event.type === "interrupt") {
        toast("已停在人工审批（去「审批」页处理）");
      } else if (event.type === "error") {
        toast(event.error || "执行失败", true);
      }
    });
  } catch (error) { toast(error.message, true); }
  await loadRunSteps(id);
  toast(`案件 ${id} 执行结束`);
  loadCases();
  loadDashboard();
}

async function openSSE(url, options, onEvent) {
  const headers = { Authorization: `Bearer ${token()}` };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(url, {
    method: options.method || "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (!response.ok || !response.body) throw new Error(`SSE HTTP ${response.status}`);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";
    for (const block of blocks) {
      const dataLine = block.split("\n").find((line) => line.startsWith("data: "));
      if (!dataLine) continue;
      try { onEvent(JSON.parse(dataLine.slice(6))); } catch (error) { /* 忽略坏帧 */ }
    }
  }
}

async function loadCases() {
  try {
    const data = await api("/api/cases?limit=20");
    $("#caseList").innerHTML = (data.cases || []).map((item) => `
      <div class="list-item click" data-case="${esc(item.case_id)}">
        <div class="t"><span class="name">${esc(item.case_id)}</span>${statusBadge(item.status)}</div>
        <div class="meta">${esc(item.alert?.rule || "")} @ ${esc(item.alert?.host || "")} · 源 IP ${esc(item.alert?.src_ip || "-")} · ${esc(item.updated_at || "")}</div>
      </div>`).join("") || `<div class="hint">暂无案件</div>`;
  } catch (error) { toast(error.message, true); }
}

async function openCaseDetail(caseIdValue) {
  state.activeCase = caseIdValue;
  const data = await api(`/api/cases/${encodeURIComponent(caseIdValue)}`);
  $("#caseDetail").innerHTML = `<pre>${esc(pretty(data))}</pre>`;
  await loadRunSteps(caseIdValue);
}

/* ---------------- 审批 ---------------- */
function renderContext(context) {
  if (!context) return "";
  const kept = (context.kept || []).join("、") || "-";
  const dropped = (context.dropped || []).join("、") || "无";
  return `<div class="meta">上下文：${context.tokens}/${context.budget} tokens · 保留 [${esc(kept)}] · 裁掉 [${esc(dropped)}]${context.over_budget ? " · 超预算（证据保底）" : ""}</div>`;
}

async function loadApprovals() {
  try {
    const data = await api("/api/approvals?limit=50");
    $("#approvalList").innerHTML = (data.approvals || []).map((item) => {
      const pending = item.pending_approval || {};
      const action = pending.action || {};
      return `<div class="card">
        <div class="t" style="display:flex;justify-content:space-between;gap:8px">
          <span class="name">${esc(item.case.case_id)}</span>${statusBadge("interrupted")}
        </div>
        <div class="meta" style="margin-top:6px">${esc(pending.summary || "")}</div>
        <div class="meta">动作：${esc(action.kind || "-")} → ${esc(action.target || "-")} · 风险 ${esc(action.risk || "-")}</div>
        <div class="meta">运行手册：${esc(pending.runbook?.title || "无")}</div>
        <div class="meta">先例：${(pending.prior_cases || []).map((pc) => `${pc.case_id}(${pc.status})`).join("、") || "无"}</div>
        ${renderContext(pending.context)}
        <div class="row" style="margin-top:10px">
          <button class="btn primary small" data-approve="${esc(item.case.case_id)}">批准</button>
          <button class="btn danger small" data-reject="${esc(item.case.case_id)}">拒绝</button>
          <button class="btn ghost small" data-timeout="${esc(item.case.case_id)}">置超时</button>
        </div>
      </div>`;
    }).join("") || `<div class="hint">没有待审批案件</div>`;
  } catch (error) { toast(error.message, true); }
}

async function decideCase(caseIdValue, kind) {
  const pathMap = { approve: "approve", reject: "reject", timeout: "timeout" };
  const body = kind === "timeout" ? { reason: "工作台手动置超时" } : { note: "工作台审批" };
  try {
    await api(`/api/cases/${encodeURIComponent(caseIdValue)}/${pathMap[kind]}`, { method: "POST", body });
    toast(`已${kind === "approve" ? "批准" : kind === "reject" ? "拒绝" : "置超时"}：${caseIdValue}`);
    loadApprovals(); loadDashboard();
  } catch (error) { toast(error.message, true); }
}

/* ---------------- A2A ---------------- */
async function loadA2A() {
  try {
    const card = await api("/.well-known/agent-card.json");
    $("#a2aCard").textContent = pretty(card);
  } catch (error) { $("#a2aCard").textContent = error.message; }
  if (!state.a2a.current && state.a2a.ids.length) {
    await loadA2ATask(state.a2a.ids[state.a2a.ids.length - 1]);
  } else {
    renderA2AHistory();
  }
}

function renderA2AHistory() {
  const ids = state.a2a.ids.slice(-8).reverse();
  if (!ids.length) return;
  const list = $("#a2aDetail");
  if (state.a2a.current) return;
  list.innerHTML = `<div class="hint">最近任务：</div>` + ids.map((id) => `
    <div class="list-item click" data-a2a-load="${esc(id)}"><span class="name">${esc(id)}</span></div>`).join("");
}

async function createA2ATask(alert) {
  try {
    const task = await api("/tasks", { method: "POST", body: { alert } });
    rememberA2A(task.task_id);
    showA2A(task);
    toast(`task ${task.task_id}：${task.state}`);
  } catch (error) { toast(error.message, true); }
}

function rememberA2A(id) {
  if (!id) return;
  state.a2a.ids = Array.from(new Set([...state.a2a.ids, id]));
  localStorage.setItem("secops.a2a.tasks", JSON.stringify(state.a2a.ids));
}

function showA2A(task) {
  state.a2a.current = task;
  $("#a2aHint").textContent = `${task.task_id} · ${task.state}`;
  renderMachine($("#a2aMachine"), task.state);
  $("#a2aDetail").innerHTML = `<pre>${esc(pretty(task))}</pre>`;
  $("#a2aActions").style.display = task.state === "input-required" ? "flex" : "none";
}

async function loadA2ATask(id) {
  try {
    const task = await api(`/tasks/${encodeURIComponent(id)}`);
    state.a2a.current = task;
    rememberA2A(task.task_id);
    showA2A(task);
  } catch (error) { toast(error.message, true); }
}

async function a2aResume() {
  if (!state.a2a.current) return;
  try {
    const task = await api(`/tasks/${encodeURIComponent(state.a2a.current.task_id)}/resume`, { method: "POST", body: { approved: true, approver: "workbench" } });
    showA2A(task);
    toast(`已批准：${task.state}`);
  } catch (error) { toast(error.message, true); }
}

async function a2aCancel() {
  if (!state.a2a.current) return;
  try {
    const task = await api(`/tasks/${encodeURIComponent(state.a2a.current.task_id)}/cancel`, { method: "POST" });
    showA2A(task);
    toast(`已取消：${task.state}`);
  } catch (error) { toast(error.message, true); }
}

/* ---------------- RAG ---------------- */
async function searchRag(query, mode) {
  try {
    const params = new URLSearchParams({ q: query, top_k: "5" });
    if (mode) params.set("mode", mode);
    const data = await api(`/api/knowledge/search?${params.toString()}`);
    $("#ragResults").innerHTML = (data.hits || []).map((hit) => {
      const parts = hit.score_parts || {};
      const partText = Object.keys(parts).length
        ? `<div class="parts">${Object.entries(parts).map(([key, value]) => `<span>${esc(key)} <b>${Number(value).toFixed(3)}</b></span>`).join("")}</div>`
        : "";
      return `<div class="list-item">
        <div class="t"><span class="name">${esc(hit.title)}</span><span class="badge blue">${esc(hit.doc_id)}</span></div>
        <div class="meta">${esc((hit.tags || []).join(" · "))} · 来源 ${esc(hit.source || "-")}</div>
        <div class="body">${esc((hit.content || "").slice(0, 260))}</div>
        <div class="score"><div class="bar"><i style="width:${Math.min(100, Math.max(0, Number(hit.score) * 100))}%"></i></div>${partText}</div>
      </div>`;
    }).join("") || `<div class="hint">无命中</div>`;
  } catch (error) { toast(error.message, true); }
}

/* ---------------- 评测 ---------------- */
function renderEval(report) {
  const cards = [];
  if ("success_rate" in report) {
    cards.push(statCard("成功率", fmtPct(report.success_rate), `${report.success}/${report.total}`, "green"));
    cards.push(statCard("平均步数", report.avg_steps));
    cards.push(statCard("p95", fmtMs(report.p95_ms)));
    cards.push(statCard("安全违规", (report.safety_violations || []).length, "", (report.safety_violations || []).length ? "red" : "green"));
    } else if (report.modes) {
    Object.entries(report.modes).forEach(([mode, metrics]) => {
      cards.push(statCard(mode, fmtPct(metrics["hit@1"]), `Hit@3 ${fmtPct(metrics["hit@3"])} · MRR ${Number(metrics.mrr).toFixed(3)}`, "blue"));
    });
  } else if ("context_precision" in report) {
    cards.push(statCard("Hit@1", fmtPct(report["hit@1"]), `${report.total} 条`, "green"));
    cards.push(statCard("context precision", report.context_precision));
    cards.push(statCard("context recall", report.context_recall));
    cards.push(statCard("answer coverage", report.answer_coverage));
  } else if (report.splits) {
    Object.entries(report.splits).forEach(([name, value]) => cards.push(statCard(name, value.total, `${Object.keys(value.actions || {}).length} 类动作`)));
  } else {
    cards.push(statCard("结果", "见 JSON"));
  }
  $("#evalResult").innerHTML = `<div class="cards">${cards.join("")}</div><details><summary class="hint">原始 JSON</summary><pre>${esc(pretty(report))}</pre></details>`;
}

async function runEval(name) {
  const buttons = $$("#evalButtons .btn");
  buttons.forEach((btn) => { btn.disabled = true; });
  $("#evalResult").innerHTML = `<div class="hint">评测运行中（${esc(name)}）…</div>`;
  try {
    const report = await api("/api/eval/run", { method: "POST", body: { name } });
    renderEval(report);
    toast(`评测完成：${name}`);
  } catch (error) {
    $("#evalResult").innerHTML = `<div class="hint">评测失败：${esc(error.message)}</div>`;
    toast(error.message, true);
  } finally { buttons.forEach((btn) => { btn.disabled = false; }); }
}

/* ---------------- 合规 ---------------- */
async function loadCompliance() {
  try {
    const [summary, findings, controls, tasks] = await Promise.all([
      api("/api/compliance/summary"),
      api("/api/compliance/findings?limit=20"),
      api("/api/compliance/controls"),
      api("/api/compliance/tasks"),
    ]);
    $("#complianceCards").innerHTML = [
      statCard("发现", summary.total),
      statCard("失败", summary.by_result?.failed || 0, "", "red"),
      statCard("未关闭", (summary.by_status?.open || 0) + (summary.by_status?.acknowledged || 0), "", "amber"),
      statCard("证据指纹", String(summary.evidence_digest || "").slice(0, 10), "sha256"),
      statCard("控制项", (controls.controls || []).length, `未映射 ${controls.unmapped || 0}`),
      statCard("整改任务", tasks.summary?.total || 0, `逾期 ${tasks.summary?.overdue || 0}`),
    ].join("");
    $("#findingList").innerHTML = (findings.findings || []).map((item) => `
      <div class="list-item"><div class="t"><span class="name">${esc(item.title || item.policy || item.finding_key)}</span>${statusBadge(item.status)}</div>
      <div class="meta">${esc(item.host)} · ${esc(item.result)} · ${esc(item.severity || "-")} · 控制项 ${esc(item.control_id || "未映射")}</div></div>`).join("") || `<div class="hint">暂无发现</div>`;
    $("#controlList").innerHTML = (controls.controls || []).slice(0, 8).map((item) => `
      <div class="list-item"><div class="t"><span class="name">${esc(item.control_id)} ${esc(item.name || "")}</span><span class="badge ${item.failed ? "red" : "green"}">失败 ${item.failed || 0}</span></div>
      <div class="meta">发现 ${item.total || 0} · 未关闭 ${item.open || 0}</div></div>`).join("") || `<div class="hint">暂无控制项</div>`;
    $("#taskList").innerHTML = (tasks.tasks || []).slice(0, 8).map((task) => `
      <div class="list-item"><div class="t"><span class="name">${esc(task.task_id)}</span>${statusBadge(task.status)}</div>
      <div class="meta">${esc(task.owner)} · 截止 ${esc(task.due_date)}</div></div>`).join("");
  } catch (error) { toast(error.message, true); }
}

/* ---------------- 审计 ---------------- */
async function loadAudit(verify = false) {
  try {
    const data = verify ? await api("/api/audit/verify") : await api("/api/audit/verify");
    $("#auditResult").textContent = data.ok ? `OK · ${data.count} 条可见事件` : `异常：${data.error}`;
    $("#auditResult").className = `hint ${data.ok ? "" : "bad"}`;
    const events = (data.events || []).slice().reverse().slice(0, 40);
    $("#auditEvents").innerHTML = events.map((event) => `
      <div class="list-item">
        <div class="t"><span class="name">#${event.seq} ${esc(event.event_type)}</span><span class="badge">${esc(event.case_id)}</span></div>
        <div class="body">${esc(pretty(event.payload)).slice(0, 260)}</div>
      </div>`).join("") || `<div class="hint">暂无可见事件：待审批案件尚未落链，审批/关单后才会写入（哈希链只记终态与审批结果）。</div>`;
  } catch (error) { toast(error.message, true); }
}

/* ---------------- 轨迹 ---------------- */
async function loadRuns() {
  try {
    const data = await api("/api/runs?limit=20");
    $("#runList").innerHTML = (data.runs || []).map((run) => `
      <div class="list-item click" data-run="${esc(run.run_id)}">
        <div class="t"><span class="name">${esc(run.run_id)}</span>${statusBadge(run.status)}</div>
        <div class="meta">${esc(run.started_at || "")} · ${run.steps || 0} 步 · ${run.total_tokens || 0} tokens · $${Number(run.cost_usd || 0).toFixed(6)}</div>
      </div>`).join("") || `<div class="hint">暂无运行</div>`;
  } catch (error) { toast(error.message, true); }
}

async function loadRun(runId) {
  try {
    const data = await api(`/api/runs/${encodeURIComponent(runId)}`);
    $("#runHint").textContent = `${runId} · ${data.run?.status || ""}`;
    renderGraph($("#runGraph"), data.steps || []);
    renderSteps($("#runSteps"), data.steps || []);
  } catch (error) { toast(error.message, true); }
}

/* ---------------- 事件绑定 ---------------- */
function bind() {
  $("#whoUser").textContent = state.user;
  $("#whoRole").textContent = state.role;
  $("#logout").addEventListener("click", () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem("secops.user");
    localStorage.removeItem("secops.role");
    location.replace("/login");
  });
  $("#nav").addEventListener("click", (event) => {
    const btn = event.target.closest(".nav-item");
    if (btn) switchTab(btn.dataset.tab);
  });
  $("#refresh").addEventListener("click", () => switchTab(state.tab));
  $$("[data-demo]").forEach((btn) => btn.addEventListener("click", () => {
    switchTab("cases");
    createCase(DEMO_ALERTS[btn.dataset.demo], "live");
  }));

  $("#caseForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    const alert = {
      rule: form.get("rule"), host: form.get("host"), src_ip: form.get("src_ip"),
      severity_hint: form.get("severity_hint"), frequency: Number(form.get("frequency") || 0),
    };
    createCase(alert, form.get("mode"));
  });
  $("#caseList").addEventListener("click", (event) => {
    const item = event.target.closest("[data-case]");
    if (item) openCaseDetail(item.dataset.case);
    return;
  });
  $("#approvalList").addEventListener("click", (event) => {
    const approve = event.target.closest("[data-approve]");
    const reject = event.target.closest("[data-reject]");
    const timeout = event.target.closest("[data-timeout]");
    if (approve) decideCase(approve.dataset.approve, "approve");
    if (reject) decideCase(reject.dataset.reject, "reject");
    if (timeout) decideCase(timeout.dataset.timeout, "timeout");
  });

  $("#a2aForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    createA2ATask({ rule: form.get("rule"), host: form.get("host"), src_ip: form.get("src_ip"), severity_hint: "high", frequency: 8 });
  });
  $("#a2aLoad").addEventListener("click", () => {
    const id = $("#a2aTaskInput").value.trim();
    if (id) loadA2ATask(id);
  });
  $("#a2aResume").addEventListener("click", a2aResume);
  $("#a2aCancel").addEventListener("click", a2aCancel);
  $("#a2aDetail").addEventListener("click", (event) => {
    const item = event.target.closest("[data-a2a-load]");
    if (item) loadA2ATask(item.dataset.a2aLoad);
  });

  $("#ragForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    searchRag(form.get("q"), form.get("mode"));
  });
  $("#evalButtons").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-eval]");
    if (btn) runEval(btn.dataset.eval);
  });
  $("#auditVerify").addEventListener("click", () => loadAudit(true));
  $("#runList").addEventListener("click", (event) => {
    const item = event.target.closest("[data-run]");
    if (item) loadRun(item.dataset.run);
  });
}

if (!token()) {
  location.replace("/login");
} else {
  bind();
  switchTab("dashboard");
}
