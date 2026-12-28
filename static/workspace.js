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
  if (!res.ok) throw Object.assign(Error(data.error || "请求失败"), { code: data.code });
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
click("#dialog-close", () => closeDialog());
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
  courseTab = "impact",
  reviewerMode = false,
  selectedTask = null,
  selectedDataset = null,
  reviewStep = "receive",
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
  if (name !== activePage && !leaveReview()) {
    if (!updateHistory) history.replaceState(null, "", "#" + activePage);
    return;
  }
  closeConversationMenu();
  activePage = name;
  $("#sidebar-toggle").hidden = name !== "analysis";
  if (name !== "analysis") closeMobileSidebar();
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
  if (name === "course" && !reviewDirty)
    renderCourse().catch((e) => notice(e.message, "error"));
}
window.addEventListener("hashchange", () => {
  const name = location.hash.slice(1);
  if (["analysis", "data", "course"].includes(name)) page(name, false);
});
$$("[data-page]").forEach(
  (b) => (b.onclick = action(() => page(b.dataset.page))),
);
const narrowChat = matchMedia("(max-width: 780px)");
let desktopSidebarOpen = true;
function setSidebar(visible) {
  if (!narrowChat.matches) desktopSidebarOpen = visible;
  document.body.classList.toggle("sidebar-closed", !visible);
  $("#sidebar-toggle").setAttribute("aria-expanded", String(visible));
  $("#sidebar-toggle").setAttribute("aria-label", visible ? "收起侧栏" : "展开侧栏");
  if (!visible) closeConversationMenu();
}
function closeMobileSidebar() {
  if (narrowChat.matches) setSidebar(false);
}
click("#sidebar-toggle", () => setSidebar(document.body.classList.contains("sidebar-closed")));
setSidebar(!narrowChat.matches);
narrowChat.addEventListener("change", e => setSidebar(!e.matches && desktopSidebarOpen));
$(".chat-shell").addEventListener("pointerdown", closeMobileSidebar);
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || activePage !== "analysis" || $("#dialog").open || !$("#conversation-menu").hidden) return;
  if (!$("#detail").hidden) $("#close-detail").click();
  else closeMobileSidebar();
});

const chatScroll = $("#chat-scroll");
let followLatest = true;
function showLatest() {
  followLatest = true;
  chatScroll.scrollTop = chatScroll.scrollHeight;
  $("#latest-turn").hidden = true;
}
function trackChatScroll() {
  if (!chatScroll.clientHeight) return;
  const gap = chatScroll.scrollHeight - chatScroll.scrollTop - chatScroll.clientHeight;
  followLatest = gap < 12;
  $("#latest-turn").hidden = gap < 60;
}
chatScroll.addEventListener("scroll", trackChatScroll, {passive:true});
click("#latest-turn", showLatest);
const chatResize = new ResizeObserver(() => {
  if (!chatScroll.clientHeight) return;
  if (followLatest) showLatest();
  else trackChatScroll();
});
chatResize.observe(chatScroll);
chatResize.observe($("#chat-messages"));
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
  $("#detail").hidden = true;
  closeMobileSidebar();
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
  if (busy) return;
  if (!question) {
    $("#question").focus();
    return notice("请先输入分析问题");
  }
  const mode = $("#model").value;
  if (mode !== "offline" && current?.datasets.some(id => !id.startsWith("course:")))
    throw Error("自导数据只支持离线试算。请切换模式或解除自导数据关联。");
  if (!current) {
    await newChat();
    $("#question").value = question;
  }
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
  $("#question").readOnly = true;
  $("#send").textContent = "分析中…";
  $("#chat-messages").insertAdjacentHTML(
    "beforeend",
    `<div class="user-msg" id="pending-question">${esc(question)}</div><p class="muted" id="pending">正在执行分析…</p>`,
  );
  showLatest();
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
    $("#question").readOnly = false;
    $("#send").textContent = "发送 ↑";
    $("#pending-question")?.remove();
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
  $("#mobile-api-settings").hidden = config.review;
  if (!config.review) {
    const state = await api("providers/deepseek");
    $("#api-settings").hidden = false;
    $("#api-settings").textContent =
      `DeepSeek · ${state.verified ? "已连接" : state.needs_update ? "需更新" : state.configured ? "已配置" : "未连接"}`;
    $("#api-settings").classList.toggle("connected", state.verified);
  } else $("#api-settings").hidden = true;
}
async function openProviderSettings() {
  if (reviewerMode) return;
  const state = await api("providers/deepseek");
  dialog(
    "DeepSeek 连接设置",
    `<form id="deepseek-form"><div class="note">模型 deepseek-flash · ${state.verified ? "已通过接口验证" : state.needs_update ? "需更新密钥" : state.configured ? "已有密钥配置，等待验证" : "请配置 API Key"}</div><label class="field">API Key<input type="password" id="deepseek-key" placeholder="${state.configured ? "留空验证当前密钥" : "粘贴 DeepSeek API Key"}" autocomplete="off" spellcheck="false" ${state.configured ? "" : "required"}></label><p class="muted">连接验证只读取模型列表。默认仅本次使用。</p>${state.can_remember ? `<label class="row"><input type="checkbox" id="remember-deepseek" ${state.remembered ? "checked" : ""}>记住在本机 · Windows 凭据管理器</label>` : ""}
    <p id="deepseek-status" class="muted" role="status"></p><div class="picker-footer">${state.configured || state.remembered ? '<button type="button" id="forget-deepseek">忘记密钥</button>' : ""}<button type="button" id="cancel-deepseek">取消</button><button id="connect-deepseek" type="submit" class="primary">验证并连接</button></div></form>`,
  );
  click("#cancel-deepseek", () => $("#dialog").close());
  if ($("#forget-deepseek")) click("#forget-deepseek", async () => {
    if (!confirm("清除当前连接和本机保存的 DeepSeek 密钥？")) return;
    await api("providers/deepseek", {forget:true});
    await refreshModels("offline");
    ruleDialog.close();
    if (courseTab === "formal") await renderFormal();
    notice("已清除 DeepSeek 连接");
  });
  $("#deepseek-form").onsubmit = action(async (event) => {
    event.preventDefault();
    const key = $("#deepseek-key").value;
    $("#deepseek-key").value = "";
    $("#connect-deepseek").disabled = true;
    $("#deepseek-status").textContent = "正在验证连接…";
    try {
      await api("providers/deepseek", { key, remember: !!$("#remember-deepseek")?.checked });
      await refreshModels("deepseek-flash");
      $("#dialog").close();
      notice("DeepSeek 验证成功，已切换为在线模型。");
      if (courseTab === "formal") await renderFormal();
    } catch (error) {
      $("#deepseek-status").textContent = error.message;
      $("#deepseek-status").classList.add("error-text");
      $("#connect-deepseek").disabled = false;
    }
  });
}
click("#api-settings", openProviderSettings);
click("#mobile-api-settings", openProviderSettings);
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
  $("#chat-title").title = $("#chat-title").textContent;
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
  showLatest();
}
function resultView(result) {
  let html = `<div class="answer rich-answer">${answerHtml(result.reply)}</div>`;
  if (result.conflicts?.length) {
    html = `<div class="note warning" role="note"><b>待核验 · 回答存在冲突</b>
      ${result.conflicts.map(text => `<p>${esc(text)}</p>`).join("")}</div>` + html;
  }
  if (result.explanation_review?.edits?.length) {
    const review = result.explanation_review;
    html += `<details class="note"><summary>解释已调整，待复核 · ${review.edits.length} 处</summary>
      ${review.edits.map(e => `<p><b>${esc(e.reason)}</b></p><p>原句　${esc(e.original)}</p><p>调整　${esc(e.correction)}</p>`).join("")}
      <details><summary>模型原答</summary><div class="rich-answer">${answerHtml(review.draft)}</div></details></details>`;
  }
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
      html += `<details><summary>工具原始输出</summary><pre>${esc(s.output)}</pre></details>`;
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
  } else if (c.op === "series" && r.groups) {
    out += table(["代码", "交易日数", "首日", "首价", "末日", "末价"],
      Object.entries(r.groups).map(([code, row]) =>
        [esc(code), fmt(row.n), esc(row.start), fmt(row.first), esc(row.end), fmt(row.last)]));
  }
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
  const turn = $("#turn-" + i);
  if (turn) {
    chatScroll.scrollTop += turn.getBoundingClientRect().top - chatScroll.getBoundingClientRect().top;
    trackChatScroll();
  }
}
function openDetail(title, content) {
  $("#detail-title").textContent = title;
  $("#detail-body").innerHTML = content;
  renderAnswerMath($("#detail-body"));
  closeMobileSidebar();
  $("#detail").scrollTop = 0;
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
        closeMobileSidebar();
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
  const draft = $("#question").value;
  if (!current) await newChat();
  current = await api("conversations/" + current.id, {
    datasets: ids,
    draft,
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
  const emptyMine = dataTab === "mine" && !list.length;
  $("#import-data").hidden = emptyMine;
  $(".data-split").classList.toggle("empty-mine", emptyMine);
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
      .join("") || (emptyMine ? '<div class="empty"><h2>还没有导入数据</h2><div class="toolbar"><button id="empty-import" class="primary">导入本地数据</button><button id="browse-course">浏览课程数据</button></div></div>' : '<div class="empty">暂无课程数据</div>');
  if (emptyMine) {
    click("#empty-import", () => $("#import-data").click());
    click("#browse-course", () => $('[data-data-tab="course"]').click());
  }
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
  const prefix = inChat ? "preview-" : "";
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
  )}<details><summary>文件版本</summary><pre>${esc(d.version)}</pre></details><div class="toolbar"><button id="${prefix}use-data" class="primary">加入当前对话</button><button id="${prefix}new-data-chat">新建分析对话</button></div>`;
  if (inChat) openDetail("数据详情", content);
  else {
    $("#dataset-detail").classList.remove("empty");
    $("#dataset-detail").innerHTML = content;
    $("#dataset-detail").scrollTop = 0;
  }
  click("#" + prefix + "use-data", async () => {
    await setData([...new Set([...(current?.datasets || []), id])]);
    $("#detail").hidden = true;
    page("analysis");
  });
  click("#" + prefix + "new-data-chat", () => newChat([id]));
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
        `<div class="path-item"><strong>${esc(title)}</strong><small>${esc(description)}</small><div>${qs.map((q) => `<button data-path-q="${q}" title="${!phase() || bank.find((t) => t.qid === q)?.phase === phase() ? "本批" : "另一批"}">${q}</button>`).join("")}</div></div>`,
    )
    .join("");
  $$("[data-path-q]").forEach(
    (b) => (b.onclick = action(() => {
      $("#bank-search").value = "";
      $("#bank-module").value = "";
      $("#bank-files").value = "";
      return selectTask(b.dataset.pathQ);
    })),
  );
}
function matchesQuestion(term, qid, ...fields) {
  if (/^q\d+$/.test(term)) return qid?.toLowerCase() === term;
  return [qid, ...fields].some(v => String(v || "").toLowerCase().includes(term));
}
function renderBank() {
  const term = $("#bank-search").value.trim().toLowerCase(),
    module = $("#bank-module").value,
    files = $("#bank-files").value;
  const list = bank.filter(
    (t) =>
      (!phase() || t.phase === phase()) &&
      (!module || module === t.module) &&
      (!files || (files === "yes") === Boolean(t.files.length)) &&
      matchesQuestion(term, t.qid, t.skill, t.question),
  );
  if (selectedTask && !list.some(t => t.qid === selectedTask)) {
    selectedTask = null;
    $("#task-detail").classList.add("empty");
  }
  $("#bank-count").textContent = `${list.length} 题`;
  if (!selectedTask && $("#task-detail").classList.contains("empty")) {
    $("#task-detail").innerHTML = '<p>选择题目查看原题与附件</p>' + (list.length ? '<button id="first-task">查看首题</button>' : "");
    if (list.length) click("#first-task", () => selectTask(list[0].qid));
  }
  $("#bank-list").innerHTML =
    list
      .map(
        (t) =>
          `<button class="list-row ${t.qid === selectedTask ? "active" : ""}" data-task="${t.qid}" aria-pressed="${t.qid === selectedTask}"><b>${esc(t.qid)} · ${esc(t.skill)}</b><p>${esc(t.question.replace(/^Q\d+\s+/, ""))}</p><small>第 ${t.phase} 批 · ${esc(t.module)} · ${t.files.length ? esc(t.files.join("、")) : "无附件"}</small></button>`,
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
  const scroll = !phase() || t.phase === phase() ? $("#bank-list").scrollTop : 0;
  if (phase()) $("#phase").value = t.phase;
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
    if (!model) throw Error("完整试跑需要已配置的模型");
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
        $("#trial-result").innerHTML = `<div class="trial-result-heading">${tag(result.status)} <span class="muted">${esc(result.model_attempts === 0 ? "本地计算，未调用模型" : result.model)}${result.model_attempts ? ` · 请求 ${fmt(result.model_attempts)} 次，收到 ${fmt(result.model_calls)} 次响应` : ""} · ${fmt(result.seconds)} 秒 · ${fmt(result.tokens)} Tokens</span><button class="text-button" id="open-trial-history">查看试跑记录 ↗</button></div>` + resultView(result);
        renderAnswerMath($("#trial-result"));
        click("#open-trial-history", async () => { courseTab="trials"; await renderCourse(); });
      }
    } finally {
      if (selectedTask === qid && $("#trial")) $("#trial").disabled = false;
    }
  });
}
for (const id of ["#bank-search", "#bank-module", "#bank-files"])
  $(id).addEventListener(
    id === "#bank-search" ? "input" : "change",
    renderBank,
  );
$("#phase").onchange = action(async () => {
  if (!leaveReview()) {
    $("#phase").value = reviewBatch;
    return;
  }
  trialSelected.clear();
  selectedTask = null;
  $("#task-detail").innerHTML = "从左侧选择题目查看原题、附件字典及试跑。";
  $("#task-detail").classList.add("empty");
  await renderCourse();
});
$$("[data-course-tab]").forEach(
  (b) =>
    (b.onclick = action(async () => {
      if (!leaveReview()) return;
      courseTab = b.dataset.courseTab;
      await renderCourse();
    })),
);
function impactLink() {
  return `<div class="assessment-context"><span class="tag">测评档案</span>
    <span>原始成绩与优化后同题复测已单独归档。下方显示本机当前范围的记录。</span>
    <button class="text-button" data-open-impact>查看优化复测 ↗</button></div>`;
}
$("#course").addEventListener("click", e => {
  if (e.target.closest("[data-open-impact]")) $("[data-course-tab='impact']").click();
});

function transferPanel(items) {
  if (!items?.length) return "";
  const total = (v, field) => items.reduce((s, row) => s + row[v][field], 0);
  const n = items.length;
  const lost = items.filter(r => r.old.score && !r.new.score).length;
  const gain = items.filter(r => !r.old.score && r.new.score).length;
  const ordered = [...items].sort((a, b) => a.new.score - b.new.score || a.old.score - b.old.score);
  return `<details class="surface impact-method transfer-panel">
    <summary>自建新题 · 单独初评　${total("old","score")}/${n} → ${total("new","score")}/${n}　<span class="tag">查看逐题结果</span></summary>
    <p>最低工资 DID 与 CAPM 作业数据 · 两版均用 Flash，按首次回答计分。开发者参与出题与初评，待独立复核。本组不计入百题，切换批次不影响本组。</p>
    <div class="transfer-stats"><b>错转对 ${gain} 题　对转错 ${lost} 题</b>
      <span>模型请求　${total("old","calls")} → ${total("new","calls")} 次</span>
      <span>Token　${total("old","tokens").toLocaleString()} → ${total("new","tokens").toLocaleString()}</span></div>
    <p>C4 共同样本回归在修复后已通过本地复验，首答仍记 0 分。D5 若严格要求四格均值显示三位小数，候选版为 22/24。</p>
    ${table(["题号","考查内容","首次 → 候选","请求次数","判分依据与备注"], ordered.map(r => [
      esc(r.qid),esc(r.skill),`<b>${r.old.score} → ${r.new.score}</b>`,`${r.old.calls} → ${r.new.calls}`,esc(r.note)
    ]))}
  </details>`;
}

let impactRequest = 0;
async function renderImpact() {
  const root = $("#course-impact"), request = ++impactRequest;
  const active = () => request === impactRequest && courseTab === "impact" && activePage === "course";
  root.innerHTML = '<div class="surface muted">正在核对两批复测记录…</div>';
  let snapshot;
  try {
    snapshot = await api("retest/published");
  } catch (err) {
    if (active()) root.innerHTML = `<div class="surface empty">${esc(err.message)}</div>`;
    return;
  }
  if (!active()) return;
  const { baseline, retest } = snapshot;
  const rows = snapshot.rows.filter(r => !phase() || r.phase === phase());
  const sum = (group, field) => group.reduce((n, row) => n + row[field], 0);
  const total = rows.length, old = sum(rows, "previous"), score = sum(rows, "score");
  const gain = score - old;
  const filters = { improved: ["错转对", r => r.score > r.previous],
    lost: ["对转错", r => r.score < r.previous], notes: ["复核备注", r => !!r.note],
    all: ["全部", () => true] };
  const count = key => rows.filter(filters[key][1]).length;
  const batches = [1,2].map(phase => {
    const group = snapshot.rows.filter(r => r.phase === phase);
    const a = sum(group, "previous"), b = sum(group, "score");
    return `<div class="impact-batch"><span>第 ${phase} 批</span><div class="impact-track">
      <i style="width:${100 * b / group.length}%"></i><i style="width:${100 * a / group.length}%"></i></div>
      <span>${a}/${group.length} → <b>${b}/${group.length}</b></span></div>`;
  }).join("");
  root.innerHTML = `<div class="surface impact-hero">
    <div><div class="impact-label">FinMetrics　·　优化后同题复测 <span class="tag">初评</span></div>
    <div class="impact-score"><strong>${score}<small>/${total}</small></strong>
      <span>原始测评 ${old}/${total}　<b>${gain >= 0 ? "+" : ""}${gain} 分</b></span></div>
    <p>由错转对 ${count("improved")} 题　·　由对转错 ${count("lost")} 题</p></div>
    <div><div class="impact-legend"><b>两批成绩</b><span>原始测评</span><span>优化复测</span></div>${batches}</div>
    <div class="impact-source">档案 ${esc(baseline)} → ${esc(retest)}　·　同一题库与判据，复测初评待交叉复核。三方比较保留首次成绩，复测仅用于检验已知问题。</div>
  </div>
  ${transferPanel(snapshot.transfer)}
  <details class="surface impact-method"><summary>优化逻辑与评分范围</summary>
    <p><b>先检查证据。</b>连接要实际计算两表配对数，收盘价要与日期位于同一行，相关系数要按共同交易日配对。</p>
    <p><b>再核算结果。</b>用未舍入系数计算百分比，分开核算逐期连乘与首尾收益。解释标准误时保留协方差的方向条件。</p>
    <p><b>最后按原判据复核。</b>${rows.filter(r => r.verification === "已核验").length} 题有程序专项核验，
      ${rows.filter(r => r.calls === 0).length} 题未调用模型。每题得分来自答卷初评，备注单列。后续代码调整未计入本次复测。</p>
  </details>
  <div class="surface impact-list"><div class="trial-header"><h2>逐题对照</h2>
    <button id="impact-export">导出 ${total} 题成绩 ↓</button></div>
    <div class="impact-tools"><div>${Object.entries(filters).map(([key,[label]]) =>
      `<button data-impact-filter="${key}">${label} ${count(key)}</button>`).join("")}</div>
    <input type="search" id="impact-q" aria-label="搜索复测题目" placeholder="题号、能力或题干"></div>
    <div id="impact-grid"></div></div>`;
  let filter = count("improved") ? "improved" : "all";
  const byId = new Map(bank.map(q => [q.qid, q.question]));
  let visible = [];
  function update() {
    const q = $("#impact-q").value.trim().toLowerCase();
    visible = rows.filter(r => filters[filter][1](r) &&
      (/^q\d+$/.test(q) ? r.qid.toLowerCase() === q :
        [r.qid, r.skill, r.module, byId.get(r.qid), r.note].join(" ").toLowerCase().includes(q)));
    $$("[data-impact-filter]").forEach(b => b.setAttribute("aria-pressed", b.dataset.impactFilter === filter));
    $("#impact-grid").innerHTML = visible.length ? table(
      ["题号", "批次", "能力", "原始", "复测初评", "变化", "复核备注", "查看"],
      visible.map(r => [esc(r.qid), r.phase, esc(r.skill), r.previous, r.score,
        r.score === r.previous ? "持平" : r.score ? '<b class="impact-gain">+1</b>' : "−1",
        esc(r.note || "—"), `<button class="text-button" data-impact-id="${esc(r.qid)}">对照详情</button>`])
    ) : '<p class="empty">当前筛选下没有题目。</p>';
  }
  for (const b of $$("[data-impact-filter]")) b.onclick = () => {filter=b.dataset.impactFilter; update();};
  $("#impact-q").oninput = update;
  let detailRequest = 0;
  async function showPair(index) {
    const r = visible[index];
    if (!r) return;
    const req = ++detailRequest;
    const wasOpen = $("#dialog").open;
    const detail = await api("retest/published?qid=" + encodeURIComponent(r.qid));
    if (!active() || req !== detailRequest || (wasOpen && !$("#dialog").open)) return;
    const question = byId.get(r.qid).replace(/^Q\d+\s+/, "");
    const outcome = r.score === r.previous ? "得分持平" : r.score ? "错转对" : "对转错";
    const panel = (title, score, reason, text) => `
      <section class="pair-card ${score ? "passed" : "missed"}">
        <div class="pair-card-head"><h3>${title}</h3><span>${score} 分 · ${score ? "通过" : "失分"}</span></div>
        <div class="pair-reason"><b>${score ? "得分依据" : "失分原因"}</b><p>${answerInline(reason || "未附判分说明")}</p></div>
        <div class="pair-body rich-answer" tabindex="0" aria-label="${title}全文">${answerHtml(text)}</div>
      </section>`;
    dialog(`${r.qid} · ${r.skill}`, `
      <div class="pair-view">
        <div class="pair-meta"><b>${outcome}　${r.previous} → ${r.score} 分</b>
          <span>第 ${r.phase} 批</span><span>复测${esc(r.verification)}</span>
          <span>${r.calls ? "复测模型响应 " + r.calls + " 次" : "复测由本地计算完成"}</span>
          ${detail.available ? `<span>判据第 ${esc(detail.rule)} 版</span>` : ""}</div>
        <p class="pair-question">${esc(question)}</p>
        ${r.note ? `<div class="pair-note"><b>复核备注</b>　${esc(r.note)}</div>` : ""}
        ${detail.available ? `<div class="pair-panels">
          ${panel("原始答卷", r.previous, detail.why, detail.before)}
          ${panel("优化复测 · 初评", r.score, detail.reason, detail.after)}
        </div>` : '<p class="muted">本机缺少配套原答，仅展示题面和成绩。</p>'}
        <div class="pair-actions">
          <button id="pair-prev" ${index === 0 ? "disabled" : ""}>← 上一题</button>
          <span>当前筛选　${index + 1} / ${visible.length}</span>
          <button id="pair-next" ${index === visible.length-1 ? "disabled" : ""}>下一题 →</button>
        </div>
      </div>`);
    $("#dialog-body").scrollTop = 0;
    click("#pair-prev", () => showPair(index - 1));
    click("#pair-next", () => showPair(index + 1));
  }
  $("#impact-grid").onclick = action(e => {
    const id = e.target.closest("[data-impact-id]")?.dataset.impactId;
    if (id) return showPair(visible.findIndex(item => item.qid === id));
  });
  click("#impact-export", () => {
    const data = [["题号","批次","模块","能力","原始得分","同题复测初评","程序核验","模型调用","复核备注"],
      ...rows.map(r => [r.qid,r.phase,r.module,r.skill,r.previous,r.score,r.verification,r.calls,r.note])];
    const csv = data.map(row => row.map(v => '"' + String(v).replace(/^\s*[=+@-]/, "'$&").replaceAll('"','""') + '"').join(",")).join("\r\n");
    download(`FinMetrics-${phase() ? "第"+phase()+"批" : "汇总"}-优化复测初评.csv`,"\uFEFF"+csv,"text/csv;charset=utf-8");
  });
  update();
}

async function renderCourse() {
  $("[data-course-tab='trials']").hidden = reviewerMode;
  $("[data-course-tab='formal']").hidden = reviewerMode;
  $("#open-formal").hidden = reviewerMode;
  $$("[data-course-tab]").forEach((b) =>
    b.classList.toggle("active", b.dataset.courseTab === courseTab),
  );
  // Avoid duplicate matrix controls from the previous panel.
  if (courseTab !== "review") $("#course-review").replaceChildren();
  if (courseTab !== "report") $("#course-report").replaceChildren();
  for (const tab of ["impact", "bank", "trials", "formal", "review", "report"])
    $("#course-" + tab).hidden = tab !== courseTab;
  if (courseTab === "impact") await renderImpact();
  else if (courseTab === "bank") renderBank();
  else if (courseTab === "trials") await renderTrials();
  else if (courseTab === "formal") await renderFormal();
  else if (courseTab === "review") await renderReview();
  else await renderReport();
}
click("#open-formal", async () => {
  courseTab = "formal";
  await renderCourse();
});
let formalRetest = false;
let formalTimer;
let formalRequest = 0;

async function downloadRetest(batch, kind) {
  const response = await fetch(`/api/retest/${kind}?phase=${batch}`, {
    headers: {"X-FinMetrics-Workspace": "research"}
  });
  if (!response.ok) throw Error((await response.json()).error);
  download(`FinMetrics-retest-P${batch}.${kind}`, await response.blob());
}

function showRetest(rows, model) {
  const score = value => value ?? "待评";
  const ordered = [...rows].sort((a, b) => (a.score ?? -1) - (b.score ?? -1));
  dialog("独立复测 · 逐题初评", table(["题号", "原版", "复测", "复核说明", "操作"],
    ordered.map(r => [esc(r.qid), score(r.previous), score(r.score), esc(r.reason || r.skill),
      `<button data-retest-view="${esc(r.qid)}">查看原答</button>`])));
  const list = $("#dialog-body .table-scroll");
  list.classList.add("retest-table");
  list.tabIndex = 0;
  list.setAttribute("role", "region");
  list.setAttribute("aria-label", "逐题评分，可横向和纵向滚动");
  list.focus({preventScroll: true});
  $$("[data-retest-view]").forEach(button => button.onclick = action(() => {
    const row = rows.find(r => r.qid === button.dataset.retestView);
    const criteria = Object.values(row.criteria).filter(Boolean).map(esc).join(" · ");
    dialog(`${row.qid} · ${row.skill}`, `<p>${esc(row.question)}</p>
      <h4>复测原答 · ${row.score === null ? "待评" : row.score + " 分"}</h4>${answerHtml(row.answer)}
      <p class="note">${esc(row.reason)} ${esc(row.note)}</p>
      ${row.reference ? `<h4>参考答案与判据</h4><p>${esc(row.reference)}</p><p>${criteria}</p>` : ""}
      ${row.score === null && row.reference ? `<form id="retest-grade">
        <label class="field">复核说明<textarea name="reason" required maxlength="2000"></textarea></label>
        <div class="toolbar"><button type="submit" value="0">记 0 分</button><button class="primary" type="submit" value="1">记 1 分</button></div></form>` : ""}
      <div class="toolbar"><button id="retest-back">返回逐题初评</button>
      ${row.score === 0 ? '<button id="retest-try">用当前 Agent 试跑本题</button>' : ""}</div>`);
    click("#retest-back", () => showRetest(rows, model));
    if ($("#retest-grade")) $("#retest-grade").onsubmit = action(async event => {
      event.preventDefault();
      const batch = phase();
      await api("retest/grade", {phase: batch, qid: row.qid, score: Number(event.submitter.value),
        reason: event.target.elements.reason.value, previous: row.score, digest: row.digest, version: row.version});
      await renderFormal();
      showRetest(await api(`retest/results?phase=${batch}`), model);
    });
    if ($("#retest-try")) click("#retest-try", () => {
      dialog("确认单题试跑", `<p>${esc(row.qid)} · ${esc(model)} · 可能产生模型费用。</p>
        <p>新答案将保存到试跑记录，供对照复核。独立复测成绩按本轮首次答卷统计。</p>
        <div class="toolbar"><button id="retest-back">取消</button><button class="primary" id="retest-confirm">确认试跑</button></div>`);
      click("#retest-back", () => showRetest(rows, model));
      click("#retest-confirm", async () => {
        $("#retest-confirm").disabled = true;
        const result = await api("chat", {qid: row.qid, model, authorize: true});
        dialog(`${row.qid} · 本次试跑`, `<p>${esc(row.question)}</p>${resultView(result)}
          <h4>复测原答</h4>${answerHtml(row.answer)}<p>${esc(row.reference)}</p>
          <button id="retest-back">返回逐题初评</button>`);
        click("#retest-back", () => showRetest(rows, model));
      });
    });
  }));
}

async function renderFormal() {
  clearTimeout(formalTimer);
  const request = ++formalRequest;
  const root = $("#course-formal");
  const batch = phase(), retest = formalRetest;
  if (!batch) {
    root.innerHTML = impactLink() + `<div class="surface"><h2>正式测评 · 两批执行范围</h2>
      <p class="muted">本机执行按批次进行。查看三方回收与评分，请进入评审工作区。</p>
      <div class="batch-pair">${[1,2].map(i => `<button data-go-phase="${i}"><b>第 ${i} 批 · ${bank.filter(t=>t.phase===i).length} 题</b>查看本机记录 ↗</button>`).join("")}</div>
      <button class="primary" id="formal-review-all">查看三方回收汇总 ↗</button></div>`;
    click("#formal-review-all", () => switchWorkspace("review"));
    return;
  }
  const data = await api(`formal-progress?phase=${batch}&retest=${Number(retest)}`);
  if (request !== formalRequest || batch !== phase() || courseTab !== "formal" || reviewerMode) return;
  const counts = data.counts;
  const recorded = counts.完成 + counts.运行失败;
  const pending = counts.待核对 + counts.记录异常;
  const ready = recorded === data.total;
  const results = ready && retest ? await api(`retest/results?phase=${batch}`) : [];
  if (request !== formalRequest) return;
  const assessed = results.filter(row => row.score !== null);
  const points = assessed.reduce((total, row) => total + row.score, 0);
  const previous = results.reduce((total, row) => total + row.previous, 0);
  const comparable = results.every(row => row.previous !== null);
  const needsFrozenCopy = !retest && data.version !== "已冻结";
  const canRun = data.enabled && !needsFrozenCopy;
  const folder = retest ? "runs_v4_retest" : "runs_v4";
  const title = retest ? "独立复测" : "正式测评";
  const status = data.running ? (data.current ? data.current + " 运行中" : "本机批测运行中")
    : ready ? "答题记录齐备" : pending ? "需核对记录" : recorded ? "已有本机记录" : "未找到本批记录";
  const summary = ready ? (retest ? "本机首次答卷已收齐" : "等待统一评分")
    : recorded || pending || data.running ? `${recorded} / ${data.total} 道已记录`
    : "此程序目录未找到本批记录。若由其他电脑运行，请到评审工作区查看回收进度。";
  const notes = data.rows.filter(row => ["运行失败","待核对","记录异常"].includes(row.status))
    .map(row => row.qid + " · " + row.status);
  const commands = `python run_v4.py --phase ${batch}${retest ? " --retest" : ""}`;
  const advanced = !!$("#formal-advanced")?.open;
  const expanded = !!$("#formal-results")?.open;
  const command = (label, text, suffix) => `<section><div><h4>${label}</h4><p class="muted">${text}</p></div>
    <code>${esc(commands + suffix)}</code><button data-formal-copy="${esc(commands + suffix)}">复制命令</button></section>`;
  root.innerHTML = impactLink() + `<div class="surface formal-card">
    <div class="trial-header"><div><h2>${title} · 本机执行记录</h2>
    <p class="muted">第 ${batch} 批 · ${esc(data.directory)} · ${retest ? "FinMetrics · 不计入正式成绩" : esc(data.operator || "自研系统")} · ${canRun ? "本机执行" : "只读查阅"}</p></div>
    <select id="formal-mode" aria-label="运行类型" ${data.running ? "disabled" : ""}>
      <option value="0" ${retest ? "" : "selected"}>正式测评</option>
      <option value="1" ${retest ? "selected" : ""}>独立复测 · 单独评分</option></select></div>
    ${needsFrozenCopy ? `<div class="note row">
      <span class="spacer">本目录仅供查看。继续原始批测时请使用原运行目录。</span>
      <button id="switch-retest">切换到独立复测</button></div>` : ""}
    <div class="formal-overview">
      <div><small>执行进度</small><strong>${esc(status)}</strong><p>${esc(summary)}</p></div>
      <div><small>版本锁</small><strong>${esc(retest && ready && data.version === "版本已变化" ? "历史答卷 · 代码已更新" : data.version)}</strong><p>${esc(data.model || "未配置模型")}</p></div>
      <div><small>本批记录</small><strong>${counts.完成} 道完成 · ${counts.运行失败} 道失败</strong>
      <p>${counts.待执行} 道待执行 · ${pending} 道需核对</p></div></div>
    <div class="formal-progress"><progress value="${recorded}" max="${data.total}" aria-label="执行记录进度"></progress>
      <span>${recorded}/${data.total}</span><button id="formal-refresh">刷新进度</button></div>
    ${results.length ? `<div class="note retest-summary">
      <strong>${assessed.length === data.total ? `复测初评 ${points} / ${data.total} 分 · ${Math.round(points / data.total * 100)}%` : `已评 ${assessed.length} / ${data.total} 题 · 待评 ${data.total - assessed.length} 题`}</strong>
      ${comparable ? `<span>原版 ${previous} / ${data.total} 分</span>` : ""}
      <span>运行失败计 0 分</span></div>` : ""}
    <div class="toolbar">
      ${results.length ? '<button class="primary" id="retest-score">查看逐题评分</button><button id="retest-zip">下载原答与评分 ZIP</button><button id="retest-csv">下载评分表 CSV</button>' :
      ready ? '<button class="primary" id="formal-files">查看结果文件</button>' :
      `<button id="formal-check" class="${canRun && data.verified && !data.running ? "primary" : ""}" ${data.running ? "disabled" : ""}>题包预检</button>
      ${canRun ? `<button class="primary" id="formal-start" disabled>${data.running ? "正在运行 · "+recorded+"/"+data.total :
        recorded ? "继续剩余题目" : "开始"+title}</button>` : '<button id="formal-files">查看执行记录</button>'}`}
      ${canRun && !data.verified && !data.running && !ready ? '<button class="primary" id="formal-connect">连接 DeepSeek</button>' : ""}
      <span id="formal-status" role="status" class="muted">${esc(results.length ? "文件保存到浏览器下载目录" : data.message || (data.running ? "每 3 秒刷新，关闭网页后本机任务继续。" :
        !data.enabled ? "本机查阅模式 · 预检不调用模型" : needsFrozenCopy ? "正式测评需匹配版本锁" :
        !data.verified ? "请先验证 DeepSeek 连接" : "预检不调用模型，联网执行前需确认费用"))}</span></div>
    ${notes.length ? `<p class="note warning">${esc(notes.join("、"))}</p>` : ""}
    <details id="formal-advanced" class="formal-commands" ${advanced ? "open" : ""}><summary>高级操作</summary>
      ${command("题包预检","检查题目、附件与字典，无模型费用。","")}
      ${needsFrozenCopy || ready ? "" : command("终端运行","在相应执行目录核对模型和题数，输入 RUN 确认费用。"," --live")}
      ${recorded ? command("重建记录表","从原答恢复 CSV，不调用模型。"," --export") : ""}</details>
    <details id="formal-results" class="formal-detail" ${expanded ? "open" : ""}>
      <summary>逐题进度及结果文件</summary><p class="muted">${folder}/${batch}/ · CSV ${data.csv_available ? "已生成" : "尚未生成"}<br>
      ${folder}/${batch}/SELF/ · 原答 JSON<br>${folder}/version.json · 版本锁</p>
      ${table(["题号", "研究任务", "执行状态"], data.rows.map(row => [esc(row.qid), esc(row.skill), tag(row.status)]))}</details>
    <div class="formal-foot muted">${retest ? "独立复测使用单独目录，成绩单独统计。" :
      `正式原答由${esc(data.coordinator || "统筹成员")}在评审工作区回收。第二批请使用首批冻结程序。`}</div></div>`;
  click("#formal-refresh", renderFormal);
  if (results.length) {
    click("#retest-score", () => showRetest(results, data.model));
    click("#retest-zip", () => downloadRetest(batch, "zip"));
    click("#retest-csv", () => downloadRetest(batch, "csv"));
  }
  const changeMode = async retest => {
    formalRetest = retest;
    const url = new URL(location.href);
    if (retest) url.searchParams.set("mode", "retest");
    else url.searchParams.delete("mode");
    history.replaceState(null, "", url);
    await renderFormal();
  };
  $("#formal-mode").onchange = action(event => changeMode(event.target.value === "1"));
  if ($("#switch-retest")) click("#switch-retest", () => changeMode(true));
  if (data.running) formalTimer = setTimeout(() => {
    if (courseTab === "formal" && !reviewerMode) renderFormal().catch(err => notice(err.message,"error"));
  }, 3000);
  if ($("#formal-files")) click("#formal-files", () => {
    $("#formal-results").open = true;
    $("#formal-results").scrollIntoView({block:"start"});
  });
  if ($("#formal-connect")) click("#formal-connect", openProviderSettings);
  if ($("#formal-check")) click("#formal-check", async () => {
    const check = $("#formal-check"), start = $("#formal-start");
    if (start) start.disabled = true;
    check.disabled = true;
    check.textContent = "正在预检…";
    $("#formal-status").textContent = "正在核对题包和版本…";
    try {
      const plan = await api("formal/preflight", {phase: batch, retest});
      if (request !== formalRequest) return;
      $("#formal-status").textContent = plan.ready ? `预检通过 · ${plan.model} · 剩余 ${plan.count} 题` : "题包检查通过 · " + plan.reason;
      if (!plan.ready) return;
      if (!start) return;
      check.classList.remove("primary");
      start.disabled = false;
      start.onclick = action(() => {
        dialog("确认联网执行", `<p>即将使用 ${esc(plan.model)} 执行第 ${plan.phase} 批${title}剩余 ${plan.count} 题。</p>
          <p class="note warning">题干、必要字段和计算结果将发送至模型服务，产生 API 费用。已记录题目会跳过，请保持本机后端运行。</p>
          <div class="toolbar"><button id="formal-cancel">取消</button><button class="primary" id="formal-confirm">确认联网并开始</button></div>`);
        click("#formal-cancel", closeDialog);
        click("#formal-confirm", async () => {
          $("#formal-confirm").disabled = true;
          if (request !== formalRequest || phase() !== batch || reviewerMode) throw Error("执行范围已改变，请重新预检");
          try {
            await api("formal/start", {phase:batch, retest, token:plan.token, model:plan.model, count:plan.count, confirmed:true});
          } finally {
            ruleDialog.close();
            await renderFormal();
          }
        });
      });
    } catch (err) {
      if (request === formalRequest) $("#formal-status").textContent = err.message;
    } finally {
      check.textContent = "题包预检";
      check.disabled = false;
    }
  });
  $$("[data-formal-copy]").forEach(button => button.onclick = action(async () => {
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
  const visible=trials.filter(r=>(!source||r.source===source)&&(!status||r.status===status)&&matchesQuestion(search, r.qid, r.skill, r.title, r.model));
  const checked=visible.length>0&&visible.every(r=>trialSelected.has(r.id));
  const rows=visible.map(r=>`<tr><td><input type="checkbox" data-trial-id="${esc(r.id)}" aria-label="选择 ${esc(r.qid)} ${esc(r.source)}" ${trialSelected.has(r.id)?'checked':''}></td><td><b>${esc(r.qid)}</b><small>第 ${r.phase} 批 · ${esc(r.skill)}</small></td><td>${esc(r.source)}${r.title?`<small>${esc(r.title)}</small>`:''}</td><td>${esc(trialTime(r.created_at))}</td><td>${esc(r.model)}</td><td>${tag(r.status)}</td><td>${fmt(r.seconds)}</td><td>${fmt(r.tokens)}</td><td><button class="text-button" data-trial-view="${esc(r.id)}">查看 ↗</button></td></tr>`).join('');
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
  $('#trial-selected-count').textContent=trialSelected.size ? `已选 ${trialSelected.size} 条` : '选中记录后可导出';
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
function tag(status, label = status) {
  const style = ["完成", "定稿", "1 · 正确", "通过"].includes(status) ? "good"
    : ["运行失败", "0 · 失分", "未通过"].includes(status) ? "bad"
    : ["待复核", "草稿"].includes(status) ? "warn" : "";
  return `<span class="tag ${style}">${esc(label)}</span>`;
}
function matrixHtml(progress, showScore = false) {
  let rows = progress.matrix;
  return `<div class="toolbar filters matrix-filters"><input id="matrix-filter" aria-label="按题号或任务搜索" placeholder="按题号或任务搜索"><label><input type="checkbox" id="matrix-anomaly"> ${showScore ? "只看分歧" : "只看异常"}</label><span id="matrix-count" class="muted" aria-live="polite">共 ${rows.length} 题</span></div><div id="matrix-table">${matrixTable(rows, showScore)}</div>`;
}
function receiptStatus(row) {
  const received = systems.filter(s => row.cells[s].received).length;
  const issues = systems.filter(s => row.cells[s].status !== "完成");
  const label = `${received}/3 已回收`;
  if (!issues.length) return label;
  return `<details class="receipt-status"><summary>${label} · ${issues.length} 项待查</summary>
    ${issues.map(s => `<p>${esc(systemName[s])} · ${esc(row.cells[s].status)}</p>`).join("")}</details>`;
}
function matrixTable(rows, showScore) {
  return table(
    [
      "题号",
      "批次",
      "研究任务",
      ...(showScore ? systems.map(s => systemName[s]) : ["回收与运行"]),
      "已判",
      "操作",
    ],
    rows.map((r) => [
      esc(r.qid),
      r.phase,
      esc(r.skill),
      ...(showScore ? systems.map(s => tag(r.cells[s].score === 1 ? "1 · 正确" : "0 · 失分"))
        : [receiptStatus(r)]),
      `${r.graded}/3`,
      `<button class="text-button" data-matrix-q="${esc(r.qid)}">${showScore ? "查看证据" : "查看题目"}</button>`,
    ]),
  );
}
function bindMatrix(p, showScore = false) {
  const filtered = () => {
    const term = $("#matrix-filter").value.trim().toLowerCase(),
      only = $("#matrix-anomaly").checked;
    let rows = p.matrix.filter(
      (r) =>
        (/^q\d+$/.test(term) ? r.qid.toLowerCase() === term : (r.qid + " " + r.skill).toLowerCase().includes(term)) &&
        (!only ||
          (showScore
            ? new Set(systems.map((s) => r.cells[s].score)).size > 1
            : systems.some((s) => r.cells[s].status !== "完成"))),
    );
    $("#matrix-count").textContent = `共 ${rows.length} 题`;
    $("#matrix-table").innerHTML = matrixTable(rows, showScore);
    bindMatrixButtons();
  };
  const bindMatrixButtons = () =>
    $$("#matrix-table [data-matrix-q]").forEach(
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
let reviewRequest = 0;
let reviewBatch;
let reviewDirty = false;
let reviewSaving = false;
let sessionReviewer = "";

window.addEventListener("beforeunload", event => {
  if (reviewDirty || reviewSaving) {
    event.preventDefault();
    event.returnValue = "";
  }
});

function leaveReview() {
  if (reviewSaving) return false;
  if (reviewDirty && !confirm("当前判断尚未保存，放弃修改并继续？")) return false;
  reviewDirty = false;
  reviewRequest++;
  activeReview = null;
  $("#review-content")?.replaceChildren();
  return true;
}

function memberName(owner, names) {
  return names[owner] || "未配置姓名";
}

function batchButtons() {
  return [1, 2].map(i => `<button data-go-phase="${i}">查看第 ${i} 批 ↗</button>`).join("");
}
$("#course").addEventListener("click", e => {
  const target = e.target.closest("[data-go-phase]");
  if (!target) return;
  $("#phase").value = target.dataset.goPhase;
  $("#phase").dispatchEvent(new Event("change"));
});
function summaryBatches(p) {
  return `<div class="batch-pair">${p.batches.map(b => `
    <button data-go-phase="${b.phase}">
      <strong>${b.phase === 1 ? "首批" : "增补"} 50 题 ↗</strong>
      <span>回收 ${b.recorded}/150</span><span>已判 ${b.graded}/150</span>
      <span>${b.reveal ? "已判齐" : "待处理"}</span>
    </button>`).join("")}</div>`;
}
function exportSummary(p) {
  const data = [["题号","批次","模块","能力", ...systems.map(s=>systemName[s]),"三方已判"],
    ...p.matrix.map(r => [r.qid, r.phase, r.module, r.skill, ...systems.map(s =>
      p.reveal ? r.cells[s].score : (r.cells[s].received ? "已回收" : "待收")), r.graded])];
  const csv = data.map(row => row.map(v => '"' + String(v).replace(/^\s*[=+@-]/, "'$&").replaceAll('"','""') + '"').join(",")).join("\r\n");
  download("FinMetrics-百题三方" + (p.reveal ? "成绩" : "回收进度") + ".csv","\uFEFF"+csv,"text/csv;charset=utf-8");
}

async function renderReview(onlyDisagreements = false) {
  const request = ++reviewRequest;
  const batch = phase();
  reviewBatch = batch;
  activeReview = null;
  reviewDirty = false;
  const root = $("#course-review");
  if (!reviewerMode) {
    root.innerHTML = impactLink() + reviewDisabled();
    root.querySelector("[data-review-switch]").onclick = action(() =>
      switchWorkspace("review"),
    );
    return;
  }
  root.replaceChildren();
  if (!batch && !["receive","compare"].includes(reviewStep)) reviewStep = "receive";
  const anonymous = ["grade", "dispute"].includes(reviewStep);
  const p = await api("v4/progress?phase=" + batch + (anonymous ? "&anonymous=1" : ""));
  if (request !== reviewRequest || batch !== phase()) return;
  const total = p.matrix.length, expected = total * systems.length;
  const steps = batch ? [["receive", "回收检查"], ["grade", "匿名判分"], ["dispute", "复核争议"], ["compare", "三方对比"]]
                      : [["receive", "回收检查"], ["compare", "三方对比"]];
  root.innerHTML = `<div class="toolbar"><div class="review-flow">
    ${steps.map(([k,t]) => `<button data-review-step="${k}" class="${k === reviewStep ? "active" : ""}">${t}</button>`).join("")}
    </div><span class="spacer"></span>${logicButton()}
    ${batch ? `<button id="rules-button">逐题依据</button>
      ${anonymous ? "" : p.reveal ? '<details class="review-more"><summary>更多</summary><button id="returns-button">导入回传</button></details>'
      : '<button id="returns-button" class="primary">导入回传</button>'}` : '<span class="muted">导入、判分与复核请进入具体批次</span>'}</div>
    <div class="metrics receipt-metrics">${metric("有效回收", p.recorded + "/" + expected)}
      ${metric("系统已判", p.graded + "/" + expected)}${metric("待复核", p.disputes)}
      ${metric("三方都已判", p.common + "/" + total)}</div>
    ${batch ? "" : summaryBatches(p)}
    ${batch !== 1 && p.reveal ? '<p class="muted batch-disclosure">增补批已按组内判据初评，仍待交叉核签。三方得分按首次答卷计算。</p>' : ""}
    <div id="review-stage"></div>`;
  $$("[data-review-step]").forEach(
    (b) =>
      (b.onclick = action(async () => {
        if (!leaveReview()) return;
        reviewStep = b.dataset.reviewStep;
        await renderReview();
      })),
  );
  if (batch) click("#rules-button", () => ruleEditor(activeReview?.task.qid));
  click("#review-logic", () => batch ? ruleEditor(activeReview?.task.qid, true) : showLogic({anonymous: !p.reveal}));
  if (batch && !anonymous) click("#returns-button", () => $("#returns-input").click());
  if (reviewStep === "receive") {
    const stage = $("#review-stage");
    const names = await api("v4/members");
    if (request !== reviewRequest) return;
    stage.innerHTML = `<div class="surface"><h2>${p.recorded ? "回收进度" : "等待回传"}</h2><small>统筹与评审组织 · ${esc(memberName("C", names))}</small><p class="muted">${p.recorded === expected ? "三方首次答卷均已回收。优化复测单独统计。" : batch ? "选中解压后的单方或三方目录，预检通过后保存原答快照。" : "点击上方批次查看缺少的答卷并导入。"}</p>${table(
      ["系统", "负责人", "已记录", "运行失败", "已判", "正式正确率"],
      p.systems.map((s) => [
        esc(systemName[s.system]),
        esc(memberName(s.owner, names)),
        `${s.recorded}/${s.expected}${s.recorded < s.expected ? " · 缺 " + (s.expected - s.recorded) + " 份" : ""}`,
        s.failures,
        `${s.graded}/${s.expected}`,
        s.correct === null ? "待判齐" : `${s.correct}/${s.expected} · ${fmt(100*s.correct/s.expected)}%`,
      ]),
    )}${matrixHtml(p)}</div>`;
    bindMatrix(p);
    if (p.reveal) {
      stage.insertAdjacentHTML("afterbegin", `<div class="toolbar review-summary">
        <b class="spacer">${batch ? "本批" : "两批"}已全部判齐 · ${p.divergence} 道分歧题</b>
        <button id="receive-compare" class="primary">${p.divergence ? `查看 ${p.divergence} 道分歧题` : "查看三方对比"}</button>
        <button id="receive-export">${batch ? "导出本批结果" : "导出百题成绩"}</button></div>`);
      click("#receive-compare", () => {
        reviewStep = "compare";
        return renderReview(!!p.divergence);
      });
      click("#receive-export", () => batch ? exportFromReview(p.phase) : exportSummary(p));
    }
  } else if (reviewStep === "compare") {
    await renderComparison("#review-stage");
    if (request === reviewRequest && onlyDisagreements && $("#matrix-anomaly")) {
      $("#matrix-anomaly").checked = true;
      $("#matrix-anomaly").onchange();
      $("#course-review").scrollIntoView({ block: "start" });
    }
  } else {
    renderReviewControls(p);
  }
}

async function exportFromReview(batch) {
  if (!leaveReview()) return;
  courseTab = "report";
  await renderCourse();
  if (courseTab === "report" && batch === phase()) $("#export-review")?.click();
}

function renderReviewControls(p) {
  const stage = $("#review-stage");
  const dispute = reviewStep === "dispute";
  const title = dispute ? "复核争议" : "匿名判分";
  if (p.missing) {
    stage.innerHTML = `<div class="surface"><h2>${title}</h2>
      <p class="note warning">尚缺 ${p.missing} 份有效回传，收齐后开放匿名评审。</p>
      <button class="primary" id="continue-receive">继续回收</button></div>`;
    click("#continue-receive", () => { reviewStep = "receive"; return renderReview(); });
    return;
  }
  const tasks = [...p.matrix].sort((a, b) => Number(a.qid.slice(1)) - Number(b.qid.slice(1)));
  const queueLabel = dispute ? "下一份争议" : p.outdated === p.pending_grade ? "按新版判据复核" : "继续判分";
  const remaining = dispute ? p.pending_dispute : p.pending_grade;
  const queue = remaining
    ? `<button id="review-queue" class="primary">${queueLabel} · 剩余 ${remaining} 份</button>`
    : dispute ? "暂无待复核答卷" : p.pending_dispute
      ? `<button id="go-dispute" class="primary">复核争议 · ${p.pending_dispute} 份</button>`
      : "已全部定稿 150/150 · 待复核 0";
  stage.innerHTML = `<div class="surface"><div class="row">
    <h2 class="spacer">${title}</h2><small>第 ${p.phase} 批 · ${p.graded}/150 已定稿</small></div>
    <div class="toolbar section-title">${queue}
    ${p.outdated ? `<span class="tag warn">${p.outdated} 份需按新版判据复核</span>` : ""}
    ${!dispute && p.pending_grade && p.pending_dispute ? `<button id="go-dispute">复核争议 · ${p.pending_dispute} 份</button>` : ""}
    ${p.reveal && !dispute ? `<button class="${p.divergence ? "" : "primary"}" id="go-compare">查看三方对比</button>
      ${p.divergence ? `<button class="primary" id="go-differences">只看 ${p.divergence} 道分歧题</button>` : ""}
      <button id="go-export">导出正式结果</button>` : ""}</div>
    ${dispute ? "" : `<div class="toolbar section-title review-lookup"><b>查阅匿名答卷</b>
      <select id="review-qid" aria-label="题号"><option value="">选择题号</option>
        ${tasks.map(t => `<option value="${t.qid}">${t.qid} · ${esc(t.skill)}</option>`).join("")}</select>
      <select id="review-slot" aria-label="匿名答卷选择" disabled>
        <option value="">选择答卷</option><option value="0">甲</option>
        <option value="1">乙</option><option value="2">丙</option></select>
      <button id="open-review" disabled>查看答卷</button>
      <small id="review-hint">先选题号，再指定甲、乙或丙</small></div>`}
    <div id="review-content" aria-live="polite"></div></div>`;
  if (remaining) click("#review-queue", () => openReview());
  if ($("#go-dispute")) click("#go-dispute", () => { reviewStep = "dispute"; return renderReview(); });
  if (p.reveal && !dispute) {
    const compare = only => {
      if (!leaveReview()) return;
      reviewStep = "compare";
      return renderReview(only);
    };
    click("#go-compare", () => compare(false));
    if (p.divergence) click("#go-differences", () => compare(true));
    click("#go-export", () => exportFromReview(p.phase));
  }
  if (dispute) return;
  const qid = $("#review-qid"), slot = $("#review-slot");
  const change = event => {
    if (!leaveReview()) {
      qid.value = activeReview.current.qid;
      slot.value = activeReview.current.slot;
      return;
    }
    if (event.target === qid) slot.value = "";
    slot.disabled = !qid.value;
    $("#open-review").disabled = !qid.value || slot.value === "";
    $("#review-hint").hidden = !!qid.value;
  };
  qid.onchange = slot.onchange = change;
  click("#open-review", () => openReview({ qid: qid.value, slot: slot.value }));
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
    if (!leaveReview()) return;
    await api("v4/imports/confirm", { token: preview.token, resolutions });
    $("#dialog").close();
    await renderReview();
    notice("回传快照已保存");
  });
});
async function openReview(position = null, edit = false) {
  const root = $("#review-content");
  const dispute = reviewStep === "dispute";
  const batch = phase();
  if (position && (!position.qid || !["0", "1", "2"].includes(String(position.slot)) || dispute))
    throw Error("请先选题号，再指定甲、乙或丙");
  if (!leaveReview()) return;
  const request = reviewRequest;
  const params = new URLSearchParams({ phase: batch });
  if (position) {
    params.set("qid", position.qid);
    params.set("slot", position.slot);
    if (position.cursor) params.set("cursor", position.cursor);
  } else {
    params.set("dispute", dispute ? "1" : "0");
    if (!dispute) {
      $("#review-qid").value = $("#review-slot").value = "";
      $("#review-slot").disabled = $("#open-review").disabled = true;
      $("#review-hint").hidden = false;
    }
  }
  const controls = $$("#review-stage button, #review-stage select").filter(el => !el.disabled);
  controls.forEach(el => el.disabled = true);
  root.textContent = "正在打开答卷…";
  let data;
  try {
    data = await api("v4/review/" + (position ? "view" : "next") + "?" + params);
    if (request !== reviewRequest || batch !== phase() || !root.isConnected) return;
    if (position && (data?.current.qid !== position.qid || data.current.slot !== Number(position.slot)))
      throw Error("答卷位置已变化，请重新定位");
  } catch (err) {
    if (request === reviewRequest && root.isConnected) {
      root.textContent = "未打开新答卷 · " + err.message;
      if (position) {
        $("#review-qid").value = position.qid;
        $("#review-slot").value = position.slot;
        $("#review-slot").disabled = $("#open-review").disabled = false;
        $("#review-hint").hidden = true;
      }
    }
    return;
  } finally {
    controls.forEach(el => el.disabled = false);
  }
  activeReview = data;
  if (!data) {
    await renderReview();
    if (batch === phase() && $("#review-content")) $("#review-content").textContent = "当前范围没有待处理的答卷。";
    return;
  }
  if (position) {
    $("#review-qid").value = data.current.qid;
    $("#review-slot").value = data.current.slot;
    $("#review-slot").disabled = $("#open-review").disabled = false;
    $("#review-hint").hidden = true;
  }
  const final = data.state === "定稿";
  const readonly = !edit && (position || final);
  const r = data.rule;
  const detail = data.detail;
  const navigation = position ? `<div class="toolbar section-title review-navigation">
    <button id="prev-review" ${data.previous ? "" : "disabled"}>上一份</button>
    <button id="next-review" ${data.next ? "" : "disabled"}>下一份</button>
    <span>第 ${data.position} / ${data.total} 份</span></div>` : "";
  const checks = r ? criteria.filter(c => r.criteria[c].trim()).map(c => {
    const applicable = r.criteria[c].trim();
    const values = applicable ? ["待核查", "通过", "未通过"] : ["不适用"];
    const current = detail.checks?.[c] || values[0];
    const control = readonly ? tag(current) :
      `<select data-check="${c}" ${applicable ? "" : "disabled"}>
       ${values.map(v => `<option ${current === v ? "selected" : ""}>${v}</option>`).join("")}</select>`;
    return `<div class="criterion"><div class="row"><b class="spacer">${c}</b>${readonly ? control : ""}</div>
      <p>${esc(applicable || "不适用")}</p>${readonly ? "" : control}</div>`;
  }).join("") : "";
  const history = `<div class="review-history">
    <b>引用证据</b><p>${esc(detail.evidence || "暂无")}</p>
    <b>判分理由</b><p>${esc(detail.reason || "暂无")}</p>
    ${detail.review_reason ? `<p>复核原因 · ${esc(detail.review_reason)}</p>` : ""}
    </div><button id="edit-review">${final ? "发起复核" : "进入评审"}</button>`;
  const form = `<button id="all-pass" class="text-button">全部适用项通过</button>${final ? '<label class="field">本次复核新理由<textarea id="review-reason" required></textarea></label>' : ""}<label class="field">引用证据<textarea id="grade-evidence">${esc(data.detail?.evidence || "")}</textarea></label><label class="field">判分或争议理由<textarea id="grade-reason">${esc(data.detail?.reason || "")}</textarea></label><label class="field">评审人<input id="grade-reviewer" value="${esc(sessionReviewer)}" placeholder="填写本次操作人" required></label><div class="toolbar"><button data-save-grade="草稿">保存草稿</button><button data-save-grade="待复核">标为争议</button><button data-save-grade="定稿" class="primary">确认判分</button></div>`;
  root.innerHTML = navigation + `<div class="review-grid"><div class="review-card">
    <div class="row"><h2>${esc(data.task.qid)} · 匿名答卷 ${esc(data.anonymous)}</h2>
      ${tag(data.run_status, "作答" + data.run_status)} ${tag(data.state, "评审" + (final ? "已定稿" : data.state))}
      ${readonly ? '<span class="tag">只读</span>' : ""}</div>
    ${data.outdated ? '<p class="note warning">判据已更新，请按当前版本重新核查。</p>' : ""}
    <h3 class="section-title">原题</h3><p>${esc(data.task.question)}</p>
    <h3 class="section-title">答卷正文</h3>
    ${data.identity_warning ? '<p class="note warning">正文含身份信息，已匿名处理，请检查。</p>' : ""}
    <div class="answer rich-answer" id="anonymous-answer">${answerHtml(data.answer)}</div>
    ${!readonly && r ? '<button id="quote-answer" class="text-button">引用选中文字</button>' : ""}</div>
    <div class="review-card"><div class="row"><h2 class="spacer">判分依据 ${r ? "· V" + r.version : ""}</h2>${logicButton("answer-logic")}</div>
    ${r ? `<p class="note">${esc(r.reference)}</p>${checks}${readonly ? history : form}` :
      '<p class="note warning">本题判分依据尚未确认。</p><button id="confirm-rule">确认本题判据</button>'}</div></div>`;
  renderAnswerMath(root);
  if (position) {
    click("#prev-review", () => openReview(data.previous));
    click("#next-review", () => openReview(data.next));
  }
  click("#answer-logic", () => ruleEditor(data.task.qid, true));
  root.oninput = root.onchange = () => { reviewDirty = true; };
  if (readonly && r) {
    click("#edit-review", () => openReview(data.current, true));
    return;
  }
  if (!r) {
    click("#confirm-rule", async () => {
      if (!leaveReview()) return;
      reviewStep = "receive";
      await renderReview();
      await ruleEditor(data.task.qid);
    });
    return;
  }
  click("#all-pass", () => {
    $$("[data-check]:not(:disabled)").forEach(x => x.value = "通过");
    reviewDirty = true;
  });
  click("#quote-answer", () => {
    const text = window.getSelection().toString();
    if (text) reviewDirty = true;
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
          cursor: data.current.cursor,
          revision: data.revision,
          rule: r.version,
          state,
          reviewer,
          evidence: $("#grade-evidence").value,
          reason: $("#grade-reason").value,
          checks: Object.fromEntries(criteria.map(c => [c, $(`[data-check="${c}"]`)?.value || "不适用"])),
        };
        if (!reviewer) {
          $("#grade-reviewer").focus();
          throw Error("请填写本次评审人");
        }
        if (final) {
          body.reopen = true;
          body.review_reason = $("#review-reason").value.trim();
          if (!body.review_reason) throw Error("请填写本次复核的新理由");
        }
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
        if (reviewSaving) return;
        reviewSaving = true;
        const controls = $$("button, input, textarea, select").filter(el => !el.disabled);
        controls.forEach(el => el.disabled = true);
        try {
          await api("v4/reviews/" + data.id, body, "PUT");
        } catch (err) {
          if (err.code === "stale_review") {
            root.querySelectorAll("[data-save-grade]").forEach(button => button.remove());
            const message = document.createElement("p");
            message.className = "note warning";
            message.textContent = "版本已变化，当前编辑内容仅供复制。请重新打开答卷。";
            root.prepend(message);
          }
          throw err;
        } finally {
          controls.forEach(el => el.disabled = false);
          reviewSaving = false;
        }
        sessionReviewer = reviewer;
        notice("评审记录已保存");
        if (dispute && state === "草稿") reviewStep = "grade";
        await renderReview();
        if (position || state === "草稿") {
          await openReview({ qid: data.current.qid, slot: data.current.slot }, state === "草稿");
        } else if ($("#review-queue")) await openReview();
      })),
  );
}
const seriesLabel = { SELF: "FinMetrics", BASE1: "TRAE", BASE2: "WorkBuddy" };

function scoreCards(c) {
  const total = c.matrix.length;
  const cards = c.systems.map(s => `<div class="metric score-card">
    <small><span class="series-dot ${s.system}"></span>${esc(seriesLabel[s.system])}</small>
    <b>${fmt(100*s.correct/total)}%</b><small>${s.correct}/${total}</small></div>`);
  return `<div class="metrics score-cards">${cards.join("")}
    ${metric("分歧率", `${fmt(100*c.divergence/total)}%`, `${c.divergence}/${total} 题有分歧`)}</div>`;
}

function moduleChart(m, index) {
  const values = systems.map(key => m.correct[key]);
  const highest = Math.max(...values);
  const lowest = Math.min(...values);
  const difference = highest - lowest;
  const namesAt = value => systems.filter(s => m.correct[s] === value).map(s => seriesLabel[s]).join("、");
  const points = m.total ? 100 * difference / m.total : 0;
  const gap = difference ? `${namesAt(lowest)} 比 ${namesAt(highest)} 少答对 ${difference} 题 · 相差 ${Number.isInteger(points) ? "" : "约 "}${Number(points.toFixed(1))} 个百分点`
    : !m.total ? "暂无题目" : highest === m.total ? "三方均答对" : "三方得分一致";
  return `<section class="module-chart">
    <div class="row"><h3 class="spacer">${esc(m.label.replace(/^\d+\s+/, ""))}</h3>
      <button class="text-button" data-chart-group="${index}">查看题目</button></div>
    ${systems.map(s => `<div class="bar-wrap"><span>${seriesLabel[s]}</span>
      <div class="bar-track" aria-hidden="true"><div class="bar-fill ${s}" style="width:${m.total ? 100*m.correct[s]/m.total : 0}%"></div></div>
      <span>${m.correct[s]}/${m.total}</span></div>`).join("")}
    <p class="muted">${gap}</p></section>`;
}

function comparisonOverview(c) {
  const disagreements = c.matrix.filter(row => new Set(systems.map(s => row.cells[s].score)).size > 1);
  const modules = c.modules.filter(m => !["附表","无附件"].includes(m.label));
  const different = modules.filter(m => new Set(systems.map(s => m.correct[s])).size > 1);
  const same = modules.filter(m => !different.includes(m));
  const perfect = same.filter(m => m.total && m.correct.SELF === m.total);
  const sameScore = same.length - perfect.length;
  const rows = disagreements.map(row => {
    const failures = systems.filter(s => !row.cells[s].score).map(s => {
      const checks = c.answers[row.qid][s].detail.checks;
      const failed = criteria.filter(k => checks[k] === "未通过");
      return `${esc(seriesLabel[s])} · ${esc(failed.join("、"))}未通过`;
    });
    return `<div class="difference-row"><b>${esc(row.qid)}</b><span>${esc(row.skill)}</span>
      <span class="failure-label">${failures.join("<br>")}</span>
      <button class="text-button" data-evidence="${esc(row.qid)}">看依据</button></div>`;
  });
  return `<div class="comparison-overview">
    <section class="surface"><h2>${!c.phase ? "百题" : c.phase === 1 ? "首批" : "增补批"}分歧题</h2>
      ${rows.join("") || '<p class="muted">本批三方得分一致。</p>'}</section>
    <section class="surface"><h2>哪些模块有差距？</h2><p class="muted module-scope">全批 ${c.matrix.length} 题 · 按模块统计</p>
      ${different.map(m => moduleChart(m,c.modules.indexOf(m))).join("")}
      ${perfect.length ? `<p class="muted">${different.length ? "其余 " : ""}${perfect.length} 个模块三方均答对，共 ${perfect.reduce((sum,m) => sum+m.total,0)} 题。</p>` : ""}
      ${sameScore ? `<p class="muted">${sameScore} 个模块三方得分一致。</p>` : ""}
    </section>
  </div>`;
}

async function renderComparison(selector) {
  const root = $(selector);
  const batch = phase();
  const c = await api("v4/comparison?phase=" + batch);
  if (!root.isConnected || batch !== phase() || root.closest("[hidden]")) return;
  if (!c.reveal) {
    root.innerHTML = `<div class="surface empty"><h2>等待本批判齐</h2><p>已回收 ${c.recorded}/${c.matrix.length*3} · 已判 ${c.graded}/${c.matrix.length*3} · 三方共同已判 ${c.common}/${c.matrix.length}。整批完成后开放系统身份与正式成绩。</p></div>`;
    return;
  }
  root.innerHTML = `${scoreCards(c)}${comparisonOverview(c)}
    <details class="surface comparison-details"><summary>查看全部模块与附件</summary>
      <div class="chart-grid">${c.modules.map(moduleChart).join("")}</div>
    </details>
    <details class="surface comparison-details"><summary>五项复核</summary><p class="muted">未通过 / 已判且适用，多个错误可同时出现。</p>${table(
    ["系统", ...criteria],
    c.dimensions.map((row) => [
      esc(systemName[row.system]),
      ...criteria.map((k) =>
        row.items[k].applicable
          ? `${row.items[k].failed}/${row.items[k].applicable}`
          : "不适用",
      ),
    ]),
  )}</details><details class="surface comparison-details"><summary>耗时与 Token</summary><p class="muted">完成记录中的有效值，各系统计时与计费口径需结合原模型设置核对。</p>${table(
    ["系统", "耗时中位数 / 秒", "有效 n", "Token 中位数", "有效 n"],
    c.efficiency.map((row) => [
      esc(systemName[row.system]),
      fmt(row.seconds_median),
      row.seconds_n,
      fmt(row.tokens_median),
      row.tokens_n,
    ]),
  )}</details><div class="surface section-title"><h2>同题矩阵</h2>${matrixHtml(c, true)}</div>`;
  bindMatrix(c, true);
  root.querySelectorAll("[data-evidence]").forEach(b => b.onclick = () => showAnswerComparison(c, b.dataset.evidence));
  root.querySelectorAll("[data-chart-group]").forEach(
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
  const rule = c.rules[q];

  dialog(q + " · 三方原答和评分", `<div class="toolbar evidence-switch">
    ${systems.map(s => `<button data-answer-system="${s}">${esc(seriesLabel[s])} · ${answers[s].score} 分</button>`).join("")}
    ${logicButton("compare-logic")}</div><div id="evidence-content"></div>`);
  const evidence = $("#evidence-content");
  const show = system => {
    const {detail,score,answer} = answers[system];
    const failed = criteria.filter(k => detail.checks[k] === "未通过");
    $$("[data-answer-system]").forEach(b => b.setAttribute("aria-pressed",b.dataset.answerSystem === system));
    evidence.innerHTML = `<section class="evidence-summary">
      <h3>${tag(score ? "1 · 正确" : "0 · 失分",score ? "全部必答项通过 · 1 分" : failed.join("、")+"未通过 · 0 分")}</h3>
      ${detail.reason ? `<p>${esc(detail.reason)}</p>` : ""}
      <b>本卷引用证据</b><p>${esc(detail.evidence || "暂无")}</p></section>
      <details open><summary>五项复核与证据 · V${rule.version}</summary>
        ${criteria.map(k => `<div class="rule-row"><b>${k}</b>${tag(detail.checks[k])}<span>${esc(rule.criteria[k] || "不适用")}</span></div>`).join("")}
        ${detail.review_reason ? `<p>复核原因　${esc(detail.review_reason)}</p>` : ""}
        <small>评审人 · ${esc(detail.reviewer)}</small></details>
      <details><summary>原答全文 · ${esc(seriesLabel[system])}</summary><div class="answer rich-answer">${answerHtml(answer)}</div></details>
      <details><summary>原题与参考答案</summary><p>${esc(bank.find(t => t.qid === q).question)}</p>
        <div class="note rich-answer">${answerHtml(rule.reference)}</div></details>`;
    renderAnswerMath(evidence);
  };
  $$("[data-answer-system]").forEach(b => b.onclick = () => show(b.dataset.answerSystem));
  show(systems.find(s => !answers[s].score) || systems[0]);
  click("#compare-logic", () => showLogic({ comparison: c, qid: q, batch: phase() }));
}
async function renderReport() {
  const root = $("#course-report");
  root.replaceChildren();
  if (!reviewerMode) {
    root.innerHTML = impactLink() + reviewDisabled();
    root.querySelector("[data-review-switch]").onclick = action(() =>
      switchWorkspace("review"),
    );
    return;
  }
  const batch = phase();
  const p = await api("v4/progress?phase=" + batch);
  if (batch !== phase() || courseTab !== "report") return;
  if (!batch) {
    root.innerHTML = impactLink() + `<div class="surface"><div class="trial-header">
      <h2>百题汇总 · 三方首次测评</h2>
      <button class="primary" id="export-review">${p.reveal ? "导出百题成绩" : "导出回收进度"} ↓</button>
      </div>${summaryBatches(p)}<p class="muted">两批汇总按题统计，耗时取所有有效记录的中位数。增补批待交叉核签。原答和评分版本可分批导出。</p>
      <div id="report-comparison"></div></div>`;
    click("#export-review", async () => {
      const latest = await api("v4/progress?phase=0");
      if (!phase() && courseTab === "report" && reviewerMode) exportSummary(latest);
    });
    await renderComparison("#report-comparison");
    return;
  }
  root.innerHTML = impactLink() + `<div class="surface"><div class="page-header"><div><h2>研究结论与成果导出</h2><p class="muted">${p.reveal ? "批次已全部定稿。可导出三方原结构 CSV、逐题报告、复核版本和汇报数据。" : "尚未全部定稿，现阶段可导出回收进度。"}</p></div><button id="export-review" class="primary">${p.reveal ? "导出正式成果" : "导出回收进度"}</button></div><div id="report-comparison"></div></div>`;
  click("#export-review", async () => {
    const latest = await api("v4/progress?phase=" + batch);
    if (batch !== phase() || courseTab !== "report") return;
    if (latest.reveal !== p.reveal) {
      await renderReport();
      throw Error("本批评审状态已更新，请核对后重新导出");
    }
    const data = await api("v4/exports", { phase: batch, formal: p.reveal });
    if (batch !== phase() || courseTab !== "report") return;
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
  $("#workspace-label").dataset.short = reviewerMode ? "评审" : "研究";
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
  if (!leaveReview()) return;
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
    sessionReviewer = "";
    reviewStep = "receive";
    dataTab = "mine";
    courseTab = reviewerMode ? "review" : "impact";
    $("#detail").hidden = true;
    $("#history-search").value = "";
    $("#dataset-detail").classList.add("empty");
    $("#dataset-detail").textContent = "选择一份数据查看详情。";
    $("#task-detail").classList.add("empty");
    $("#task-detail").textContent = "从左侧选择题目查看原题、附件字典及试跑。";
    $("#course-impact").replaceChildren();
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
  const params = new URL(location.href).searchParams;
  const requested =
    params.get("workspace") ||
    sessionStorage.getItem("fin-workspace-mode");
  workspaceMode = supportedWorkspaces.includes(requested)
    ? requested
    : config.review
      ? "review"
      : "research";
  reviewerMode = workspaceMode === "review";
  if (params.get("mode") === "impact") courseTab = "impact";
  else if (reviewerMode) courseTab = "review";
  else if (params.get("mode") === "retest") {
    courseTab = "formal";
    formalRetest = true;
    $("#phase").value = "1";
  }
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
