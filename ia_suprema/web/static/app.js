(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = { agents: [], sessions: [], activeSession: null, socket: null, terminal: null, fit: null, refreshTimer: null };
  const icons = { codex: "✳", devin: "D", antigravity: "✧", copilot: "⌘", kiro: "K", claude: "✺", goose: "G", aider: "A", ollama: "◉" };
  const tones = { codex: "cyan", devin: "violet", antigravity: "blue", copilot: "blue", kiro: "violet", claude: "violet", goose: "green", aider: "green", ollama: "cyan" };
  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
  }
  function toast(message, error) {
    const node = document.createElement("div");
    node.className = "toast" + (error ? " error" : "");
    node.textContent = message;
    document.body.appendChild(node);
    setTimeout(() => node.remove(), 3600);
  }
  async function api(url, options) {
    const config = Object.assign({ credentials: "same-origin" }, options || {});
    config.headers = Object.assign({ "Content-Type": "application/json" }, config.headers || {});
    const response = await fetch(url, config);
    if (response.status === 401 && url !== "/api/login") {
      showLogin();
      throw new Error("Sua sessão expirou. Entre novamente.");
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Não foi possível concluir a operação.");
    return data;
  }
  function showLogin() {
    $("#app").classList.add("hidden");
    $("#loginScreen").classList.remove("hidden");
    $("#passwordInput").focus();
  }
  function showApp() {
    $("#loginScreen").classList.add("hidden");
    $("#app").classList.remove("hidden");
  }
  async function login(event) {
    event.preventDefault();
    $("#loginError").textContent = "";
    const password = $("#passwordInput").value;
    try {
      await api("/api/login", { method: "POST", body: JSON.stringify({ password }) });
      $("#passwordInput").value = "";
      showApp();
      await refresh();
      toast("Bem-vindo à central IA-Suprema.");
    } catch (error) {
      $("#loginError").textContent = error.message;
    }
  }
  async function refresh() {
    try {
      const [status, agentData, sessionData] = await Promise.all([
        api("/api/status"), api("/api/agents"), api("/api/sessions")
      ]);
      state.agents = agentData.agents || [];
      state.sessions = sessionData.sessions || [];
      $("#workspaceName").textContent = status.workspace.split("/").filter(Boolean).pop() || "Workspace";
      $("#statWorkspace").textContent = status.workspace;
      $("#serverAddress").textContent = location.origin;
      $("#statInstalled").innerHTML = state.agents.filter((agent) => agent.installed).length + "<span>/" + state.agents.length + "</span>";
      $("#statActive").innerHTML = status.active_sessions + "<span>/" + status.max_sessions + "</span>";
      const ollama = state.agents.find((agent) => agent.id === "ollama");
      $("#statModels").textContent = ollama && ollama.models ? ollama.models.length : "0";
      $("#agentNavCount").textContent = state.agents.filter((agent) => agent.installed).length;
      $("#agentCount").textContent = String(state.agents.length).padStart(2, "0");
      renderAgents();
      renderSessions();
    } catch (error) {
      if (!/sessão expirou/i.test(error.message)) toast(error.message, true);
    }
  }
  function renderAgents() {
    const query = ($("#agentSearch").value || "").toLowerCase();
    const visible = state.agents.filter((agent) => (agent.name + " " + agent.description + " " + agent.category + " " + (agent.capabilities || []).join(" ") + " " + (agent.limitations || []).join(" ") + " " + (agent.cost_note || "")).toLowerCase().includes(query));
    $("#agentGrid").innerHTML = visible.map((agent) => {
      const tone = tones[agent.id] || "cyan";
      const status = agent.running ? '<span class="agent-status active">● EM SESSÃO</span>' :
        (agent.installed ? '<span class="agent-status ready">● INSTALADO</span>' : '<span class="agent-status missing">○ NÃO INSTALADO</span>');
      const actionLabel = agent.running ? "Reabrir sessão" : "Iniciar sessão";
      const models = agent.id === "ollama" && agent.installed
        ? '<select class="model-select" id="model-' + escapeHtml(agent.id) + '">' +
          (agent.models || []).map((model) => '<option value="' + escapeHtml(model) + '">' + escapeHtml(model) + '</option>').join("") +
          '</select>'
        : "";
      const action = agent.installed
        ? '<button class="agent-action" data-start="' + escapeHtml(agent.id) + '" ' + (agent.id === "ollama" && (!agent.models || !agent.models.length) ? "disabled" : "") + '>' + actionLabel + ' ↗</button>'
        : '<button class="agent-action" data-copy="' + escapeHtml(agent.id) + '">Copiar instalação ⧉</button>';
      const capabilities = (agent.capabilities || []).join(" · ") || "Não declaradas";
      const limitations = (agent.limitations || []).join(" ");
      const cost = agent.cost_note || "Custo não consultado.";
      const costModel = {
        account_plan_or_usage: "CONTA / PLANO",
        provider_or_model: "PROVEDOR / MODELO",
        local_hardware_only: "LOCAL / HARDWARE"
      }[agent.cost_model] || "NÃO VERIFICADO";
      return '<article class="agent-card ' + (agent.running ? "running" : "") + '">' +
        '<div class="agent-top"><div class="agent-logo ' + tone + '">' + (icons[agent.id] || "✧") + '</div>' +
        '<div class="agent-heading"><h3>' + escapeHtml(agent.name) + '</h3><p>' + escapeHtml(agent.category.toUpperCase()) + '</p></div>' + status + '</div>' +
        '<p class="agent-description">' + escapeHtml(agent.description) + '</p>' +
        '<p class="agent-note">' + escapeHtml(agent.note) + '</p>' +
        '<div class="agent-meta"><b>CAPACIDADES</b><p>' + escapeHtml(capabilities) + '</p>' +
        '<b>CUSTO · ' + escapeHtml(costModel) + '</b><p>' + escapeHtml(cost) + '</p>' +
        '<b>LIMITAÇÕES</b><p>' + escapeHtml(limitations || "Consulte a documentação do provedor.") + '</p></div>' +
        models +
        '<div class="agent-foot">' + action + '<a class="docs-link" href="' + escapeHtml(agent.docs_url) + '" target="_blank" rel="noopener">Docs ↗</a></div>' +
        (!agent.installed ? '<div class="install-command" data-copy="' + escapeHtml(agent.id) + '" title="Clique para copiar">' + escapeHtml(agent.install_command) + '</div>' : "") +
        '</article>';
    }).join("") || '<div class="empty-state">Nenhum agente corresponde à sua busca.</div>';
  }
  function renderSessions() {
    if (!state.sessions.length) {
      $("#sessionsList").innerHTML = '<div class="empty-state">Nenhuma sessão iniciada. Escolha um agente acima para começar.</div>';
      return;
    }
    $("#sessionsList").innerHTML = state.sessions.map((session) => {
      const started = new Date(session.started_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      return '<div class="session-row"><div class="session-symbol">⟡</div><div class="session-details"><b>' + escapeHtml(session.agent_name) + '</b><small>' + escapeHtml(session.workspace) + '</small></div>' +
        '<span class="session-time">' + started + '</span><span class="session-badge ' + (session.running ? "" : "closed") + '">' + (session.running ? "ATIVA" : "ENCERRADA") + '</span>' +
        (session.running ? '<button class="session-open" data-reopen="' + escapeHtml(session.id) + '">Abrir</button>' : "") + '</div>';
    }).join("");
  }
  async function startAgent(agentId) {
    const modelSelect = $("#model-" + agentId);
    try {
      const payload = {};
      if (modelSelect) payload.model = modelSelect.value;
      const data = await api("/api/agents/" + encodeURIComponent(agentId) + "/start", {
        method: "POST", body: JSON.stringify(payload)
      });
      await refresh();
      openTerminal(data.session);
    } catch (error) {
      toast(error.message, true);
    }
  }
  async function reopenSession(sessionId) {
    const session = state.sessions.find((item) => item.id === sessionId);
    if (session) openTerminal(session);
  }
  function openTerminal(session) {
    state.activeSession = session;
    $("#terminalPanel").classList.remove("hidden");
    $("#terminalAgentName").textContent = session.agent_name;
    $("#terminalWorkspace").textContent = session.workspace;
    $("#terminalState").textContent = "CONECTANDO";
    $("#terminalPanel").scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (state.socket) state.socket.close();
    $("#terminal").innerHTML = "";
    if (!window.Terminal) {
      $("#terminal").innerHTML = '<div style="padding:16px;color:#ffb8c4;font:12px monospace">O terminal visual não foi carregado. Verifique sua conexão com a internet e recarregue a página.</div>';
      return;
    }
    state.terminal = new window.Terminal({
      cursorBlink: true, convertEol: true, scrollback: 4000, fontSize: 12,
      fontFamily: "'DM Mono', monospace",
      theme: { background: "#080d17", foreground: "#d9e8f5", cursor: "#6ce3e8", selectionBackground: "#29445c", black: "#111827", green: "#79e0b3", yellow: "#e8ce8a", blue: "#83aaff", magenta: "#b6a8ff", cyan: "#6ce3e8", white: "#e3edf8" }
    });
    state.terminal.open($("#terminal"));
    if (window.FitAddon && window.FitAddon.FitAddon) {
      state.fit = new window.FitAddon.FitAddon();
      state.terminal.loadAddon(state.fit);
      state.fit.fit();
    }
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    state.socket = new WebSocket(protocol + "//" + location.host + "/ws/sessions/" + encodeURIComponent(session.id));
    state.socket.onopen = () => {
      $("#terminalState").textContent = "CONECTADO";
      sendResize();
    };
    state.socket.onmessage = (event) => {
      const message = JSON.parse(event.data);
      if (message.type === "output" && state.terminal) state.terminal.write(message.data);
      if (message.type === "state") {
        $("#terminalState").textContent = message.running ? "EM EXECUÇÃO" : "FINALIZADO";
      }
    };
    state.socket.onclose = () => {
      if ($("#terminalState").textContent === "CONECTANDO") $("#terminalState").textContent = "DESCONECTADO";
    };
    state.terminal.onData((data) => {
      if (state.socket && state.socket.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify({ type: "input", data }));
    });
    state.terminal.onResize(sendResize);
    window.setTimeout(() => { if (state.fit) state.fit.fit(); sendResize(); }, 120);
  }
  function sendResize() {
    if (state.socket && state.socket.readyState === WebSocket.OPEN && state.terminal) {
      state.socket.send(JSON.stringify({ type: "resize", columns: state.terminal.cols, rows: state.terminal.rows }));
    }
  }
  async function stopActiveSession() {
    if (!state.activeSession) return;
    try {
      await api("/api/sessions/" + encodeURIComponent(state.activeSession.id) + "/stop", { method: "POST", body: "{}" });
      if (state.socket) state.socket.close();
      $("#terminalState").textContent = "ENCERRADO";
      toast("Sessão encerrada.");
      await refresh();
    } catch (error) { toast(error.message, true); }
  }
  async function copyInstall(agentId) {
    const agent = state.agents.find((item) => item.id === agentId);
    if (!agent) return;
    try { await navigator.clipboard.writeText(agent.install_command); toast("Comando de instalação copiado."); }
    catch (_) { toast(agent.install_command); }
  }
  async function logout() {
    try { await api("/api/logout", { method: "POST", body: "{}" }); } catch (_) {}
    if (state.socket) state.socket.close();
    showLogin();
  }
  function updateClock() {
    $("#clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  document.addEventListener("submit", (event) => { if (event.target.id === "loginForm") login(event); });
  document.addEventListener("click", (event) => {
    const start = event.target.closest("[data-start]");
    const copy = event.target.closest("[data-copy]");
    const reopen = event.target.closest("[data-reopen]");
    if (start) startAgent(start.dataset.start);
    if (copy) copyInstall(copy.dataset.copy);
    if (reopen) reopenSession(reopen.dataset.reopen);
  });
  $("#refreshButton").addEventListener("click", refresh);
  $("#logoutButton").addEventListener("click", logout);
  $("#stopSessionButton").addEventListener("click", stopActiveSession);
  $("#hideTerminalButton").addEventListener("click", () => $("#terminalPanel").classList.add("hidden"));
  $("#agentSearch").addEventListener("input", renderAgents);
  window.addEventListener("resize", () => { if (state.fit) { state.fit.fit(); sendResize(); } });
  updateClock();
  setInterval(updateClock, 15000);
  api("/api/status").then(async () => { showApp(); await refresh(); }).catch(() => showLogin());
  state.refreshTimer = setInterval(() => { if (!$("#app").classList.contains("hidden")) refresh(); }, 7000);
})();