const state = {
  projects: [],
  sessions: [],
  status: null,
  results: [],
  selected: new Map(),
  project: "",
  session: "",
  sources: new Set(["qoder", "document", "codex"]),
  query: "",
  limit: 100,
  budget: 20000,
  mode: "verbatim",
  maxItemTokens: 3000,
  includeHidden: false,
  detail: null,
  repairStatus: null,
  repair: {
    items: [],
    selected: new Set(),
    result: null,
  },
};

const elements = {
  workspace: document.querySelector("#workspace"),
  indexStatus: document.querySelector("#index-status"),
  refreshIndex: document.querySelector("#refresh-index"),
  projectCount: document.querySelector("#project-count"),
  projectList: document.querySelector("#project-list"),
  sessionCount: document.querySelector("#session-count"),
  sessionList: document.querySelector("#session-list"),
  qoderCount: document.querySelector("#qoder-count"),
  documentCount: document.querySelector("#document-count"),
  codexCount: document.querySelector("#codex-count"),
  hiddenCount: document.querySelector("#hidden-count"),
  includeHidden: document.querySelector("#include-hidden"),
  searchInput: document.querySelector("#search-input"),
  resultLimit: document.querySelector("#result-limit"),
  resultHeading: document.querySelector("#result-heading"),
  activeProjectLabel: document.querySelector("#active-project-label"),
  activeSessionLabel: document.querySelector("#active-session-label"),
  selectVisible: document.querySelector("#select-visible"),
  openRepair: document.querySelector("#open-repair"),
  resultList: document.querySelector("#result-list"),
  selectedCount: document.querySelector("#selected-count"),
  selectedTokens: document.querySelector("#selected-tokens"),
  selectedProjects: document.querySelector("#selected-projects"),
  selectedList: document.querySelector("#selected-list"),
  maxItemTokens: document.querySelector("#max-item-tokens"),
  hideSelected: document.querySelector("#hide-selected"),
  budgetFill: document.querySelector("#budget-fill"),
  budgetLabel: document.querySelector("#budget-label"),
  exportBundle: document.querySelector("#export-bundle"),
  exportResult: document.querySelector("#export-result"),
  detailDialog: document.querySelector("#detail-dialog"),
  detailSource: document.querySelector("#detail-source"),
  detailTitle: document.querySelector("#detail-title"),
  detailMeta: document.querySelector("#detail-meta"),
  detailBody: document.querySelector("#detail-body"),
  detailSelect: document.querySelector("#detail-select"),
  detailHide: document.querySelector("#detail-hide"),
  closeDetail: document.querySelector("#close-detail"),
  repairDialog: document.querySelector("#repair-dialog"),
  closeRepair: document.querySelector("#close-repair"),
  repairSessionLabel: document.querySelector("#repair-session-label"),
  repairStepSelect: document.querySelector("#repair-step-select"),
  repairStepConfirm: document.querySelector("#repair-step-confirm"),
  repairStepComplete: document.querySelector("#repair-step-complete"),
  repairKeptCount: document.querySelector("#repair-kept-count"),
  repairRemovedCount: document.querySelector("#repair-removed-count"),
  repairTurnList: document.querySelector("#repair-turn-list"),
  repairKeepAll: document.querySelector("#repair-keep-all"),
  repairKeepRecent: document.querySelector("#repair-keep-recent"),
  repairNext: document.querySelector("#repair-next"),
  repairBack: document.querySelector("#repair-back"),
  repairTitle: document.querySelector("#repair-title"),
  repairConfirmKept: document.querySelector("#repair-confirm-kept"),
  repairSubmit: document.querySelector("#repair-submit"),
  repairError: document.querySelector("#repair-error"),
  repairResultSummary: document.querySelector("#repair-result-summary"),
  repairResumeCommand: document.querySelector("#repair-resume-command"),
  copyResumeCommand: document.querySelector("#copy-resume-command"),
  repairRefreshWarning: document.querySelector("#repair-refresh-warning"),
  repairCloseComplete: document.querySelector("#repair-close-complete"),
  repairViewNew: document.querySelector("#repair-view-new"),
};

const sourceNames = { qoder: "Qoder", document: "文档", codex: "Codex", hidden: "已删除" };
const numberFormatter = new Intl.NumberFormat("zh-CN");
let searchTimer = 0;

function formatNumber(value) {
  return numberFormatter.format(value || 0);
}

function formatBudget(value) {
  return value >= 1000 ? `${Math.round(value / 1000)}K` : formatNumber(value);
}

function effectiveTokenEstimate(item) {
  const tokens = Number(item.token_estimate || 0);
  if (state.mode !== "compact") return tokens;
  return Math.min(tokens, state.maxItemTokens);
}

function formatDate(value) {
  if (!value) return "未知时间";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString("zh-CN");
}

function shortSessionId(value) {
  const text = String(value || "");
  return text.length > 12 ? `${text.slice(0, 8)}...` : text;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function stripMarks(value) {
  return String(value || "").replaceAll("<mark>", "").replaceAll("</mark>", "");
}

function safeSnippet(value) {
  const escaped = escapeHtml(stripMarks(value));
  const terms = state.query.trim().split(/\s+/).filter(Boolean).slice(0, 12);
  return terms.reduce((html, term) => {
    const escapedTerm = escapeHtml(term).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return html.replace(new RegExp(`(${escapedTerm})`, "gi"), "<mark>$1</mark>");
  }, escaped);
}

function renderProjects() {
  elements.projectCount.textContent = formatNumber(state.projects.length);
  const allCount = state.status?.item_count || 0;
  const rows = [
    `<button class="project-row ${state.project ? "" : "is-active"}" data-project="" type="button">
      <span><strong>全部项目</strong><small>跨来源索引</small></span><output>${formatNumber(allCount)}</output>
    </button>`,
  ];
  state.projects.forEach((project) => {
    rows.push(
      `<button class="project-row ${state.project === project.key ? "is-active" : ""}" data-project="${escapeHtml(project.key)}" type="button">
        <span><strong>${escapeHtml(project.name)}</strong><small>${escapeHtml(project.root || project.key)}</small></span>
        <output>${formatNumber(project.item_count)}</output>
      </button>`,
    );
  });
  elements.projectList.innerHTML = rows.join("");
  elements.projectList.querySelectorAll(".project-row").forEach((button) => {
    button.addEventListener("click", async () => {
      state.project = button.dataset.project;
      state.session = "";
      renderProjects();
      await loadSessions();
      await search();
      const mobileLayout = window.matchMedia("(max-width: 840px)").matches;
      if (!mobileLayout || !state.project) switchMobilePane("results");
      else elements.sessionList.scrollIntoView({ block: "nearest" });
    });
  });
  const active = state.projects.find((project) => project.key === state.project);
  elements.activeProjectLabel.textContent = active?.name || "全部项目";
}

function renderSessions() {
  elements.sessionCount.textContent = formatNumber(state.sessions.length);
  if (!state.project) {
    elements.sessionList.innerHTML = '<div class="session-placeholder">选择项目后查看会话</div>';
    elements.activeSessionLabel.hidden = true;
    elements.activeSessionLabel.textContent = "";
    updateRepairButton();
    return;
  }
  const rows = [
    `<button class="session-row ${state.session ? "" : "is-active"}" data-session="" type="button">
      <span><strong>全部上下文</strong><small>会话、记忆与项目文档</small></span>
    </button>`,
  ];
  state.sessions.forEach((session) => {
    const hidden = session.hidden_count ? ` · 已删除 ${formatNumber(session.hidden_count)}` : "";
    const scope = session.scope === "archived" ? " · 已归档" : "";
    rows.push(
      `<button class="session-row ${state.session === session.id ? "is-active" : ""}" data-session="${escapeHtml(session.id)}" type="button" title="${escapeHtml(session.id)}">
        <span><strong>${escapeHtml(session.title)}</strong><small>${escapeHtml(shortSessionId(session.id))} · ${formatNumber(session.turn_count)} 轮${hidden}${scope}</small></span>
        <time>${formatDate(session.updated_at)}</time>
      </button>`,
    );
  });
  elements.sessionList.innerHTML = rows.join("");
  elements.sessionList.querySelectorAll(".session-row").forEach((button) => {
    button.addEventListener("click", () => {
      state.session = button.dataset.session;
      if (state.session) {
        state.sources.add("codex");
        document.querySelector('.source-filter input[value="codex"]').checked = true;
      }
      renderSessions();
      search();
      switchMobilePane("results");
    });
  });
  const active = state.sessions.find((session) => session.id === state.session);
  elements.activeSessionLabel.hidden = !active;
  elements.activeSessionLabel.textContent = active ? `会话：${active.title}` : "";
  updateRepairButton();
}

function activeSession() {
  return state.sessions.find((session) => session.id === state.session) || null;
}

function updateRepairButton() {
  const session = activeSession();
  const available = Boolean(state.repairStatus?.available);
  const active = session && session.scope !== "archived";
  elements.openRepair.disabled = !(available && active);
  if (!available) elements.openRepair.title = state.repairStatus?.message || "Codex 任务修复不可用";
  else if (!session) elements.openRepair.title = "选择一个活动 Codex 会话后清理重建";
  else if (!active) elements.openRepair.title = "已归档任务不能再次清理重建";
  else elements.openRepair.title = "选择保留的轮次，创建清理后的新任务";
}

function renderSourceCounts() {
  elements.qoderCount.value = formatNumber(state.status?.sources?.qoder || 0);
  elements.documentCount.value = formatNumber(state.status?.sources?.document || 0);
  elements.codexCount.value = formatNumber(state.status?.sources?.codex || 0);
  elements.hiddenCount.value = formatNumber(state.status?.hidden_count || 0);
}

function renderResults() {
  elements.resultHeading.textContent = state.query ? `“${state.query}”` : "最近上下文";
  if (!state.results.length) {
    elements.resultList.innerHTML = '<div class="empty-results"><strong>没有匹配的上下文</strong></div>';
    elements.selectVisible.checked = false;
    elements.selectVisible.indeterminate = false;
    return;
  }
  elements.resultList.innerHTML = state.results.map((item) => {
    const selected = state.selected.has(item.id);
    const hidden = Boolean(item.hidden);
    const action = hidden ? "restore" : "hide";
    const actionLabel = hidden ? "恢复此条上下文" : "隐藏此条上下文";
    const sessionId = item.metadata?.session_id;
    const turnIndex = item.metadata?.turn_index;
    const sessionLabel = sessionId ? `<span class="session-ref" title="${escapeHtml(sessionId)}">${escapeHtml(shortSessionId(sessionId))}${turnIndex ? ` · 第 ${formatNumber(turnIndex)} 轮` : ""}</span>` : "";
    return `<article class="result-row ${selected ? "is-selected" : ""} ${hidden ? "is-hidden" : ""}" data-id="${item.id}">
      <label class="result-check" title="选择此条上下文">
        <input type="checkbox" ${selected ? "checked" : ""} ${hidden ? "disabled" : ""} aria-label="选择 ${escapeHtml(item.title)}">
      </label>
      <button class="result-open" type="button">
        <span class="result-topline">
          <span class="source-label is-${item.source_type}">${sourceNames[item.source_type]}</span>
          ${hidden ? '<span class="source-label is-hidden">已删除</span>' : ""}
          <span>${escapeHtml(item.project_name)}</span>
          ${sessionLabel}
          <time>${formatDate(item.updated_at)}</time>
        </span>
        <strong>${escapeHtml(item.title)}</strong>
        <span class="result-snippet">${safeSnippet(item.snippet)}</span>
        <span class="result-foot"><code>${escapeHtml(item.source_ref)}</code><span>${formatNumber(item.token_estimate)} tokens</span></span>
      </button>
      <button class="row-command" data-action="${action}" type="button" title="${actionLabel}" aria-label="${actionLabel}">${hidden ? "↺" : "−"}</button>
    </article>`;
  }).join("");
  elements.resultList.querySelectorAll(".result-row").forEach((row) => {
    const item = state.results.find((candidate) => candidate.id === row.dataset.id);
    row.querySelector("input").addEventListener("change", (event) => toggleSelected(item, event.target.checked));
    row.querySelector(".result-open").addEventListener("click", () => openDetail(item.id));
    row.querySelector(".row-command").addEventListener("click", async () => {
      try {
        if (item.hidden) await restoreItems([item.id]);
        else await hideItems([item.id]);
      } catch (error) {
        elements.resultList.innerHTML = `<div class="empty-results"><strong>${escapeHtml(error.message)}</strong></div>`;
      }
    });
  });
  const selectable = state.results.filter((item) => !item.hidden);
  const visibleSelected = selectable.filter((item) => state.selected.has(item.id)).length;
  elements.selectVisible.checked = selectable.length > 0 && visibleSelected === selectable.length;
  elements.selectVisible.indeterminate = visibleSelected > 0 && visibleSelected < selectable.length;
  elements.selectVisible.disabled = selectable.length === 0;
}

function toggleSelected(item, selected) {
  if (item.hidden) selected = false;
  if (selected) state.selected.set(item.id, item);
  else state.selected.delete(item.id);
  persistSelection();
  renderResults();
  renderSelection();
  updateDetailAction();
}

function renderSelection() {
  const selected = [...state.selected.values()];
  const tokens = selected.reduce((total, item) => total + effectiveTokenEstimate(item), 0);
  const projects = new Set(selected.map((item) => item.project_key));
  elements.selectedCount.textContent = formatNumber(selected.length);
  elements.selectedTokens.textContent = formatNumber(tokens);
  elements.selectedProjects.textContent = formatNumber(projects.size);
  elements.exportBundle.disabled = selected.length === 0;
  elements.hideSelected.disabled = selected.length === 0;
  const ratio = Math.min(1, tokens / state.budget);
  elements.budgetFill.style.width = `${ratio * 100}%`;
  elements.budgetFill.classList.toggle("is-over", tokens > state.budget);
  elements.budgetLabel.textContent = `${formatNumber(tokens)} / ${formatBudget(state.budget)}`;

  if (!selected.length) {
    elements.selectedList.innerHTML = '<div class="empty-selection">尚未选择上下文</div>';
    return;
  }
  elements.selectedList.innerHTML = selected.map((item) => `
    <div class="selected-row" data-id="${item.id}">
      <span class="source-dot is-${item.source_type}"></span>
      <span><strong>${escapeHtml(item.title)}</strong><small>${formatNumber(effectiveTokenEstimate(item))} tokens</small></span>
      <button type="button" title="移除" aria-label="移除 ${escapeHtml(item.title)}">×</button>
    </div>
  `).join("");
  elements.selectedList.querySelectorAll(".selected-row").forEach((row) => {
    row.querySelector("button").addEventListener("click", () => {
      state.selected.delete(row.dataset.id);
      persistSelection();
      renderResults();
      renderSelection();
      updateDetailAction();
    });
  });
}

async function search() {
  if (!state.sources.size) {
    state.results = [];
    renderResults();
    return;
  }
  elements.resultList.innerHTML = '<div class="loading-row">正在搜索本地索引</div>';
  const params = new URLSearchParams({
    q: state.query,
    project: state.project,
    source: [...state.sources].join(","),
    limit: String(state.limit),
    include_hidden: state.includeHidden ? "1" : "",
    session: state.session,
  });
  try {
    const response = await fetch(`/api/search?${params}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "搜索失败");
    state.results = payload.results;
    renderResults();
  } catch (error) {
    elements.resultList.innerHTML = `<div class="empty-results"><strong>${escapeHtml(error.message)}</strong></div>`;
  }
}

async function openDetail(itemId) {
  elements.detailTitle.textContent = "正在读取";
  elements.detailBody.textContent = "";
  elements.detailDialog.showModal();
  try {
    const response = await fetch(`/api/items/${encodeURIComponent(itemId)}`);
    const item = await response.json();
    if (!response.ok) throw new Error(item.error || "详情读取失败");
    state.detail = item;
    elements.detailSource.className = `source-label is-${item.source_type}`;
    elements.detailSource.textContent = sourceNames[item.source_type];
    elements.detailTitle.textContent = item.title;
    elements.detailMeta.innerHTML = `
      <span>${escapeHtml(item.project_name)}</span>
      <span>${formatDate(item.updated_at)}</span>
      ${item.metadata?.session_id ? `<span>会话 ${escapeHtml(shortSessionId(item.metadata.session_id))} · 第 ${formatNumber(item.metadata.turn_index)} 轮</span>` : ""}
      <code>${escapeHtml(item.source_ref)}</code>
      <span>${formatNumber(item.token_estimate)} tokens</span>
      ${item.hidden ? '<span class="source-label is-hidden">已删除</span>' : ""}`;
    elements.detailBody.textContent = item.body;
    updateDetailAction();
  } catch (error) {
    elements.detailTitle.textContent = "读取失败";
    elements.detailBody.textContent = error.message;
  }
}

function updateDetailAction() {
  if (!state.detail) return;
  const selected = state.selected.has(state.detail.id);
  elements.detailSelect.textContent = selected ? "从上下文包移除" : "加入上下文包";
  elements.detailSelect.classList.toggle("is-secondary", selected);
  elements.detailSelect.disabled = Boolean(state.detail.hidden);
  elements.detailHide.textContent = state.detail.hidden ? "恢复此条" : "隐藏此条";
}

async function hideItems(ids) {
  if (!ids.length) return;
  await changeItemVisibility("/api/items/hide", ids);
  ids.forEach((id) => state.selected.delete(id));
  if (state.detail && ids.includes(state.detail.id)) state.detail.hidden = true;
  persistSelection();
  await loadCatalog();
  await search();
  renderSelection();
  updateDetailAction();
}

async function restoreItems(ids) {
  if (!ids.length) return;
  await changeItemVisibility("/api/items/restore", ids);
  if (state.detail && ids.includes(state.detail.id)) state.detail.hidden = false;
  await loadCatalog();
  await search();
  renderSelection();
  updateDetailAction();
}

async function changeItemVisibility(path, ids) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "上下文状态更新失败");
  return payload;
}

async function exportBundle() {
  elements.exportBundle.disabled = true;
  elements.exportBundle.querySelector("span").textContent = "正在生成";
  elements.exportResult.hidden = true;
  const selected = [...state.selected.values()];
  const projectNames = [...new Set(selected.map((item) => item.project_name))];
  try {
    const response = await fetch("/api/bundles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ids: selected.map((item) => item.id),
        token_budget: state.budget,
        project_name: projectNames.length === 1 ? projectNames[0] : "Mixed projects",
        mode: state.mode,
        max_item_tokens: state.maxItemTokens,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "导出失败");
    elements.exportResult.className = "export-result";
    const modeLabel = result.mode === "compact" ? "精简" : "完整";
    elements.exportResult.innerHTML = `<strong>已生成 ${formatNumber(result.included_count)} 条${modeLabel}上下文</strong><code>${escapeHtml(result.bundle)}</code>`;
    elements.exportResult.hidden = false;
  } catch (error) {
    elements.exportResult.className = "export-result is-error";
    elements.exportResult.textContent = error.message;
    elements.exportResult.hidden = false;
  } finally {
    elements.exportBundle.querySelector("span").textContent = "生成上下文包";
    renderSelection();
  }
}

async function refreshIndex() {
  elements.refreshIndex.disabled = true;
  elements.refreshIndex.classList.add("is-spinning");
  elements.indexStatus.textContent = "正在刷新本地索引";
  try {
    const response = await fetch("/api/index", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "索引刷新失败");
    await loadCatalog();
    await restoreSelection();
    await search();
  } catch (error) {
    elements.indexStatus.textContent = error.message;
  } finally {
    elements.refreshIndex.disabled = false;
    elements.refreshIndex.classList.remove("is-spinning");
  }
}

function persistSelection() {
  localStorage.setItem("context-hub-selection", JSON.stringify([...state.selected.keys()]));
}

async function restoreSelection() {
  let ids = [];
  try {
    ids = JSON.parse(localStorage.getItem("context-hub-selection") || "[]");
  } catch {
    ids = [];
  }
  state.selected.clear();
  await Promise.all(ids.slice(0, 500).map(async (id) => {
    try {
      const response = await fetch(`/api/items/${encodeURIComponent(id)}`);
      if (response.ok) {
        const item = await response.json();
        if (!item.hidden) state.selected.set(id, item);
      }
    } catch {
      return;
    }
  }));
  persistSelection();
  renderSelection();
}

async function loadCatalog() {
  const [statusResponse, projectsResponse, repairResponse] = await Promise.all([
    fetch("/api/status"),
    fetch("/api/projects"),
    fetch("/api/repair/status"),
  ]);
  if (!statusResponse.ok || !projectsResponse.ok || !repairResponse.ok) throw new Error("索引目录读取失败");
  state.status = await statusResponse.json();
  state.projects = (await projectsResponse.json()).projects;
  state.repairStatus = await repairResponse.json();
  const hidden = state.status.hidden_count ? ` · 已删除 ${formatNumber(state.status.hidden_count)}` : "";
  elements.indexStatus.textContent = `${formatNumber(state.status.item_count)} 条上下文 · ${formatNumber(state.status.project_count)} 个项目 · ${formatNumber(state.status.session_count)} 个会话${hidden}`;
  renderProjects();
  renderSourceCounts();
  await loadSessions();
}

function showRepairStep(step) {
  elements.repairStepSelect.hidden = step !== 1;
  elements.repairStepConfirm.hidden = step !== 2;
  elements.repairStepComplete.hidden = step !== 3;
  document.querySelectorAll("[data-step-indicator]").forEach((indicator) => {
    const value = Number(indicator.dataset.stepIndicator);
    indicator.classList.toggle("is-active", value === step);
    indicator.classList.toggle("is-complete", value < step);
  });
}

async function openRepairDialog() {
  const session = activeSession();
  if (!session || session.scope === "archived" || !state.repairStatus?.available) return;
  state.repair.items = [];
  state.repair.selected = new Set();
  state.repair.result = null;
  elements.repairSessionLabel.textContent = `${session.title} · ${shortSessionId(session.id)}`;
  elements.repairTurnList.innerHTML = '<div class="loading-row">正在读取任务轮次</div>';
  elements.repairError.hidden = true;
  showRepairStep(1);
  elements.repairDialog.showModal();
  try {
    const params = new URLSearchParams({ project: state.project });
    const response = await fetch(`/api/sessions/${encodeURIComponent(session.id)}/items?${params}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "任务轮次读取失败");
    state.repair.items = payload.items;
    state.repair.selected = new Set(payload.items.filter((item) => !item.hidden).map((item) => item.id));
    elements.repairTitle.value = `清理后 · ${session.title}`.slice(0, 120);
    renderRepairTurns();
  } catch (error) {
    elements.repairTurnList.innerHTML = `<div class="empty-results"><strong>${escapeHtml(error.message)}</strong></div>`;
    elements.repairNext.disabled = true;
  }
}

function renderRepairTurns() {
  const selectable = state.repair.items.filter((item) => !item.hidden);
  elements.repairKeptCount.textContent = formatNumber(state.repair.selected.size);
  elements.repairRemovedCount.textContent = formatNumber(state.repair.items.length - state.repair.selected.size);
  elements.repairNext.disabled = state.repair.selected.size === 0;
  if (!state.repair.items.length) {
    elements.repairTurnList.innerHTML = '<div class="empty-results"><strong>该任务没有可重建的完整轮次</strong></div>';
    return;
  }
  elements.repairTurnList.innerHTML = state.repair.items.map((item) => {
    const selected = state.repair.selected.has(item.id);
    const turnIndex = item.metadata?.turn_index || "?";
    const preview = String(item.body || "").replace(/\*\*(User|Assistant)\*\*/g, "").trim().slice(0, 180);
    return `<label class="repair-turn ${selected ? "is-kept" : "is-removed"} ${item.hidden ? "is-hidden" : ""}">
      <input type="checkbox" data-repair-id="${escapeHtml(item.id)}" ${selected ? "checked" : ""} ${item.hidden ? "disabled" : ""}>
      <span><strong>第 ${formatNumber(turnIndex)} 轮 · ${escapeHtml(item.title)}</strong><small>${escapeHtml(preview)}</small></span>
      <em>${item.hidden ? "已隐藏" : selected ? "保留" : "移除"}</em>
    </label>`;
  }).join("");
  elements.repairTurnList.querySelectorAll("[data-repair-id]").forEach((input) => {
    input.addEventListener("change", () => {
      if (input.checked) state.repair.selected.add(input.dataset.repairId);
      else state.repair.selected.delete(input.dataset.repairId);
      renderRepairTurns();
    });
  });
  elements.repairKeepAll.disabled = selectable.length === 0 || state.repair.selected.size === selectable.length;
}

function prepareRepairConfirmation() {
  const kept = state.repair.selected.size;
  if (!kept) return;
  elements.repairConfirmKept.textContent = `写入 ${formatNumber(kept)} 轮可见上下文，移除 ${formatNumber(state.repair.items.length - kept)} 轮`;
  elements.repairError.hidden = true;
  showRepairStep(2);
  elements.repairTitle.focus();
  elements.repairTitle.select();
}

async function submitRepair() {
  const session = activeSession();
  if (!session || !state.repair.selected.size) return;
  const title = elements.repairTitle.value.trim();
  if (!title) {
    elements.repairError.textContent = "请输入新任务标题";
    elements.repairError.hidden = false;
    elements.repairTitle.focus();
    return;
  }
  elements.repairSubmit.disabled = true;
  elements.repairBack.disabled = true;
  elements.closeRepair.disabled = true;
  elements.repairSubmit.textContent = "正在创建并验证";
  elements.repairError.hidden = true;
  try {
    const response = await fetch("/api/sessions/rebuild", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: session.id,
        project: state.project,
        ids: [...state.repair.selected],
        title,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "任务修复失败");
    state.repair.result = result;
    elements.repairResultSummary.textContent = `保留 ${formatNumber(result.kept_turn_count)} 轮，移除 ${formatNumber(result.removed_turn_count)} 轮；旧任务已归档。`;
    elements.repairResumeCommand.textContent = result.resume_command;
    elements.repairRefreshWarning.textContent = result.refresh_error ? `索引刷新失败：${result.refresh_error}` : "";
    elements.repairRefreshWarning.hidden = !result.refresh_error;
    showRepairStep(3);
    await loadCatalog();
  } catch (error) {
    elements.repairError.textContent = error.message;
    elements.repairError.hidden = false;
  } finally {
    elements.repairSubmit.disabled = false;
    elements.repairBack.disabled = false;
    elements.closeRepair.disabled = false;
    elements.repairSubmit.textContent = "创建新任务并归档旧任务";
  }
}

async function viewNewSession() {
  const result = state.repair.result;
  if (!result) return;
  await loadSessions();
  state.session = result.new_session_id;
  renderSessions();
  await search();
  elements.repairDialog.close();
  switchMobilePane("results");
}

async function loadSessions() {
  if (!state.project) {
    state.sessions = [];
    state.session = "";
    renderSessions();
    return;
  }
  const params = new URLSearchParams({
    project: state.project,
    include_hidden: state.includeHidden ? "1" : "",
  });
  const response = await fetch(`/api/sessions?${params}`);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "会话目录读取失败");
  state.sessions = payload.sessions;
  if (state.session && !state.sessions.some((session) => session.id === state.session)) {
    state.session = "";
  }
  renderSessions();
}

function switchMobilePane(pane) {
  elements.workspace.dataset.mobilePane = pane;
  document.querySelectorAll(".mobile-tab").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.pane === pane);
  });
}

elements.searchInput.addEventListener("input", () => {
  state.query = elements.searchInput.value.trim();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(search, 180);
});

elements.resultLimit.addEventListener("change", () => {
  state.limit = Number(elements.resultLimit.value);
  search();
});

document.querySelectorAll('.source-filter input[type="checkbox"][value]').forEach((input) => {
  input.addEventListener("change", () => {
    if (input.checked) state.sources.add(input.value);
    else state.sources.delete(input.value);
    search();
  });
});

elements.includeHidden.addEventListener("change", async () => {
  state.includeHidden = elements.includeHidden.checked;
  await loadSessions();
  await search();
});

elements.selectVisible.addEventListener("change", () => {
  state.results.filter((item) => !item.hidden).forEach((item) => {
    if (elements.selectVisible.checked) state.selected.set(item.id, item);
    else state.selected.delete(item.id);
  });
  persistSelection();
  renderResults();
  renderSelection();
});

document.querySelectorAll('input[name="budget"]').forEach((input) => {
  input.addEventListener("change", () => {
    state.budget = Number(input.value);
    renderSelection();
  });
});

document.querySelectorAll('input[name="mode"]').forEach((input) => {
  input.addEventListener("change", () => {
    state.mode = input.value;
    elements.maxItemTokens.disabled = state.mode !== "compact";
    renderSelection();
  });
});

elements.maxItemTokens.addEventListener("change", () => {
  state.maxItemTokens = Number(elements.maxItemTokens.value);
  renderSelection();
});

elements.hideSelected.addEventListener("click", async () => {
  try {
    await hideItems([...state.selected.keys()]);
  } catch (error) {
    elements.exportResult.className = "export-result is-error";
    elements.exportResult.textContent = error.message;
    elements.exportResult.hidden = false;
  }
});

elements.detailSelect.addEventListener("click", () => {
  if (!state.detail) return;
  toggleSelected(state.detail, !state.selected.has(state.detail.id));
});
elements.detailHide.addEventListener("click", async () => {
  if (!state.detail) return;
  try {
    if (state.detail.hidden) await restoreItems([state.detail.id]);
    else await hideItems([state.detail.id]);
  } catch (error) {
    elements.detailBody.textContent = error.message;
  }
});
elements.closeDetail.addEventListener("click", () => elements.detailDialog.close());
elements.detailDialog.addEventListener("click", (event) => {
  if (event.target === elements.detailDialog) elements.detailDialog.close();
});
elements.exportBundle.addEventListener("click", exportBundle);
elements.refreshIndex.addEventListener("click", refreshIndex);
elements.openRepair.addEventListener("click", openRepairDialog);
elements.closeRepair.addEventListener("click", () => elements.repairDialog.close());
document.querySelectorAll("[data-repair-cancel]").forEach((button) => {
  button.addEventListener("click", () => elements.repairDialog.close());
});
elements.repairKeepAll.addEventListener("click", () => {
  state.repair.selected = new Set(state.repair.items.filter((item) => !item.hidden).map((item) => item.id));
  renderRepairTurns();
});
elements.repairKeepRecent.addEventListener("click", () => {
  const ids = state.repair.items.filter((item) => !item.hidden).slice(-10).map((item) => item.id);
  state.repair.selected = new Set(ids);
  renderRepairTurns();
});
elements.repairNext.addEventListener("click", prepareRepairConfirmation);
elements.repairBack.addEventListener("click", () => showRepairStep(1));
elements.repairSubmit.addEventListener("click", submitRepair);
elements.copyResumeCommand.addEventListener("click", async () => {
  await navigator.clipboard.writeText(elements.repairResumeCommand.textContent);
  elements.copyResumeCommand.textContent = "已复制";
  setTimeout(() => { elements.copyResumeCommand.textContent = "复制"; }, 1400);
});
elements.repairCloseComplete.addEventListener("click", () => elements.repairDialog.close());
elements.repairViewNew.addEventListener("click", viewNewSession);
elements.repairDialog.addEventListener("cancel", (event) => {
  if (elements.repairSubmit.disabled) event.preventDefault();
});
document.querySelectorAll(".mobile-tab").forEach((button) => {
  button.addEventListener("click", () => switchMobilePane(button.dataset.pane));
});

async function initialize() {
  try {
    await loadCatalog();
    await restoreSelection();
    await search();
  } catch (error) {
    elements.indexStatus.textContent = "索引读取失败";
    elements.resultList.innerHTML = `<div class="empty-results"><strong>${escapeHtml(error.message)}</strong></div>`;
  }
}

initialize();
