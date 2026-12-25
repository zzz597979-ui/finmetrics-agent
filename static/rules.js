"use strict";

const ruleHistory = new Map();
let ruleWindow = null;
let logicPanel = null;
const ruleDialog = $("#dialog");

function logicButton(id = "review-logic") {
  return `<button id="${id}" class="logic-button" title="查看五项判据、计分方式和判例">
    <span aria-hidden="true">ⓘ</span> 判分逻辑</button>`;
}

function closeDialog() {
  if (logicPanel?.returnTo) return backFromLogic();
  if (ruleWindow?.saving) return;
  if (ruleWindow?.editing && !confirm("放弃未保存的判据修改？")) return;
  ruleDialog.close();
}

ruleDialog.addEventListener("cancel", event => {
  event.preventDefault();
  closeDialog();
});
ruleDialog.addEventListener("close", () => {
  if (ruleDialog.open) return;
  ruleWindow = logicPanel = null;
  ruleDialog.classList.remove("rules-dialog");
  $("#dialog-body").classList.remove("logic-open");
  $("#dialog-body").replaceChildren();
});

async function ruleEditor(qid, logicOnly = false) {
  const batch = phase();
  const anonymous = ["grade", "dispute"].includes(reviewStep);
  const request = reviewRequest;
  const path = "v4/rules/view?phase=" + batch + (anonymous ? "&anonymous=1" : "");
  const data = await api(path);
  if (batch !== phase() || request !== reviewRequest) return;
  const tasks = bank.filter(t => t.phase === batch).sort((a,b) => Number(a.qid.slice(1)) - Number(b.qid.slice(1)));
  const selected = [qid, ruleHistory.get(batch), tasks.find(t => !data.rules[t.qid])?.qid, tasks[0].qid]
    .find(id => tasks.some(t => t.qid === id));
  const comparison = !anonymous && data.progress.reveal ? await api("v4/comparison?phase=" + batch) : null;
  if (batch !== phase() || request !== reviewRequest) return;
  if (logicOnly) {
    if (batch === phase() && request === reviewRequest) showLogic({ ...data, batch, anonymous, comparison });
    return;
  }
  ruleWindow = { ...data, batch, tasks, path, qid: selected, anonymous, comparison, editing: false, saving: false };
  ruleDialog.classList.add("rules-dialog");
  dialog("判分依据", `<div class="rules-heading">
    <span>第 ${batch} 批 · 已确认 ${Object.keys(data.rules).length}/${tasks.length}</span>
    ${logicButton("rule-logic")}</div>
    <div class="rules-columns"><aside>
      <input id="rule-search" type="search" placeholder="搜索题号或任务…" aria-label="搜索题号或任务">
      <select id="rule-filter" aria-label="判据状态"><option value="">全部</option>
        <option>未确认</option><option>已确认</option><option>已修订</option></select>
      <div id="rule-list"></div><select id="rule-qid" aria-label="选择题目"></select>
    </aside><article id="rule-content"></article></div><footer id="rule-footer"></footer>`);
  click("#rule-logic", () => showLogic(ruleWindow));
  $("#rule-search").oninput = $("#rule-filter").onchange = filterRules;
  $("#rule-qid").onchange = e => selectRule(e.target.value);
  filterRules();
  showRule();
}

function filterRules() {
  const w = ruleWindow;
  const search = $("#rule-search").value.trim().toLowerCase();
  const filter = $("#rule-filter").value;
  w.visible = w.tasks.filter(t => {
    const rule = w.rules[t.qid];
    return (t.qid + " " + t.skill).toLowerCase().includes(search) &&
      (!filter || (filter === "未确认" ? !rule : filter === "已修订" ? rule?.version > 1 : !!rule));
  });
  $("#rule-list").innerHTML = w.visible.map(t => `<button data-rule-qid="${t.qid}">
    <b>${t.qid}</b> ${esc(t.skill)}<span class="rule-mark" aria-label="${w.rules[t.qid] ? "已确认" : "待确认"}">${w.rules[t.qid] ? "✓" : "○"}</span></button>`).join("") || "无匹配题目";
  $("#rule-qid").innerHTML = w.visible.map(t => `<option value="${t.qid}">${t.qid} · ${esc(t.skill)}</option>`).join("");
  $$("[data-rule-qid]").forEach(b => b.onclick = () => selectRule(b.dataset.ruleQid));
  if (!w.visible.some(t => t.qid === w.qid) && w.visible.length) selectRule(w.visible[0].qid);
  syncRuleNavigation();
}

function syncRuleNavigation() {
  const w = ruleWindow;
  $("#rule-qid").value = w.qid;
  const index = w.visible.findIndex(t => t.qid === w.qid);
  $$("[data-rule-qid]").forEach(b => b.setAttribute("aria-current", b.dataset.ruleQid === w.qid));
  if ($("#rule-prev")) $("#rule-prev").disabled = index <= 0;
  if ($("#rule-next")) $("#rule-next").disabled = index < 0 || index === w.visible.length - 1;
}

function selectRule(id) {
  if (!id || ruleWindow.editing) return;
  ruleWindow.qid = id;
  showRule();
}

function showRule() {
  const w = ruleWindow;
  w.editing = false;
  const id = w.qid;
  ruleHistory.set(w.batch, id);
  const t = w.tasks.find(task => task.qid === id);
  const rule = w.rules[id];
  const draft = w.drafts[id];
  const items = criteria.filter(k => rule?.criteria[k]?.trim());
  const omitted = criteria.filter(k => !items.includes(k));
  const content = $("#rule-content");
  content.innerHTML = `<div class="row"><h3 class="spacer">${id} · ${esc(t.skill)}</h3>
    ${rule ? tag("完成","已确认 · V" + rule.version) : tag("草稿",draft ? "草案 · 未确认" : "待确认")}
    <button id="rule-prev">上一题</button><button id="rule-next">下一题</button></div>
    <small>${esc(t.module)} · ${esc(t.files.join("、") || "无附件")}</small>
    <h4>原题</h4><div class="note rich-answer">${answerHtml(t.question)}</div>
    <section id="rule-body">${rule || draft ? `<h4>${rule ? "参考答案" : "参考稿"}</h4>
      <div class="rich-answer">${answerHtml((rule || draft).reference)}</div>` : ""}
    ${rule ? `<h4>${items.length} 项必答条件 · 全部通过得 1 分</h4>
      ${items.map(k => `<div class="rule-row"><b>${k}</b><span class="tag">必答</span>
        <div class="rich-answer">${answerHtml(rule.criteria[k])}</div></div>`).join("")}
      ${omitted.length ? `<details><summary>${omitted.join("、")} · 本题不单独考查</summary>
        ${omitted.map(k => `<p>${k} · 不适用</p>`).join("")}</details>` : ""}` :
      '<p class="muted">待确认参考答案和适用条件。</p>'}</section>`;
  content.scrollTop = 0;
  renderAnswerMath(content);
  const move = offset => selectRule(w.visible[w.visible.findIndex(x => x.qid === id) + offset]?.qid);
  click("#rule-prev", () => move(-1));
  click("#rule-next", () => move(1));
  $("#rule-footer").innerHTML = `<span class="spacer">${w.anonymous ? "匿名查阅" : w.confirmer ? `${rule ? "确认人" : "拟确认人"}　<b>${esc(w.confirmer)}</b>${rule ? "　规则 V" + rule.version : ""}` :
    "确认人配置未就绪，请检查组内成员设置"}</span>
    ${w.anonymous ? "" : !rule ? '<button id="read-rule">导入参考稿</button>' :
      '<details class="review-more"><summary>更多 ⋯</summary><button id="read-rule">导入参考稿</button></details>'}
    ${w.anonymous ? "" : `<button id="edit-rule" ${w.confirmer ? "" : "disabled"}>${rule ? "修订判据" : "建立判据"}</button>`}
    <button id="rule-close">关闭</button>`;
  if (!w.anonymous) {
    click("#read-rule", () => $("#rules-input").click());
    click("#edit-rule", () => editRule());
  }
  click("#rule-close", closeDialog);
  $(".rules-columns aside").inert = false;
  syncRuleNavigation();
  $("#rule-list [aria-current=true]")?.scrollIntoView({block:"nearest"});
}

function editRule() {
  const w = ruleWindow;
  const rule = w.rules[w.qid];
  const initial = rule || w.drafts[w.qid] || {};
  w.editing = true;
  $(".rules-columns aside").inert = true;
  $("#rule-prev").disabled = $("#rule-next").disabled = true;
  $("#rule-body").innerHTML = `<label class="field">参考答案<textarea id="reference" rows="3">${esc(initial.reference)}</textarea></label>
    ${criteria.map(k => {
      const text = initial.criteria?.[k];
      return `<div class="rule-row"><b>${k}</b><select aria-label="${k}适用性" data-applicable="${k}">
        <option value="">选择</option><option ${text ? "selected" : ""}>必答</option>
        <option ${text === "" ? "selected" : ""}>不适用</option></select>
        <textarea rows="2" aria-label="${k}判据" data-rule-item="${k}" ${text ? "" : "disabled"}>${esc(text)}</textarea></div>`;
    }).join("")}<p role="status" id="rule-error"></p>`;
  $$("[data-applicable]").forEach(el => el.onchange = () => {
    $(`[data-rule-item="${el.dataset.applicable}"]`).disabled = el.value !== "必答";
  });
  $("#rule-footer").innerHTML = `<span class="spacer">确认人　<b>${esc(w.confirmer)}</b></span>
    <button id="cancel-rule">取消编辑</button><button id="preview-rule" class="primary">预览判据</button>`;
  click("#cancel-rule", () => { if (confirm("放弃本次修改？")) showRule(); });
  click("#preview-rule", previewRule);
}

function previewRule() {
  const w = ruleWindow;
  const old = w.rules[w.qid];
  const reference = $("#reference").value.trim();
  const conditions = {};
  const error = $("#rule-error");
  for (const item of criteria) {
    const choice = $(`[data-applicable="${item}"]`).value;
    const text = $(`[data-rule-item="${item}"]`).value.trim();
    if (!choice || (choice === "必答" && !text)) {
      error.textContent = "请确认" + item + "的适用性和必答条件";
      return;
    }
    conditions[item] = choice === "必答" ? text : "";
  }
  if (!reference || !Object.values(conditions).some(Boolean)) {
    error.textContent = "请填写参考答案并保留至少一项必答条件";
    return;
  }
  const changes = [["参考答案",old?.reference,reference], ...criteria.map(k => [k,old?.criteria[k],conditions[k]])];
  if (old && changes.every(([,before,after]) => before === after)) {
    error.textContent = "判据内容没有变化，无需创建新版本";
    return;
  }
  const graded = w.progress.matrix.find(t => t.qid === w.qid).graded;
  const total = w.progress.graded;
  const version = old?.version || 0;
  const preview = document.createElement("section");
  preview.id = "rule-preview";
  preview.innerHTML = `<h4>${w.qid} · ${version ? "V" + version + " → " : ""}V${version+1}</h4>
    <p class="note">${graded} 份定稿答卷需重新复核，当前批次定稿数 ${total} → ${total-graded}。
      ${w.progress.reveal && graded ? "复核完成前暂停正式对比与导出。" : ""}</p>
    ${table(["项目", "原版", "拟确认", "变化"],changes.map(([k,b,a]) =>
      [k,esc(b || "—"),esc(a || "不适用"),b === a ? "相同" : !b ? "新增" : !a ? "删除" : "变更"]))}
    <p id="preview-error" role="status"></p>
    <div class="row"><span class="spacer">确认人　<b>${esc(w.confirmer)}</b></span><button id="back-edit">返回检查</button>
    <button class="primary" id="save-rule">${version ? "确认修订并重新复核" : "确认 V1"}</button></div>`;
  $("#rule-body").hidden = $("#rule-footer").hidden = true;
  $("#rule-content").append(preview);
  preview.scrollIntoView({block:"start"});
  click("#back-edit", () => {
    preview.remove();
    $("#rule-body").hidden = $("#rule-footer").hidden = false;
    $("#preview-rule").focus();
  });
  click("#save-rule", async () => {
    if (w.saving || !leaveReview()) return;
    w.saving = true;
    $("#save-rule").disabled = $("#back-edit").disabled = true;
    try {
      await api("v4/rules", {phase:w.batch, qid:w.qid, reference, criteria:conditions,
        reviewer:w.confirmer, version, confirmed:true, impact:{graded,total}});
    } catch (err) {
      $("#preview-error").textContent = err.message;
      $("#back-edit").disabled = false;
      $("#save-rule").disabled = err.code === "stale_rule";
      if (err.code === "stale_rule") {
        const latest = await api(w.path);
        const current = latest.rules[w.qid];
        $("#preview-error").textContent += " · 最新参考答案　" + (current?.reference || "未确认");
        const button = document.createElement("button");
        button.textContent = "对照最新版并保留编辑内容";
        preview.append(button);
        button.onclick = () => {
          Object.assign(w, latest);
          w.comparison = null;
          const next = latest.rules[w.qid];
          $("#rule-content .row .tag").textContent = next ? "已确认 · V" + next.version : "待确认";
          $("#rule-footer .spacer").textContent = "确认人　" + latest.confirmer;
          $("#rule-error").textContent = "已载入最新版本，请重新预览差异";
          $("#back-edit").click();
        };
      }
      return;
    } finally {
      w.saving = false;
    }
    w.editing = false;
    ruleDialog.close();
    notice("判据已确认");
    await renderReview();
    await ruleEditor(w.qid);
  });
}

$("#rules-input").onchange = action(async event => {
  const file = event.target.files[0];
  event.target.value = "";
  const w = ruleWindow;
  if (!file || !w || w.editing) return;
  const sections = (await file.text()).split(/^###\s+(?=Q\d+\b)/m).slice(1);
  const found = new Map();
  const duplicates = new Set();
  const other = [];
  const conflicts = [];
  for (const section of sections) {
    const id = section.match(/^Q\d+/)?.[0];
    const reference = section.match(/^\*\*A\s+参考与复核\*\*\s*([^\r\n]+)/m)?.[1]?.trim();
    if (!reference) continue;
    if (found.has(id)) duplicates.add(id);
    found.set(id, reference);
    if (taskPhase(id) !== w.batch) other.push(id);
    else if (w.rules[id] || w.drafts[id]) conflicts.push(id);
  }
  const drafts = Object.fromEntries([...found].filter(([id]) => !duplicates.has(id) && !other.includes(id) && !conflicts.includes(id))
    .map(([id,reference]) => [id,{reference,criteria:{}}]));
  const count = Object.keys(drafts).length;
  if (!found.size) throw Error("未识别组内 Markdown 参考稿格式");
  if (!confirm(`识别 ${found.size} 题，当前批次可新增 ${count} 份草案。
跨批或未知题号 ${other.join("、") || "无"}
重复题 ${[...duplicates].join("、") || "无"}
已有判据或草案 ${conflicts.join("、") || "无"}
仅导入可新增的参考文本，继续？`) || !count) return;
  const result = await api("v4/rules/drafts", {phase:w.batch,drafts});
  notice("已新增 " + result.imported + " 份参考草案");
  if (w === ruleWindow) await ruleEditor(w.qid);
});

function taskPhase(id) {
  return bank.find(t => t.qid === id)?.phase;
}

function backFromLogic() {
  const panel = logicPanel;
  logicPanel = null;
  panel.element.remove();
  if (ruleWindow) {
    $("#dialog-body").classList.remove("logic-open");
    $("#dialog-body").querySelectorAll(":scope > *").forEach(el => el.inert = false);
  } else {
    panel.returnTo.replaceWith(...panel.returnTo.childNodes);
  }
  $("#dialog-title").textContent = panel.title;
  panel.focus?.focus({preventScroll:true});
}

function showLogic(context) {
  const body = $("#dialog-body");
  const returnTo = ruleDialog.open ? body.firstElementChild : null;
  const title = $("#dialog-title").textContent;
  const focus = document.activeElement;
  if (returnTo) {
    const wrapper = document.createElement("div");
    wrapper.className = "logic-source";
    if (!ruleWindow) {
      wrapper.append(...body.childNodes);
      body.append(wrapper);
    }
    if (ruleWindow) {
      body.querySelectorAll(":scope > *").forEach(el => el.inert = true);
      body.classList.add("logic-open");
    }
    wrapper.hidden = true;
    logicPanel = {returnTo:wrapper,title,focus};
    $("#dialog-title").textContent = "判分逻辑";
  } else {
    ruleDialog.classList.add("rules-dialog");
    dialog("判分逻辑", "");
    logicPanel = {returnTo:null};
  }
  const panel = document.createElement("section");
  panel.className = "logic-panel";
  logicPanel.element = panel;
  panel.innerHTML = `<div class="toolbar logic-tabs">
    ${returnTo ? `<button id="logic-back">← 返回 ${esc(context.qid)} ${ruleWindow ? "判分依据" : "三方对比"}</button>` : ""}
    <div class="logic-switch">${["如何计分","五项能力","判例与复核"].map((label,i) =>
      `<button data-logic="${i}">${label}</button>`).join("")}</div></div>
    <div id="logic-content"></div>`;
  body.append(panel);
  if (returnTo) click("#logic-back", backFromLogic);
  const tabs = $$("[data-logic]");
  function show(index) {
    tabs.forEach((tab,i) => tab.setAttribute("aria-pressed", i === index));
    $("#logic-content").innerHTML = [scoreHelp, abilityHelp, exampleHelp][index](context);
    $("#logic-content").scrollTop = 0;
    $$(".ability-card").forEach(card => card.ontoggle = () => {
      if (card.open) card.scrollIntoView({block:"nearest"});
    });
  }
  tabs.forEach((b,i) => b.onclick = () => show(i));
  show(0);
  tabs[0].focus();
}

function scoreHelp() {
  return `<section class="score-guide">
    <h3>每题 1 分，按必答项逐项核验</h3>
    <p class="logic-intro">三套系统的首次答复使用同一版判据。先确认本题的适用条件，再对照原答记录证据。</p>
    <div class="score-outcomes">
      <div><strong>1 分</strong><b>全部必答项通过</b><p>保留可核查的原答证据。</p></div>
      <div><strong>0 分</strong><b>至少一项未通过</b><p>核查完所有必答项，记录失分理由和证据。</p></div>
      <div><strong>未定稿</strong><b>仍有待核查项或争议</b><p>保存草稿或标为待复核，暂不计分。</p></div>
    </div>
    <div class="score-notes">
      <h4>不适用项与运行失败</h4>
      <p>不适用项由本题判据确定，排除在该项统计之外。运行失败时保留故障证据，核实后处理，不能判为正确。</p>
      <h4>本批成绩怎么算</h4>
      <p>正确率 = 答对题数 ÷ 本批题数。每项能力的通过率 = 通过题数 ÷ 适用题数。</p>
      <p>五项能力无额外权重。耗时、Token 和工具重试单独统计。</p>
    </div>
  </section>`;
}

function abilityHelp(context) {
  const rules = context.rules || context.comparison.rules;
  const confirmed = Object.values(rules);
  const counts = confirmed.map(rule => criteria.filter(k => rule.criteria[k].trim()).length);
  const total = context.progress?.matrix.length || context.comparison.matrix.length;
  const descriptions = [
    ["核对对象、数值、方向、单位和题定精度。", "把最高价当作末日收盘。"],
    ["核对分组、排序、样本、固定效应和标准误。", "要求城市聚类却使用普通标准误。"],
    ["检查关键数据、公式和估计依据能否从原答复核。", "日期和价格缺少同一行的对应依据。"],
    ["检查机制、因果推理和结论边界。", "将价格变化不显著解释为消费数量不变。"],
    ["核对精度、统计口径和术语。", "混淆百分点与百分比。"]
  ];
  const rows = criteria.map((item, index) => {
    const ids = Object.keys(rules).filter(id => rules[id].criteria[item].trim())
      .sort((a,b) => Number(a.slice(1)) - Number(b.slice(1)));
    const [check, example] = descriptions[index];
    return `<details class="ability-card" name="ability">
      <summary data-dimension="${item}" aria-label="${item} · ${ids.length}/${total} 题 · 查看详情">
        <b>${item}</b>
        ${confirmed.length ? `<span class="ability-bar" aria-hidden="true"><span style="width:${100*ids.length/total}%"></span></span>
          <span class="ability-count">${ids.length}<small> / ${total} 题</small></span>` : ""}
        <span class="ability-action" aria-hidden="true"><i></i></span>
      </summary>
      <div class="ability-detail">
        <p>${check}</p><p><b>典型失分</b>　${example}</p>
        ${confirmed.length ? `<p><b>适用题目</b>　${ids.join("、") || "本批未考查"}</p>` : ""}
      </div>
    </details>`;
  });
  return `<section class="ability-guide">
    <h3>本批考查覆盖</h3>
    <p class="logic-intro">${confirmed.length ? `已确认 ${confirmed.length}/${total} 题 · ${counts.filter(n=>n>=2).length} 题至少两项 · ${counts.filter(n=>n>=3).length} 题至少三项` : "暂无已确认判据"}</p>
    <div class="ability-list">${rows.join("")}</div>
    ${context.comparison?.reveal && !context.anonymous ? `<h3>三方通过 / 适用</h3>
      ${table(["系统",...criteria], context.comparison.dimensions.map(row =>
        [esc(systemName[row.system]), ...criteria.map(k => {
          const {failed, applicable} = row.items[k];
          return applicable ? `${applicable-failed}/${applicable}` : "本批未考查";
        })]))}` : ""}
  </section>`;
}

function exampleHelp(context) {
  const comparison = context.comparison;
  if (!comparison?.reveal || context.anonymous) return `<h3>为什么算对仍可能失分？</h3>
    <p>示例题要求列出首日收盘价及对应日期。答卷只列出最低价和日期频次，缺少两者来自同一行的证据。若本题证据为必答项，即使价格正确，整题仍得 0 分。</p>
    <p>判据修订后，同题三份原答按新版复核。其余题目沿用各自已确认的标准。</p>`;
  const ids = ["Q2","Q15","Q46","Q58","Q75"].filter(id => comparison.answers[id]);
  return `<h3>已定稿判例 · ${esc(systemName.SELF)}</h3>
    ${ids.map(id => {
      const entry = comparison.answers[id].SELF;
      const rule = comparison.rules[id];
      return `<details ${id==="Q15" ? "open" : ""}><summary>${id} · ${esc(bank.find(t=>t.qid===id).skill)} · V${rule.version} · ${entry.score} 分</summary>
        ${criteria.map(k => `<div class="rule-row"><b>${k}</b>${tag(entry.detail.checks[k])}<span>${esc(rule.criteria[k] || "不适用")}</span></div>`).join("")}
        <p>本卷引用证据　${esc(entry.detail.evidence)}</p><p>判分理由　${esc(entry.detail.reason || "暂无")}</p></details>`;
    }).join("") || "本批暂无所选判例"}`;
}
