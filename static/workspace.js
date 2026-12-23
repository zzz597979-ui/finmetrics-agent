"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const fmt = (v) =>
  typeof v === "number"
    ? v !== 0 && Math.abs(v) < 0.0001
      ? v.toExponential(3)
      : Number(v.toFixed(6))
    : esc(v ?? "—");
const json = (v) => esc(JSON.stringify(v, null, 2));
const table = (head, rows) =>
  `<div class="table-scroll"><table><thead><tr>${head.map((x) => `<th>${esc(x)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((x) => `<td>${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
// Only formatted text is emitted; model-provided HTML stays escaped.
function answerInline(text) {
  return String(text).split(/(`[^`\n]+`|\\\([^\n]*?\\\)|\$\$[\s\S]*?\$\$|\$[^\n$]+\$)/g).map(part => {
    if (part.startsWith('`') && part.endsWith('`')) return `<code>${esc(part.slice(1,-1))}</code>`;
    if (part.startsWith('\\(') || part.startsWith('$')) return esc(part);
    return esc(part).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>').replace(/\*([^*\n]+)\*/g,'<em>$1</em>');
  }).join('');
}
function answerHtml(value) {
  const lines = String(value ?? '').replace(/\r\n?/g,'\n').split('\n');
  const blocks = [];
  const cells = line => line.trim().replace(/^\||\|$/g,'').split(/(?<!\\)\|/).map(x=>x.trim().replace(/\\\|/g,'|'));
  const separator = line => /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line || '');
  for (let i=0;i<lines.length;i++) {
    const line = lines[i].trim();
    if (!line) continue;
    if (line.startsWith('```')) {
      const body=[];
      while (++i<lines.length && !lines[i].trim().startsWith('```')) body.push(lines[i]);
      blocks.push(`<pre><code>${esc(body.join('\n'))}</code></pre>`); continue;
    }
    const mathEnd = line.startsWith('\\[') ? '\\]' : line.startsWith('$$') ? '$$' : '';
    if (mathEnd) {
      const body=[lines[i]];
      while (!body.join('\n').trim().slice(2).endsWith(mathEnd) && i+1<lines.length) body.push(lines[++i]);
      blocks.push(`<div class="math-block">${esc(body.join('\n'))}</div>`); continue;
    }
    if (line.includes('|') && separator(lines[i+1])) {
      const head=cells(line), dividers=cells(lines[i+1]);
      if (head.length===dividers.length) {
        const rows=[]; i++;
        while (i+1<lines.length && lines[i+1].includes('|') && cells(lines[i+1]).length===head.length) rows.push(cells(lines[++i]));
        blocks.push(`<div class="table-scroll"><table><thead><tr>${head.map(c=>`<th>${answerInline(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(c=>`<td>${answerInline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`); continue;
      }
    }
    const heading=line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) { const level=Math.min(heading[1].length+2,6); blocks.push(`<h${level}>${answerInline(heading[2])}</h${level}>`); continue; }
    const list=line.match(/^(?:[-+*]|\d+\.)\s+(.+)$/);
    if (list) {
      const ordered=/^\d+\./.test(line), items=[list[1]], pattern=ordered?/^\s*\d+\.\s+(.+)$/:/^\s*[-+*]\s+(.+)$/;
      let match;
      while ((match=(lines[i+1]||'').match(pattern))) { items.push(match[1]); i++; }
      const type=ordered?'ol':'ul'; blocks.push(`<${type}>${items.map(item=>`<li>${answerInline(item)}</li>`).join('')}</${type}>`); continue;
    }
    blocks.push(`<p>${answerInline(lines[i])}</p>`);
  }
  return blocks.join('');
}
function renderAnswerMath(root) {
  root.querySelectorAll('.rich-answer').forEach(el => {
    window.renderMathInElement?.(el, {delimiters:[{left:'$$',right:'$$',display:true},{left:'\\[',right:'\\]',display:true},{left:'\\(',right:'\\)',display:false},{left:'$',right:'$',display:false}],throwOnError:false,trust:false});
  });
}
async function api(path, body, method = "POST") {
  const headers = workspaceMode
    ? { "X-FinMetrics-Workspace": workspaceMode }
    : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch("/api/" + path, {
    method: body === undefined && method === "POST" ? "GET" : method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw Error(data.error || "请求失败");
  return data;
}
let noticeTimer;
function notice(message, status = "info") {
  $("#notice").textContent = message;
  $("#notice").dataset.status = status;
  $("#notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($("#notice").hidden = true), 7500);
}
function action(fn) {
  return async (e) => {
    try {
      await fn(e);
    } catch (err) {
      notice(err.message, "error");
    }
  };
}
function click(selector, fn) {
  $(selector).onclick = action(fn);
}
function dialog(title, content) {
  $("#dialog-title").textContent = title;
  $("#dialog-body").innerHTML = content;
  renderAnswerMath($("#dialog-body"));
  if (!$("#dialog").open) $("#dialog").showModal();
}
click("#dialog-close", () => $("#dialog").close());
function download(name, content, type = "text/plain;charset=utf-8") {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
let workspace = { conversations: [], datasets: [], course: [] },
  workspaceMode = null,
  supportedWorkspaces = [],
  current = null,
  bank = [],
  activePage = "analysis",
  dataTab = "mine",
  courseTab = "bank",
  reviewerMode = false,
  selectedTask = null,
  selectedDataset = null,
  reviewStep = "receive",
  ruleDrafts = {},
  activeReview = null;
const systems = ["SELF", "BASE1", "BASE2"];
const systemName = {
  SELF: "FinMetrics SELF",
  BASE1: "TRAE BASE1",
  BASE2: "WorkBuddy BASE2",
};
const criteria = ["结果", "方法", "证据", "解读", "表述"];
const phase = () => Number($("#phase").value);
let busy = false,
  importing = false,
  initialized = false,
  workspaceSwitching = false,
  historyRefreshing = false,
  workspaceLoadVersion = 0,
  draftTimer;
const currentPreferenceKey = () => "fin-current-" + workspaceMode;
const modelPreferenceKey = () => "fin-model-" + workspaceMode;
function page(name, updateHistory = true) {
  closeConversationMenu();
  activePage = name;
  ["analysis", "data", "course"].forEach(
    (p) => ($("#" + p).hidden = p !== name),
  );
  $$("[data-page]").forEach((x) =>
    x.classList.toggle("active", x.dataset.page === name),
  );
  if (updateHistory && location.hash !== "#" + name)
    history.pushState(null, "", "#" + name);
  window.scrollTo(0, 0);
  if (name === "analysis" && initialized)
    refreshHistory().catch((e) => notice(e.message, "error"));
  if (name === "data") renderDatasets();
  if (name === "course")
    renderCourse().catch((e) => notice(e.message, "error"));
}
window.addEventListener("hashchange", () => {
  const name = location.hash.slice(1);
  if (["analysis", "data", "course"].includes(name)) page(name, false);
});
$$("[data-page]").forEach(
  (b) => (b.onclick = action(() => page(b.dataset.page))),
);
click("#sidebar-toggle", () =>
  document.body.classList.toggle("sidebar-closed"),
);
if (innerWidth < 780) document.body.classList.add("sidebar-closed");
async function loadWorkspace() {
  const requestedMode = workspaceMode;
  const version = ++workspaceLoadVersion;
  const data = await api("workspace");
  if (requestedMode !== workspaceMode || version !== workspaceLoadVersion)
    return;
  workspace = data;
  if (current)
    current = workspace.conversations.find((c) => c.id === current.id) || null;
}
async function refreshHistory() {
  if (
    !initialized ||
    busy ||
    importing ||
    workspaceSwitching ||
    historyRefreshing ||
    $("#dialog").open
  )
    return;
  historyRefreshing = true;
  const previousId = current?.id;
  const requestedMode = workspaceMode;
  try {
    await loadWorkspace();
    if (requestedMode !== workspaceMode) return;
    if (previousId && !current) {
      current = workspace.conversations.find((c) => !c.archived) || null;
      if (current) localStorage.setItem(currentPreferenceKey(), current.id);
      else localStorage.removeItem(currentPreferenceKey());
      renderChat();
    } else renderHistory();
  } finally {
    historyRefreshing = false;
  }
}
window.addEventListener("focus", () =>
  refreshHistory().catch((e) => notice(e.message, "error")),
);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden)
    refreshHistory().catch((e) => notice(e.message, "error"));
});
function allData() {
  return [...workspace.datasets, ...workspace.course];
}
function dataName(id) {
  return allData().find((d) => d.id === id)?.name || id;
}
async function newChat(datasets = []) {
  if (busy) throw Error("请等待当前分析完成");
  await saveDraft();
  current = await api("conversations", { datasets });
  await loadWorkspace();
  localStorage.setItem(currentPreferenceKey(), current.id);
  renderChat();
  page("analysis");
  $("#question").focus();
}
async function saveDraft() {
  clearTimeout(draftTimer);
  if (!current || busy) return;
  const draft = $("#question").value;
  if (draft !== current.draft) {
    current = await api("conversations/" + current.id, { draft });
  }
}
click("#new-chat", () => newChat());
$("#question").addEventListener("input", () => {
  clearTimeout(draftTimer);
  draftTimer = setTimeout(
    () => saveDraft().catch((e) => notice(e.message, "error")),
    350,
  );
});
$("#question").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
});
$("#composer").onsubmit = action(async (e) => {
  e.preventDefault();
  const question = $("#question").value.trim();
  if (!question || busy) return;
  if (!current) {
    await newChat();
    $("#question").value = question;
  }
  const mode = $("#model").value;
  if (
    mode !== "offline" &&
    !confirm(
      "将向 " +
        mode +
        " 发送问题、已选课程文件的字段说明及计算结果。可能产生费用，确认继续？",
    )
  )
    return;
  busy = true;
  $("#send").disabled = true;
  $("#chat-messages").insertAdjacentHTML(
    "beforeend",
    `<div class="user-msg">${esc(question)}</div><p class="muted" id="pending">正在执行分析…</p>`,
  );
  $("#chat-scroll").scrollTop = $("#chat-scroll").scrollHeight;
  try {
    current = await api("conversations/" + current.id + "/turns", {
      question,
      model: mode,
      authorize: mode !== "offline",
    });
    await loadWorkspace();
    renderChat();
  } finally {
    busy = false;
    $("#send").disabled = false;
    $("#pending")?.remove();
  }
});
function modelHint() {
  $("#model-hint").textContent =
    $("#model").value === "offline"
      ? "本地计算 · 无模型费用"
      : "在线模型 · 发送前确认费用";
}
async function refreshModels(preferred) {
  const config = await api("models");
  const models = config.models;
  const menu = $("#model");
  menu.replaceChildren(
    ...models.map(
      (model) => new Option(model === "offline" ? "离线试算" : model, model),
    ),
  );
  if (!config.review && !models.includes("deepseek-flash"))
    menu.add(new Option("连接 DeepSeek…", "__connect__"));
  menu.value = models.includes(preferred) ? preferred : "offline";
  localStorage.setItem(modelPreferenceKey(), menu.value);
  modelHint();
  const trial = $("#trial-model");
  if (trial) {
    const online = models.filter((model) => model !== "offline");
    trial.replaceChildren(
      ...(online.length
        ? online.map((model) => new Option(model, model))
        : [new Option("未配置在线模型", "")]),
    );
    if ($("#trial")) $("#trial").disabled = config.review || !online.length;
  }
  if (!config.review) {
    const state = await api("providers/deepseek");
    $("#api-settings").hidden = false;
    $("#api-settings").textContent =
      `DeepSeek · ${state.verified ? "已连接" : state.configured ? "已配置" : "未连接"}`;
    $("#api-settings").classList.toggle("connected", state.verified);
  } else $("#api-settings").hidden = true;
}
async function openProviderSettings() {
  if (reviewerMode) return;
  const state = await api("providers/deepseek");
  dialog(
    "DeepSeek 连接设置",
    `<form id="deepseek-form"><div class="note">模型 deepseek-flash · ${state.verified ? "已通过接口验证" : state.configured ? "已有密钥配置，等待验证" : "请配置 API Key"}</div><label class="field">API Key<input type="password" id="deepseek-key" placeholder="${state.configured ? "留空验证当前密钥" : "粘贴 DeepSeek API Key"}" autocomplete="off" spellcheck="false" ${state.configured ? "" : "required"}></label><p class="muted">密钥仅用于本机当前服务的验证与调用。连接验证读取模型列表，不会提交题目。</p><p id="deepseek-status" class="muted" role="status"></p><div class="picker-footer"><button type="button" id="cancel-deepseek">取消</button><button id="connect-deepseek" type="submit" class="primary">验证并连接</button></div></form>`,
  );
  click("#cancel-deepseek", () => $("#dialog").close());
  $("#deepseek-form").onsubmit = action(async (event) => {
    event.preventDefault();
    const key = $("#deepseek-key").value;
    $("#deepseek-key").value = "";
    $("#connect-deepseek").disabled = true;
    $("#deepseek-status").textContent = "正在验证连接…";
    try {
      await api("providers/deepseek", { key });
      await refreshModels("deepseek-flash");
      $("#dialog").close();
      notice("DeepSeek 验证成功，已切换为在线模型。");
    } catch (error) {
      $("#deepseek-status").textContent = error.message;
      $("#deepseek-status").classList.add("error-text");
      $("#connect-deepseek").disabled = false;
    }
  });
}
click("#api-settings", openProviderSettings);
$("#model").onchange = action(async () => {
  if ($("#model").value === "__connect__") {
    $("#model").value = localStorage.getItem(modelPreferenceKey()) || "offline";
    await openProviderSettings();
  } else localStorage.setItem(modelPreferenceKey(), $("#model").value);
  modelHint();
});
function renderChat() {
  const conv = current;
  $("#chat-title").textContent = conv ? conversationLabel(conv) : "新对话";
  $("#question").value = conv?.draft || "";
  $("#chat-detail").hidden = !conv?.datasets?.length;
  const turns = conv?.turns || [];
  $("#chat-messages").innerHTML = turns.length
    ? turns
        .map(
          (t, i) =>
            `<div class="user-msg">${esc(t.result.question)}</div><div class="assistant-msg" id="turn-${i}"><div class="assistant-heading"><span class="brand-mark">ƒ</span> FinMetrics <span class="tag ${t.result.status === "完成" ? "good" : "bad"}">${esc(t.result.status)}</span><small>${esc(t.result.model)} · ${fmt(t.result.seconds)} 秒</small></div>${resultView(t.result)}<button data-turn="${i}" class="text-button">查看结果 ↗</button></div>`,
        )
        .join("")
    : `<div class="welcome"><span class="brand-mark">ƒ</span><h1>今天想分析什么？</h1><p>提出计量问题，或添加数据，检查样本、运行回归并比较模型。</p></div>`;
  $$("[data-turn]").forEach(
    (b) => (b.onclick = () => showResult(Number(b.dataset.turn))),
  );
  renderAnswerMath($("#chat-messages"));
  const ids = conv?.datasets || [];
  $("#selected-data").innerHTML = ids
    .map(
      (id, i) =>
        `<span class="chip"><button data-preview="${i}">${esc(dataName(id))}</button><button data-remove="${i}" aria-label="解除数据关联">×</button></span>`,
    )
    .join("");
  $$("[data-preview]").forEach(
    (b) => (b.onclick = action(() => openData(ids[+b.dataset.preview], true))),
  );
  $$("[data-remove]").forEach(
    (b) =>
      (b.onclick = action(() =>
        setData(ids.filter((_, i) => i !== +b.dataset.remove)),
      )),
  );
  $("#sidebar-data").innerHTML =
    `<div class="side-heading">本次数据</div>${ids.map((id, i) => `<button class="side-item" data-side-data="${i}">▤ ${esc(dataName(id))}</button>`).join("")}<button class="text-button" id="side-add">＋ 添加数据</button>`;
  click("#side-add", chooseData);
  $$("[data-side-data]").forEach(
    (b) => (b.onclick = action(() => openData(ids[+b.dataset.sideData], true))),
  );
  $("#sidebar-results").innerHTML = turns.length
    ? `<div class="side-heading">分析结果</div>${turns.map((t, i) => `<button class="side-item" data-side-turn="${i}">◫ 第 ${i + 1} 轮 · ${esc(t.result.steps?.[0] ? JSON.parse(t.result.steps[0].code).op : t.result.status)}</button>`).join("")}`
    : "";
  $$("[data-side-turn]").forEach(
    (b) => (b.onclick = () => showResult(+b.dataset.sideTurn)),
  );
  renderHistory();
  $("#chat-scroll").scrollTop = $("#chat-scroll").scrollHeight;
}
function resultView(result) {
  let html = `<div class="answer rich-answer">${answerHtml(result.reply)}</div>`;
  if (result.comparison) {
    const c = result.comparison;
    html += table(
      ["模型", "系数", "标准误", "样本量", "R²"],
      [
        ["基准", fmt(c.old.coef), fmt(c.old.se), c.old_n, fmt(c.old_r2)],
        ["调整后", fmt(c.new.coef), fmt(c.new.se), c.new_n, fmt(c.new_r2)],
      ],
    );
  }
  for (const s of result.steps || []) {
    try {
      html += toolView(s);
    } catch (e) {
      html += `<pre>${esc(s.output)}</pre>`;
    }
  }
  if (result.errors?.length)
    html += `<details><summary>错误与重试</summary><pre>${json(result.errors)}</pre></details>`;
  return html;
}
function toolView(s) {
  const c = JSON.parse(s.code),
    r = JSON.parse(s.output);
  let out = `<div class="result-box"><h3>${esc(c.op)} · ${esc(c.file)}</h3>`;
  if (r.estimates) {
    out += `<p class="muted">N = ${r.n} · R² = ${fmt(r.R2)} · 剔除 ${r.excluded} · 固定效应 ${esc(r.FE.join(" + ") || "无")}</p>`;
    for (const [method, values] of Object.entries(r.estimates))
      out += table(
        ["变量", "系数", method + " 标准误", "统计量", "p 值"],
        Object.entries(values).map(([name, v]) => [
          esc(name),
          fmt(v.coef),
          fmt(v.se),
          fmt(v.t),
          fmt(v.p),
        ]),
      );
  } else if (c.op === "describe") {
    const numeric=Object.entries(r).filter(([,v])=>Object.hasOwn(v,'mean'));
    const categories=Object.entries(r).filter(([,v])=>!Object.hasOwn(v,'mean'));
    if(numeric.length) out += table(
      ["数值变量", "有效数", "缺失", "均值", "标准差", "中位数", "最小值", "最大值"],
      numeric.map(([name, v]) => [
        esc(name),
        ...["count", "missing", "mean", "std", "50%", "min", "max"].map((k) =>
          fmt(v[k]),
        ),
      ]),
    );
    if(categories.length) out += table(['分类字段','有效数','缺失','不同类别数','众数','频数'],categories.map(([name,v])=>[esc(name),...['count','missing','unique','top','freq'].map(k=>fmt(v[k]))]));
  } else if (c.op === "audit") {
    if(r.groups){
      const columns=(c.cols || []).filter(name=>Object.hasOwn(r.summary?.[name] || {},'total'));
      const rows=[...Object.entries(r.groups),['全表合计',r.summary]];
      out += table(['分组 '+(c.by || []).join('、'),'样本量',...columns.flatMap(name=>[`${name} 合计`,`${name} 均值`])],rows.map(([name,summary])=>[esc(name),fmt(summary.n),...columns.flatMap(column=>[fmt(summary[column]?.total),fmt(summary[column]?.mean)])]));
    }
    if(r.maximum?.length){
      const columns=Object.keys(r.maximum[0]);
      out += `<h3>最大值记录</h3>${table(columns,r.maximum.map(row=>columns.map(column=>fmt(row[column]))))}`;
    }
    out += table(
      ["字段", "缺失数"],
      Object.entries(r.missing || {}).map(([k, v]) => [esc(k), v]),
    );
  } else out += `<pre>${json(r)}</pre>`;
  return (
    out +
    `<details><summary>工具参数与完整输出</summary><pre>${json(c)}</pre><pre>${json(r)}</pre></details></div>`
  );
}
function showResult(i) {
  const t = current.turns[i];
  openDetail(
    `第 ${i + 1} 轮 · 分析结果`,
    resultView(t.result) +
      `<button id="export-result">导出工具结果</button><details><summary>输入数据版本</summary><pre>${json(t.versions)}</pre></details>`,
  );
  click("#export-result", () =>
    download(
      `finmetrics-turn-${i + 1}.json`,
      JSON.stringify(t, null, 2),
      "application/json",
    ),
  );
  $("#turn-" + i)?.scrollIntoView({ block: "start" });
}
function openDetail(title, content) {
  $("#detail-title").textContent = title;
  $("#detail-body").innerHTML = content;
  renderAnswerMath($("#detail-body"));
  $("#detail").hidden = false;
}
click("#close-detail", () => {
  $("#detail").hidden = true;
  $("#detail").classList.remove("full");
});
click("#wide-detail", () => $("#detail").classList.toggle("full"));
click("#chat-detail", () => openData(current.datasets[0], true));
function conversationLabel(conversation) {
  const matching = workspace.conversations.filter(
    (c) => c.title === conversation.title,
  );
  return matching.length > 1
    ? `${conversation.title} ${matching.length - matching.findIndex((c) => c.id === conversation.id)}`
    : conversation.title;
}
function closeConversationMenu() {
  $("#conversation-menu").hidden = true;
  $("[data-conversation-more][aria-expanded='true']")?.setAttribute(
    "aria-expanded",
    "false",
  );
}
async function updateConversation(conversation, patch) {
  if (busy) throw Error("请等待当前分析完成");
  await saveDraft();
  await api("conversations/" + conversation.id, patch);
  await loadWorkspace();
  if (patch.archived && current?.id === conversation.id) {
    current = workspace.conversations.find((c) => !c.archived) || null;
    if (current) localStorage.setItem(currentPreferenceKey(), current.id);
    else localStorage.removeItem(currentPreferenceKey());
    $("#detail").hidden = true;
  }
  renderChat();
}
function openConversationMenu(conversation, trigger) {
  const alreadyOpen = trigger.getAttribute("aria-expanded") === "true";
  closeConversationMenu();
  if (alreadyOpen) return;
  const menu = $("#conversation-menu");
  menu.innerHTML = `<button type="button" role="menuitem" data-conversation-action="rename"><span class="menu-icon" aria-hidden="true">✎</span>重命名</button>${conversation.archived ? '<div class="menu-divider" role="separator"></div><button type="button" role="menuitem" class="restore-action" data-conversation-action="restore"><span class="menu-icon" aria-hidden="true">↶</span>恢复对话</button><button type="button" role="menuitem" class="delete-action" data-conversation-action="delete"><span class="menu-icon" aria-hidden="true">×</span>删除对话</button>' : `<button type="button" role="menuitem" class="pin-action" data-conversation-action="pin"><span class="menu-icon" aria-hidden="true">${conversation.pinned ? "↓" : "↑"}</span>${conversation.pinned ? "取消置顶" : "置顶对话"}</button><div class="menu-divider" role="separator"></div><button type="button" role="menuitem" class="archive-action" data-conversation-action="archive"><span class="menu-icon" aria-hidden="true">▣</span>归档对话</button>`}`;
  trigger.setAttribute("aria-expanded", "true");
  menu.hidden = false;
  const rect = trigger.getBoundingClientRect();
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(rect.right + 6, innerWidth - width - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(rect.top, innerHeight - height - 8))}px`;
  menu.querySelectorAll("[data-conversation-action]").forEach((button) => {
    button.onclick = action(async () => {
      const kind = button.dataset.conversationAction;
      closeConversationMenu();
      if (kind === "delete") {
        dialog(
          "删除已归档对话",
          `<p>确定永久删除「${esc(conversationLabel(conversation))}」及其中的消息和分析记录？已导入的数据文件仍将保留。</p><div class="picker-footer"><button id="cancel-delete">取消</button><button id="confirm-delete" class="danger">永久删除</button></div>`,
        );
        click("#cancel-delete", () => $("#dialog").close());
        click("#confirm-delete", async () => {
          if (busy) throw Error("请等待当前分析完成");
          await saveDraft();
          const wasCurrent = current?.id === conversation.id;
          await api("conversations/" + conversation.id, undefined, "DELETE");
          await loadWorkspace();
          if (wasCurrent) {
            current = workspace.conversations.find((c) => !c.archived) || null;
            if (current)
              localStorage.setItem(currentPreferenceKey(), current.id);
            else localStorage.removeItem(currentPreferenceKey());
            $("#detail").hidden = true;
          }
          renderChat();
          $("#dialog").close();
          notice("已删除该归档对话");
        });
        return;
      }
      if (kind === "rename") {
        dialog(
          "重命名对话",
          `<form id="rename-conversation-form"><label class="field">对话名称<input id="rename-conversation-title" value="${esc(conversation.title)}" maxlength="100" required></label><div class="toolbar"><button type="button" id="cancel-rename">取消</button><button type="submit" class="primary">保存名称</button></div></form>`,
        );
        click("#cancel-rename", () => $("#dialog").close());
        $("#rename-conversation-title").select();
        $("#rename-conversation-form").onsubmit = action(async (event) => {
          event.preventDefault();
          const title = $("#rename-conversation-title").value.trim();
          if (!title) throw Error("请输入对话名称");
          await updateConversation(conversation, { title });
          $("#dialog").close();
        });
        return;
      }
      await updateConversation(
        conversation,
        kind === "pin"
          ? { pinned: !conversation.pinned }
          : { archived: kind === "archive" },
      );
    });
  });
  menu.querySelector("button").focus({ preventScroll: true });
}
document.addEventListener("pointerdown", (event) => {
  if (!event.target.closest("#conversation-menu, [data-conversation-more]"))
    closeConversationMenu();
});
document.addEventListener("keydown", (event) => {
  const menu = $("#conversation-menu");
  if (menu.hidden) return;
  if (event.key === "Escape") {
    const trigger = $("[data-conversation-more][aria-expanded='true']");
    closeConversationMenu();
    trigger?.focus();
  } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
    event.preventDefault();
    const items = [...menu.querySelectorAll("button")];
    const index = items.indexOf(document.activeElement);
    items[
      (index + (event.key === "ArrowDown" ? 1 : -1) + items.length) %
        items.length
    ].focus();
  }
});
$("#sidebar").addEventListener("scroll", closeConversationMenu, {
  passive: true,
});
window.addEventListener("resize", closeConversationMenu);
function renderHistory() {
  closeConversationMenu();
  const term = $("#history-search").value.toLowerCase();
  const visible = workspace.conversations.filter((c) =>
    conversationLabel(c).toLowerCase().includes(term),
  );
  const list = visible
    .filter((c) => !c.archived)
    .sort((a, b) => Number(b.pinned) - Number(a.pinned));
  const row = (c) =>
    `<div class="conversation-row ${c.id === current?.id ? "active" : ""} ${c.pinned ? "pinned" : ""}"><button class="side-item" data-conv="${esc(c.id)}" title="${esc(conversationLabel(c))}" ${c.id === current?.id ? 'aria-current="true"' : ""}><span class="conversation-icon" aria-hidden="true">${c.pinned ? "◆" : "◷"}</span><span class="conversation-title">${esc(conversationLabel(c))}</span></button><button type="button" class="conversation-more" data-conversation-more="${esc(c.id)}" aria-label="${esc(conversationLabel(c))}的操作" aria-haspopup="menu" aria-expanded="false" title="对话操作">⋯</button></div>`;
  $("#conversations").innerHTML =
    list.map(row).join("") || '<small class="history-empty">暂无对话</small>';
  const archived = visible.filter((c) => c.archived);
  $("#archived-conversations").hidden = !archived.length;
  if (
    archived.length &&
    (!list.length || archived.some((c) => c.id === current?.id))
  )
    $("#archived-conversations").open = true;
  $("#archived-count").textContent = archived.length;
  $("#archived-list").innerHTML = archived.map(row).join("");
  $$("[data-conv]").forEach(
    (b) =>
      (b.onclick = action(async () => {
        if (busy) return;
        await saveDraft();
        current = workspace.conversations.find((c) => c.id === b.dataset.conv);
        localStorage.setItem(currentPreferenceKey(), current.id);
        $("#detail").hidden = true;
        renderChat();
      })),
  );
  $$("[data-conversation-more]").forEach((button) => {
    button.onclick = () =>
      openConversationMenu(
        workspace.conversations.find(
          (c) => c.id === button.dataset.conversationMore,
        ),
        button,
      );
  });
}
$("#history-search").oninput = renderHistory;
click("#archive-button", async () => {
  const history = await api("history");
  dialog(
    "只读历史记录",
    history
      .map(
        (r, i) =>
          `<button class="list-row" data-old="${i}"><b>${esc(r.question)}</b><small>${esc(r.group)} · ${esc(r.date)}</small></button>`,
      )
      .join("") || "暂无旧记录",
  );
  $$("[data-old]").forEach(
    (b) =>
      (b.onclick = () => {
        const r = history[+b.dataset.old];
        dialog(
          "历史结果",
          `<p>${esc(r.question)}</p>${resultView(r)}<button id="copy-old">复制问题到新对话</button>`,
        );
        click("#copy-old", async () => {
          $("#dialog").close();
          await newChat();
          $("#question").value = r.question;
          await saveDraft();
        });
      }),
  );
});
async function setData(ids) {
  if (busy) throw Error("请等待当前分析完成");
  if (!current) await newChat();
  current = await api("conversations/" + current.id, {
    datasets: ids,
    draft: $("#question").value,
  });
  await loadWorkspace();
  renderChat();
}
function selectFileCard(
  id,
  name,
  metadata,
  checked,
  attribute = "data-choice",
) {
  return `<label class="file-choice"><input type="checkbox" ${attribute}="${esc(id)}" ${checked ? "checked" : ""}><span class="file-choice-text"><b>${esc(name)}</b>${metadata ? `<small>${esc(metadata)}</small>` : ""}</span></label>`;
}
function updateChoiceCount(attribute, id) {
  const items = $$(`[${attribute}]`);
  const update = () => {
    $(id).textContent =
      `已选择 ${items.filter((item) => item.checked).length} 份`;
  };
  items.forEach((item) => item.addEventListener("change", update));
  update();
}
function chooseData() {
  const groups = [
    ["我的数据", workspace.datasets],
    ["课程数据", workspace.course],
  ];
  const content = groups
    .map(([name, items]) => {
      const available = items.filter((d) => d.available);
      return available.length
        ? `<h3 class="picker-heading">${esc(name)} <small>${available.length} 份</small></h3><div class="file-choices">${available.map((d) => selectFileCard(d.id, d.name, d.sheet || "", current?.datasets.includes(d.id))).join("")}</div>`
        : "";
    })
    .join("");
  dialog(
    "添加数据",
    `<div class="picker-import" id="picker-drop"><div><b>已有数据</b><p class="muted">选择要关联到当前对话的文件，也可直接拖入新文件。</p></div><button id="choose-import">↑ 导入数据</button></div><div class="picker-list">${content || '<p class="muted">暂无数据，请先导入。</p>'}</div><div class="picker-footer"><span id="choice-count" class="muted"></span><button id="choose-confirm" class="primary">应用到当前对话</button></div>`,
  );
  click("#choose-import", openImportDialog);
  attachFileDrop($("#picker-drop"));
  updateChoiceCount("data-choice", "#choice-count");
  click("#choose-confirm", async () => {
    const ids = $$("[data-choice]:checked").map((x) => x.dataset.choice);
    $("#dialog").close();
    await setData(ids);
  });
}
click("#add-data", chooseData);
function openImportDialog() {
  dialog(
    "导入数据",
    `<div id="import-drop" class="import-drop"><span class="import-symbol" aria-hidden="true">↑</span><h2>拖入文件或文件夹</h2><p class="muted">支持 CSV、XLSX，单个文件不超过 15 MB。</p><div class="toolbar"><button id="choose-files" class="primary">选择文件</button><button id="choose-folder">选择文件夹</button></div></div>`,
  );
  click("#choose-files", () => $("#file-input").click());
  click("#choose-folder", () => $("#folder-input").click());
  attachFileDrop($("#import-drop"));
}
click("#import-data", openImportDialog);
const droppedPaths = new WeakMap();
async function readDroppedEntry(entry) {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) =>
      entry.file(resolve, reject),
    );
    droppedPaths.set(file, entry.fullPath.replace(/^\//, ""));
    return [file];
  }
  if (!entry.isDirectory) return [];
  const reader = entry.createReader();
  const files = [];
  while (true) {
    const entries = await new Promise((resolve, reject) =>
      reader.readEntries(resolve, reject),
    );
    if (!entries.length) return files;
    for (const child of entries) files.push(...(await readDroppedEntry(child)));
  }
}
function attachFileDrop(target) {
  const hasFiles = (event) =>
    Array.from(event.dataTransfer?.types || []).includes("Files");
  target.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = "copy";
    target.classList.add("dragover");
  });
  target.addEventListener("dragleave", (event) => {
    if (!target.contains(event.relatedTarget))
      target.classList.remove("dragover");
  });
  target.addEventListener(
    "drop",
    action(async (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.stopPropagation();
      target.classList.remove("dragover");
      const entries = Array.from(event.dataTransfer.items || [])
        .map((item) => item.webkitGetAsEntry?.())
        .filter(Boolean);
      const fallback = Array.from(event.dataTransfer.files);
      const files = entries.length
        ? (await Promise.all(entries.map(readDroppedEntry))).flat()
        : fallback;
      await importFiles(files);
    }),
  );
}
function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reject;
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.readAsDataURL(file);
  });
}
async function importFiles(files) {
  const candidates = [...files].filter(
    (f) => /\.(csv|xlsx)$/i.test(f.name) && !f.name.startsWith("~$"),
  );
  if (!candidates.length) throw Error("没有可导入的 CSV / XLSX 文件");
  dialog(
    "选择导入文件",
    `<div class="file-choices import-choices">${candidates
      .map((f, i) =>
        selectFileCard(
          i,
          f.webkitRelativePath || droppedPaths.get(f) || f.name,
          `${(f.size / 1024).toFixed(1)} KB`,
          true,
          "data-file",
        ),
      )
      .join(
        "",
      )}</div><div class="picker-footer"><span id="import-count" class="muted"></span><button id="import-confirm" class="primary">导入选中数据</button></div>`,
  );
  updateChoiceCount("data-file", "#import-count");
  click("#import-confirm", async () => {
    const chosen = $$("[data-file]:checked").map(
      (x) => candidates[+x.dataset.file],
    );
    $("#dialog").close();
    importing = true;
    try {
      let ids = [];
      for (const file of chosen) {
        if (file.size > 15000000) {
          notice(file.name + " 超过 15 MB", "error");
          continue;
        }
        const content = await readBase64(file);
        let d = await api("datasets", { name: file.name, content });
        if (d.sheets) {
          const sheet = prompt(
            "请选择工作表：\n" + d.sheets.join("\n"),
            d.sheets[0],
          );
          if (!sheet) continue;
          if (!d.sheets.includes(sheet)) throw Error("工作表不存在");
          d = await api("datasets", { name: file.name, content, sheet });
        }
        ids.push(d.id);
      }
      await loadWorkspace();
      if (activePage === "analysis")
        await setData([...new Set([...(current?.datasets || []), ...ids])]);
      else {
        dataTab = "mine";
        renderDatasets();
      }
      notice("已导入 " + ids.length + " 份数据");
    } finally {
      importing = false;
    }
  });
}
$("#file-input").onchange = action((e) => {
  const files = [...e.target.files];
  e.target.value = "";
  return importFiles(files);
});
$("#folder-input").onchange = $("#file-input").onchange;
attachFileDrop($("#composer"));
attachFileDrop($("#data"));
function renderDatasets() {
  $$("[data-data-tab]").forEach((b) =>
    b.classList.toggle("active", b.dataset.dataTab === dataTab),
  );
  const list = dataTab === "mine" ? workspace.datasets : workspace.course;
  if (selectedDataset && !list.some((d) => d.id === selectedDataset)) {
    selectedDataset = null;
    $("#dataset-detail").classList.add("empty");
    $("#dataset-detail").textContent = "选择一份数据查看详情。";
  }
  const scroll = $("#dataset-list").scrollTop;
  $("#dataset-list").innerHTML =
    list
      .map(
        (d, i) =>
          `<button class="list-row ${selectedDataset === d.id ? "active" : ""}" data-dataset="${i}" aria-pressed="${selectedDataset === d.id}"><b>▤ ${esc(d.name)}</b><p>${esc(d.source)} ${d.available ? "" : "· 文件缺失"} ${esc(d.sheet || "")}</p></button>`,
      )
      .join("") || '<div class="empty">还没有导入数据</div>';
  $$("[data-dataset]").forEach(
    (b) =>
      (b.onclick = action(() => openData(list[+b.dataset.dataset].id, false))),
  );
  $("#dataset-list").scrollTop = scroll;
}
$$("[data-data-tab]").forEach(
  (b) =>
    (b.onclick = () => {
      dataTab = b.dataset.dataTab;
      renderDatasets();
    }),
);
async function openData(id, inChat) {
  if (!inChat) {
    selectedDataset = id;
    renderDatasets();
    $("#dataset-detail").classList.add("empty");
    $("#dataset-detail").textContent = "正在加载数据详情…";
  }
  let d;
  try {
    d = await api("datasets/detail?id=" + encodeURIComponent(id));
  } catch (error) {
    if (!inChat && selectedDataset === id)
      $("#dataset-detail").textContent = "无法加载数据详情，请重新选择。";
    throw error;
  }
  if (!inChat && selectedDataset !== id) return;
  const content = `<h2>${esc(d.name)}</h2><div class="note">${d.rows.toLocaleString()} 行 · ${d.columns} 列 · 重复整行 ${d.duplicates} · 缺失单元格 ${d.fields.reduce((a, b) => a + b.missing, 0)}</div><h3>字段与缺失值</h3>${table(
    ["字段", "类型", "说明", "缺失", "比例"],
    d.fields.map((f) => [
      esc(f.name),
      esc(f.type),
      esc(f.description),
      f.missing,
      ((100 * f.missing) / d.rows).toFixed(2) + "%",
    ]),
  )}<h3>前 20 行样本</h3>${table(
    d.fields.map((f) => f.name),
    d.preview.map((row) => d.fields.map((f) => fmt(row[f.name]))),
  )}<details><summary>文件版本</summary><pre>${esc(d.version)}</pre></details><div class="toolbar"><button id="use-data" class="primary">加入当前对话</button><button id="new-data-chat">新建分析对话</button></div>`;
  if (inChat) openDetail("数据详情", content);
  else {
    $("#dataset-detail").classList.remove("empty");
    $("#dataset-detail").innerHTML = content;
    $("#dataset-detail").scrollTop = 0;
  }
  click("#use-data", async () => {
    await setData([...new Set([...(current?.datasets || []), id])]);
    page("analysis");
  });
  click("#new-data-chat", () => newChat([id]));
}
const researchPath = [
  ["核对样本", "城市月份双键与连接行数", ["Q18", "Q22", "Q23"]],
  ["定义指标", "同比增速、基期与编码", ["Q33", "Q69"]],
  ["建立对照", "四格均值与原始双差", ["Q72", "Q77"]],
  ["估计与推断", "固定效应与聚类层级", ["Q70", "Q71", "Q95"]],
  ["检查敏感性", "政策起点与缺报月份", ["Q79", "Q73", "Q74"]],
  ["限定结论", "价格和消费数量的边界", ["Q75", "Q78"]],
];
function renderPath() {
  $("#research-path").innerHTML = researchPath
    .map(
      ([title, description, qs], i) =>
        `<div class="path-item"><strong>${esc(title)}</strong><small>${esc(description)}</small><div>${qs.map((q) => `<button data-path-q="${q}" title="${bank.find((t) => t.qid === q)?.phase === phase() ? "本批" : "另一批"}">${q}</button>`).join("")}</div></div>`,
    )
    .join("");
  $$("[data-path-q]").forEach(
    (b) => (b.onclick = action(() => selectTask(b.dataset.pathQ))),
  );
}
function renderBank() {
  const term = $("#bank-search").value.toLowerCase(),
    module = $("#bank-module").value,
    files = $("#bank-files").value;
  const list = bank.filter(
    (t) =>
      t.phase === phase() &&
      (!module || module === t.module) &&
      (!files || (files === "yes") === Boolean(t.files.length)) &&
      [t.qid, t.skill, t.question].some((x) => x.toLowerCase().includes(term)),
  );
  $("#bank-count").textContent = `${list.length} 题`;
  $("#bank-list").innerHTML =
    list
      .map(
        (t) =>
          `<button class="list-row ${t.qid === selectedTask ? "active" : ""}" data-task="${t.qid}" aria-pressed="${t.qid === selectedTask}"><b>${esc(t.qid)} · ${esc(t.skill)}</b><p>${esc(t.question.replace(/^Q\d+\s+/, ""))}</p><small>${esc(t.module)} · ${t.files.length ? esc(t.files.join("、")) : "无附件"}</small></button>`,
      )
      .join("") || '<div class="empty">没有匹配的题目</div>';
  $$("[data-task]").forEach(
    (b) => (b.onclick = action(() => selectTask(b.dataset.task))),
  );
  renderPath();
}
async function selectTask(qid) {
  const t = bank.find((x) => x.qid === qid);
  if (!t) return;
  const scroll = t.phase === phase() ? $("#bank-list").scrollTop : 0;
  $("#phase").value = t.phase;
  selectedTask = qid;
  renderBank();
  const list = $("#bank-list");
  list.scrollTop = scroll;
  const selected = list.querySelector(".list-row.active");
  if (selected) {
    const viewport = list.getBoundingClientRect();
    const row = selected.getBoundingClientRect();
    if (row.top < viewport.top) list.scrollTop -= viewport.top - row.top;
    else if (row.bottom > viewport.bottom)
      list.scrollTop += row.bottom - viewport.bottom;
  }
  const detail = $("#task-detail");
  detail.classList.add("empty");
  detail.textContent = "正在加载题目…";
  let task, docs;
  try {
    [task, docs] = await api("task?qid=" + qid);
  } catch (error) {
    if (selectedTask === qid) detail.textContent = "无法加载题目，请重新选择。";
    throw error;
  }
  if (selectedTask !== qid) return;
  detail.classList.remove("empty");
  detail.innerHTML = `<div class="row"><span class="tag">${esc(task.module)}</span><span class="tag">第 ${task.phase} 批</span></div><h2 class="section-title">${esc(task.qid)} · ${esc(task.skill)}</h2><p class="answer">${esc(task.question)}</p><h3 class="section-title">题目附件</h3>${
    Object.entries(docs)
      .map(
        ([name, doc]) =>
          `<details><summary>${esc(name)}</summary><p class="muted">${esc(doc.source)} · ${esc(doc.notes)}</p>${table(
            ["字段", "含义"],
            Object.entries(doc.fields).map(([k, v]) => [esc(k), esc(v)]),
          )}</details>`,
      )
      .join("") || '<p class="muted">本题无附件</p>'
  }<div class="toolbar section-title"><button id="copy-task">复制到分析对话</button><select id="trial-model">${
    [...$("#model").options]
      .filter((o) => !["offline", "__connect__"].includes(o.value))
      .map((o) => `<option value="${esc(o.value)}">${esc(o.text)}</option>`)
      .join("") || '<option value="">未配置在线模型</option>'
  }</select><button id="trial" class="primary" ${reviewerMode || ![...$("#model").options].some((o) => !["offline", "__connect__"].includes(o.value)) ? "disabled" : ""}>试跑 · 不计分</button></div><div id="trial-result"></div>`;
  detail.scrollTop = 0;
  click("#copy-task", async () => {
    await newChat(task.files.map((n) => "course:" + n));
    $("#question").value = task.question;
    await saveDraft();
  });
  click("#trial", async () => {
    const model = $("#trial-model").value;
    if (!model) throw Error("完整 V4 试跑需要已配置的模型");
    if (
      !confirm(
        "仅发送本题题干、允许附件的字段说明及计算结果，可能产生 API 费用。确认试跑？",
      )
    )
      return;
    $("#trial").disabled = true;
    $("#trial-result").textContent = "正在独立试跑…";
    try {
      const result = await api("chat", { qid, model, authorize: true });
      if (selectedTask === qid) {
        $("#trial-result").innerHTML = `<div class="trial-result-heading">${tag(result.status)} <span class="muted">${esc(result.model)} · ${fmt(result.seconds)} 秒 · ${fmt(result.tokens)} Tokens</span><button class="text-button" id="open-trial-history">查看试跑记录 ↗</button></div>` + resultView(result);
        renderAnswerMath($("#trial-result"));
        click("#open-trial-history", async () => { courseTab="trials"; await renderCourse(); });
      }
    } finally {
      if (selectedTask === qid) $("#trial").disabled = false;
    }
  });
}
for (const id of ["#bank-search", "#bank-module", "#bank-files"])
  $(id).addEventListener(
    id === "#bank-search" ? "input" : "change",
    renderBank,
  );
$("#phase").onchange = action(async () => {
  trialSelected.clear();
  selectedTask = null;
  $("#task-detail").innerHTML = "从左侧选择题目查看原题、附件字典及试跑。";
  $("#task-detail").classList.add("empty");
  await renderCourse();
});
$$("[data-course-tab]").forEach(
  (b) =>
    (b.onclick = action(async () => {
      courseTab = b.dataset.courseTab;
      await renderCourse();
    })),
);
async function renderCourse() {
  $("[data-course-tab='trials']").hidden = reviewerMode;
  $("[data-course-tab='formal']").hidden = reviewerMode;
  $("#open-formal").hidden = reviewerMode;
  $$("[data-course-tab]").forEach((b) =>
    b.classList.toggle("active", b.dataset.courseTab === courseTab),
  );
  for (const tab of ["bank", "trials", "formal", "review", "report"])
    $("#course-" + tab).hidden = tab !== courseTab;
  if (courseTab === "bank") renderBank();
  else if (courseTab === "trials") await renderTrials();
  else if (courseTab === "formal") await renderFormal();
  else if (courseTab === "review") await renderReview();
  else await renderReport();
}
click("#open-formal", async () => {
  courseTab = "formal";
  await renderCourse();
});
async function renderFormal() {
  const root = $("#course-formal");
  const batch = phase();
  root.innerHTML = '<div class="surface empty">正在读取本机正式记录…</div>';
  const data = await api("formal-progress?phase=" + batch);
  if (batch !== phase() || courseTab !== "formal" || reviewerMode) return;
  const counts = data.counts;
  const recorded = counts.完成 + counts.运行失败;
  const state = recorded === data.total ? "答题记录齐备" : data.rows.some(row => row.status !== "待执行") ? "已有正式运行记录" : "本批尚未开始";
  const preflight = `python run_v4.py --phase ${batch} --owner A`;
  const execute = `${preflight} --live`;
  const rebuild = `${preflight} --export`;
  root.innerHTML = `<div class="surface formal-card">
    <div class="trial-header"><div><h2>正式测评 · 第 ${batch} 批</h2><p class="muted">SELF（A）正式独立答题记录 · 本机当前程序目录</p></div><span class="tag formal-tag">计入正式评分流程</span></div>
    <div class="formal-overview"><div><small>正式执行状态</small><strong>${esc(state)}</strong><p>${recorded} / ${data.total} 道已记录，等待三方统一评分。</p></div><div><small>版本锁</small><strong>${esc(data.version)}</strong><p>${data.model ? esc(data.model) : '首次正式执行时生成'}</p></div><div><small>本批记录</small><strong>${counts.完成} 道完成 · ${counts.运行失败} 道失败</strong><p>${counts.待执行} 道待执行 · ${counts.待核对 + counts.记录异常} 道需核对</p></div></div>
    <div class="formal-progress"><progress value="${recorded}" max="${data.total}" aria-label="正式执行记录进度"></progress><span>${recorded}/${data.total}</span><button id="formal-refresh">刷新进度</button></div>
    <p class="note">在冻结的程序副本中按小组开测安排执行正式命令。确认输入 RUN 后才会开始联网运行并保存正式记录；此页面仅显示进度和命令。</p>
    <div class="formal-commands"><h3>正式执行步骤</h3>
    <section><div><h4>题包预检</h4><p class="muted">检查题目、附件与字典，无模型费用。</p></div><code>${esc(preflight)}</code><button data-formal-copy="${esc(preflight)}">复制命令</button></section>
    <section><div><h4>正式运行</h4><p class="muted">逐题独立执行，保留每题首轮结果。</p></div><code>${esc(execute)}</code><button class="primary" data-formal-copy="${esc(execute)}">复制正式命令</button></section>
    <section><div><h4>重建正式记录表</h4><p class="muted">读取已保存的原答，无模型费用。</p></div><code>${esc(rebuild)}</code><button data-formal-copy="${esc(rebuild)}">复制命令</button></section></div>
    <details class="formal-detail"><summary>逐题进度及正式文件</summary><p class="muted">runs_v4/${batch}/A_SELF.csv · ${data.csv_available ? '已生成' : '尚未生成'}<br>runs_v4/${batch}/SELF/ · 原答 JSON<br>runs_v4/version.json · 版本锁</p>${table(["题号", "研究任务", "执行状态"], data.rows.map(row => [esc(row.qid), esc(row.skill), tag(row.status)]))}</details>
    <div class="formal-foot muted">题库试跑记录用于开发验证。正式答题原件由 C 在评审工作区回收、复核并计分。若 A 使用另一台电脑或程序副本，以其实际交回的记录为准。</div>
  </div>`;
  click("#formal-refresh", renderFormal);
  $$('[data-formal-copy]').forEach(button => button.onclick = action(async () => {
    await navigator.clipboard.writeText(button.dataset.formalCopy);
    notice("命令已复制");
  }));
}
function reviewDisabled() {
  return `<div class="surface workspace-gate"><div class="workspace-gate-content"><h2>进入评审工作区</h2><p>三方答卷回收、匿名判分及成绩导出在评审工作区完成。</p><button class="primary" data-review-switch>切换到评审工作区</button></div></div>`;
}
let trials = [];
const trialSelected = new Set();
function trialTime(value) {
  return value ? new Date(value).toLocaleString('zh-CN',{hour12:false}) : '历史记录';
}
async function renderTrials() {
  const root = $("#course-trials"), requestedPhase=phase();
  root.innerHTML='<div class="surface empty">正在加载试跑记录…</div>';
  const records=await api('trials?phase='+requestedPhase);
  if (phase()!==requestedPhase || courseTab!=='trials' || reviewerMode) return;
  trials=records;
  for (const id of trialSelected) if (!trials.some(r=>r.id===id)) trialSelected.delete(id);
  root.innerHTML=`<div class="surface trial-surface"><div class="trial-header"><div><h2>试跑记录</h2><p class="muted">每次运行独立保存。选择本批记录导出 CSV 或原始计算证据，供功能检验和汇报使用。</p></div><span class="tag">试跑 · 不计分</span></div><div class="trial-tools"><div class="toolbar trial-filters"><input id="trial-search" aria-label="搜索题号或任务" placeholder="搜索题号或任务"><select id="trial-source" aria-label="记录来源"><option value="">全部来源</option><option>题库试跑</option><option>分析对话</option></select><select id="trial-status" aria-label="运行状态"><option value="">全部状态</option><option>完成</option><option>运行失败</option></select></div><button id="trial-refresh">刷新</button></div><div class="trial-export-bar"><div><strong id="trial-selected-count">已选 0 条</strong><span id="trial-visible-count" class="muted"></span><button class="text-button" id="trial-clear">清空选择</button></div><div class="toolbar"><button id="trial-export-json">原始证据 JSON</button><button class="primary" id="trial-export-csv">导出选中 CSV</button></div></div><div id="trial-list"></div></div>`;
  for (const selector of ['#trial-search','#trial-source','#trial-status']) $(selector).oninput=renderTrialList;
  click('#trial-refresh',renderTrials);
  click('#trial-clear',()=>{trialSelected.clear();renderTrialList();});
  click('#trial-export-csv',()=>downloadTrials('.csv'));
  click('#trial-export-json',()=>downloadTrials('.json'));
  renderTrialList();
}
function renderTrialList() {
  const search=$('#trial-search').value.trim().toLowerCase(), source=$('#trial-source').value, status=$('#trial-status').value;
  const visible=trials.filter(r=>(!source||r.source===source)&&(!status||r.status===status)&&[r.qid,r.skill,r.title,r.model].some(v=>String(v||'').toLowerCase().includes(search)));
  const checked=visible.length>0&&visible.every(r=>trialSelected.has(r.id));
  const rows=visible.map(r=>`<tr><td><input type="checkbox" data-trial-id="${esc(r.id)}" aria-label="选择 ${esc(r.qid)} ${esc(r.source)}" ${trialSelected.has(r.id)?'checked':''}></td><td><b>${esc(r.qid)}</b><small>${esc(r.skill)}</small></td><td>${esc(r.source)}${r.title?`<small>${esc(r.title)}</small>`:''}</td><td>${esc(trialTime(r.created_at))}</td><td>${esc(r.model)}</td><td>${tag(r.status)}</td><td>${fmt(r.seconds)}</td><td>${fmt(r.tokens)}</td><td><button class="text-button" data-trial-view="${esc(r.id)}">查看 ↗</button></td></tr>`).join('');
  $('#trial-list').innerHTML=visible.length ? `<div class="table-scroll"><table class="trial-table"><thead><tr><th><input type="checkbox" id="trial-select-all" aria-label="全选当前筛选记录" ${checked?'checked':''}></th><th>题目</th><th>来源</th><th>运行时间</th><th>模型</th><th>状态</th><th>秒</th><th>Tokens</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>`:'<div class="empty">没有匹配的试跑记录</div>';
  if (visible.length) {
    $('#trial-select-all').indeterminate=!checked&&visible.some(r=>trialSelected.has(r.id));
    $('#trial-select-all').onchange=e=>{for (const r of visible) e.target.checked?trialSelected.add(r.id):trialSelected.delete(r.id);renderTrialList();};
  }
  $$("[data-trial-id]").forEach(box=>box.onchange=()=>{box.checked?trialSelected.add(box.dataset.trialId):trialSelected.delete(box.dataset.trialId);renderTrialList();});
  $$("[data-trial-view]").forEach(button=>button.onclick=action(async()=>{
    const record=await api('trials?phase='+phase()+'&id='+encodeURIComponent(button.dataset.trialView));
    dialog(`${record.qid} · ${record.source}`,`<p class="muted">${esc(record.title||trialTime(record.created_at))} · ${esc(record.result.model)}</p><p class="trial-question">${esc(record.result.question)}</p>${resultView(record.result)}`);
  }));
  $('#trial-selected-count').textContent=`已选 ${trialSelected.size} 条`;
  $('#trial-visible-count').textContent=`当前 ${visible.length} / ${trials.length} 条`;
  for (const selector of ['#trial-export-csv','#trial-export-json','#trial-clear']) $(selector).disabled=!trialSelected.size;
}
async function downloadTrials(suffix) {
  if (!trialSelected.size) return;
  const result=await api('trials/export',{phase:phase(),ids:[...trialSelected]});
  const [name,content]=Object.entries(result.files).find(([name])=>name.endsWith(suffix));
  download(name,content,suffix==='.csv'?'text/csv;charset=utf-8':'application/json');
  notice(`已导出 ${result.count} 条试跑记录`,'success');
}
function metric(label, value, sub = "") {
  return `<div class="metric"><small>${esc(label)}</small><b>${esc(value)}</b><small>${esc(sub)}</small></div>`;
}
function tag(status) {
  return `<span class="tag ${status === "完成" ? "good" : status === "运行失败" ? "bad" : status === "待复核" ? "warn" : ""}">${esc(status)}</span>`;
}
function matrixHtml(progress, showScore = false) {
  let rows = progress.matrix;
  return `<div class="toolbar filters"><input id="matrix-filter" placeholder="按题号或任务搜索"><label><input type="checkbox" id="matrix-anomaly"> ${showScore ? "只看分歧" : "只看异常"}</label><span class="muted">共 ${rows.length} 题</span></div><div id="matrix-table">${matrixTable(rows, showScore)}</div>`;
}
function matrixTable(rows, showScore) {
  return table(
    [
      "题号",
      "研究任务",
      ...systems.map((s) => (showScore ? systemName[s] : s)),
      "已判",
      "操作",
    ],
    rows.map((r) => [
      esc(r.qid),
      esc(r.skill),
      ...systems.map((s) =>
        showScore
          ? tag(r.cells[s].score === 1 ? "1 · 正确" : "0 · 失分")
          : tag(r.cells[s].status),
      ),
      `${r.graded}/3`,
      `<button data-matrix-q="${esc(r.qid)}">${showScore ? "查看证据" : "查看要求"}</button>`,
    ]),
  );
}
function bindMatrix(p, showScore = false) {
  const filtered = () => {
    const term = $("#matrix-filter").value.toLowerCase(),
      only = $("#matrix-anomaly").checked;
    let rows = p.matrix.filter(
      (r) =>
        (r.qid + " " + r.skill).toLowerCase().includes(term) &&
        (!only ||
          (showScore
            ? new Set(systems.map((s) => r.cells[s].score)).size > 1
            : systems.some((s) => r.cells[s].status !== "完成"))),
    );
    $("#matrix-table").innerHTML = matrixTable(rows, showScore);
    bindMatrixButtons();
  };
  const bindMatrixButtons = () =>
    $$("[data-matrix-q]").forEach(
      (b) =>
        (b.onclick = action(async () => {
          const q = b.dataset.matrixQ;
          if (showScore) showAnswerComparison(p, q);
          else {
            const [t, docs] = await api("task?qid=" + q);
            dialog(
              q + " · " + t.skill,
              `<p>${esc(t.question)}</p><p class="muted">${esc(t.files.join("、") || "无附件")}</p>`,
            );
          }
        })),
    );
  $("#matrix-filter").oninput = filtered;
  $("#matrix-anomaly").onchange = filtered;
  bindMatrixButtons();
}
async function renderReview() {
  const root = $("#course-review");
  if (!reviewerMode) {
    root.innerHTML = reviewDisabled();
    root.querySelector("[data-review-switch]").onclick = action(() =>
      switchWorkspace("review"),
    );
    return;
  }
  const p = await api("v4/progress?phase=" + phase());
  root.innerHTML = `<div class="toolbar"><div class="review-flow">${[
    ["receive", "回收检查"],
    ["grade", "匿名判分"],
    ["dispute", "复核争议"],
    ["compare", "三方对比"],
  ]
    .map(
      ([k, t]) =>
        `<button data-review-step="${k}" class="${k === reviewStep ? "active" : ""}">${t}</button>`,
    )
    .join(
      "",
    )}</div><span class="spacer"></span><small>题库 V4 · 本地评审</small><button id="rules-button">判分依据</button><button id="returns-button" class="primary">导入回传</button></div><div class="metrics">${metric("有效回收", p.recorded + "/150")}${metric("正式定稿", p.graded + "/150")}${metric("待复核", p.disputes)}${metric("三方都已判", p.common + "/50")}</div><div id="review-stage"></div>`;
  $$("[data-review-step]").forEach(
    (b) =>
      (b.onclick = action(async () => {
        reviewStep = b.dataset.reviewStep;
        await renderReview();
      })),
  );
  click("#rules-button", () => ruleEditor());
  click("#returns-button", () => $("#returns-input").click());
  if (reviewStep === "receive") {
    const stage = $("#review-stage");
    stage.innerHTML = `<div class="surface"><h2>${p.recorded ? "回收进度" : "等待回传"}</h2><p class="muted">选中解压后的单方或三方目录，预检通过后保存原答快照。</p>${table(
      ["系统", "负责人", "已记录", "运行失败", "已判", "正式正确率"],
      p.systems.map((s) => [
        esc(systemName[s.system]),
        esc(s.owner),
        `${s.recorded}/50`,
        s.failures,
        `${s.graded}/50`,
        s.correct === null ? "待判齐" : `${s.correct}/50 · ${2 * s.correct}%`,
      ]),
    )}${matrixHtml(p)}</div>`;
    bindMatrix(p);
  } else if (reviewStep === "compare") {
    await renderComparison("#review-stage");
  } else {
    const stage = $("#review-stage");
    stage.innerHTML = `<div class="surface"><h2>${reviewStep === "dispute" ? "复核争议" : "匿名判分"}</h2><p class="muted">回传齐备后一次只显示一份答卷。已确认判据用于五项复核。</p><div class="toolbar section-title"><select id="review-qid"><option value="">下一条</option>${bank
      .filter((t) => t.phase === phase())
      .map(
        (t) => `<option value="${t.qid}">${t.qid} · ${esc(t.skill)}</option>`,
      )
      .join(
        "",
      )}</select><select id="review-slot" aria-label="匿名答卷选择"><option value="">自动下一条</option><option value="0">甲</option><option value="1">乙</option><option value="2">丙</option></select><button class="primary" id="open-review" ${p.recorded !== 150 ? "disabled" : ""}>进入评审</button></div>${p.recorded !== 150 ? '<div class="note warning">尚未收齐 150 份有效原答或故障证据。</div>' : ""}<div id="review-content"></div></div>`;
    click("#open-review", () =>
      openReview($("#review-qid").value, $("#review-slot").value),
    );
  }
}
$("#returns-input").onchange = action(async (e) => {
  const entries = [...e.target.files];
  e.target.value = "";
  let files = {};
  for (const f of entries) {
    const parts = (f.webkitRelativePath || f.name).split("/");
    let key;
    if (/^[ABD]_(SELF|BASE1|BASE2)\.csv$/.test(f.name)) key = f.name;
    else if (
      parts.length >= 2 &&
      /^(SELF|BASE1|BASE2)$/.test(parts.at(-2)) &&
      /^Q\d+\.(txt|json)$/.test(f.name)
    )
      key = parts.at(-2) + "/" + f.name;
    if (!key) continue;
    if (key in files) throw Error("选中目录内存在重复文件 " + key);
    if (f.size > 10000000) throw Error("单个回传文件超过 10 MB");
    files[key] = await f.text();
  }
  const preview = await api("v4/imports/preview", { phase: phase(), files });
  dialog(
    "回传预检",
    `<div class="metrics">${metric("系统", preview.systems.join(" / ") || "—")}${metric("有效记录", preview.valid)}${metric("重复内容", preview.duplicates)}${metric("问题", preview.issues.length)}</div>${preview.issues.length ? `<div class="note error">${preview.issues.map(esc).join("<br>")}</div><button id="download-issues">下载问题清单</button>` : ""}${preview.conflicts.map((c, i) => `<div class="field"><b>${esc(c.system)} · ${esc(c.qid)} 存在冲突版本</b><small>原件 ${esc(c.old_status)} ${esc(c.old.slice(0, 12))} · 新件 ${esc(c.new_status)} ${esc(c.new.slice(0, 12))}</small><select data-conflict="${i}"><option value="keep">保留首次正式原件</option><option value="replace">使用新回传原件</option></select><input data-reason="${i}" placeholder="更换依据"></div>`).join("")}<button id="confirm-returns" class="primary" ${preview.issues.length ? "disabled" : ""}>确认保存快照</button>`,
  );
  if (preview.issues.length)
    click("#download-issues", () =>
      download("回传问题清单.txt", preview.issues.join("\n")),
    );
  click("#confirm-returns", async () => {
    const resolutions = {};
    for (const [i, c] of preview.conflicts.entries())
      resolutions[c.system + "/" + c.qid] = {
        choice: $(`[data-conflict="${i}"]`).value,
        reason: $(`[data-reason="${i}"]`).value,
      };
    await api("v4/imports/confirm", { token: preview.token, resolutions });
    $("#dialog").close();
    await renderReview();
    notice("回传快照已保存");
  });
});
async function ruleEditor(qid) {
  const [rules, drafts] = await Promise.all([
    api("v4/rules?phase=" + phase()),
    api("v4/rules/drafts?phase=" + phase()),
  ]);
  ruleDrafts = { ...ruleDrafts, ...drafts };
  const tasks = bank.filter((t) => t.phase === phase());
  qid = qid || tasks[0].qid;
  const rule = rules[qid],
    draft = ruleDrafts[qid];
  dialog(
    "确认判分依据",
    `<p class="muted">参考依据仅在本评审工作区保留。逐题对照原题确认五项必答条件，留空代表事先确认该项不适用。修改已确认规则会要求统一复核本题三份答卷。</p><div class="toolbar section-title"><select id="rule-qid">${tasks.map((t) => `<option value="${t.qid}" ${qid === t.qid ? "selected" : ""}>${t.qid} · ${esc(t.skill)} ${rules[t.qid] ? "✓" : ""}</option>`).join("")}</select><button id="read-rule">读取组内参考稿</button><small>已确认 ${Object.keys(rules).length}/50</small></div><p class="note">${esc(tasks.find((t) => t.qid === qid).question)}</p><label class="field">参考答案 / 可接受条件<textarea id="reference" rows="5">${esc(rule?.reference || draft?.reference || "")}</textarea></label>${criteria.map((c) => `<label class="field">${c} · 必答判据<textarea data-rule-item="${c}" placeholder="不适用时留空">${esc(rule?.criteria[c] || draft?.criteria?.[c] || "")}</textarea></label>`).join("")}<label class="field">确认人<input id="rule-reviewer" value="${esc(rule?.reviewer || localStorage.getItem("fin-reviewer") || "")}"></label><button id="save-rule" class="primary">确认并保存第 ${(rule?.version || 0) + 1} 版规则</button>`,
  );
  $("#rule-qid").onchange = action(() => ruleEditor($("#rule-qid").value));
  click("#read-rule", () => $("#rules-input").click());
  click("#save-rule", async () => {
    const reviewer = $("#rule-reviewer").value.trim();
    if (!confirm("确认参考答案和适用判据已经组内核对？")) return;
    await api("v4/rules", {
      qid,
      reference: $("#reference").value,
      criteria: Object.fromEntries(
        $$("[data-rule-item]").map((x) => [x.dataset.ruleItem, x.value]),
      ),
      reviewer,
      version: rule?.version || 0,
    });
    localStorage.setItem("fin-reviewer", reviewer);
    notice("判据已保存");
    await ruleEditor(qid);
  });
}
$("#rules-input").onchange = action(async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const text = await file.text();
  const matches = [
    ...text.matchAll(
      /^###\s+(Q\d+)[^\r\n]*[\s\S]*?^\*\*A\s+参考与复核\*\*\s*([^\r\n]+)/gm,
    ),
  ];
  if (!matches.length) throw Error("未识别组内 Markdown 参考稿格式");
  const drafts = Object.fromEntries(
    matches.map((m) => [m[1], { reference: m[2], criteria: {} }]),
  );
  await api("v4/rules/drafts", { drafts });
  notice(`已读取 ${matches.length} 条参考草案，待逐题确认`);
  await ruleEditor($("#rule-qid")?.value);
});
async function openReview(qid, slot = "") {
  const data = await api(
    `v4/review/next?phase=${phase()}&qid=${encodeURIComponent(qid || "")}&dispute=${reviewStep === "dispute" ? 1 : 0}&slot=${slot}`,
  );
  activeReview = data;
  const root = $("#review-content");
  if (!data) {
    root.innerHTML = '<p class="note">当前范围没有待处理的答卷。</p>';
    return;
  }
  const r = data.rule;
  root.innerHTML = `<div class="review-grid"><div class="review-card"><div class="row"><h2>${esc(data.task.qid)} · 匿名答卷 ${esc(data.anonymous)}</h2>${tag(data.run_status)}</div><h3 class="section-title">原题</h3><p>${esc(data.task.question)}</p><h3 class="section-title">答卷正文</h3>${data.identity_warning ? '<p class="note warning">正文包含可能暴露身份的文字，已对已知系统名称做匿名处理。</p>' : ""}<div class="answer rich-answer" id="anonymous-answer">${answerHtml(data.answer)}</div><button id="quote-answer" class="text-button">引用选中文字</button></div><div class="review-card"><h2>判分依据 ${r ? "· V" + r.version : ""}</h2>${r ? `<p class="note">${esc(r.reference)}</p>${criteria.map((c) => `<div class="criterion"><b>${c}</b><p>${esc(r.criteria[c] || "不适用")}</p><select data-check="${c}" ${!r.criteria[c].trim() ? "disabled" : ""}>${(r.criteria[c].trim() ? ["待核查", "通过", "未通过"] : ["不适用"]).map((v) => `<option ${data.detail?.checks?.[c] === v ? "selected" : ""}>${v}</option>`).join("")}</select></div>`).join("")}<button id="all-pass" class="text-button">全部适用项通过</button><label class="field">引用证据<textarea id="grade-evidence">${esc(data.detail?.evidence || "")}</textarea></label><label class="field">判分或争议理由<textarea id="grade-reason">${esc(data.detail?.reason || "")}</textarea></label><label class="field">评审人<input id="grade-reviewer" value="${esc(data.detail?.reviewer || localStorage.getItem("fin-reviewer") || "")}"></label><div class="toolbar"><button data-save-grade="草稿">保存草稿</button><button data-save-grade="待复核">标为争议</button><button data-save-grade="定稿" class="primary">确认判分</button></div>` : '<p class="note warning">本题判分依据尚未确认。</p><button id="confirm-rule">确认本题判据</button>'}</div></div>`;
  renderAnswerMath(root);
  if (!r) {
    click("#confirm-rule", () => ruleEditor(data.task.qid));
    return;
  }
  click("#all-pass", () =>
    $$("[data-check]:not(:disabled)").forEach((x) => (x.value = "通过")),
  );
  click("#quote-answer", () => {
    const text = window.getSelection().toString();
    if (text)
      $("#grade-evidence").value +=
        ($("#grade-evidence").value ? "\n" : "") + text;
  });
  $$("[data-save-grade]").forEach(
    (b) =>
      (b.onclick = action(async () => {
        const state = b.dataset.saveGrade;
        const reviewer = $("#grade-reviewer").value.trim();
        const body = {
          revision: data.revision,
          rule: r.version,
          state,
          reviewer,
          evidence: $("#grade-evidence").value,
          reason: $("#grade-reason").value,
          checks: Object.fromEntries(
            $$("[data-check]").map((x) => [x.dataset.check, x.value]),
          ),
        };
        if (state === "定稿") {
          const values = Object.values(body.checks);
          if (
            !confirm(
              "确认 " +
                (values.includes("待核查")
                  ? "仍有待核查项"
                  : values.includes("未通过")
                    ? "0 分"
                    : "1 分") +
                " 并保存？",
            )
          )
            return;
        }
        await api("v4/reviews/" + data.id, body, "PUT");
        localStorage.setItem("fin-reviewer", reviewer);
        notice("评审记录已保存");
        await renderReview();
        if (state !== "草稿") await openReview(qid);
      })),
  );
}
async function renderComparison(selector) {
  const c = await api("v4/comparison?phase=" + phase());
  const root = $(selector);
  if (!c.reveal) {
    root.innerHTML = `<div class="surface empty"><h2>等待本批判齐</h2><p>已回收 ${c.recorded}/150 · 已定稿 ${c.graded}/150 · 三方共同已判 ${c.common}/50。整批完成后开放系统身份与正式成绩。</p></div>`;
    return;
  }
  root.innerHTML = `<div class="metrics">${c.systems.map((s) => metric(systemName[s.system], `${s.correct}/50`, `${s.correct * 2}%`)).join("")}${metric("分歧率", `${c.divergence}/50`, `${c.divergence * 2}%`)}</div><h2 class="section-title">六模块与附件对比</h2><div class="chart-grid">${c.modules.map((m, index) => `<div class="surface"><div class="row"><h3 class="spacer">${esc(m.label)}</h3><button class="text-button" data-chart-group="${index}">查看题目 ↗</button></div>${systems.map((s, i) => `<div class="bar-wrap"><span>${esc(s)}</span><div class="bar-track"><div class="bar-fill s${i}" style="width:${(100 * m.correct[s]) / m.total}%"></div></div><span>${m.correct[s]}/${m.total}</span></div>`).join("")}</div>`).join("")}</div><div class="surface section-title"><h2>五项复核</h2><p class="muted">未通过 / 已判且适用，多个错误可同时出现。</p>${table(
    ["系统", ...criteria],
    c.dimensions.map((row) => [
      esc(systemName[row.system]),
      ...criteria.map((k) =>
        row.items[k].applicable
          ? `${row.items[k].failed}/${row.items[k].applicable}`
          : "不适用",
      ),
    ]),
  )}</div><div class="surface section-title"><h2>耗时与 Token</h2><p class="muted">完成记录中的有效值，各系统计时与计费口径需结合原模型设置核对。</p>${table(
    ["系统", "耗时中位数 / 秒", "有效 n", "Token 中位数", "有效 n"],
    c.efficiency.map((row) => [
      esc(systemName[row.system]),
      fmt(row.seconds_median),
      row.seconds_n,
      fmt(row.tokens_median),
      row.tokens_n,
    ]),
  )}</div><div class="surface section-title"><h2>同题矩阵</h2>${matrixHtml(c, true)}</div>`;
  bindMatrix(c, true);
  $$("[data-chart-group]").forEach(
    (button) =>
      (button.onclick = () => {
        const { label } = c.modules[Number(button.dataset.chartGroup)];
        const rows = c.matrix.filter(
          (row) =>
            row.module === label ||
            (label === "附表" && row.attached) ||
            (label === "无附件" && !row.attached),
        );
        dialog(label + " · 同题评分", matrixTable(rows, true));
        $("#dialog-body")
          .querySelectorAll("[data-matrix-q]")
          .forEach(
            (item) =>
              (item.onclick = () =>
                showAnswerComparison(c, item.dataset.matrixQ)),
          );
      }),
  );
}
function showAnswerComparison(c, q) {
  const answers = c.answers[q];
  dialog(
    q + " · 三方原答和评分",
    `<div class="note">参考依据：${esc(c.rules[q].reference)}</div>${systems.map((s) => `<div class="result-box"><h3>${esc(systemName[s])} · ${answers[s].score} 分</h3><div class="answer rich-answer">${answerHtml(answers[s].answer)}</div><details><summary>五项复核与证据</summary><pre>${json(answers[s].detail)}</pre></details></div>`).join("")}`,
  );
}
async function renderReport() {
  const root = $("#course-report");
  if (!reviewerMode) {
    root.innerHTML = reviewDisabled();
    root.querySelector("[data-review-switch]").onclick = action(() =>
      switchWorkspace("review"),
    );
    return;
  }
  const p = await api("v4/progress?phase=" + phase());
  root.innerHTML = `<div class="surface"><div class="page-header"><div><h2>研究结论与成果导出</h2><p class="muted">${p.reveal ? "批次已全部定稿。可导出三方原结构 CSV、逐题报告、复核版本和汇报数据。" : "尚未全部定稿，现阶段可导出回收进度。"}</p></div><button id="export-review" class="primary">${p.reveal ? "导出正式成果" : "导出回收进度"}</button></div><div id="report-comparison"></div></div>`;
  click("#export-review", async () => {
    const data = await api("v4/exports", { phase: phase(), formal: p.reveal });
    if (data.files) {
      dialog(
        "下载本次导出文件 · " + data.snapshot,
        Object.entries(data.files)
          .map(
            ([name], i) =>
              `<button class="list-row" data-download="${i}">${esc(name)}　↓</button>`,
          )
          .join(""),
      );
      $$("[data-download]").forEach(
        (b) =>
          (b.onclick = () => {
            const [name, content] = Object.entries(data.files)[
              +b.dataset.download
            ];
            download(name, content);
          }),
      );
    } else download(data.filename, data.content, "application/json");
  });
  await renderComparison("#report-comparison");
}
function restoreCurrentConversation() {
  const previousId =
    localStorage.getItem(currentPreferenceKey()) ||
    localStorage.getItem("fin-current");
  current =
    workspace.conversations.find((c) => c.id === previousId) ||
    workspace.conversations.find((c) => !c.archived) ||
    null;
  if (current) localStorage.setItem(currentPreferenceKey(), current.id);
  renderChat();
}
function updateWorkspaceLabel() {
  $("#workspace-label").textContent = reviewerMode
    ? "评审工作区"
    : "研究工作区";
  $("#workspace-label").title = "切换工作区";
}
async function switchWorkspace(mode) {
  if (mode === workspaceMode) {
    $("#dialog").close();
    return;
  }
  if (busy || importing || workspaceSwitching)
    throw Error("请等待当前任务完成再切换工作区");
  if (!supportedWorkspaces.includes(mode))
    throw Error("当前后端需要升级才能切换工作区");
  await saveDraft();
  workspaceSwitching = true;
  $("#dialog").close();
  document.querySelector("main").inert = true;
  document.querySelector("header").inert = true;
  const previousMode = workspaceMode;
  try {
    workspaceMode = mode;
    reviewerMode = mode === "review";
    current = null;
    selectedTask = null;
    selectedDataset = null;
    activeReview = null;
    ruleDrafts = {};
    reviewStep = "receive";
    dataTab = "mine";
    courseTab = reviewerMode ? "review" : "bank";
    $("#detail").hidden = true;
    $("#history-search").value = "";
    $("#dataset-detail").classList.add("empty");
    $("#dataset-detail").textContent = "选择一份数据查看详情。";
    $("#task-detail").classList.add("empty");
    $("#task-detail").textContent = "从左侧选择题目查看原题、附件字典及试跑。";
    $("#course-review").replaceChildren();
    $("#course-report").replaceChildren();
    await loadWorkspace();
    await refreshModels(localStorage.getItem(modelPreferenceKey()));
    updateWorkspaceLabel();
    restoreCurrentConversation();
    sessionStorage.setItem("fin-workspace-mode", mode);
    const next = new URL(location.href);
    next.searchParams.set("workspace", mode);
    next.hash = reviewerMode ? "course" : "analysis";
    history.replaceState(null, "", next);
    page(reviewerMode ? "course" : "analysis", false);
  } catch (error) {
    workspaceMode = previousMode;
    reviewerMode = previousMode === "review";
    await loadWorkspace();
    await refreshModels(localStorage.getItem(modelPreferenceKey()));
    updateWorkspaceLabel();
    restoreCurrentConversation();
    throw error;
  } finally {
    workspaceSwitching = false;
    document.querySelector("main").inert = false;
    document.querySelector("header").inert = false;
  }
}
function openWorkspaceSelector() {
  const modes = [
    [
      "research",
      "研究工作区",
      "自由分析、数据管理、课程题库试跑，可接入 DeepSeek。",
    ],
    [
      "review",
      "评审工作区",
      "三方答卷回收、匿名判分、复核及成果导出。评审保存在独立工作区，仅允许本地计算。",
    ],
  ];
  dialog(
    "切换工作区",
    `<div class="workspace-options">${modes.map(([mode, title, description]) => `<button type="button" data-workspace-mode="${mode}" class="workspace-option ${mode === workspaceMode ? "current" : ""}" ${!supportedWorkspaces.includes(mode) ? "disabled" : ""}><span class="workspace-option-heading"><strong>${esc(title)}</strong><span class="tag">${mode === workspaceMode ? "当前" : "切换 →"}</span></span><span class="workspace-description">${esc(description)}</span></button>`).join("")}</div>`,
  );
  $$("[data-workspace-mode]").forEach(
    (button) =>
      (button.onclick = action(() =>
        switchWorkspace(button.dataset.workspaceMode),
      )),
  );
}
async function init() {
  document.querySelector("main").inert = true;
  document.querySelector("header").inert = true;
  const config = await api("models");
  supportedWorkspaces = config.workspaces || [
    config.review ? "review" : "research",
  ];
  const requested =
    new URL(location.href).searchParams.get("workspace") ||
    sessionStorage.getItem("fin-workspace-mode");
  workspaceMode = supportedWorkspaces.includes(requested)
    ? requested
    : config.review
      ? "review"
      : "research";
  reviewerMode = workspaceMode === "review";
  if (reviewerMode) courseTab = "review";
  updateWorkspaceLabel();
  click("#workspace-label", openWorkspaceSelector);
  click("#mobile-workspace-switch", openWorkspaceSelector);
  $("#research-case").open =
    localStorage.getItem("fin-research-case") === "open";
  $("#research-case").ontoggle = () =>
    localStorage.setItem(
      "fin-research-case",
      $("#research-case").open ? "open" : "closed",
    );
  await refreshModels(localStorage.getItem(modelPreferenceKey()));
  await loadWorkspace();
  restoreCurrentConversation();
  bank = await api("bank");
  [...new Set(bank.map((t) => t.module))].forEach((m) =>
    $("#bank-module").add(new Option(m, m)),
  );
  const initial = location.hash.slice(1);
  page(
    ["analysis", "data", "course"].includes(initial)
      ? initial
      : reviewerMode
        ? "course"
        : "analysis",
  );
  initialized = true;
  document.querySelector("main").inert = false;
  document.querySelector("header").inert = false;
}
init().catch((e) => notice(e.message, "error"));
