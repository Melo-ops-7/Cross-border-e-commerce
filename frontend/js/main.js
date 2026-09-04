// Authenticated SPA Router, Login/Register Portal & Topbar Status Sync
(function initApp() {
  const TITLES = {
    overview: "经营总览",
    research: "选品调研",
    supply_chain: "供应链计划",
    profit: "利润与对账",
    ads: "广告与经营",
    service: "客服与合规",
    settings: "系统设置",
  };

  const AUTONOMY_LABELS = {
    assist: "人工辅助",
    semi_auto: "半自动审批",
    auto: "低风险自动",
  };

  let currentUser = null;
  let authCatalog = { roles: [], permissions: [] };
  let currentView = "overview";
  let demoAccountsLoaded = false;

  function toIdentity(user) {
    if (!user) {
      return {
        id: "viewer",
        userId: null,
        username: "",
        displayName: "未登录",
        label: "查看者",
        category: "readonly",
        scRole: "viewer",
        approverName: "查看者",
        approverNames: [],
        extraPermissions: [],
        isAdmin: false,
        canManageUsers: false,
        canManageSettings: false,
        kbRole: "student",
        dotClass: "dot-slate",
        desc: "只读查看",
      };
    }
    return {
      id: user.role,
      userId: user.id,
      username: user.username,
      displayName: user.display_name || user.username,
      label: user.role_label || user.role,
      category: user.category || "readonly",
      scRole: user.sc_role || "viewer",
      approverName: user.approver_name || user.role_label || "查看者",
      approverNames: Array.isArray(user.approver_names) ? user.approver_names : [],
      extraPermissions: Array.isArray(user.extra_permissions) ? user.extra_permissions : [],
      isAdmin: Boolean(user.is_admin),
      canManageUsers: Boolean(user.can_manage_users),
      canManageSettings: Boolean(user.can_manage_settings),
      kbRole: user.kb_role || "student",
      dotClass: user.dot_class || "dot-blue",
      desc: user.desc || "",
    };
  }

  function syncUserUI() {
    const idObj = toIdentity(currentUser);
    const nameEl = document.getElementById("top-user-name");
    const roleEl = document.getElementById("top-user-role");
    const dotEl = document.getElementById("dot-identity");
    const pillEl = document.getElementById("pill-user");

    if (nameEl) nameEl.textContent = idObj.displayName;
    if (roleEl) {
      roleEl.textContent = idObj.label;
      roleEl.className = `badge ${idObj.isAdmin ? "badge-danger" : (idObj.category === "approver" ? "badge-info" : "badge-neutral")}`;
    }
    if (dotEl) dotEl.className = `dot ${idObj.dotClass}`;
    if (pillEl) {
      const extraHint = idObj.extraPermissions.length ? ` · 含 ${idObj.extraPermissions.length} 项附加权限` : "";
      pillEl.title = `${idObj.displayName}（${idObj.username}）· ${idObj.label}${extraHint}`;
    }
  }

  window.AppIdentity = {
    get: () => toIdentity(currentUser),
    raw: () => currentUser,
    catalog: () => authCatalog,
    async refreshUser() {
      try {
        const res = await EcomAPI.get("/api/auth/me");
        currentUser = res.user;
        if (res.catalog) authCatalog = res.catalog;
        syncUserUI();
        window.dispatchEvent(new CustomEvent("ecom:identity-changed", { detail: toIdentity(currentUser) }));
      } catch {}
      return toIdentity(currentUser);
    },
  };

  window.updateTopBarStatus = function (autonomy, _policyVersion, modeInfo = null) {
    const a = document.getElementById("top-autonomy");
    if (a && autonomy) a.textContent = AUTONOMY_LABELS[autonomy] || autonomy;

    if (modeInfo) {
      const liveOn = Boolean(modeInfo.live_erp_mode);
      const erpEl = document.getElementById("top-erp-mode");
      const dotErp = document.getElementById("dot-erp");
      if (erpEl) {
        erpEl.innerHTML = liveOn
          ? `<strong style="color:var(--success);">数据已同步</strong>`
          : `<strong style="color:var(--ink-muted);">离线模式</strong>`;
      }
      if (dotErp) dotErp.style.background = liveOn ? "var(--success)" : "var(--ink-faint)";

      const llmEl = document.getElementById("top-llm");
      const dotLlm = document.getElementById("dot-llm");
      if (llmEl) {
        llmEl.textContent = modeInfo.llm_configured ? "AI 助手在线" : "规则引擎模式";
      }
      if (dotLlm) dotLlm.style.background = modeInfo.llm_configured ? "var(--success)" : "var(--ink-faint)";
    }
  };

  async function syncModeBar() {
    try {
      const m = await EcomAPI.get("/api/mode");
      window.updateTopBarStatus(null, null, m);
    } catch {}
  }

  window.navigateTo = async function (viewKey) {
    if (!currentUser) {
      showAuthGate();
      return;
    }
    const target = TITLES[viewKey] ? viewKey : "overview";
    currentView = target;
    document.getElementById("page-title").textContent = TITLES[target] || "经营总览";

    document.querySelectorAll("#nav-list .nav-item").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.view === target);
    });

    const content = document.getElementById("app-content");
    content.innerHTML = `<div class="loading-box">正在加载数据……</div>`;
    try {
      const renderFn = window.Views && window.Views[target];
      if (!renderFn) throw new Error(`未找到页面：${target}`);
      await renderFn(content);
    } catch (err) {
      if (err && err.status === 401) return;
      content.innerHTML = `<div class="callout callout-danger">加载失败：${EcomAPI.esc(err.message)}</div>`;
    }
  };

  function setAuthError(msg) {
    const box = document.getElementById("auth-error");
    if (!box) return;
    if (!msg) {
      box.classList.add("hidden");
      box.textContent = "";
    } else {
      box.classList.remove("hidden");
      box.textContent = msg;
    }
  }

  function switchAuthMode(mode) {
    const isLogin = mode === "login";
    document.getElementById("auth-tab-login")?.classList.toggle("active", isLogin);
    document.getElementById("auth-tab-register")?.classList.toggle("active", !isLogin);
    document.getElementById("form-login")?.classList.toggle("hidden", !isLogin);
    document.getElementById("form-register")?.classList.toggle("hidden", isLogin);
    setAuthError("");
  }

  async function loadDemoAccounts() {
    const host = document.getElementById("auth-demo-list");
    if (!host) return;
    try {
      const res = await EcomAPI.get("/api/auth/demo-accounts");
      const list = res.accounts || [];
      demoAccountsLoaded = true;
      host.innerHTML = list.map(acc => {
        const isAdmin = acc.role === "admin";
        return `
          <div class="demo-acc-item ${isAdmin ? "is-admin" : ""}">
            <div class="demo-acc-main">
              <div class="demo-acc-top">
                <strong>${EcomAPI.esc(acc.role_label)}</strong>
                ${isAdmin ? `<span class="badge badge-danger">全权控制</span>` : `<span class="badge badge-neutral">${EcomAPI.esc(acc.display_name)}</span>`}
              </div>
              <div class="demo-acc-creds">
                <span>账号：<code>${EcomAPI.esc(acc.username)}</code></span>
                <span>密码：<code>${EcomAPI.esc(acc.password)}</code></span>
              </div>
              <div class="demo-acc-desc">${EcomAPI.esc(acc.desc)}</div>
            </div>
            <button type="button" class="btn ${isAdmin ? "btn-primary" : "btn-secondary"} btn-sm btn-fill-demo"
              data-user="${EcomAPI.esc(acc.username)}" data-pass="${EcomAPI.esc(acc.password)}">填入</button>
          </div>
        `;
      }).join("");

      host.querySelectorAll(".btn-fill-demo").forEach(btn => {
        btn.addEventListener("click", () => {
          switchAuthMode("login");
          const uInput = document.getElementById("login-username");
          const pInput = document.getElementById("login-password");
          if (uInput) uInput.value = btn.dataset.user || "";
          if (pInput) pInput.value = btn.dataset.pass || "";
          EcomAPI.toast(`已填入账号 ${btn.dataset.user}，点击「登录进入工作台」即可登录`, "info");
        });
      });
    } catch (err) {
      host.innerHTML = `<div class="callout callout-warning">加载演示账号失败：${EcomAPI.esc(err.message)}</div>`;
    }
  }

  function showAuthGate() {
    currentUser = null;
    document.getElementById("app-shell")?.classList.add("hidden");
    document.getElementById("auth-gate")?.classList.remove("hidden");
    setAuthError("");
    if (!demoAccountsLoaded) {
      loadDemoAccounts();
    }
  }

  async function enterWorkspace(user, catalog) {
    currentUser = user;
    if (catalog) authCatalog = catalog;
    syncUserUI();
    document.getElementById("auth-gate")?.classList.add("hidden");
    document.getElementById("app-shell")?.classList.remove("hidden");
    await syncModeBar();
    await window.navigateTo("overview");
  }

  window.onAuthExpired = function () {
    if (currentUser !== null) {
      EcomAPI.toast("登录状态已失效，请重新登录", "warning");
    }
    showAuthGate();
  };

  // Wire Auth Tabs & Forms
  document.getElementById("auth-tab-login")?.addEventListener("click", () => switchAuthMode("login"));
  document.getElementById("auth-tab-register")?.addEventListener("click", () => switchAuthMode("register"));

  document.getElementById("form-login")?.addEventListener("submit", async e => {
    e.preventDefault();
    setAuthError("");
    const username = document.getElementById("login-username")?.value.trim() || "";
    const password = document.getElementById("login-password")?.value || "";
    const btn = document.getElementById("btn-login-submit");
    if (btn) { btn.disabled = true; btn.textContent = "正在登录……"; }
    try {
      const res = await EcomAPI.post("/api/auth/login", { username, password });
      EcomAPI.setToken(res.token);
      EcomAPI.toast(`欢迎回来，${res.user.display_name}（${res.user.role_label}）`, "success");
      await enterWorkspace(res.user, res.catalog);
    } catch (err) {
      setAuthError(err.message || "登录失败，请检查账号和密码");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "登录进入工作台"; }
    }
  });

  document.getElementById("form-register")?.addEventListener("submit", async e => {
    e.preventDefault();
    setAuthError("");
    const username = document.getElementById("reg-username")?.value.trim() || "";
    const display_name = document.getElementById("reg-display-name")?.value.trim() || "";
    const password = document.getElementById("reg-password")?.value || "";
    const password2 = document.getElementById("reg-password2")?.value || "";
    if (password !== password2) {
      setAuthError("两次输入的密码不一致，请重新确认");
      return;
    }
    const btn = document.getElementById("btn-reg-submit");
    if (btn) { btn.disabled = true; btn.textContent = "正在注册……"; }
    try {
      const res = await EcomAPI.post("/api/auth/register", { username, password, display_name });
      EcomAPI.setToken(res.token);
      EcomAPI.toast(`注册成功！当前角色：${res.user.role_label}（如需更多权限请联系管理员）`, "success");
      document.getElementById("form-register")?.reset();
      await enterWorkspace(res.user, res.catalog);
    } catch (err) {
      setAuthError(err.message || "注册失败");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "注册并立即登录"; }
    }
  });

  // Wire Sidebar Nav & Logout
  document.querySelectorAll("#nav-list .nav-item").forEach(btn => {
    btn.addEventListener("click", () => window.navigateTo(btn.dataset.view));
  });

  document.getElementById("btn-logout")?.addEventListener("click", async () => {
    try { await EcomAPI.post("/api/auth/logout", {}); } catch {}
    EcomAPI.clearToken();
    EcomAPI.toast("已安全退出登录", "info");
    showAuthGate();
  });

  // Boot: Check Existing Session Token
  async function boot() {
    const token = EcomAPI.getToken();
    if (!token) {
      showAuthGate();
      return;
    }
    try {
      const res = await EcomAPI.get("/api/auth/me");
      await enterWorkspace(res.user, res.catalog);
    } catch {
      EcomAPI.clearToken();
      showAuthGate();
    }
  }

  boot();
})();
