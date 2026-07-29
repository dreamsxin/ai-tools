const state = {
  projects: [],
  status: null,
  results: [],
  selected: new Map(),
  project: "",
  sources: new Set(["qoder", "document", "codex"]),
  query: "",
  limit: 100,
  budget: 20000,
  detail: null,
};

const elements = {
  workspace: document.querySelector("#workspace"),
  indexStatus: document.querySelector("#index-status"),
  refreshIndex: document.querySelector("#refresh-index"),
  projectCount: document.querySelector("#project-count"),
  projectList: document.querySelector("#project-list"),
  qoderCount: document.querySelector("#qoder-count"),
  documentCount: document.querySelector("#document-count"),
  codexCount: document.querySelector("#codex-count"),
  searchInput: document.querySelector("#search-input"),
  resultLimit: document.querySelector("#result-limit"),
  resultHeading: document.querySelector("#result-heading"),
  activeProjectLabel: document.querySelector("#active-project-label"),
  selectVisible: document.querySelector("#select-visible"),
  resultList: document.querySelector("#result-list"),
  selectedCount: document.querySelector("#selected-count"),
  selectedTokens: document.querySelector("#selected-tokens"),
  selectedProjects: document.querySelector("#selected-projects"),
  selectedList: document.querySelector("#selected-list"),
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
  closeDetail: document.querySelector("#close-detail"),
};

const sourceNames = { qoder: "Qoder", document: "文档", codex: "Codex" };
const numberFormatter = new Intl.NumberFormat("zh-CN");
let searchTimer = 0;

function formatNumber(value) {
  return numberFormatter.format(value || 0);
}

function formatBudget(value) {
  return value >= 1000 ? `${Math.round(value / 1000)}K` : formatNumber(value);
}

function formatDate(value) {
  if (!value) return "未知时间";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString("zh-CN");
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
    button.addEventListener("click", () => {
      state.project = button.dataset.project;
      renderProjects();
      search();
      switchMobilePane("results");
    });
  });
  const active = state.projects.find((project) => project.key === state.project);
  elements.activeProjectLabel.textContent = active?.name || "全部项目";
}

function renderSourceCounts() {
  elements.qoderCount.value = formatNumber(state.status?.sources?.qoder || 0);
  elements.documentCount.value = formatNumber(state.status?.sources?.document || 0);
  elements.codexCount.value = formatNumber(state.status?.sources?.codex || 0);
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
    return `<article class="result-row ${selected ? "is-selected" : ""}" data-id="${item.id}">
      <label class="result-check" title="选择此条上下文">
        <input type="checkbox" ${selected ? "checked" : ""} aria-label="选择 ${escapeHtml(item.title)}">
      </label>
      <button class="result-open" type="button">
        <span class="result-topline">
          <span class="source-label is-${item.source_type}">${sourceNames[item.source_type]}</span>
          <span>${escapeHtml(item.project_name)}</span>
          <time>${formatDate(item.updated_at)}</time>
        </span>
        <strong>${escapeHtml(item.title)}</strong>
        <span class="result-snippet">${safeSnippet(item.snippet)}</span>
        <span class="result-foot"><code>${escapeHtml(item.source_ref)}</code><span>${formatNumber(item.token_estimate)} tokens</span></span>
      </button>
    </article>`;
  }).join("");
  elements.resultList.querySelectorAll(".result-row").forEach((row) => {
    const item = state.results.find((candidate) => candidate.id === row.dataset.id);
    row.querySelector("input").addEventListener("change", (event) => toggleSelected(item, event.target.checked));
    row.querySelector(".result-open").addEventListener("click", () => openDetail(item.id));
  });
  const visibleSelected = state.results.filter((item) => state.selected.has(item.id)).length;
  elements.selectVisible.checked = visibleSelected === state.results.length;
  elements.selectVisible.indeterminate = visibleSelected > 0 && visibleSelected < state.results.length;
}

function toggleSelected(item, selected) {
  if (selected) state.selected.set(item.id, item);
  else state.selected.delete(item.id);
  persistSelection();
  renderResults();
  renderSelection();
  updateDetailAction();
}

function renderSelection() {
  const selected = [...state.selected.values()];
  const tokens = selected.reduce((total, item) => total + Number(item.token_estimate || 0), 0);
  const projects = new Set(selected.map((item) => item.project_key));
  elements.selectedCount.textContent = formatNumber(selected.length);
  elements.selectedTokens.textContent = formatNumber(tokens);
  elements.selectedProjects.textContent = formatNumber(projects.size);
  elements.exportBundle.disabled = selected.length === 0;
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
      <span><strong>${escapeHtml(item.title)}</strong><small>${formatNumber(item.token_estimate)} tokens</small></span>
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
      <code>${escapeHtml(item.source_ref)}</code>
      <span>${formatNumber(item.token_estimate)} tokens</span>`;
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
      }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "导出失败");
    elements.exportResult.className = "export-result";
    elements.exportResult.innerHTML = `<strong>已生成 ${formatNumber(result.included_count)} 条上下文</strong><code>${escapeHtml(result.bundle)}</code>`;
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
      if (response.ok) state.selected.set(id, await response.json());
    } catch {
      return;
    }
  }));
  persistSelection();
  renderSelection();
}

async function loadCatalog() {
  const [statusResponse, projectsResponse] = await Promise.all([fetch("/api/status"), fetch("/api/projects")]);
  if (!statusResponse.ok || !projectsResponse.ok) throw new Error("索引目录读取失败");
  state.status = await statusResponse.json();
  state.projects = (await projectsResponse.json()).projects;
  elements.indexStatus.textContent = `${formatNumber(state.status.item_count)} 条上下文 · ${formatNumber(state.status.project_count)} 个项目`;
  renderProjects();
  renderSourceCounts();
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

document.querySelectorAll(".source-filter input").forEach((input) => {
  input.addEventListener("change", () => {
    if (input.checked) state.sources.add(input.value);
    else state.sources.delete(input.value);
    search();
  });
});

elements.selectVisible.addEventListener("change", () => {
  state.results.forEach((item) => {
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

elements.detailSelect.addEventListener("click", () => {
  if (!state.detail) return;
  toggleSelected(state.detail, !state.selected.has(state.detail.id));
});
elements.closeDetail.addEventListener("click", () => elements.detailDialog.close());
elements.detailDialog.addEventListener("click", (event) => {
  if (event.target === elements.detailDialog) elements.detailDialog.close();
});
elements.exportBundle.addEventListener("click", exportBundle);
elements.refreshIndex.addEventListener("click", refreshIndex);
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
