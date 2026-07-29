"use strict";

const state = {
  sessions: [],
  details: new Map(),
  selected: new Map(),
  activeSessionId: null,
  query: "",
  scope: "all",
  mode: "verbatim",
  maxAssistantChars: 8000,
};

const elements = {
  workspace: document.querySelector(".workspace"),
  catalogStatus: document.querySelector("#catalog-status"),
  headerMeta: document.querySelector("#header-meta"),
  sessionCount: document.querySelector("#session-count"),
  search: document.querySelector("#session-search"),
  scope: document.querySelector("#scope-filter"),
  selectVisible: document.querySelector("#select-visible"),
  sessionList: document.querySelector("#session-list"),
  sessionTemplate: document.querySelector("#session-row-template"),
  activeSessionMeta: document.querySelector("#active-session-meta"),
  turnsHeading: document.querySelector("#turns-heading"),
  turnList: document.querySelector("#turn-list"),
  selectAllTurns: document.querySelector("#select-all-turns"),
  invertTurns: document.querySelector("#invert-turns"),
  selectedSessions: document.querySelector("#selected-sessions"),
  selectedTurns: document.querySelector("#selected-turns"),
  selectedChars: document.querySelector("#selected-chars"),
  selectedTokens: document.querySelector("#selected-tokens"),
  compactSettings: document.querySelector("#compact-settings"),
  assistantLimit: document.querySelector("#assistant-limit"),
  assistantLimitOutput: document.querySelector("#assistant-limit-output"),
  outputRoot: document.querySelector("#output-root"),
  exportButton: document.querySelector("#export-button"),
  exportResult: document.querySelector("#export-result"),
};

const numberFormat = new Intl.NumberFormat("zh-CN");
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

function formatNumber(value) {
  return numberFormat.format(value || 0);
}

function formatDate(value) {
  if (!value) return "日期未知";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value.slice(0, 10) : dateFormat.format(parsed);
}

function formatPath(value) {
  return value || "未记录项目路径";
}

function estimateTokens(chars) {
  return Math.ceil(Math.max(chars, 0) / 4);
}

function filteredSessions() {
  const query = state.query.trim().toLocaleLowerCase();
  return state.sessions.filter((session) => {
    if (state.scope !== "all" && session.source_kind !== state.scope) return false;
    if (!query) return true;
    return [session.title, session.cwd, session.id]
      .filter(Boolean)
      .some((value) => value.toLocaleLowerCase().includes(query));
  });
}

function selectedTurnIds(sessionId) {
  if (!state.selected.has(sessionId)) state.selected.set(sessionId, new Set());
  return state.selected.get(sessionId);
}

function setSessionSelection(session, checked) {
  const selected = selectedTurnIds(session.id);
  selected.clear();
  if (checked) session.turn_ids.forEach((turnId) => selected.add(turnId));
  if (selected.size === 0) state.selected.delete(session.id);
}

function renderSessions() {
  const sessions = filteredSessions();
  elements.sessionCount.textContent = formatNumber(sessions.length);
  elements.sessionList.replaceChildren();
  if (sessions.length === 0) {
    const empty = document.createElement("div");
    empty.className = "no-results";
    empty.textContent = "没有匹配的会话";
    elements.sessionList.append(empty);
  }

  sessions.forEach((session) => {
    const row = elements.sessionTemplate.content.firstElementChild.cloneNode(true);
    const selected = state.selected.get(session.id);
    const checkbox = row.querySelector("input");
    const allSelected = selected?.size === session.turn_ids.length && session.turn_ids.length > 0;
    checkbox.checked = allSelected;
    checkbox.indeterminate = Boolean(selected?.size) && !allSelected;
    checkbox.disabled = session.turn_ids.length === 0;
    row.classList.toggle("is-selected", Boolean(selected?.size));
    row.classList.toggle("is-active", state.activeSessionId === session.id);
    row.querySelector(".session-title").textContent = session.title || session.id;
    row.querySelector(".session-path").textContent = formatPath(session.cwd);
    row.querySelector(".session-date").textContent = formatDate(session.updated_at || session.created_at);
    row.querySelector(".session-size").textContent = `${session.turn_count} 轮 · ${formatNumber(session.char_count)} 字`;

    checkbox.addEventListener("change", () => {
      setSessionSelection(session, checkbox.checked);
      renderSessions();
      if (state.activeSessionId === session.id) renderTurns();
      renderStats();
    });
    row.querySelector(".session-open").addEventListener("click", () => openSession(session.id));
    elements.sessionList.append(row);
  });

  const selectable = sessions.filter((session) => session.turn_ids.length > 0);
  const fullySelected = selectable.length > 0 && selectable.every((session) => state.selected.get(session.id)?.size === session.turn_ids.length);
  const partlySelected = selectable.some((session) => state.selected.get(session.id)?.size);
  elements.selectVisible.checked = fullySelected;
  elements.selectVisible.indeterminate = partlySelected && !fullySelected;
  elements.selectVisible.disabled = selectable.length === 0;
}

async function openSession(sessionId, switchPane = true) {
  state.activeSessionId = sessionId;
  renderSessions();
  if (switchPane) switchMobilePane("turns");
  if (!state.details.has(sessionId)) {
    elements.turnList.className = "turn-list empty-state";
    elements.turnList.innerHTML = '<p>正在读取对话</p>';
    try {
      const response = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}`);
      if (!response.ok) throw new Error("会话读取失败");
      state.details.set(sessionId, await response.json());
    } catch (error) {
      elements.turnList.innerHTML = `<p>${escapeHtml(error.message)}</p>`;
      return;
    }
  }
  renderTurns();
}

function renderTurns() {
  const detail = state.details.get(state.activeSessionId);
  const session = state.sessions.find((item) => item.id === state.activeSessionId);
  if (!detail || !session) return;
  elements.turnsHeading.textContent = detail.title || detail.id;
  elements.activeSessionMeta.textContent = `${detail.source_kind === "archived" ? "归档" : "活动"} · ${formatPath(detail.cwd)}`;
  elements.turnList.className = "turn-list";
  elements.turnList.replaceChildren();
  const selected = selectedTurnIds(detail.id);

  if (detail.turns.length === 0) {
    elements.turnList.className = "turn-list empty-state";
    elements.turnList.innerHTML = '<p>没有可见的用户或助手消息</p>';
  }

  detail.turns.forEach((turn, index) => {
    const row = document.createElement("article");
    row.className = "turn-row";
    row.classList.toggle("is-selected", selected.has(turn.id));

    const summary = document.createElement("div");
    summary.className = "turn-summary";
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = selected.has(turn.id);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) selected.add(turn.id);
      else selected.delete(turn.id);
      if (selected.size === 0) state.selected.delete(detail.id);
      renderTurns();
      renderSessions();
      renderStats();
    });
    const turnNumber = document.createElement("span");
    turnNumber.className = "turn-number";
    turnNumber.textContent = `轮次 ${index + 1}`;
    label.append(checkbox, turnNumber);
    const size = document.createElement("span");
    size.className = "turn-size";
    size.textContent = `${formatNumber(turn.char_count)} 字 · ${formatNumber(turn.estimated_tokens)} tokens`;
    summary.append(label, size);
    row.append(summary);

    turn.messages.forEach((message) => row.append(renderMessage(message)));
    elements.turnList.append(row);
  });

  const allSelected = detail.turns.length > 0 && selected.size === detail.turns.length;
  elements.selectAllTurns.disabled = detail.turns.length === 0;
  elements.selectAllTurns.checked = allSelected;
  elements.selectAllTurns.indeterminate = selected.size > 0 && !allSelected;
  elements.invertTurns.disabled = detail.turns.length === 0;
}

function renderMessage(message) {
  const block = document.createElement("div");
  block.className = "message-block";
  const role = document.createElement("div");
  role.className = "message-role";
  role.innerHTML = `<span class="role-label">${message.role === "user" ? "用户" : "助手"}</span><span class="message-size">${formatNumber(message.char_count)} 字</span>`;
  block.append(role);

  const previewLength = 900;
  const preview = document.createElement("pre");
  preview.className = "message-text message-preview";
  const truncated = message.text.length > previewLength;
  preview.classList.toggle("is-truncated", truncated);
  preview.textContent = truncated ? `${message.text.slice(0, previewLength).trimEnd()}…` : message.text;
  block.append(preview);

  if (truncated) {
    const details = document.createElement("details");
    details.className = "message-details";
    const summary = document.createElement("summary");
    summary.textContent = "展开全文";
    const full = document.createElement("pre");
    full.className = "message-text";
    full.textContent = message.text;
    details.append(summary, full);
    block.append(details);
  }
  return block;
}

function renderStats() {
  let sessions = 0;
  let turns = 0;
  let chars = 0;
  state.sessions.forEach((session) => {
    const selected = state.selected.get(session.id);
    if (!selected?.size) return;
    sessions += 1;
    turns += selected.size;
    const detail = state.details.get(session.id);
    if (detail) {
      chars += detail.turns.filter((turn) => selected.has(turn.id)).reduce((sum, turn) => sum + turn.char_count, 0);
    } else if (selected.size === session.turn_ids.length) {
      chars += session.char_count;
    } else {
      chars += Math.round(session.char_count * selected.size / Math.max(session.turn_ids.length, 1));
    }
  });
  elements.selectedSessions.textContent = formatNumber(sessions);
  elements.selectedTurns.textContent = formatNumber(turns);
  elements.selectedChars.textContent = formatNumber(chars);
  elements.selectedTokens.textContent = formatNumber(estimateTokens(chars));
  elements.exportButton.disabled = turns === 0;
  elements.headerMeta.textContent = turns ? `已选 ${turns} 个轮次` : "尚未选择";
}

function switchMobilePane(pane) {
  elements.workspace.dataset.mobilePane = pane;
  document.querySelectorAll(".mobile-tab").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.pane === pane);
  });
}

async function exportSelection() {
  const sessions = [];
  state.selected.forEach((turnIds, id) => {
    if (turnIds.size) sessions.push({ id, turn_ids: [...turnIds] });
  });
  elements.exportButton.disabled = true;
  elements.exportButton.querySelector("span").textContent = "正在导出";
  elements.exportResult.hidden = true;
  try {
    const response = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sessions,
        mode: state.mode,
        max_assistant_chars: state.maxAssistantChars,
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "导出失败");
    elements.exportResult.className = "export-result";
    elements.exportResult.innerHTML = `<strong>已导出 ${formatNumber(result.turn_count)} 个轮次</strong><code>${escapeHtml(result.bundle)}</code>`;
    elements.exportResult.hidden = false;
  } catch (error) {
    elements.exportResult.className = "export-result is-error";
    elements.exportResult.textContent = error.message;
    elements.exportResult.hidden = false;
  } finally {
    elements.exportButton.querySelector("span").textContent = "导出上下文包";
    renderStats();
  }
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

elements.search.addEventListener("input", () => {
  state.query = elements.search.value;
  renderSessions();
});

elements.scope.addEventListener("change", () => {
  state.scope = elements.scope.value;
  renderSessions();
});

elements.selectVisible.addEventListener("change", () => {
  filteredSessions().forEach((session) => setSessionSelection(session, elements.selectVisible.checked));
  renderSessions();
  if (state.activeSessionId) renderTurns();
  renderStats();
});

elements.selectAllTurns.addEventListener("change", () => {
  const detail = state.details.get(state.activeSessionId);
  if (!detail) return;
  const selected = selectedTurnIds(detail.id);
  selected.clear();
  if (elements.selectAllTurns.checked) detail.turns.forEach((turn) => selected.add(turn.id));
  if (selected.size === 0) state.selected.delete(detail.id);
  renderTurns();
  renderSessions();
  renderStats();
});

elements.invertTurns.addEventListener("click", () => {
  const detail = state.details.get(state.activeSessionId);
  if (!detail) return;
  const selected = selectedTurnIds(detail.id);
  detail.turns.forEach((turn) => {
    if (selected.has(turn.id)) selected.delete(turn.id);
    else selected.add(turn.id);
  });
  if (selected.size === 0) state.selected.delete(detail.id);
  renderTurns();
  renderSessions();
  renderStats();
});

document.querySelectorAll('input[name="mode"]').forEach((input) => {
  input.addEventListener("change", () => {
    state.mode = input.value;
    const compact = state.mode === "compact";
    elements.compactSettings.classList.toggle("is-disabled", !compact);
    elements.assistantLimit.disabled = !compact;
  });
});

elements.assistantLimit.addEventListener("input", () => {
  state.maxAssistantChars = Number(elements.assistantLimit.value);
  elements.assistantLimitOutput.value = formatNumber(state.maxAssistantChars);
});

elements.exportButton.addEventListener("click", exportSelection);
document.querySelectorAll(".mobile-tab").forEach((button) => {
  button.addEventListener("click", () => switchMobilePane(button.dataset.pane));
});

async function initialize() {
  elements.sessionList.innerHTML = '<div class="loading-row">正在建立会话索引</div>';
  try {
    const response = await fetch("/api/sessions");
    if (!response.ok) throw new Error("会话索引读取失败");
    const data = await response.json();
    state.sessions = data.sessions;
    elements.outputRoot.textContent = data.output_root;
    elements.catalogStatus.textContent = `${formatNumber(state.sessions.length)} 个本地会话`;
    renderSessions();
    renderStats();
    if (state.sessions.length) openSession(state.sessions[0].id, false);
  } catch (error) {
    elements.catalogStatus.textContent = "读取失败";
    elements.sessionList.innerHTML = `<div class="no-results">${escapeHtml(error.message)}</div>`;
  }
}

initialize();
