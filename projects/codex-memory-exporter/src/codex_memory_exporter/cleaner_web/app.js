(() => {
  "use strict";

  const state = {
    projects: [],
    sessions: [],
    selected: new Set(),
    project: "all",
    scope: "all",
    query: "",
  };
  const el = (id) => document.getElementById(id);
  const sessionList = el("session-list");
  const projectList = el("project-list");

  function escapeText(value) {
    return String(value ?? "");
  }

  function escapeHtml(value) {
    return escapeText(value).replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]);
  }

  function formatBytes(value) {
    const size = Number(value) || 0;
    if (size < 1024) return `${size} B`;
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
    if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
    return `${(size / 1024 / 1024 / 1024).toFixed(2)} GB`;
  }

  function formatDate(value) {
    if (!value) return "时间未知";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "时间未知";
    return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
  }

  function filteredSessions() {
    const query = state.query.trim().toLowerCase();
    return state.sessions.filter((session) => {
      if (state.project !== "all" && session.project_key !== state.project) return false;
      if (state.scope === "active" && session.archived) return false;
      if (state.scope === "archived" && !session.archived) return false;
      if (!query) return true;
      return [session.title, session.cwd, session.id, session.project].some((value) => escapeText(value).toLowerCase().includes(query));
    });
  }

  function renderProjects() {
    projectList.replaceChildren();
    const all = document.createElement("button");
    all.type = "button";
    all.className = `project-item${state.project === "all" ? " is-active" : ""}`;
    all.setAttribute("role", "option");
    all.setAttribute("aria-selected", state.project === "all" ? "true" : "false");
    all.dataset.projectKey = "all";
    all.innerHTML = '<span class="project-icon" aria-hidden="true">∑</span><span class="project-copy"><span class="project-name">全部项目</span><span class="project-path">所有 Codex 会话</span></span><span class="project-count"></span>';
    all.querySelector(".project-count").textContent = state.sessions.length;
    all.addEventListener("click", () => { state.project = "all"; render(); });
    projectList.append(all);
    state.projects.forEach((project) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = `project-item${state.project === project.key ? " is-active" : ""}`;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", state.project === project.key ? "true" : "false");
      item.dataset.projectKey = project.key;
      item.innerHTML = `<span class="project-icon" aria-hidden="true">${escapeHtml(project.name.slice(0, 1).toUpperCase())}</span><span class="project-copy"><span class="project-name">${escapeHtml(project.name)}</span><span class="project-path">${escapeHtml(project.cwd || "")}</span></span><span class="project-count">${project.session_count}</span>`;
      item.addEventListener("click", () => { state.project = project.key; render(); });
      projectList.append(item);
    });
    el("project-count").textContent = `${state.projects.length}`;
  }

  function renderSessions() {
    const visible = filteredSessions();
    const visibleIds = new Set(visible.map((session) => session.id));
    state.selected.forEach((id) => { if (!state.sessions.some((session) => session.id === id)) state.selected.delete(id); });
    const selectedProject = state.projects.find((project) => project.key === state.project);
    el("session-heading").textContent = selectedProject?.name || "全部会话";
    el("session-subtitle").textContent = `${visible.length} 个结果 · ${formatBytes(visible.reduce((sum, session) => sum + session.size_bytes, 0))}`;
    el("visible-summary").textContent = visible.length ? `${visible.length} 个会话` : "";
    const selectAll = el("select-all");
    selectAll.checked = visible.length > 0 && visible.every((session) => state.selected.has(session.id));
    selectAll.indeterminate = visible.some((session) => state.selected.has(session.id)) && !selectAll.checked;
    sessionList.replaceChildren();
    el("empty-state").hidden = visible.length !== 0;
    visible.forEach((session) => {
      const row = document.createElement("article");
      row.className = `session-row${state.selected.has(session.id) ? " is-selected" : ""}${session.current ? " is-current" : ""}`;
      row.dataset.sessionId = session.id;
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = state.selected.has(session.id);
      checkbox.disabled = session.current;
      checkbox.title = session.current ? "当前正在运行的会话不能删除" : "选择会话";
      checkbox.setAttribute("aria-label", `选择 ${session.title}`);
      checkbox.addEventListener("change", () => toggleSelection(session.id, checkbox.checked));
      row.append(checkbox);

      const main = document.createElement("div");
      main.className = "session-main";
      const titleLine = document.createElement("div");
      titleLine.className = "session-title-line";
      const title = document.createElement("span");
      title.className = "session-title";
      title.title = session.title;
      title.textContent = session.title;
      titleLine.append(title);
      const badge = document.createElement("span");
      badge.className = `badge ${session.archived ? "archived" : "active"}`;
      badge.textContent = session.archived ? "归档" : "活动";
      titleLine.append(badge);
      if (session.pinned) { const pinned = document.createElement("span"); pinned.className = "badge pinned"; pinned.textContent = "已固定"; titleLine.append(pinned); }
      if (session.current) { const current = document.createElement("span"); current.className = "badge current"; current.textContent = "当前"; titleLine.append(current); }
      main.append(titleLine);
      const meta = document.createElement("div");
      meta.className = "session-meta";
      meta.innerHTML = `<span title="${escapeHtml(session.cwd)}">${escapeHtml(session.cwd || "未指定项目")}</span><span>${escapeHtml(formatDate(session.updated_at || session.created_at))}</span><span>${session.file_count} 个文件</span>`;
      main.append(meta);
      row.append(main);

      const side = document.createElement("div");
      side.className = "session-side";
      const stats = document.createElement("span");
      stats.className = "session-stats";
      stats.textContent = formatBytes(session.size_bytes);
      side.append(stats);
      row.append(side);
      sessionList.append(row);
    });
    updateSelectionSummary();
  }

  function toggleSelection(id, checked) {
    if (checked) state.selected.add(id); else state.selected.delete(id);
    renderSessions();
  }

  function updateSelectionSummary() {
    const selected = state.sessions.filter((session) => state.selected.has(session.id));
    const total = selected.reduce((sum, session) => sum + session.size_bytes, 0);
    el("selected-count").textContent = selected.length ? `已选择 ${selected.length} 个会话` : "未选择会话";
    el("selected-size").textContent = selected.length ? `约 ${formatBytes(total)} · 删除前会自动备份` : "选择后在这里查看占用空间";
    el("delete-button").disabled = selected.length === 0;
    el("select-visible").disabled = filteredSessions().length === 0;
    el("selection-dot").classList.toggle("is-active", selected.length > 0);
  }

  function render() {
    renderProjects();
    renderSessions();
    document.querySelectorAll("[data-scope]").forEach((button) => button.classList.toggle("is-active", button.dataset.scope === state.scope));
  }

  function openConfirm() {
    const selected = state.sessions.filter((session) => state.selected.has(session.id));
    if (!selected.length) return;
    el("confirm-copy").textContent = `将从 Codex 列表中移除 ${selected.length} 个会话。源文件会先移动到备份目录，清理完成后可以手动恢复。`;
    const items = el("confirm-items");
    items.replaceChildren();
    selected.slice(0, 8).forEach((session) => { const item = document.createElement("div"); item.className = "confirm-item"; item.innerHTML = `<strong>${escapeHtml(session.title)}</strong><br><span>${escapeHtml(session.project)} · ${formatBytes(session.size_bytes)}</span>`; items.append(item); });
    if (selected.length > 8) { const more = document.createElement("div"); more.className = "confirm-item muted"; more.textContent = `以及另外 ${selected.length - 8} 个会话`; items.append(more); }
    el("confirm-input").value = "";
    el("confirm-delete").disabled = true;
    el("confirm-dialog").hidden = false;
    el("confirm-input").focus();
  }

  function closeDialogs() { document.querySelectorAll(".dialog-backdrop").forEach((dialog) => { dialog.hidden = true; }); }

  async function loadCatalog() {
    el("connection-status").className = "status-pill is-loading";
    el("connection-status").textContent = "加载中";
    try {
      const response = await fetch("/api/catalog", { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const catalog = await response.json();
      state.projects = catalog.projects || [];
      state.sessions = catalog.sessions || [];
      if (state.project !== "all" && !state.sessions.some((session) => session.project_key === state.project)) state.project = "all";
      state.selected.clear();
      el("connection-status").className = "status-pill is-ready";
      el("connection-status").textContent = "已连接";
      render();
    } catch (error) {
      el("connection-status").className = "status-pill is-error";
      el("connection-status").textContent = "连接失败";
      showToast(`无法加载会话列表：${error.message}`);
    }
  }

  async function deleteSelected() {
    if (el("confirm-input").value.trim() !== "DELETE") {
      showToast("请输入 DELETE 后再确认清理");
      return;
    }
    const confirmButton = el("confirm-delete");
    confirmButton.disabled = true;
    confirmButton.textContent = "清理中...";
    try {
      const response = await fetch("/api/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_ids: [...state.selected], confirmation: "DELETE" }) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      closeDialogs();
      el("result-copy").textContent = `已移除 ${result.deleted_session_count} 个会话和 ${result.deleted_file_count} 个 rollout 文件。`;
      el("backup-path").textContent = result.backup_dir;
      el("result-dialog").hidden = false;
      await loadCatalog();
    } catch (error) {
      showToast(`清理失败：${error.message}`);
      confirmButton.disabled = false;
      confirmButton.textContent = "确认删除";
    }
  }

  let toastTimer;
  function showToast(message) {
    const toast = el("toast");
    toast.textContent = message;
    toast.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 5000);
  }

  el("search-input").addEventListener("input", (event) => { state.query = event.target.value; renderSessions(); });
  el("reload-button").addEventListener("click", loadCatalog);
  el("select-visible").addEventListener("click", () => { filteredSessions().forEach((session) => { if (!session.current) state.selected.add(session.id); }); renderSessions(); });
  el("select-all").addEventListener("change", (event) => { filteredSessions().forEach((session) => { if (!session.current) { if (event.target.checked) state.selected.add(session.id); else state.selected.delete(session.id); } }); renderSessions(); });
  document.querySelectorAll("[data-scope]").forEach((button) => button.addEventListener("click", () => { state.scope = button.dataset.scope; render(); }));
  el("delete-button").addEventListener("click", openConfirm);
  el("confirm-input").addEventListener("input", (event) => { el("confirm-delete").disabled = event.target.value.trim() !== "DELETE"; });
  el("confirm-delete").addEventListener("click", deleteSelected);
  document.querySelectorAll("[data-close-dialog]").forEach((button) => button.addEventListener("click", closeDialogs));
  document.querySelectorAll(".dialog-backdrop").forEach((backdrop) => backdrop.addEventListener("click", (event) => { if (event.target === backdrop) closeDialogs(); }));
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeDialogs(); });
  loadCatalog();
})();
