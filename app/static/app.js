(function () {
  "use strict";

  const HISTORY_KEY = "ea-chat-history-v1";
  const THEME_KEY = "ea-theme";
  const state = {
    view: "chat",
    mode: "auto",
    topK: 4,
    depts: [],
    adminProtected: false,
    busy: false,
    history: [],
    lastSqlResult: null,
  };

  // Elements
  const themeToggle = document.getElementById("theme-toggle");
  const statusDot = document.getElementById("status-dot");
  const providerLabel = document.getElementById("provider-label");
  const adminBox = document.getElementById("admin-box");
  const adminKeyInput = document.getElementById("admin-key-input");
  const chatFeed = document.getElementById("chat-feed");
  const emptyState = document.getElementById("empty-state");
  const chatForm = document.getElementById("chat-form");
  const chatInput = document.getElementById("chat-input");
  const sendBtn = document.getElementById("send-btn");
  const clearChatBtn = document.getElementById("clear-chat-btn");
  const schemaList = document.getElementById("schema-list");
  const schemaCount = document.getElementById("schema-count");
  const sqlEditor = document.getElementById("sql-editor");
  const sqlRunBtn = document.getElementById("sql-run-btn");
  const sqlOutput = document.getElementById("sql-output");
  const docTableBody = document.getElementById("doc-table-body");
  const docCountTag = document.getElementById("doc-count-tag");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("doc-file-input");
  const uploadDept = document.getElementById("upload-dept");
  const uploadStatus = document.getElementById("upload-status");
  const evalRunBtn = document.getElementById("eval-run-btn");
  const evalPanel = document.getElementById("eval-panel");

  function adminHeaders() {
    const key = sessionStorage.getItem("admin_key") || "";
    return key ? { "X-Admin-Key": key } : {};
  }

  // Animated theme toggle (View Transitions circular reveal + fallback)
  function applyTheme(next) {
    document.documentElement.setAttribute("data-theme", next);
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = next;
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch (_) {}
  }

  themeToggle.addEventListener("click", (e) => {
    const current = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
    const next = current === "dark" ? "light" : "dark";
    const rect = themeToggle.getBoundingClientRect();
    const x = e.clientX || rect.left + rect.width / 2;
    const y = e.clientY || rect.top + rect.height / 2;
    const maxR = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));

    document.documentElement.style.setProperty("--theme-x", `${x}px`);
    document.documentElement.style.setProperty("--theme-y", `${y}px`);
    document.documentElement.style.setProperty("--theme-r", `${Math.ceil(maxR)}px`);

    const prefersReduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (typeof document.startViewTransition === "function" && !prefersReduced) {
      document.startViewTransition(() => applyTheme(next));
    } else {
      applyTheme(next);
    }
  });

  // Navigation
  function switchView(view) {
    state.view = view;
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === view);
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${view}`);
    });
    if (view === "sql" && !schemaList.childElementCount) loadSchema();
    if (view === "kb") loadDocuments();
  }

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  // Admin key persistence (session only)
  if (adminKeyInput) {
    adminKeyInput.addEventListener("input", () => {
      sessionStorage.setItem("admin_key", adminKeyInput.value);
    });
  }

  // Mode & Top-K segmented controls
  document.querySelectorAll('#view-chat .seg:not(.seg-compact) .seg-btn').forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll('#view-chat .seg:not(.seg-compact) .seg-btn').forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.mode = btn.dataset.mode || "auto";
    });
  });

  document.querySelectorAll("#topk-seg .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#topk-seg .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.topK = Number(btn.dataset.k || 4);
    });
  });

  // Department ACL filters
  document.querySelectorAll("#dept-filters .chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dept = btn.dataset.dept;
      if (dept === "all") {
        state.depts = [];
        document.querySelectorAll("#dept-filters .chip-btn").forEach((b) => b.classList.toggle("active", b.dataset.dept === "all"));
        return;
      }
      document.querySelector('#dept-filters .chip-btn[data-dept="all"]').classList.remove("active");
      btn.classList.toggle("active");
      const active = Array.from(document.querySelectorAll("#dept-filters .chip-btn.active"))
        .map((b) => b.dataset.dept)
        .filter((d) => d && d !== "all");
      state.depts = active;
      if (active.length === 0) {
        document.querySelector('#dept-filters .chip-btn[data-dept="all"]').classList.add("active");
      }
    });
  });

  // Helpers
  function copyText(text, btn) {
    navigator.clipboard.writeText(text).then(() => {
      const prev = btn.textContent;
      btn.textContent = "کپی شد";
      setTimeout(() => { btn.textContent = prev; }, 1200);
    }).catch(() => {});
  }

  function downloadCsv(columns, rows, filename) {
    const esc = (v) => {
      const s = v === null || v === undefined ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [columns.map(esc).join(",")];
    for (const r of rows) {
      lines.push(columns.map((c) => esc(r[c])).join(","));
    }
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  function detectChartable(columns, rows) {
    if (!rows || rows.length < 2 || !columns || columns.length < 2) return null;
    const labelCol = columns.find((c) => typeof rows[0][c] === "string") || columns[0];
    const numCol = columns.find((c) => c !== labelCol && typeof rows[0][c] === "number");
    if (!numCol) return null;
    return { labelCol, numCol };
  }

  function renderBarChart(canvas, rows, labelCol, numCol) {
    const slice = rows.slice(0, 10);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const W = canvas.clientWidth || 640;
    const H = canvas.clientHeight || 196;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);

    const cs = getComputedStyle(document.documentElement);
    const accent = cs.getPropertyValue("--accent").trim() || "#38bdf8";
    const muted = cs.getPropertyValue("--muted").trim() || "#85858b";
    const hairline = cs.getPropertyValue("--hairline").trim() || "rgba(255,255,255,0.08)";

    const vals = slice.map((r) => Number(r[numCol]) || 0);
    const maxV = Math.max(1, ...vals);
    const pad = { top: 18, right: 20, bottom: 42, left: 64 };
    const cw = W - pad.left - pad.right;
    const ch = H - pad.top - pad.bottom;

    ctx.clearRect(0, 0, W, H);
    ctx.font = '11px "Geist Mono", monospace';
    ctx.strokeStyle = hairline;
    ctx.fillStyle = muted;
    ctx.lineWidth = 1;

    for (let i = 0; i <= 3; i++) {
      const y = pad.top + (ch * i) / 3;
      const v = Math.round(maxV * (1 - i / 3));
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(W - pad.right, y);
      ctx.stroke();
      ctx.textAlign = "right";
      ctx.fillText(v.toLocaleString("en-US"), pad.left - 8, y + 4);
    }

    const gap = Math.max(8, cw / slice.length * 0.28);
    const bw = Math.max(10, (cw - gap * (slice.length + 1)) / slice.length);
    slice.forEach((r, idx) => {
      const v = vals[idx];
      const bh = Math.max(2, (v / maxV) * ch);
      const x = pad.left + gap + idx * (bw + gap);
      const y = pad.top + ch - bh;
      ctx.fillStyle = idx === 0 ? accent : muted;
      ctx.globalAlpha = idx === 0 ? 1 : 0.45;
      ctx.beginPath();
      ctx.roundRect(x, y, bw, bh, [4, 4, 0, 0]);
      ctx.fill();
      ctx.globalAlpha = 1;

      const rawLabel = String(r[labelCol] ?? "");
      const short = rawLabel.length > 10 ? rawLabel.slice(0, 10) + "…" : rawLabel;
      ctx.fillStyle = muted;
      ctx.textAlign = "center";
      ctx.fillText(short, x + bw / 2, H - 14);
    });
  }

  function buildResultTable(columns, rows) {
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    const table = document.createElement("table");
    table.className = "data-table";

    const thead = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const c of columns) {
      const th = document.createElement("th");
      th.className = "ltr";
      th.textContent = c;
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (const r of rows.slice(0, 40)) {
      const tr = document.createElement("tr");
      for (const c of columns) {
        const td = document.createElement("td");
        const val = r[c];
        if (typeof val === "number") {
          td.className = "num";
          td.textContent = val.toLocaleString("en-US");
        } else {
          td.textContent = val ?? "";
        }
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function buildSqlEvidence(payload) {
    const box = document.createElement("div");
    box.className = "evidence";

    const head = document.createElement("div");
    head.className = "evidence-head";

    const tag = document.createElement("span");
    tag.className = "route-tag";
    const dot = document.createElement("span");
    dot.className = "dot dot-sql";
    const label = document.createElement("span");
    label.textContent = `SQL (${payload.row_count})`;
    tag.append(dot, label);

    const actions = document.createElement("div");
    actions.className = "msg-actions";

    const copyBtn = document.createElement("button");
    copyBtn.className = "mini-btn";
    copyBtn.type = "button";
    copyBtn.textContent = "کپی SQL";
    copyBtn.addEventListener("click", () => copyText(payload.sql || payload.sanitized_sql || "", copyBtn));
    actions.appendChild(copyBtn);

    const cols = payload.columns || [];
    const rows = payload.rows || [];
    const sqlText = payload.sql || payload.sanitized_sql || "";
    const chartMeta = detectChartable(cols, rows);
    let viewMode = "table";
    let bodySlot = null;

    if (rows.length > 0 && cols.length > 0) {
      const csvBtn = document.createElement("button");
      csvBtn.className = "mini-btn";
      csvBtn.type = "button";
      csvBtn.textContent = "CSV";
      csvBtn.addEventListener("click", () => downloadCsv(cols, rows, "query_result.csv"));
      actions.appendChild(csvBtn);

      if (chartMeta) {
        const toggleBtn = document.createElement("button");
        toggleBtn.className = "mini-btn";
        toggleBtn.type = "button";
        toggleBtn.textContent = "نمودار";
        toggleBtn.addEventListener("click", () => {
          viewMode = viewMode === "table" ? "chart" : "table";
          toggleBtn.textContent = viewMode === "table" ? "نمودار" : "جدول";
          renderSlot();
        });
        actions.appendChild(toggleBtn);
      }
    }

    head.append(tag, actions);
    box.appendChild(head);

    const pre = document.createElement("pre");
    pre.className = "sql-pre";
    pre.textContent = sqlText;
    box.appendChild(pre);

    function renderSlot() {
      if (bodySlot) bodySlot.remove();
      if (!rows.length || !cols.length) return;
      if (viewMode === "chart" && chartMeta) {
        const cb = document.createElement("div");
        cb.className = "chart-box";
        const cv = document.createElement("canvas");
        cb.appendChild(cv);
        bodySlot = cb;
        box.appendChild(cb);
        requestAnimationFrame(() => renderBarChart(cv, rows, chartMeta.labelCol, chartMeta.numCol));
      } else {
        bodySlot = buildResultTable(cols, rows);
        box.appendChild(bodySlot);
      }
    }
    renderSlot();
    return box;
  }

  function buildRagEvidence(sources) {
    const box = document.createElement("div");
    box.className = "evidence";

    const head = document.createElement("div");
    head.className = "evidence-head";
    const tag = document.createElement("span");
    tag.className = "route-tag";
    const dot = document.createElement("span");
    dot.className = "dot dot-rag";
    const txt = document.createElement("span");
    txt.textContent = `منابع (${sources.length})`;
    tag.append(dot, txt);
    head.appendChild(tag);
    box.appendChild(head);

    const list = document.createElement("div");
    list.className = "source-list";
    const maxRrf = Math.max(0.0001, ...sources.map((s) => Number(s.rrf_score) || 0));

    for (const s of sources) {
      const card = document.createElement("div");
      card.className = "source-card";

      const top = document.createElement("div");
      top.className = "source-top";

      const name = document.createElement("span");
      name.className = "mono ltr";
      name.style.fontSize = "12.5px";
      name.style.fontWeight = "500";
      name.textContent = `${s.filename} · ${s.department || "public"}`;

      const scores = document.createElement("div");
      scores.className = "source-scores";
      scores.textContent = `RRF ${Number(s.rrf_score || 0).toFixed(4)} · BM25 ${Number(s.bm25_score || 0).toFixed(2)} · Vec ${Number(s.dense_score || 0).toFixed(2)}`;

      top.append(name, scores);

      const track = document.createElement("div");
      track.className = "score-bar-track";
      const fill = document.createElement("div");
      fill.className = "score-bar-fill";
      fill.style.width = `${Math.max(8, Math.round(((Number(s.rrf_score) || 0) / maxRrf) * 100))}%`;
      track.appendChild(fill);

      const snippet = document.createElement("div");
      snippet.className = "source-snippet";
      snippet.textContent = s.text || "";

      card.append(top, track, snippet);
      list.appendChild(card);
    }
    box.appendChild(list);
    return box;
  }

  function renderMessage(entry) {
    emptyState.style.display = "none";
    const wrap = document.createElement("div");
    wrap.className = "msg";

    if (entry.role === "user") {
      wrap.classList.add("msg-user");
      const b = document.createElement("div");
      b.className = "msg-user-bubble";
      b.textContent = entry.text;
      wrap.appendChild(b);
    } else {
      wrap.classList.add("msg-assistant");
      const head = document.createElement("div");
      head.className = "msg-head";

      const meta = document.createElement("div");
      meta.className = "msg-meta";
      const p = entry.payload || {};
      const route = document.createElement("span");
      route.className = "route-tag";
      const dot = document.createElement("span");
      dot.className = `dot ${p.mode === "sql" ? "dot-sql" : p.error ? "dot-warn" : "dot-rag"}`;
      const rt = document.createElement("span");
      rt.textContent = p.mode === "sql" ? "SQL Guard" : p.error ? "خطا" : "Hybrid RAG";
      route.append(dot, rt);
      meta.appendChild(route);

      if (p.provider) {
        const prov = document.createElement("span");
        prov.className = "mono muted";
        prov.style.fontSize = "12px";
        prov.textContent = p.provider;
        meta.appendChild(prov);
      }

      const actions = document.createElement("div");
      actions.className = "msg-actions";
      const copyBtn = document.createElement("button");
      copyBtn.className = "mini-btn";
      copyBtn.type = "button";
      copyBtn.textContent = "کپی";
      copyBtn.addEventListener("click", () => copyText(entry.text, copyBtn));
      actions.appendChild(copyBtn);

      head.append(meta, actions);
      wrap.appendChild(head);

      const body = document.createElement("div");
      body.className = "msg-body";
      body.textContent = entry.text;
      wrap.appendChild(body);

      if (p.mode === "sql" && p.sql) {
        wrap.appendChild(buildSqlEvidence(p));
      } else if (p.mode === "rag" && Array.isArray(p.sources) && p.sources.length > 0) {
        wrap.appendChild(buildRagEvidence(p.sources));
      }
    }

    chatFeed.appendChild(wrap);
    chatFeed.scrollTop = chatFeed.scrollHeight;
    return wrap;
  }

  function saveHistory() {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(state.history.slice(-30)));
    } catch (_) {}
  }

  function loadHistory() {
    try {
      const raw = localStorage.getItem(HISTORY_KEY);
      if (!raw) return;
      const items = JSON.parse(raw);
      if (!Array.isArray(items) || !items.length) return;
      state.history = items;
      for (const entry of items) renderMessage(entry);
    } catch (_) {}
  }

  clearChatBtn.addEventListener("click", () => {
    state.history = [];
    try { localStorage.removeItem(HISTORY_KEY); } catch (_) {}
    Array.from(chatFeed.children).forEach((el) => {
      if (el !== emptyState) el.remove();
    });
    emptyState.style.display = "grid";
  });

  async function sendQuestion(question, forceMode = null) {
    const q = (question || "").trim();
    if (!q || state.busy) return;
    state.busy = true;
    sendBtn.disabled = true;

    const userEntry = { role: "user", text: q };
    state.history.push(userEntry);
    renderMessage(userEntry);
    saveHistory();

    const loading = document.createElement("div");
    loading.className = "msg msg-assistant";
    const lt = document.createElement("div");
    lt.className = "loading-line";
    lt.textContent = "در حال پردازش...";
    loading.appendChild(lt);
    chatFeed.appendChild(loading);
    chatFeed.scrollTop = chatFeed.scrollHeight;

    try {
      const body = {
        question: q,
        mode: forceMode || state.mode,
        top_k: state.topK,
      };
      if (state.depts.length > 0) body.allowed_departments = state.depts;

      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      loading.remove();

      const assistantEntry = !res.ok
        ? { role: "assistant", text: data.detail || "خطا در پردازش پرسش", payload: { error: true } }
        : { role: "assistant", text: data.answer || "", payload: data };
      state.history.push(assistantEntry);
      renderMessage(assistantEntry);
      saveHistory();
    } catch (_) {
      loading.remove();
      const errEntry = { role: "assistant", text: "خطا در ارتباط با سرور", payload: { error: true } };
      state.history.push(errEntry);
      renderMessage(errEntry);
      saveHistory();
    } finally {
      state.busy = false;
      sendBtn.disabled = false;
      chatInput.focus();
    }
  }

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = chatInput.value;
    chatInput.value = "";
    sendQuestion(q);
  });

  document.querySelectorAll(".starter-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendQuestion(btn.dataset.q || "", btn.dataset.m || null);
    });
  });

  // Health
  async function loadHealth() {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) return;
      const d = await res.json();
      const prov = d.provider || "mock";
      const model = d.model ? ` · ${d.model}` : "";
      providerLabel.textContent = `${prov}${model}`;
      statusDot.classList.toggle("live", prov !== "mock");
      state.adminProtected = Boolean(d.admin_protected);
      if (adminBox) adminBox.hidden = !state.adminProtected;
      if (state.adminProtected && adminKeyInput) {
        adminKeyInput.value = sessionStorage.getItem("admin_key") || "";
      }
      const dt = document.getElementById("sql-dialect-tag");
      if (dt && d.sql_dialect) {
        dt.replaceChildren();
        const dot = document.createElement("span");
        dot.className = "dot dot-sql";
        const tx = document.createElement("span");
        tx.textContent = `${d.sql_dialect} · read-only`;
        dt.append(dot, tx);
      }
    } catch (_) {}
  }

  // SQL Lab
  async function loadSchema() {
    try {
      const res = await fetch("/api/schema");
      if (!res.ok) return;
      const data = await res.json();
      schemaList.replaceChildren();
      const tables = data.tables || [];
      schemaCount.textContent = String(tables.length);

      for (const tbl of tables) {
        const card = document.createElement("div");
        card.className = "table-card";

        const head = document.createElement("button");
        head.type = "button";
        head.className = "table-card-head";
        const n = document.createElement("span");
        n.textContent = tbl.name;
        const c = document.createElement("span");
        c.className = "muted";
        c.textContent = `${tbl.row_count} rows`;
        head.append(n, c);
        head.addEventListener("click", () => {
          sqlEditor.value = `SELECT * FROM ${tbl.name} LIMIT 20;`;
          executeSql();
        });

        const cols = document.createElement("div");
        cols.className = "col-list";
        for (const col of tbl.columns || []) {
          const row = document.createElement("div");
          row.className = "col-row";
          const cn = document.createElement("span");
          cn.textContent = col.pk ? `${col.name} (PK)` : col.name;
          const ct = document.createElement("span");
          ct.className = "muted";
          ct.textContent = col.type;
          row.append(cn, ct);
          cols.appendChild(row);
        }

        card.append(head, cols);
        schemaList.appendChild(card);
      }
    } catch (_) {}
  }

  async function executeSql() {
    const sql = sqlEditor.value.trim();
    if (!sql) return;
    sqlRunBtn.disabled = true;
    sqlOutput.replaceChildren();
    try {
      const res = await fetch("/api/sql/execute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sql }),
      });
      const data = await res.json();
      if (!res.ok) {
        const err = document.createElement("div");
        err.className = "error-box";
        err.textContent = `SQL Guard: ${data.detail || "Rejected"}`;
        sqlOutput.appendChild(err);
      } else {
        sqlOutput.appendChild(buildSqlEvidence({
          sql: data.sanitized_sql,
          columns: data.columns,
          rows: data.rows,
          row_count: data.row_count,
        }));
      }
    } catch (_) {
      const err = document.createElement("div");
      err.className = "error-box";
      err.textContent = "خطا در ارتباط با سرور";
      sqlOutput.appendChild(err);
    } finally {
      sqlRunBtn.disabled = false;
    }
  }

  sqlRunBtn.addEventListener("click", executeSql);
  sqlEditor.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      executeSql();
    }
  });

  document.querySelectorAll('#view-sql .quick-row .chip-btn').forEach((btn) => {
    btn.addEventListener("click", () => {
      sqlEditor.value = btn.dataset.sql || "";
      executeSql();
    });
  });

  // Knowledge Base & Eval
  async function loadDocuments() {
    try {
      const res = await fetch("/api/documents");
      if (!res.ok) return;
      const data = await res.json();
      const docs = data.documents || [];
      docCountTag.textContent = String(docs.length);
      docTableBody.replaceChildren();

      for (const doc of docs) {
        const tr = document.createElement("tr");

        const tdFile = document.createElement("td");
        tdFile.className = "mono ltr";
        tdFile.style.color = "var(--text)";
        tdFile.textContent = doc.filename;

        const tdDept = document.createElement("td");
        tdDept.className = "mono";
        tdDept.textContent = doc.department || "public";

        const tdChunks = document.createElement("td");
        tdChunks.className = "num";
        tdChunks.textContent = String(doc.chunk_count ?? 0);

        const tdHash = document.createElement("td");
        tdHash.className = "mono ltr muted";
        tdHash.textContent = String(doc.content_hash || "").slice(0, 10);

        const tdDel = document.createElement("td");
        const btn = document.createElement("button");
        btn.className = "del-btn";
        btn.type = "button";
        btn.title = "حذف";
        btn.setAttribute("aria-label", `حذف ${doc.filename}`);
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("width", "15");
        svg.setAttribute("height", "15");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "1.5");
        const p1 = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
        p1.setAttribute("points", "3 6 5 6 21 6");
        const p2 = document.createElementNS("http://www.w3.org/2000/svg", "path");
        p2.setAttribute("d", "M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6");
        svg.append(p1, p2);
        btn.appendChild(svg);
        btn.addEventListener("click", async () => {
          if (!window.confirm(`حذف «${doc.filename}»؟`)) return;
          const del = await fetch(`/api/documents/${encodeURIComponent(doc.doc_id)}`, {
            method: "DELETE",
            headers: adminHeaders(),
          });
          if (del.status === 403) {
            uploadStatus.textContent = "دسترسی ادمین لازم است";
            return;
          }
          uploadStatus.textContent = "";
          loadDocuments();
        });
        tdDel.appendChild(btn);

        tr.append(tdFile, tdDept, tdChunks, tdHash, tdDel);
        docTableBody.appendChild(tr);
      }
    } catch (_) {}
  }

  async function uploadFile(file) {
    if (!file) return;
    uploadStatus.textContent = `در حال ایندکس ${file.name}...`;
    const form = new FormData();
    form.append("file", file);
    form.append("department", uploadDept.value || "public");
    try {
      const res = await fetch("/api/documents/upload", {
        method: "POST",
        headers: adminHeaders(),
        body: form,
      });
      if (res.ok) {
        const d = await res.json();
        uploadStatus.textContent = `${d.filename} (${d.chunk_count} چانک)`;
        loadDocuments();
      } else if (res.status === 403) {
        uploadStatus.textContent = "دسترسی ادمین لازم است";
      } else {
        const err = await res.json().catch(() => ({}));
        uploadStatus.textContent = err.detail || "خطا در آپلود فایل";
      }
    } catch (_) {
      uploadStatus.textContent = "خطا در ارتباط با سرور";
    }
  }

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => {
    const f = fileInput.files && fileInput.files[0];
    uploadFile(f);
    fileInput.value = "";
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    uploadFile(f);
  });

  evalRunBtn.addEventListener("click", async () => {
    evalRunBtn.disabled = true;
    evalPanel.replaceChildren();
    const loading = document.createElement("span");
    loading.className = "muted";
    loading.textContent = "در حال محاسبه...";
    evalPanel.appendChild(loading);
    try {
      const res = await fetch("/api/eval?top_k=5");
      const data = await res.json();
      evalPanel.replaceChildren();
      const results = data.results || {};
      const order = ["hybrid_rrf", "bm25_only", "vector_only"];
      for (const key of order) {
        const m = results[key];
        if (!m) continue;
        const row = document.createElement("div");
        row.className = "eval-row";

        const name = document.createElement("span");
        name.className = "mono";
        name.style.color = "var(--text)";
        name.textContent = key;

        const track = document.createElement("div");
        track.className = "eval-bar-track";
        const fill = document.createElement("div");
        fill.className = `eval-bar-fill ${key === "hybrid_rrf" ? "lead" : ""}`;
        fill.style.width = `${Math.round((Number(m.mrr) || 0) * 100)}%`;
        track.appendChild(fill);

        const rec = document.createElement("span");
        rec.className = "num";
        rec.textContent = `R@5 ${Math.round((Number(m.recall_at_k) || 0) * 100)}%`;

        const mrr = document.createElement("span");
        mrr.className = "num";
        mrr.textContent = `MRR ${Number(m.mrr || 0).toFixed(3)}`;

        const lat = document.createElement("span");
        lat.className = "num muted";
        lat.textContent = `${Number(m.avg_latency_ms || 0).toFixed(1)} ms`;

        row.append(name, track, rec, mrr, lat);
        evalPanel.appendChild(row);
      }
    } catch (_) {
      evalPanel.textContent = "خطا در اجرای ارزیابی";
    } finally {
      evalRunBtn.disabled = false;
    }
  });

  // Init
  loadHistory();
  loadHealth();
  loadDocuments();
})();
