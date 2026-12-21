(function () {
  "use strict";

  let currentMode = "auto";
  const docListEl = document.getElementById("doc-list");
  const providerBadgeEl = document.getElementById("provider-badge");
  const chatFeedEl = document.getElementById("chat-feed");
  const chatFormEl = document.getElementById("chat-form");
  const chatInputEl = document.getElementById("chat-input");
  const uploadBtnEl = document.getElementById("upload-btn");
  const fileInputEl = document.getElementById("doc-file-input");
  const themeToggleEl = document.getElementById("theme-toggle");
  const adminKeyInputEl = document.getElementById("admin-key-input");

  if (adminKeyInputEl) {
    adminKeyInputEl.addEventListener("input", () => {
      sessionStorage.setItem("admin_key", adminKeyInputEl.value);
    });
  }

  function adminHeaders() {
    const key = sessionStorage.getItem("admin_key") || "";
    return key ? { "X-Admin-Key": key } : {};
  }

  themeToggleEl.addEventListener("click", () => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
  });

  document.querySelectorAll(".pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      currentMode = btn.getAttribute("data-mode") || "auto";
    });
  });

  async function loadHealth() {
    try {
      const res = await fetch("/api/health");
      if (res.ok) {
        const data = await res.json();
        providerBadgeEl.textContent = data.provider || "mock";
        if (adminKeyInputEl && data.admin_protected) {
          adminKeyInputEl.hidden = false;
          adminKeyInputEl.value = sessionStorage.getItem("admin_key") || "";
        }
      }
    } catch (_) {}
  }

  async function loadDocuments() {
    try {
      const res = await fetch("/api/documents");
      if (!res.ok) return;
      const data = await res.json();
      docListEl.replaceChildren();
      for (const doc of data.documents || []) {
        const li = document.createElement("li");
        li.className = "doc-item";

        const nameSpan = document.createElement("span");
        nameSpan.className = "doc-name";
        nameSpan.textContent = doc.filename;

        const delBtn = document.createElement("button");
        delBtn.className = "del-btn";
        delBtn.type = "button";
        delBtn.textContent = "✕";
        delBtn.addEventListener("click", async () => {
          if (!window.confirm(`حذف «${doc.filename}»؟`)) return;
          const res = await fetch(`/api/documents/${encodeURIComponent(doc.doc_id)}`, {
            method: "DELETE",
            headers: adminHeaders(),
          });
          if (res.status === 403) {
            appendMessage("assistant", "دسترسی ادمین لازم است");
            return;
          }
          loadDocuments();
        });

        li.append(nameSpan, delBtn);
        docListEl.appendChild(li);
      }
    } catch (_) {}
  }

  uploadBtnEl.addEventListener("click", () => fileInputEl.click());
  fileInputEl.addEventListener("change", async () => {
    const file = fileInputEl.files && fileInputEl.files[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/documents/upload", {
      method: "POST",
      headers: adminHeaders(),
      body: form,
    });
    fileInputEl.value = "";
    if (res.ok) {
      loadDocuments();
    } else if (res.status === 403) {
      appendMessage("assistant", "دسترسی ادمین لازم است");
    } else {
      const err = await res.json().catch(() => ({}));
      appendMessage("assistant", err.detail || "خطا در آپلود فایل");
    }
  });

  function appendMessage(role, text, payload = null) {
    const box = document.createElement("div");
    box.className = `msg ${role}`;

    const body = document.createElement("div");
    body.textContent = text;
    box.appendChild(body);

    if (payload && payload.mode === "sql" && payload.sql) {
      const details = document.createElement("details");
      details.className = "evidence-box";
      const summary = document.createElement("summary");
      summary.textContent = `SQL (${payload.row_count})`;
      details.appendChild(summary);

      const pre = document.createElement("pre");
      pre.className = "sql-code";
      pre.textContent = payload.sql;
      details.appendChild(pre);

      if (payload.rows && payload.rows.length > 0 && payload.columns) {
        const wrap = document.createElement("div");
        wrap.className = "table-wrap";
        const table = document.createElement("table");
        table.className = "result-table";

        const thead = document.createElement("thead");
        const headTr = document.createElement("tr");
        for (const col of payload.columns) {
          const th = document.createElement("th");
          th.textContent = col;
          headTr.appendChild(th);
        }
        thead.appendChild(headTr);
        table.appendChild(thead);

        const tbody = document.createElement("tbody");
        for (const row of payload.rows.slice(0, 20)) {
          const tr = document.createElement("tr");
          for (const col of payload.columns) {
            const td = document.createElement("td");
            td.textContent = row[col] ?? "";
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        details.appendChild(wrap);
      }
      box.appendChild(details);
    } else if (payload && payload.mode === "rag" && payload.sources && payload.sources.length > 0) {
      const details = document.createElement("details");
      details.className = "evidence-box";
      const summary = document.createElement("summary");
      summary.textContent = `منابع (${payload.sources.length})`;
      details.appendChild(summary);

      for (const src of payload.sources) {
        const item = document.createElement("div");
        item.className = "source-item";
        const title = document.createElement("strong");
        title.textContent = `${src.filename} (RRF: ${src.rrf_score})`;
        const snippet = document.createElement("div");
        snippet.textContent = src.text;
        item.append(title, snippet);
        details.appendChild(item);
      }
      box.appendChild(details);
    }

    chatFeedEl.appendChild(box);
    chatFeedEl.scrollTop = chatFeedEl.scrollHeight;
  }

  chatFormEl.addEventListener("submit", async (e) => {
    e.preventDefault();
    const question = chatInputEl.value.trim();
    if (!question) return;
    chatInputEl.value = "";
    appendMessage("user", question);

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, mode: currentMode, top_k: 4 }),
      });
      const data = await res.json();
      if (!res.ok) {
        appendMessage("assistant", data.detail || "خطا در پردازش پرسش");
      } else {
        appendMessage("assistant", data.answer, data);
      }
    } catch (_) {
      appendMessage("assistant", "خطا در ارتباط با سرور");
    }
  });

  loadHealth();
  loadDocuments();
})();
