(function () {
    "use strict";

    const AGENT_KEY = "agentcore.agent";
    const CONVOS_KEY = "agentcore.conversations.v1";
    const ACTIVE_KEY = "agentcore.activeConversation";
    const TABLE_KEY = "agentcore.table";
    const MONITOR_MODE_KEY = "agentcore.monitor.mode";
    const MAX_CONVERSATIONS = 30;
    const API_BASE = (window.AGENTCORE_API_BASE || "").replace(/\/+$/, "");
    const CHAT_PATH = "/chat";
    const SESSIONS_PATH = "/api/sessions";
    const RISK_PATH = "/riskassessment";
    const PROBLEM_PATH = "/api/problem/assess";
    const USER_ID = window.AGENTCORE_USER_ID || "default_user";

    const SERVER_AGENT_MAP = {
        chat_agent: "snow",
        snow_agent: "snow",
        change_qa_agent: "snow",
        monitoring_agent: "snow",
    };

    function apiUrl(path) {
        return API_BASE + path;
    }

    const FALLBACK_TABLES = ["snow_embeddings_table", "XYZ123"];
    const TABLE_LABELS = {
        snow_embeddings_table: "SNOW incidents",
        XYZ123: "JIRA incidents",
    };

    const AGENTS = {
        snow: {
            key: "snow",
            label: "Chat",
            letter: "C",
            placeholder: "Ask about closed incidents…",
            samples: [
                "How was VPN error 809 resolved in past tickets?",
                "Show resolutions for database failover incidents.",
                "What is the standard fix for disk space alerts?",
            ],
        },
    };

    const $ = (selector, root) => (root || document).querySelector(selector);
    const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

    const el = {
        sidebar: $("#sidebar"),
        backdrop: $("#backdrop"),
        menuBtn: $("#menuBtn"),
        closeSidebar: $("#closeSidebar"),
        collapseBtn: $("#collapseBtn"),
        expandBtn: $("#expandBtn"),
        newChatBtn: $("#newChatBtn"),
        agentList: $("#agentList"),
        agentGrid: $("#agentGrid"),
        chatRail: $("#chatRail"),
        railList: $("#railList"),
        railNewChat: $("#railNewChat"),
        railHint: $("#railHint"),
        themeToggle: $("#themeToggle"),
        themeLabel: $("#themeLabel"),
        themeIcon: $("#themeIcon"),
        statusDot: $("#statusDot"),
        statusText: $("#statusText"),
        activeAgentName: $("#activeAgentName"),
        activeAgentChip: $("#activeAgentChip"),
        topbarHint: $("#topbarHint"),
        chat: $("#chat"),
        welcome: $("#welcome"),
        samples: $("#samples"),
        composer: $("#composer"),
        form: $("#chatForm"),
        input: $("#input"),
        sendBtn: $("#sendBtn"),
        tableSelect: $("#tableSelect"),
        composerAgent: $("#composerAgent"),
        changeView: $("#changeView"),
        changeForm: $("#changeForm"),
        changeNumber: $("#changeNumber"),
        changeSubmit: $("#changeSubmit"),
        changeStatus: $("#changeStatus"),
        changeResult: $("#changeResult"),
        changeTabQuality: $("#changeTabQuality"),
        changeTabRisk: $("#changeTabRisk"),
        changePanelQuality: $("#changePanelQuality"),
        changePanelRisk: $("#changePanelRisk"),
        riskForm: $("#riskForm"),
        riskNumber: $("#riskNumber"),
        riskSubmit: $("#riskSubmit"),
        riskStatus: $("#riskStatus"),
        riskResult: $("#riskResult"),
        problemView: $("#problemView"),
        problemForm: $("#problemForm"),
        problemNumber: $("#problemNumber"),
        problemSubmit: $("#problemSubmit"),
        problemStatus: $("#problemStatus"),
        problemResult: $("#problemResult"),
        dashboardView: $("#dashboardView"),
        dashStats: $("#dashStats"),
        dashEndpoints: $("#dashEndpoints"),
        dashEndpointCount: $("#dashEndpointCount"),
        dashInvocations: $("#dashInvocations"),
        dashInvocationCount: $("#dashInvocationCount"),
        dashUpdated: $("#dashUpdated"),
        dashRefresh: $("#dashRefresh"),
        dashSource: $("#dashSource"),
        dashModeDemo: $("#dashModeDemo"),
        dashModeLive: $("#dashModeLive"),
        dashTrend: $("#dashTrend"),
        dashTrendMeta: $("#dashTrendMeta"),
        dashAwsServices: $("#dashAwsServices"),
        dashAwsStatus: $("#dashAwsStatus"),
        dashAwsMessage: $("#dashAwsMessage"),
        observeView: $("#observeView"),
        obsStatus: $("#obsStatus"),
        obsKpis: $("#obsKpis"),
        obsMessage: $("#obsMessage"),
        obsSource: $("#obsSource"),
        obsUpdated: $("#obsUpdated"),
        obsRefresh: $("#obsRefresh"),
    };

    const messagesEl = document.createElement("div");
    messagesEl.className = "messages";
    messagesEl.hidden = true;
    el.chat.appendChild(messagesEl);

    const state = {
        agent: safeGet(AGENT_KEY) || "chat",
        conversations: loadConversations(),
        sessions: [],
        sessionsLoaded: false,
        sessionsError: null,
        userId: USER_ID,
        pendingNewChat: false,
        activeId: safeGet(ACTIVE_KEY) || null,
        sending: false,
        changeSending: false,
        riskSending: false,
        problemSending: false,
        changeTab: "quality",
        view: "chat",
        dashboardLoading: false,
        dashboardPending: false,
        dashboardTimer: null,
        dashboardMode: "live",
        observeTimer: null,
        observeLoading: false,
        observePending: false,
        tables: FALLBACK_TABLES.slice(),
        defaultTable: FALLBACK_TABLES[0],
        table: safeGet(TABLE_KEY) || FALLBACK_TABLES[0],
    };

    if (!AGENTS[state.agent]) state.agent = "snow";

    /* ---------------- storage ---------------- */

    function safeGet(key) {
        try {
            return localStorage.getItem(key);
        } catch (e) {
            return null;
        }
    }

    function safeSet(key, value) {
        try {
            localStorage.setItem(key, value);
        } catch (e) {
            /* storage may be unavailable */
        }
    }

    function safeRemove(key) {
        try {
            localStorage.removeItem(key);
        } catch (e) {
            /* ignore */
        }
    }

    function loadConversations() {
        try {
            const parsed = JSON.parse(safeGet(CONVOS_KEY) || "[]");
            return Array.isArray(parsed) ? parsed : [];
        } catch (e) {
            return [];
        }
    }

    function saveConversations() {
        state.conversations = state.conversations
            .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
            .slice(0, MAX_CONVERSATIONS);

        if (state.activeId && !state.conversations.some((c) => c.id === state.activeId)) {
            state.activeId = null;
        }

        safeSet(CONVOS_KEY, JSON.stringify(state.conversations));
        if (state.activeId) safeSet(ACTIVE_KEY, state.activeId);
        else safeRemove(ACTIVE_KEY);
    }

    function activeConversation() {
        return state.conversations.find((c) => c.id === state.activeId) || null;
    }

    function uid() {
        if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
        return "c-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
    }

    /* ---------------- theme ---------------- */

    function applyTheme(theme) {
        document.documentElement.setAttribute("data-theme", theme);
        safeSet("agentcore.theme", theme);
        el.themeLabel.textContent = theme === "dark" ? "Dark mode" : "Light mode";
        el.themeToggle.setAttribute("aria-pressed", theme === "light" ? "true" : "false");
    }

    el.themeToggle.addEventListener("click", () => {
        const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
        applyTheme(next);
    });

    /* ---------------- data source tables ---------------- */

    function tableLabel(name) {
        const label = TABLE_LABELS[name];
        return label ? label + " (" + name + ")" : name;
    }

    function renderTableOptions(tables, defaultTable) {
        const list = Array.isArray(tables) && tables.length ? tables : FALLBACK_TABLES.slice();
        state.tables = list;
        state.defaultTable = defaultTable || list[0];
        if (!state.table || !list.includes(state.table)) state.table = state.defaultTable;

        el.tableSelect.innerHTML = "";
        list.forEach((name) => {
            const option = document.createElement("option");
            option.value = name;
            option.textContent = tableLabel(name);
            el.tableSelect.appendChild(option);
        });
        el.tableSelect.value = state.table;
        safeSet(TABLE_KEY, state.table);
    }

    function syncTableVisibility() {
        el.tableSelect.hidden = false;
        el.tableSelect.disabled = state.sending;
        el.tableSelect.title = state.agent === "snow"
            ? "Incident data source table"
            : "Incident data source table (used by the SNOW agent)";
    }

    function loadTables() {
        fetch("/api/tables", { cache: "no-store" })
            .then((res) => (res.ok ? res.json() : Promise.reject(new Error("tables"))))
            .then((data) => renderTableOptions(data.tables, data.default))
            .catch(() => renderTableOptions(FALLBACK_TABLES, FALLBACK_TABLES[0]));
    }

    el.tableSelect.addEventListener("change", () => {
        state.table = el.tableSelect.value;
        safeSet(TABLE_KEY, state.table);
        const convo = activeConversation();
        if (convo && convo.messages.length) {
            convo.table = state.table;
            saveConversations();
        }
    });

    /* ---------------- views ---------------- */

    function setView(view) {
        state.view = ["change", "problem", "monitor", "observe"].includes(view) ? view : "chat";
        const isChat = state.view === "chat";
        const isChange = state.view === "change";
        const isProblem = state.view === "problem";
        const isMonitor = state.view === "monitor";
        const isObserve = state.view === "observe";

        el.chat.hidden = !isChat;
        el.composer.hidden = !isChat;
        el.chatRail.hidden = !isChat;
        el.changeView.hidden = !isChange;
        el.problemView.hidden = !isProblem;
        el.dashboardView.hidden = !isMonitor;
        el.observeView.hidden = !isObserve;
        el.topbarHint.hidden = !isChat;

        $$(".agent-item[data-agent]").forEach((btn) => {
            const active = isChat && btn.dataset.agent === state.agent;
            btn.classList.toggle("active", active);
            btn.setAttribute("aria-checked", active ? "true" : "false");
        });

        $$("[data-tool]").forEach((btn) => {
            btn.classList.toggle("active", !isChat && btn.dataset.tool === state.view);
        });

        stopDashboard();
        stopObserve();

        if (isChange) {
            el.activeAgentName.textContent = "CI QA";
            el.activeAgentChip.textContent = "ci_qa";
            setChangeTab(state.changeTab, true);
        } else if (isProblem) {
            el.activeAgentName.textContent = "Problem RCA";
            el.activeAgentChip.textContent = "problem_rca";
            if (el.problemNumber) el.problemNumber.focus();
        } else if (isMonitor) {
            el.activeAgentName.textContent = "Dashboard";
            el.activeAgentChip.textContent = "monitor";
            startDashboard();
        } else if (isObserve) {
            el.activeAgentName.textContent = "Observability";
            el.activeAgentChip.textContent = "observe";
            startObserve();
        } else {
            const meta = AGENTS[state.agent];
            el.activeAgentName.textContent = meta.label;
            el.activeAgentChip.textContent = state.agent;
            syncTableVisibility();
        }
    }

    /* ---------------- agents ---------------- */

    function setAgent(key, persist) {
        if (!AGENTS[key]) return;
        state.agent = key;
        const meta = AGENTS[key];

        $$(".agent-item[data-agent]").forEach((btn) => {
            const active = btn.dataset.agent === key;
            btn.classList.toggle("active", active);
            btn.setAttribute("aria-checked", active ? "true" : "false");
        });
        $$(".agent-card").forEach((card) => {
            card.classList.toggle("active", card.dataset.agent === key);
        });

        el.composerAgent.textContent = meta.label;
        el.input.placeholder = meta.placeholder;
        renderSamples();
        setView("chat");

        if (persist !== false) safeSet(AGENT_KEY, key);
    }

    function renderSamples() {
        el.samples.innerHTML = "";
        AGENTS[state.agent].samples.forEach((text) => {
            const chip = document.createElement("button");
            chip.type = "button";
            chip.className = "sample-chip";
            chip.textContent = text;
            chip.addEventListener("click", () => sendMessage(text));
            el.samples.appendChild(chip);
        });
    }

    el.agentList.addEventListener("click", (event) => {
        const btn = event.target.closest(".agent-item");
        if (btn) setAgent(btn.dataset.agent);
    });

    el.agentGrid.addEventListener("click", (event) => {
        const card = event.target.closest(".agent-card");
        if (card) {
            setAgent(card.dataset.agent);
            el.input.focus();
        }
    });

    $$("[data-tool]").forEach((btn) => {
        btn.addEventListener("click", () => {
            if (state.sending) return;
            setView(btn.dataset.tool);
            closeSidebar();
        });
    });

    /* ---------------- history (server sessions) ---------------- */

    function activeSessionId() {
        const convo = activeConversation();
        return convo ? (convo.sessionId || convo.id) : null;
    }

    function agentFromServer(key) {
        if (!key) return state.agent;
        if (AGENTS[key]) return key;
        return SERVER_AGENT_MAP[key] || state.agent;
    }

    function sessionUrl(sessionId) {
        return apiUrl(SESSIONS_PATH + "/" + encodeURIComponent(sessionId) + "?user_id=" + encodeURIComponent(state.userId));
    }

    async function loadSessions() {
        try {
            const data = await fetchJSON(apiUrl(SESSIONS_PATH + "?user_id=" + encodeURIComponent(state.userId)));
            state.sessions = Array.isArray(data.sessions) ? data.sessions : [];
            state.sessionsLoaded = true;
            state.sessionsError = null;
        } catch (error) {
            state.sessionsLoaded = false;
            state.sessionsError = error.message;
        }
        renderHistory();
    }

    function historyItem({ id, title, onOpen, onRename, onDelete, active }) {
        const row = document.createElement("div");
        row.className = "rail-item" + (active ? " active" : "");

        const open = document.createElement("button");
        open.type = "button";
        open.className = "rail-open";
        const labelText = title || "Untitled";
        open.title = id ? (labelText + "\nSession: " + id) : labelText;
        const dot = document.createElement("span");
        dot.className = "rail-dot";
        const label = document.createElement("span");
        label.className = "rail-label";
        label.textContent = labelText;
        open.appendChild(dot);
        open.appendChild(label);
        if (id) {
            const sid = document.createElement("span");
            sid.className = "rail-id";
            sid.textContent = String(id).slice(0, 8);
            open.appendChild(sid);
        }
        open.addEventListener("click", onOpen);

        const actions = document.createElement("div");
        actions.className = "rail-actions";

        if (onRename) {
            const renameBtn = document.createElement("button");
            renameBtn.type = "button";
            renameBtn.className = "rail-btn";
            renameBtn.title = "Rename chat";
            renameBtn.setAttribute("aria-label", "Rename chat");
            renameBtn.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M3 17.25V21h3.75L17.8 9.94l-3.75-3.75zM20.7 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75z"/></svg>';
            renameBtn.addEventListener("click", (event) => {
                event.stopPropagation();
                onRename();
            });
            actions.appendChild(renameBtn);
        }

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "rail-btn danger";
        delBtn.title = "Delete chat";
        delBtn.setAttribute("aria-label", "Delete chat");
        delBtn.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M9 3h6l1 2h4v2H4V5h4zm1 6h2v9h-2zm4 0h2v9h-2zM6 9h12l-1 12H7z"/></svg>';
        delBtn.addEventListener("click", (event) => {
            event.stopPropagation();
            onDelete();
        });
        actions.appendChild(delBtn);

        row.appendChild(open);
        row.appendChild(actions);
        return row;
    }

    function renderHistory() {
        if (!el.railList) return;
        el.railList.innerHTML = "";
        el.railHint.hidden = true;

        const activeId = activeSessionId();

        if (state.sessionsLoaded) {
            const serverIds = new Set();
            state.sessions.forEach((session) => {
                const id = session.session_id;
                serverIds.add(id);
                el.railList.appendChild(historyItem({
                    id,
                    title: session.title,
                    active: id === activeId,
                    onOpen: () => openSession(id),
                    onRename: () => renameSession(id, session.title),
                    onDelete: () => deleteSession(id),
                }));
            });

            // Show the UI-created "New chat" immediately, before it is saved
            // to DynamoDB by the first message.
            const pending = activeConversation();
            if (
                pending &&
                pending.sessionId &&
                !serverIds.has(pending.sessionId) &&
                (!pending.messages || pending.messages.length === 0)
            ) {
                const pendingRow = historyItem({
                    id: pending.sessionId,
                    title: pending.title || "New chat",
                    active: pending.sessionId === activeId,
                    onOpen: () => openConversation(pending.id),
                    onRename: null,
                    onDelete: () => deleteLocalConversation(pending.id),
                });
                el.railList.insertBefore(pendingRow, el.railList.firstChild);
            }

            if (state.sessions.length || el.railList.childElementCount) return;
        }

        // Offline/local fallback so the browser still has usable history.
        if (!state.sessionsLoaded) {
            if (state.conversations.length) {
                state.conversations
                    .slice()
                    .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
                    .forEach((convo) => {
                        el.railList.appendChild(historyItem({
                            id: convo.id,
                            title: convo.title,
                            active: convo.id === state.activeId,
                            onOpen: () => openConversation(convo.id),
                            onRename: () => renameLocalConversation(convo.id),
                            onDelete: () => deleteLocalConversation(convo.id),
                        }));
                    });
            }
            el.railHint.hidden = false;
            el.railHint.textContent = state.sessionsError
                ? "Session store unavailable — showing local history."
                : "Loading chats…";
            return;
        }

        const empty = document.createElement("div");
        empty.className = "rail-empty";
        empty.textContent = "No chats yet. Start a new one.";
        el.railList.appendChild(empty);
    }

    async function openSession(sessionId) {
        if (state.sending) return;
        state.pendingNewChat = false;
        let convo = state.conversations.find((c) => c.id === sessionId || c.sessionId === sessionId);

        if (!convo) {
            try {
                const data = await fetchJSON(sessionUrl(sessionId));
                convo = {
                    id: sessionId,
                    title: data.title || "Untitled",
                    agent: agentFromServer(data.agent),
                    table: state.table,
                    sessionId: data.session_id || sessionId,
                    messages: (data.messages || []).map((message) => ({
                        role: message.role === "assistant" ? "assistant" : "user",
                        content: message.content || "",
                        agent: agentFromServer(message.agent || data.agent),
                        ts: Date.parse(message.timestamp) || Date.now(),
                    })),
                    updatedAt: Date.now(),
                };
                state.conversations.unshift(convo);
            } catch (error) {
                el.railHint.hidden = false;
                el.railHint.textContent = "Could not load chat: " + error.message;
                return;
            }
        }

        state.activeId = convo.id;
        setAgent(convo.agent || state.agent);
        if (convo.table && state.tables.includes(convo.table)) {
            state.table = convo.table;
            el.tableSelect.value = convo.table;
        }
        renderConversation();
        renderHistory();
        closeSidebar();
        saveConversations();
    }

    async function renameSession(sessionId, currentTitle) {
        const next = window.prompt("Rename chat", currentTitle || "");
        if (next === null) return;
        const title = next.trim();
        if (!title) return;

        try {
            const record = await fetchJSON(sessionUrl(sessionId), {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ title, user_id: state.userId }),
            });
            state.sessions = state.sessions.map((session) =>
                session.session_id === sessionId ? Object.assign({}, session, { title: record.title }) : session
            );
            const convo = state.conversations.find((c) => c.id === sessionId || c.sessionId === sessionId);
            if (convo) convo.title = record.title;
            saveConversations();
            renderHistory();
        } catch (error) {
            window.alert("Could not rename chat: " + error.message);
        }
    }

    async function deleteSession(sessionId) {
        if (state.sending) return;
        if (!window.confirm("Delete this chat? This cannot be undone.")) return;

        try {
            await fetchJSON(sessionUrl(sessionId), { method: "DELETE" });
        } catch (error) {
            window.alert("Could not delete chat: " + error.message);
            return;
        }

        state.sessions = state.sessions.filter((session) => session.session_id !== sessionId);
        state.conversations = state.conversations.filter((c) => c.id !== sessionId && c.sessionId !== sessionId);
        if (state.activeId === sessionId) {
            state.activeId = null;
            renderWelcome();
        }
        saveConversations();
        renderHistory();
    }

    function openConversation(id) {
        if (state.sending) return;
        state.pendingNewChat = false;
        state.activeId = id;
        const convo = activeConversation();
        if (convo) {
            // If this conversation is backed by a DynamoDB session but has no
            // local transcript, load the historic messages from the backend.
            if (
                convo.sessionId &&
                (!convo.messages || convo.messages.length === 0)
            ) {
                openSession(convo.sessionId);
                return;
            }
            setAgent(convo.agent || state.agent);
            if (convo.table && state.tables.includes(convo.table)) {
                state.table = convo.table;
                el.tableSelect.value = convo.table;
            }
            renderConversation();
        }
        renderHistory();
        closeSidebar();
        saveConversations();
    }

    function renameLocalConversation(id) {
        const convo = state.conversations.find((c) => c.id === id);
        if (!convo) return;
        const next = window.prompt("Rename chat", convo.title || "");
        if (next === null) return;
        const title = next.trim();
        if (!title) return;
        convo.title = title;
        convo.updatedAt = Date.now();
        saveConversations();
        renderHistory();
    }

    function deleteLocalConversation(id) {
        if (state.sending) return;
        if (!window.confirm("Delete this chat? This cannot be undone.")) return;
        state.conversations = state.conversations.filter((c) => c.id !== id);
        if (state.activeId === id) {
            state.activeId = null;
            renderWelcome();
        }
        saveConversations();
        renderHistory();
    }

    /* ---------------- rendering ---------------- */

    function renderConversation() {
        const convo = activeConversation();
        if (!convo || !convo.messages.length) {
            renderWelcome();
            return;
        }

        el.welcome.hidden = true;
        messagesEl.hidden = false;
        messagesEl.innerHTML = "";

        convo.messages.forEach((message) => {
            messagesEl.appendChild(buildMessage(message, convo));
        });

        if (state.sending) {
            messagesEl.appendChild(buildTyping(convo.agent || state.agent));
        }

        scrollToBottom();
    }

    function renderWelcome() {
        messagesEl.hidden = true;
        messagesEl.innerHTML = "";
        el.welcome.hidden = false;
        renderSamples();
    }

    function buildMessage(message, convo) {
        const isUser = message.role === "user";
        const agentKey = message.agent || convo.agent || state.agent;
        const meta = AGENTS[agentKey] || AGENTS.snow;

        const row = document.createElement("div");
        row.className = "msg " + (isUser ? "user" : "assistant");

        const avatar = document.createElement("div");
        avatar.className = "avatar " + (isUser ? "" : agentKey);
        avatar.textContent = isUser ? "You" : meta.letter;

        const body = document.createElement("div");
        body.className = "msg-body";

        const metaRow = document.createElement("div");
        metaRow.className = "msg-meta";
        const name = document.createElement("span");
        name.className = "name";
        name.textContent = isUser ? "You" : meta.label;
        metaRow.appendChild(name);
        if (message.ts) {
            const time = document.createElement("span");
            time.textContent = new Date(message.ts).toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit",
            });
            metaRow.appendChild(time);
        }

        const bubble = document.createElement("div");
        bubble.className = "bubble";
        if (message.error) bubble.classList.add("error");

        if (isUser) {
            bubble.textContent = message.content;
        } else {
            bubble.innerHTML = renderMarkdown(message.content || "");
            const actions = document.createElement("div");
            actions.className = "msg-actions";
            actions.appendChild(buildCopyButton(message.content || ""));
            body.appendChild(metaRow);
            body.appendChild(bubble);
            body.appendChild(actions);
            row.appendChild(avatar);
            row.appendChild(body);
            return row;
        }

        body.appendChild(metaRow);
        body.appendChild(bubble);
        row.appendChild(avatar);
        row.appendChild(body);
        return row;
    }

    function buildCopyButton(text) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "copy-btn";
        btn.textContent = "Copy";
        btn.addEventListener("click", async () => {
            try {
                await navigator.clipboard.writeText(text);
                btn.textContent = "Copied";
            } catch (e) {
                btn.textContent = "Copy failed";
            }
            setTimeout(() => {
                btn.textContent = "Copy";
            }, 1200);
        });
        return btn;
    }

    function buildTyping(agentKey) {
        const meta = AGENTS[agentKey] || AGENTS.snow;
        const row = document.createElement("div");
        row.className = "msg assistant";
        row.dataset.typing = "true";

        const avatar = document.createElement("div");
        avatar.className = "avatar " + (meta.key || "chat");
        avatar.textContent = meta.letter;

        const body = document.createElement("div");
        body.className = "msg-body";
        const metaRow = document.createElement("div");
        metaRow.className = "msg-meta";
        const name = document.createElement("span");
        name.className = "name";
        name.textContent = meta.label;
        metaRow.appendChild(name);

        const typing = document.createElement("div");
        typing.className = "typing";
        typing.innerHTML = "<span></span><span></span><span></span>";

        body.appendChild(metaRow);
        body.appendChild(typing);
        row.appendChild(avatar);
        row.appendChild(body);
        return row;
    }

    function scrollToBottom() {
        requestAnimationFrame(() => {
            el.chat.scrollTop = el.chat.scrollHeight;
        });
    }

    /* ---------------- markdown ---------------- */

    function escapeHtml(text) {
        return String(text)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function inlineFormat(text) {
        return text
            .replace(/`([^`]+)`/g, "<code>$1</code>")
            .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
            .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    }

    function renderMarkdown(markdown) {
        const parts = escapeHtml(markdown).split("```");
        return parts
            .map((part, index) => {
                if (index % 2 === 1) {
                    const code = part.replace(/^[a-zA-Z0-9_+-]*\n/, "");
                    return "<pre><code>" + code.replace(/\n$/, "") + "</code></pre>";
                }
                return renderTextBlocks(part);
            })
            .join("");
    }

    function renderTextBlocks(text) {
        const lines = text.split("\n");
        const out = [];
        let list = null;
        let listType = null;
        let paragraph = [];

        function flushList() {
            if (list) {
                out.push("<" + listType + ">" + list.join("") + "</" + listType + ">");
                list = null;
                listType = null;
            }
        }

        function flushParagraph() {
            if (paragraph.length) {
                out.push("<p>" + inlineFormat(paragraph.join(" ")) + "</p>");
                paragraph = [];
            }
        }

        lines.forEach((raw) => {
            const line = raw.replace(/\s+$/, "");
            const heading = line.match(/^\s*(#{1,3})\s+(.*)$/);
            const ordered = line.match(/^\s*\d+[.)]\s+(.*)$/);
            const bullet = line.match(/^\s*[-*]\s+(.*)$/);

            if (ordered || bullet) {
                flushParagraph();
                const type = ordered ? "ol" : "ul";
                if (listType !== type) {
                    flushList();
                    listType = type;
                    list = [];
                }
                list.push("<li>" + inlineFormat(ordered ? ordered[1] : bullet[1]) + "</li>");
                return;
            }

            flushList();

            if (heading) {
                flushParagraph();
                const level = heading[1].length;
                out.push("<h" + level + ">" + inlineFormat(heading[2]) + "</h" + level + ">");
                return;
            }

            if (!line.trim()) {
                flushParagraph();
                return;
            }

            paragraph.push(line.trim());
        });

        flushList();
        flushParagraph();
        return out.join("");
    }

    /* ---------------- sending ---------------- */

    function newSessionId() {
        // UI-generated session id for new chats. Sent to the backend and stored
        // in DynamoDB. Keep it alphanumeric for AgentCore compatibility.
        if (window.crypto && window.crypto.randomUUID) {
            return window.crypto.randomUUID().replace(/-/g, "");
        }
        if (window.crypto && window.crypto.getRandomValues) {
            const bytes = new Uint8Array(16);
            window.crypto.getRandomValues(bytes);
            return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
        }
        return "s" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
    }

    function ensureConversation(text) {
        if (state.pendingNewChat) {
            state.activeId = null;
            state.pendingNewChat = false;
        }

        let convo = activeConversation();
        if (convo) return convo;

        // UI creates the session id and passes it to the backend for storage.
        const sid = newSessionId();
        convo = {
            id: sid,
            title: (text || "New chat").slice(0, 60),
            agent: state.agent,
            table: state.table,
            sessionId: sid,
            messages: [],
            updatedAt: Date.now(),
        };
        state.conversations.unshift(convo);
        state.activeId = sid;
        return convo;
    }

    async function sendMessage(text) {
        const message = String(text || "").trim();
        if (!message || state.sending) return;

        const convo = ensureConversation(message);
        convo.agent = state.agent;
        convo.table = state.table;
        convo.messages.push({
            role: "user",
            content: message,
            agent: state.agent,
            ts: Date.now(),
        });
        convo.updatedAt = Date.now();

        state.sending = true;
        setComposerBusy(true);
        saveConversations();
        renderHistory();
        renderConversation();

        el.input.value = "";
        resizeInput();
        updateSendState();

        let assistantMessage;
        try {
            const response = await fetchJSON(apiUrl(CHAT_PATH), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    message: message,
                    session_id: convo.sessionId || convo.id,
                    new_session: false,
                    user_id: state.userId,
                    agent: state.agent,
                    table_name: state.table,
                }),
            });

            if (response.session_id) {
                const previousId = convo.id;
                convo.sessionId = response.session_id;
                convo.id = response.session_id;
                if (state.activeId === previousId) state.activeId = response.session_id;
            }
            assistantMessage = {
                role: "assistant",
                content: response.response || "(empty response)",
                agent: state.agent,
                ts: Date.now(),
            };
        } catch (error) {
            assistantMessage = {
                role: "assistant",
                content: error.message || "Request failed.",
                agent: state.agent,
                error: true,
                ts: Date.now(),
            };
        }

        convo.messages.push(assistantMessage);
        convo.updatedAt = Date.now();
        state.sending = false;
        setComposerBusy(false);
        saveConversations();
        renderConversation();
        updateRuntimeStatus(assistantMessage.error ? "error" : "online");

        // Refresh the left-nav history so the new title/order appears.
        if (!assistantMessage.error) loadSessions();
        else renderHistory();
    }

    async function fetchJSON(url, options) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 120000);
        let response;
        try {
            response = await fetch(url, Object.assign({}, options, { signal: controller.signal }));
        } catch (error) {
            clearTimeout(timer);
            throw new Error(
                error.name === "AbortError"
                    ? "The request timed out. Please try again."
                    : "Could not reach the runtime. Check that the server is running."
            );
        }
        clearTimeout(timer);

        const raw = await response.text();
        let data = {};
        try {
            data = raw ? JSON.parse(raw) : {};
        } catch (e) {
            data = { detail: raw };
        }

        if (!response.ok) {
            const detail = data.detail || data.error || "Request failed with status " + response.status;
            throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
        }
        return data;
    }

    function setComposerBusy(busy) {
        el.input.disabled = busy;
        el.sendBtn.disabled = busy || !el.input.value.trim();
        el.tableSelect.disabled = busy;
        if (!busy) el.input.focus();
    }

    function updateSendState() {
        el.sendBtn.disabled = state.sending || !el.input.value.trim();
    }

    /* ---------------- composer ---------------- */

    function resizeInput() {
        el.input.style.height = "auto";
        el.input.style.height = Math.min(el.input.scrollHeight, 190) + "px";
    }

    el.input.addEventListener("input", () => {
        resizeInput();
        updateSendState();
    });

    el.input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            el.form.requestSubmit();
        }
    });

    el.form.addEventListener("submit", (event) => {
        event.preventDefault();
        sendMessage(el.input.value);
    });

    /* ---------------- change quality assessment ---------------- */

    function setChangeTab(tab, focusInput) {
        const next = tab === "risk" ? "risk" : "quality";
        state.changeTab = next;

        [el.changeTabQuality, el.changeTabRisk].forEach((btn) => {
            if (!btn) return;
            const active = btn.dataset.changeTab === next;
            btn.classList.toggle("active", active);
            btn.setAttribute("aria-selected", active ? "true" : "false");
            btn.tabIndex = active ? 0 : -1;
        });

        if (el.changePanelQuality) el.changePanelQuality.hidden = next !== "quality";
        if (el.changePanelRisk) el.changePanelRisk.hidden = next !== "risk";

        if (focusInput) {
            const input = next === "risk" ? el.riskNumber : el.changeNumber;
            if (input) input.focus();
        }
    }

    $$("[data-change-tab]").forEach((btn) => {
        btn.addEventListener("click", () => setChangeTab(btn.dataset.changeTab, true));
        btn.addEventListener("keydown", (event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const next = state.changeTab === "quality" ? "risk" : "quality";
            setChangeTab(next, true);
        });
    });

    function setChangeBusy(busy) {
        state.changeSending = busy;
        el.changeNumber.disabled = busy;
        el.changeSubmit.disabled = busy;
    }

    el.changeForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (state.changeSending) return;

        const changeNumber = el.changeNumber.value.trim();
        if (!changeNumber) return;

        setChangeBusy(true);
        el.changeResult.hidden = true;
        el.changeResult.innerHTML = "";
        el.changeStatus.hidden = false;
        el.changeStatus.className = "change-status loading";
        el.changeStatus.textContent = "Assessing " + changeNumber + "…";

        try {
            const data = await fetchJSON(apiUrl(CHAT_PATH), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    message: changeNumber,
                    agent: "ci_qa",
                }),
            });

            el.changeStatus.hidden = true;
            el.changeResult.hidden = false;
            el.changeResult.innerHTML =
                '<div class="change-result-head">' +
                "<strong>" + escapeHtml(changeNumber) + "</strong>" +
                "<span>Quality assessment</span>" +
                "</div>" +
                '<div class="change-result-body">' +
                renderMarkdown(data.response || "(empty response)") +
                "</div>";
            updateRuntimeStatus("online");
        } catch (error) {
            el.changeStatus.hidden = false;
            el.changeStatus.className = "change-status error";
            el.changeStatus.textContent = error.message || "Request failed.";
            updateRuntimeStatus("error");
        } finally {
            setChangeBusy(false);
        }
    });

    function setRiskBusy(busy) {
        state.riskSending = busy;
        el.riskNumber.disabled = busy;
        el.riskSubmit.disabled = busy;
    }

    function riskAssessmentText(data) {
        if (typeof data === "string") return data;
        if (!data || typeof data !== "object") return String(data || "");

        const keys = [
            "assessment",
            "risk_assessment",
            "riskAssessment",
            "result",
            "response",
            "message",
            "summary",
            "detail",
            "data",
        ];
        for (const key of keys) {
            const value = data[key];
            if (typeof value === "string" && value.trim()) return value;
            if (value && typeof value === "object") {
                return "```json\n" + JSON.stringify(value, null, 2) + "\n```";
            }
        }
        return "```json\n" + JSON.stringify(data, null, 2) + "\n```";
    }

    el.riskForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (state.riskSending) return;

        const changeItem = el.riskNumber.value.trim();
        if (!changeItem) return;

        setRiskBusy(true);
        el.riskResult.hidden = true;
        el.riskResult.innerHTML = "";
        el.riskStatus.hidden = false;
        el.riskStatus.className = "change-status loading";
        el.riskStatus.textContent = "Assessing risk for " + changeItem + "…";

        try {
            const data = await fetchJSON(apiUrl(RISK_PATH), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    change_item_number: changeItem,
                    change_number: changeItem,
                }),
            });

            el.riskStatus.hidden = true;
            el.riskResult.hidden = false;
            el.riskResult.innerHTML =
                '<div class="change-result-head">' +
                "<strong>" + escapeHtml(changeItem) + "</strong>" +
                "<span>Risk assessment</span>" +
                "</div>" +
                '<div class="change-result-body">' +
                renderMarkdown(riskAssessmentText(data) || "(empty response)") +
                "</div>";
            updateRuntimeStatus("online");
        } catch (error) {
            el.riskStatus.hidden = false;
            el.riskStatus.className = "change-status error";
            el.riskStatus.textContent = error.message || "Request failed.";
            updateRuntimeStatus("error");
        } finally {
            setRiskBusy(false);
        }
    });

    function setProblemBusy(busy) {
        state.problemSending = busy;
        el.problemNumber.disabled = busy;
        el.problemSubmit.disabled = busy;
    }

    el.problemForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (state.problemSending) return;

        const problemNumber = el.problemNumber.value.trim();
        if (!problemNumber) return;

        setProblemBusy(true);
        el.problemResult.hidden = true;
        el.problemResult.innerHTML = "";
        el.problemStatus.hidden = false;
        el.problemStatus.className = "change-status loading";
        el.problemStatus.textContent = "Analysing problem " + problemNumber + "…";

        try {
            const data = await fetchJSON(apiUrl(PROBLEM_PATH), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ problem_number: problemNumber }),
            });

            el.problemStatus.hidden = true;
            el.problemResult.hidden = false;
            el.problemResult.innerHTML =
                '<div class="change-result-head">' +
                "<strong>" + escapeHtml(problemNumber) + "</strong>" +
                "<span>Problem RCA</span>" +
                "</div>" +
                '<div class="change-result-body">' +
                renderMarkdown(data.assessment || data.detail || "(empty response)") +
                "</div>";
            updateRuntimeStatus("online");
        } catch (error) {
            el.problemStatus.hidden = false;
            el.problemStatus.className = "change-status error";
            el.problemStatus.textContent = error.message || "Request failed.";
            updateRuntimeStatus("error");
        } finally {
            setProblemBusy(false);
        }
    });

    /* ---------------- monitoring dashboard ---------------- */

    function formatNumber(value) {
        return Number(value || 0).toLocaleString();
    }

    function formatMs(value) {
        const ms = Number(value || 0);
        return ms >= 1000 ? (ms / 1000).toFixed(2) + " s" : ms.toFixed(0) + " ms";
    }

    function formatClock(value) {
        if (!value) return "—";
        const date = new Date(value);
        return isNaN(date.getTime())
            ? "—"
            : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    }

    function statCard(label, value, meta) {
        return '<div class="stat-card">' +
            '<span class="stat-label">' + escapeHtml(label) + "</span>" +
            '<strong class="stat-value">' + escapeHtml(value) + "</strong>" +
            '<span class="stat-meta">' + escapeHtml(meta || "") + "</span>" +
            "</div>";
    }

    function formatMetric(metric) {
        const value = Number(metric.value || 0);
        if (metric.unit === "ms") return formatMs(value);
        if (metric.unit === "%") return value.toFixed(2) + "%";
        if (metric.unit === "score") return value.toFixed(2);
        return formatNumber(value);
    }

    function renderTrend(points) {
        const trend = points || [];
        if (!trend.length) {
            el.dashTrend.innerHTML = '<div class="dash-empty">No trend data yet.</div>';
            return;
        }
        const max = Math.max.apply(null, trend.map((point) => Number(point.requests || 0)).concat([1]));
        el.dashTrend.innerHTML = trend.map((point) => {
            const requests = Number(point.requests || 0);
            const height = Math.max(4, Math.round((requests / max) * 100));
            const pointDate = new Date(point.timestamp);
            const label = isNaN(pointDate.getTime())
                ? ""
                : pointDate.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
            const title = requests + " requests · " + formatMs(point.latency_ms) + " · " + formatNumber(point.tokens) + " tokens";
            return '<div class="trend-bar" title="' + escapeHtml(title) + '">' +
                '<span class="trend-fill" style="height:' + height + '%"></span>' +
                "<small>" + escapeHtml(label) + "</small>" +
                "</div>";
        }).join("");
    }

    function renderAws(aws) {
        const feed = aws || {};
        const simulated = Boolean(feed.simulated);
        const configured = Boolean(feed.configured);
        const label = simulated ? "Simulated" : configured ? "CloudWatch" : "Not configured";
        if (el.dashAwsStatus) {
            el.dashAwsStatus.textContent = feed.region ? label + " · " + feed.region : label;
        }

        const services = feed.services || [];
        if (!services.length) {
            if (el.dashAwsServices) {
                el.dashAwsServices.innerHTML = '<div class="dash-empty">No AWS service metrics available.</div>';
            }
        } else {
            if (el.dashAwsServices) {
                el.dashAwsServices.innerHTML = services.map((service) => {
                    const metrics = (service.metrics || []).map((metric) =>
                        '<div class="aws-metric">' +
                        '<span>' + escapeHtml(metric.label) + "</span>" +
                        "<strong>" + escapeHtml(formatMetric(metric)) + "</strong>" +
                        "</div>"
                    ).join("");
                    return '<div class="aws-card">' +
                        '<div class="aws-card-head"><strong>' + escapeHtml(service.service) + "</strong>" +
                        "<small>" + escapeHtml(service.resource || "") + "</small></div>" +
                        '<div class="aws-metric-grid">' + metrics + "</div>" +
                        "</div>";
                }).join("");
            }
        }

        if (feed.message) {
            if (el.dashAwsMessage) {
                el.dashAwsMessage.hidden = false;
                el.dashAwsMessage.textContent = feed.message;
            }
        } else {
            if (el.dashAwsMessage) {
                el.dashAwsMessage.hidden = true;
                el.dashAwsMessage.textContent = "";
            }
        }
    }

    const DYNATRACE_STATUS_LABELS = {
        healthy: "Healthy",
        degraded: "Degraded",
        unavailable: "Unavailable",
        unconfigured: "Not configured",
        disabled: "Disabled",
    };

    function renderDynatraceFeed(feed, parts) {
        const data = feed || {};
        const status = data.status || "unavailable";
        const statusClass = status === "healthy" ? "good"
            : status === "degraded" || status === "unavailable" ? "bad"
            : "";
        if (parts.status) {
            parts.status.innerHTML =
                '<span class="status-pill ' + statusClass + '">' +
                escapeHtml(DYNATRACE_STATUS_LABELS[status] || status) + "</span>" +
                (data.app_name ? " · " + escapeHtml(data.app_name) : "");
        }


        const kpis = data.kpis || [];
        const extended = data.extended || [];
        const cards = [];

        if (kpis.length) {
            const metrics = kpis.map((kpi) =>
                '<div class="aws-metric">' +
                "<span>" + escapeHtml(kpi.label) + "</span>" +
                "<strong>" + escapeHtml(formatMetric(kpi)) + "</strong>" +
                "</div>"
            ).join("");
            cards.push('<div class="aws-card">' +
                '<div class="aws-card-head"><strong>' + escapeHtml(data.app_name || "Monitored application") + "</strong>" +
                "<small>" + escapeHtml(data.url || "Dynatrace") + "</small></div>" +
                '<div class="aws-metric-grid">' + metrics + "</div>" +
                "</div>");
        }

        if (extended.length) {
            const metrics = extended.map((kpi) =>
                '<div class="aws-metric">' +
                "<span>" + escapeHtml(kpi.label) + "</span>" +
                "<strong>" + escapeHtml(formatMetric(kpi)) + "</strong>" +
                "</div>"
            ).join("");
            cards.push('<div class="aws-card">' +
                '<div class="aws-card-head"><strong>Extended metrics</strong>' +
                "<small>" + escapeHtml(data.app_name || "Dynatrace") + " · last hour</small></div>" +
                '<div class="aws-metric-grid">' + metrics + "</div>" +
                "</div>");
        }

        if (parts.kpis) {
            parts.kpis.innerHTML = cards.length
                ? cards.join("")
                : '<div class="dash-empty">No Dynatrace metrics available.</div>';
        }

        if (data.message && parts.message) {
            parts.message.hidden = false;
            parts.message.textContent = data.message;
        } else if (parts.message) {
            parts.message.hidden = true;
            parts.message.textContent = "";
        }
    }

    function renderDynatrace(feed) {
        renderDynatraceFeed(feed, {
            status: el.dashDynatraceStatus,
            kpis: el.dashDynatraceKpis,
            message: el.dashDynatraceMessage,
        });
    }

    function renderObservability(feed) {
        renderDynatraceFeed(feed, {
            status: el.obsStatus,
            kpis: el.obsKpis,
            message: el.obsMessage,
        });
        el.obsUpdated.textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    }

    function renderObservabilityError(message) {
        el.obsStatus.textContent = "Unavailable";
        el.obsKpis.innerHTML = '<div class="dash-error">' + escapeHtml(message || "Could not load Dynatrace metrics.") + "</div>";
        el.obsMessage.hidden = true;
        el.obsUpdated.textContent = "Update failed";
    }

    async function loadObservability() {
        if (state.observeLoading) {
            state.observePending = true;
            return;
        }
        state.observeLoading = true;
        state.observePending = false;
        el.obsRefresh.disabled = true;
        try {
            const url = apiUrl("/api/monitor/dynatrace?mode=" + encodeURIComponent(state.dashboardMode) + "&_=" + Date.now());
            const data = await fetchJSON(url, { cache: "no-store" });
            if (data.error) throw new Error(data.error);
            renderObservability(data);
            updateRuntimeStatus("online");
        } catch (error) {
            renderObservabilityError(error.message || "Could not load Dynatrace metrics.");
            updateRuntimeStatus("error");
        } finally {
            state.observeLoading = false;
            el.obsRefresh.disabled = false;
            if (state.observePending) {
                state.observePending = false;
                loadObservability();
            }
        }
    }

    function startObserve() {
        stopObserve();
        updateModeButtons();
        loadObservability();
        state.observeTimer = setInterval(loadObservability, 10000);
    }

    function stopObserve() {
        if (state.observeTimer) {
            clearInterval(state.observeTimer);
            state.observeTimer = null;
        }
    }

    function updateModeButtons() {
        const live = state.dashboardMode === "live";
        [el.dashModeDemo, el.obsModeDemo].forEach((btn) => {
            if (btn) btn.hidden = true;
        });
        [el.dashModeLive, el.obsModeLive].forEach((btn) => {
            if (btn) {
                btn.classList.toggle("active", live);
                btn.setAttribute("aria-pressed", String(live));
            }
        });
        el.dashSource.textContent = live ? "Live data" : "Demo data";
        el.dashSource.classList.toggle("live", live);
        el.obsSource.textContent = live ? "Live data" : "Demo data";
        el.obsSource.classList.toggle("live", live);
    }

    function renderDashboard(data) {
        const metrics = data.stats || {};
        const endpoints = data.endpoints || [];
        const recent = data.invocations || [];
        if (data.source === "live" || data.mode === "live") state.dashboardMode = "live";

        const tokenSource = metrics.token_source || (metrics.tokens_estimated === false ? "bedrock" : "estimated");
        const tokenLabel = tokenSource === "bedrock" ? "Bedrock tokens" : tokenSource === "demo" ? "Tokens (demo)" : "Estimated tokens";
        const llmCalls = Number(metrics.llm_calls || 0);
        const tokenMeta = "In " + formatNumber(metrics.input_tokens) + " · Out " + formatNumber(metrics.output_tokens);
        const callsMeta = tokenSource === "bedrock" ? "Exact Bedrock usage" : tokenSource === "demo" ? "Demo data" : "No usage recorded yet";

        el.dashStats.innerHTML = [
            statCard("Agent requests", formatNumber(metrics.total_requests), "Since runtime start"),
            statCard("Bedrock calls", formatNumber(llmCalls), callsMeta),
            statCard(tokenLabel, formatNumber(metrics.total_tokens), tokenMeta),
            statCard("Avg agent latency", formatMs(metrics.avg_latency_ms), "Per invocation"),
            statCard("Error rate", Number(metrics.error_rate || 0).toFixed(2) + "%", "Failed invocations"),
            statCard("Active sessions", formatNumber(metrics.active_sessions), "Recent sessions"),
            statCard("Uptime", data.uptime || "—", "Current process"),
        ].join("");

        el.dashEndpointCount.textContent = endpoints.length + (endpoints.length === 1 ? " endpoint" : " endpoints");
        if (!endpoints.length) {
            el.dashEndpoints.innerHTML = '<tr><td colspan="6"><div class="dash-empty">No API requests recorded yet.</div></td></tr>';
        } else {
            el.dashEndpoints.innerHTML = endpoints.map((endpoint) => {
                const status = endpoint.last_status;
                const statusClass = status >= 400 ? "bad" : status ? "good" : "";
                return "<tr>" +
                    '<td><span class="method-badge ' + escapeHtml(String(endpoint.method || "").toLowerCase()) + '">' + escapeHtml(endpoint.method || "") + "</span>" +
                    '<code class="endpoint-path">' + escapeHtml(endpoint.path || "") + "</code></td>" +
                    "<td>" + formatNumber(endpoint.requests) + "</td>" +
                    "<td>" + formatMs(endpoint.avg_latency_ms) + "</td>" +
                    "<td>" + formatMs(endpoint.p95_latency_ms) + "</td>" +
                    "<td>" + formatNumber(endpoint.errors) + "</td>" +
                    '<td><span class="status-pill ' + statusClass + '">' + escapeHtml(status || "—") + "</span></td>" +
                    "</tr>";
            }).join("");
        }

        el.dashInvocationCount.textContent = recent.length + " recent";
        if (!recent.length) {
            el.dashInvocations.innerHTML = '<div class="dash-empty">No agent invocations yet.</div>';
        } else {
            el.dashInvocations.innerHTML = recent.map((item) => {
                const ok = item.status !== "error";
                return '<div class="invocation-row">' +
                    '<span class="invocation-dot ' + (ok ? "good" : "bad") + '"></span>' +
                    '<div class="invocation-copy">' +
                    '<strong>' + escapeHtml(item.query || "(empty query)") + "</strong>" +
                    '<small>' + escapeHtml(formatClock(item.timestamp)) + " · " + formatNumber(item.tokens) + " tokens" +
                    (item.llm_calls ? " · " + formatNumber(item.llm_calls) + " LLM" : "") + "</small>" +
                    "</div>" +
                    '<span class="invocation-latency">' + formatMs(item.latency * 1000) + "</span>" +
                    "</div>";
            }).join("");
        }

        renderTrend(data.trend || []);
        renderAws(data.aws || {});
        updateModeButtons();
        el.dashUpdated.textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    }

    function renderDashboardError(message) {
        el.dashUpdated.textContent = "Update failed";
        el.dashStats.innerHTML = '<div class="dash-error">' + escapeHtml(message || "Could not load monitoring metrics.") + "</div>";
        el.dashEndpoints.innerHTML = "";
        el.dashInvocations.innerHTML = "";
        el.dashEndpointCount.textContent = "";
        el.dashInvocationCount.textContent = "";
        el.dashTrend.innerHTML = "";
        if (el.dashAwsServices) {
            el.dashAwsServices.innerHTML = "";
        }
        if (el.dashAwsStatus) {
            el.dashAwsStatus.textContent = "Unavailable";
        }
        if (el.dashAwsMessage) {
            el.dashAwsMessage.hidden = true;
        }
    }

    async function loadDashboard() {
        if (state.dashboardLoading) {
            state.dashboardPending = true;
            return;
        }
        state.dashboardLoading = true;
        state.dashboardPending = false;
        el.dashRefresh.disabled = true;
        try {
            const url = apiUrl("/api/monitor/dashboard?mode=" + encodeURIComponent(state.dashboardMode) + "&_=" + Date.now());
            const data = await fetchJSON(url, { cache: "no-store" });
            if (data.error) throw new Error(data.error);
            renderDashboard(data);
            updateRuntimeStatus("online");
        } catch (error) {
            renderDashboardError(error.message || "Could not load monitoring metrics.");
            updateRuntimeStatus("error");
        } finally {
            state.dashboardLoading = false;
            el.dashRefresh.disabled = false;
            if (state.dashboardPending) {
                state.dashboardPending = false;
                loadDashboard();
            }
        }
    }

    function setDashboardMode(mode) {
        state.dashboardMode = mode === "live" ? "live" : "demo";
        safeSet(MONITOR_MODE_KEY, state.dashboardMode);
        updateModeButtons();
        if (state.view === "monitor") loadDashboard();
        if (state.view === "observe") loadObservability();
    }

    function startDashboard() {
        stopDashboard();
        updateModeButtons();
        loadDashboard();
        state.dashboardTimer = setInterval(loadDashboard, 10000);
    }

    function stopDashboard() {
        if (state.dashboardTimer) {
            clearInterval(state.dashboardTimer);
            state.dashboardTimer = null;
        }
    }

    el.dashRefresh.addEventListener("click", loadDashboard);
    el.obsRefresh.addEventListener("click", loadObservability);
    if (el.dashModeDemo) el.dashModeDemo.addEventListener("click", () => setDashboardMode("demo"));
    if (el.dashModeLive) el.dashModeLive.addEventListener("click", () => setDashboardMode("live"));

    function startNewChat() {
        if (state.sending) return;
        setView("chat");

        // New Chat: UI creates the session id and passes it to the backend.
        // The DynamoDB session row is created on the first message.
        const sid = newSessionId();
        const convo = {
            id: sid,
            title: "New chat",
            agent: state.agent,
            table: state.table,
            sessionId: sid,
            messages: [],
            updatedAt: Date.now(),
        };
        state.conversations.unshift(convo);
        state.activeId = sid;
        state.pendingNewChat = false;
        safeSet(ACTIVE_KEY, sid);
        saveConversations();

        renderWelcome();
        renderHistory();
        el.input.value = "";
        resizeInput();
        updateSendState();
        closeSidebar();
        el.input.focus();
    }

    el.newChatBtn.addEventListener("click", startNewChat);
    if (el.railNewChat) el.railNewChat.addEventListener("click", startNewChat);

    /* ---------------- runtime status ---------------- */

    function updateRuntimeStatus(status) {
        el.statusDot.className = "dot " + (status === "online" ? "online" : status === "error" ? "offline" : "");
        el.statusText.textContent =
            status === "online" ? "Runtime online" : status === "error" ? "Last request failed" : "Checking runtime…";
    }

    fetch("/ping", { cache: "no-store" })
        .then((res) => updateRuntimeStatus(res.ok ? "online" : "offline"))
        .catch(() => updateRuntimeStatus("offline"));

    /* ---------------- sidebar ---------------- */

    const SIDEBAR_KEY = "agentcore.sidebar";
    const desktopQuery = window.matchMedia("(min-width: 881px)");

    function sidebarCollapsed() {
        return document.documentElement.getAttribute("data-sidebar") === "collapsed";
    }

    function syncSidebarA11y() {
        const collapsed = sidebarCollapsed() && desktopQuery.matches;
        el.collapseBtn.setAttribute("aria-expanded", String(!collapsed));
        el.expandBtn.setAttribute("aria-expanded", String(!collapsed));
    }

    function setSidebarCollapsed(collapsed) {
        document.documentElement.setAttribute("data-sidebar", collapsed ? "collapsed" : "expanded");
        safeSet(SIDEBAR_KEY, collapsed ? "collapsed" : "expanded");
        if (!desktopQuery.matches) closeSidebar();
        syncSidebarA11y();
    }

    el.collapseBtn.addEventListener("click", (event) => {
        event.stopPropagation();
        setSidebarCollapsed(true);
    });
    el.expandBtn.addEventListener("click", () => setSidebarCollapsed(false));
    el.sidebar.addEventListener("click", (event) => {
        if (event.target.closest(".collapse-btn")) return;
        if (sidebarCollapsed() && desktopQuery.matches) setSidebarCollapsed(false);
    });
    desktopQuery.addEventListener("change", syncSidebarA11y);
    syncSidebarA11y();

    /* ---------------- mobile ---------------- */

    function openSidebar() {
        el.sidebar.classList.add("open");
        el.backdrop.hidden = false;
    }

    function closeSidebar() {
        el.sidebar.classList.remove("open");
        el.backdrop.hidden = true;
    }

    el.menuBtn.addEventListener("click", openSidebar);
    el.closeSidebar.addEventListener("click", closeSidebar);
    el.backdrop.addEventListener("click", closeSidebar);
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") closeSidebar();
    });

    /* ---------------- init ---------------- */

    applyTheme(document.documentElement.getAttribute("data-theme") || "dark");
    renderTableOptions(state.tables, state.defaultTable);
    loadTables();
    setAgent(state.agent, false);
    renderHistory();
    loadSessions();

    if (state.activeId && activeConversation()) {
        renderConversation();
    } else {
        state.activeId = null;
        renderWelcome();
    }

    updateSendState();
    setView("monitor");
})();
