// Lightweight API client, Session Token Auth & UI helpers
window.EcomAPI = {
  AUTH_TOKEN_KEY: "ecom_auth_token",

  getToken() {
    try { return localStorage.getItem(this.AUTH_TOKEN_KEY) || ""; } catch { return ""; }
  },
  setToken(token) {
    try {
      if (token) localStorage.setItem(this.AUTH_TOKEN_KEY, token);
      else localStorage.removeItem(this.AUTH_TOKEN_KEY);
    } catch {}
  },
  clearToken() {
    this.setToken("");
  },

  async request(url, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    const token = this.getToken();
    if (token && !headers.Authorization) {
      headers.Authorization = `Bearer ${token}`;
    }
    const resp = await fetch(url, Object.assign({}, options, { headers }));
    const text = await resp.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
    if (!resp.ok) {
      if (resp.status === 401 && !String(url).startsWith("/api/auth/login") && !String(url).startsWith("/api/auth/register")) {
        this.clearToken();
        if (typeof window.onAuthExpired === "function") {
          window.onAuthExpired();
        }
      }
      const msg = data.detail || data.message || `HTTP ${resp.status}`;
      const err = new Error(msg);
      err.status = resp.status;
      throw err;
    }
    return data;
  },
  get(url, headers = {}) {
    return this.request(url, { method: "GET", headers });
  },
  post(url, body = {}, headers = {}) {
    return this.request(url, { method: "POST", body: JSON.stringify(body), headers });
  },
  put(url, body = {}, headers = {}) {
    return this.request(url, { method: "PUT", body: JSON.stringify(body), headers });
  },
  del(url, headers = {}) {
    return this.request(url, { method: "DELETE", headers });
  },
  toast(message, type = "info") {
    const root = document.getElementById("toast-root");
    if (!root) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    root.appendChild(el);
    setTimeout(() => { el.remove(); }, 3600);
  },
  esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  },
  badge(text, variant = "neutral") {
    return `<span class="badge badge-${variant}">${this.esc(text)}</span>`;
  },
  // Clean XSS-safe Markdown -> styled HTML renderer (headings, tables, lists, bold, inline code)
  renderMarkdown(md) {
    if (!md) return "";
    const esc = (s) => this.esc(s);
    const fmtInline = (line) => {
      let s = esc(line);
      s = s.replace(/`([^`]+)`/g, '<code class="md-code">$1</code>');
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      return s;
    };

    const lines = String(md).replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) { i++; continue; }

      // Fenced code block
      if (trimmed.startsWith("```")) {
        const codeLines = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i++;
        }
        i++;
        out.push(`<pre class="code-block">${esc(codeLines.join("\n"))}</pre>`);
        continue;
      }

      // Headings
      const hm = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (hm) {
        const lvl = hm[1].length;
        out.push(`<h${lvl + 1} class="md-h md-h${lvl}">${fmtInline(hm[2])}</h${lvl + 1}>`);
        i++;
        continue;
      }

      // Markdown table
      if (trimmed.startsWith("|") && i + 1 < lines.length && /^\|\s*[-:]+/.test(lines[i + 1].trim())) {
        const parseRow = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => c.trim());
        const headers = parseRow(trimmed);
        i += 2; // skip header + separator
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          rows.push(parseRow(lines[i]));
          i++;
        }
        const badgeCell = (val) => {
          if (val === "completed") return this.badge("已完成", "success");
          if (val === "aborted") return this.badge("已终止", "danger");
          if (val === "skipped") return this.badge("已跳过", "neutral");
          if (val === "failed") return this.badge("异常降级", "warning");
          if (val === "High") return this.badge("High 高", "success");
          if (val === "Medium") return this.badge("Medium 中", "info");
          if (val === "Low") return this.badge("Low 低", "warning");
          return fmtInline(val);
        };
        out.push(`
          <div class="table-wrap" style="margin:10px 0 14px;">
            <table>
              <thead><tr>${headers.map(h => `<th>${fmtInline(h)}</th>`).join("")}</tr></thead>
              <tbody>
                ${rows.map(r => `<tr>${r.map(c => `<td>${badgeCell(c)}</td>`).join("")}</tr>`).join("")}
              </tbody>
            </table>
          </div>`);
        continue;
      }

      // Unordered list
      if (/^[-*•]\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) {
          items.push(lines[i].trim().replace(/^[-*•]\s+/, ""));
          i++;
        }
        out.push(`<ul class="md-ul">${items.map(it => `<li>${fmtInline(it)}</li>`).join("")}</ul>`);
        continue;
      }

      // Ordered list
      if (/^\d+\.\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
          i++;
        }
        out.push(`<ol class="md-ol">${items.map(it => `<li>${fmtInline(it)}</li>`).join("")}</ol>`);
        continue;
      }

      // Paragraph
      out.push(`<p class="md-p">${fmtInline(trimmed)}</p>`);
      i++;
    }
    return `<div class="md-body">${out.join("")}</div>`;
  },
};
