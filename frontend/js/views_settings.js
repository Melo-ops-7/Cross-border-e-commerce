// Production System Settings: Service Health + Approval Threshold Governance + Admin User/RBAC Management
window.Views = window.Views || {};

window.Views.settings = async function renderSettings(root) {
  const me = window.AppIdentity ? window.AppIdentity.get() : { isAdmin: false, canManageUsers: false, canManageSettings: false };

  let statusData = await EcomAPI.get("/api/settings/status");
  let usersData = null;
  if (me.canManageUsers) {
    try {
      usersData = await EcomAPI.get("/api/auth/users");
    } catch {
      usersData = null;
    }
  }

  let editingUserId = null;

  function renderServiceCards(services) {
    const items = [services?.erp, services?.market_data, services?.ai_assistant].filter(Boolean);
    return items.map(s => `
      <div class="service-status-card">
        <div class="service-status-top">
          <span class="service-status-name">${EcomAPI.esc(s.label)}</span>
          ${EcomAPI.badge(s.connected ? "运行正常" : "未启用", s.connected ? "success" : "neutral")}
        </div>
        <div class="service-status-desc">${EcomAPI.esc(s.status_text)}</div>
      </div>
    `).join("");
  }

  function renderPolicySection() {
    const active = statusData.active_policy || { version: "v1", low_max: 10000, medium_max: 500000 };
    const versions = statusData.policy_versions || [];
    const autonomy = statusData.autonomy_level || "semi_auto";
    const editable = Boolean(me.canManageSettings);

    return `
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">审批模式与风控金额门槛</div>
            <div class="card-subtitle">
              当前生效规则：<strong>${EcomAPI.esc(active.version)}</strong>（低风险 &lt; ¥${Number(active.low_max).toLocaleString()} · 中风险 ≤ ¥${Number(active.medium_max).toLocaleString()} · 高风险需多级会签）
            </div>
          </div>
          ${editable ? EcomAPI.badge("可配置", "info") : EcomAPI.badge("只读", "neutral")}
        </div>

        ${!editable ? `
          <div class="callout callout-info" style="margin-bottom:0;">
            当前账号（${EcomAPI.esc(me.label)}）仅支持查看审批规则；如需调整审批模式或金额门槛，请由超级管理员、负责人或被授予「系统设置与阈值配置」权限的账号操作。
          </div>
        ` : `
          <div class="grid-2" style="gap:18px;align-items:start;">
            <div>
              <div class="field" style="margin-bottom:10px;">
                <label>全局审批模式</label>
                <select id="set-autonomy">
                  <option value="assist" ${autonomy === "assist" ? "selected" : ""}>人工辅助（仅生成方案，全部写操作需人工确认）</option>
                  <option value="semi_auto" ${autonomy === "semi_auto" ? "selected" : ""}>半自动审批（所有写操作均经审批链放行）</option>
                  <option value="auto" ${autonomy === "auto" ? "selected" : ""}>低风险自动（低于低风险门槛自动执行，中高风险审批）</option>
                </select>
              </div>
              <button class="btn btn-primary btn-sm" id="btn-set-save-autonomy">保存审批模式</button>
            </div>

            <div>
              <div class="field" style="margin-bottom:8px;">
                <label>风控金额门槛版本</label>
                <div class="btn-row" style="flex-wrap:wrap;gap:6px;">
                  ${versions.map(v => {
                    const isAct = v.version === active.version;
                    const canDel = !isAct && v.version !== "v1";
                    return `
                      <span style="display:inline-flex;align-items:center;gap:2px;">
                        <button class="btn ${isAct ? "btn-primary" : "btn-secondary"} btn-sm btn-set-pv"
                          data-ver="${EcomAPI.esc(v.version)}"
                          title="${EcomAPI.esc(v.description || "")}（低风险 < ¥${Number(v.low_max).toLocaleString()}，中风险 ≤ ¥${Number(v.medium_max).toLocaleString()}）">
                          ${EcomAPI.esc(v.version)}${isAct ? " ✓" : ""}
                        </button>
                        ${canDel ? `<button class="btn btn-ghost btn-sm btn-set-pv-del" data-ver="${EcomAPI.esc(v.version)}" title="删除版本 ${EcomAPI.esc(v.version)}" style="padding:4px 7px;color:var(--danger);">×</button>` : ""}
                      </span>
                    `;
                  }).join("")}
                  <button class="btn btn-ghost btn-sm" id="btn-set-pv-rollback">恢复上版</button>
                </div>
              </div>

              <details style="margin-top:8px;">
                <summary style="cursor:pointer;font-size:12.5px;color:var(--accent);font-weight:600;">+ 新增自定义风控门槛版本</summary>
                <div class="form-grid" style="margin-top:8px;">
                  <div class="field"><label>版本代号</label><input type="text" id="set-pv-name" value="v3_custom" /></div>
                  <div class="field"><label>低风险上限 (¥)</label><input type="number" id="set-pv-low" value="5000" /></div>
                  <div class="field"><label>中风险上限 (¥)</label><input type="number" id="set-pv-med" value="200000" /></div>
                </div>
                <button class="btn btn-secondary btn-sm" id="btn-set-pv-register">创建并启用该版本</button>
              </details>
            </div>
          </div>
        `}
      </div>
    `;
  }

  function renderMyPermissionsCard() {
    const perms = me.extraPermissions || [];
    const catalogPerms = (window.AppIdentity?.catalog()?.permissions) || [];
    const permLabel = (code) => {
      const hit = catalogPerms.find(p => p.code === code);
      return hit ? hit.label : code;
    };
    return `
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">当前账号权限概览</div>
            <div class="card-subtitle">如需新增审批权、采购执行权或管理权限，请联系超级管理员在后台为您授权</div>
          </div>
          ${EcomAPI.badge(me.label, "info")}
        </div>
        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">登录账号</div>
            <div class="kpi-value" style="font-size:18px;">${EcomAPI.esc(me.displayName)}</div>
            <div class="kpi-sub">用户名：${EcomAPI.esc(me.username)}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">主岗位角色</div>
            <div class="kpi-value" style="font-size:18px;">${EcomAPI.esc(me.label)}</div>
            <div class="kpi-sub">${EcomAPI.esc(me.desc)}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">具备审批角色</div>
            <div class="kpi-value" style="font-size:16px;">${me.approverNames.length ? EcomAPI.esc(me.approverNames.join(" / ")) : "无签批权"}</div>
            <div class="kpi-sub">供应链权限：${EcomAPI.esc(me.scRole)}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">管理员叠加权限</div>
            <div class="kpi-value" style="font-size:16px;">${perms.length ? `${perms.length} 项` : "无"}</div>
            <div class="kpi-sub">${perms.length ? EcomAPI.esc(perms.map(permLabel).join("、")) : "按主岗位默认权限执行"}</div>
          </div>
        </div>
      </div>
    `;
  }

  function renderAdminUsersCard() {
    const users = usersData?.users || [];
    const roles = usersData?.catalog?.roles || [];
    const perms = usersData?.catalog?.permissions || [];
    const permLabelMap = {};
    perms.forEach(p => { permLabelMap[p.code] = p.label; });

    const editUser = editingUserId ? users.find(u => u.id === editingUserId) : null;

    return `
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">账号与权限管理</div>
            <div class="card-subtitle">支持为新注册账号或现有成员调整岗位角色、叠加细粒度审批与操作权限，或停用/删除自定义账号</div>
          </div>
          <div class="btn-row">
            ${EcomAPI.badge(`共 ${users.length} 个账号`, "info")}
            <button class="btn btn-secondary btn-sm" id="btn-refresh-users">刷新列表</button>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>用户名 / 姓名</th>
                <th>主岗位角色</th>
                <th>叠加附加权限</th>
                <th>有效审批链角色</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              ${users.map(u => {
                const isSelf = u.id === me.userId;
                const extraHtml = (u.extra_permissions || []).length
                  ? u.extra_permissions.map(code => EcomAPI.badge(permLabelMap[code] || code, "info")).join(" ")
                  : `<span style="color:var(--ink-faint);font-size:12px;">按岗位默认</span>`;
                const apHtml = u.is_admin
                  ? EcomAPI.badge("全审批链终审权", "danger")
                  : ((u.approver_names || []).length
                    ? EcomAPI.esc(u.approver_names.join("、"))
                    : `<span style="color:var(--ink-faint);">—</span>`);
                return `
                  <tr>
                    <td>
                      <strong>${EcomAPI.esc(u.display_name)}</strong>
                      ${isSelf ? EcomAPI.badge("当前登录", "success") : ""}
                      ${!u.is_builtin ? EcomAPI.badge("新注册", "warning") : ""}
                      <div style="font-size:12px;color:var(--ink-muted);"><code>${EcomAPI.esc(u.username)}</code></div>
                    </td>
                    <td>
                      ${EcomAPI.badge(u.role_label, u.is_admin ? "danger" : (u.category === "approver" ? "info" : "neutral"))}
                    </td>
                    <td>${extraHtml}</td>
                    <td style="font-size:12.5px;">${apHtml}</td>
                    <td>${EcomAPI.badge(u.is_active ? "启用" : "已停用", u.is_active ? "success" : "danger")}</td>
                    <td>
                      <div class="btn-row">
                        <button class="btn btn-secondary btn-sm btn-edit-user" data-uid="${u.id}">编辑权限</button>
                        ${(!u.is_builtin && !isSelf) ? `<button class="btn btn-danger-soft btn-sm btn-del-user" data-uid="${u.id}" data-name="${EcomAPI.esc(u.username)}">删除</button>` : ""}
                      </div>
                    </td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>

        ${editUser ? `
          <div class="perm-editor-box" id="settings-perm-editor">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px;">
              <div>
                <strong style="font-size:14.5px;">编辑账号权限：${EcomAPI.esc(editUser.display_name)}（<code>${EcomAPI.esc(editUser.username)}</code>）</strong>
                <div style="font-size:12px;color:var(--ink-muted);margin-top:2px;">修改保存后立即生效；若赋予「超级管理员」角色，该账号将拥有全系统最高权限。</div>
              </div>
              <button class="btn btn-ghost btn-sm" id="btn-cancel-edit-user">关闭</button>
            </div>

            <div class="form-grid">
              <div class="field">
                <label>姓名 / 昵称</label>
                <input type="text" id="edit-user-name" value="${EcomAPI.esc(editUser.display_name)}" />
              </div>
              <div class="field">
                <label>主岗位角色</label>
                <select id="edit-user-role">
                  ${roles.map(r => `<option value="${EcomAPI.esc(r.id)}" ${r.id === editUser.role ? "selected" : ""}>${EcomAPI.esc(r.label)} — ${EcomAPI.esc(r.desc.slice(0, 26))}</option>`).join("")}
                </select>
              </div>
              <div class="field">
                <label>账号状态</label>
                <select id="edit-user-active">
                  <option value="1" ${editUser.is_active ? "selected" : ""}>启用</option>
                  <option value="0" ${!editUser.is_active ? "selected" : ""}>停用（立即强制下线）</option>
                </select>
              </div>
            </div>

            <div style="font-size:12.5px;font-weight:600;color:var(--ink-secondary);margin-top:4px;">
              叠加细粒度权限（可为新账号单独追加审批、采购或管理能力）：
            </div>
            <div class="perm-grid">
              ${perms.map(p => {
                const checked = (editUser.extra_permissions || []).includes(p.code);
                return `
                  <label class="perm-chip">
                    <input type="checkbox" class="chk-extra-perm" value="${EcomAPI.esc(p.code)}" ${checked ? "checked" : ""} />
                    <span><strong>${EcomAPI.esc(p.label)}</strong> <span style="font-size:11px;color:var(--ink-faint);">· ${EcomAPI.esc(p.group)}</span></span>
                  </label>
                `;
              }).join("")}
            </div>

            <div class="btn-row">
              <button class="btn btn-primary btn-sm" id="btn-save-user-perms" data-uid="${editUser.id}">保存权限变更</button>
              <button class="btn btn-ghost btn-sm" id="btn-cancel-edit-user-2">取消</button>
            </div>
          </div>
        ` : ""}
      </div>
    `;
  }

  function paint() {
    root.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">服务运行状态</div>
            <div class="card-subtitle">核心业务数据同步、市场选品与智能分析服务健康概览</div>
          </div>
          <button class="btn btn-secondary btn-sm" id="btn-recheck-services">重新检测</button>
        </div>
        <div class="service-status-grid" id="settings-service-cards">
          ${renderServiceCards(statusData.services)}
        </div>
      </div>

      ${renderPolicySection()}
      ${me.canManageUsers && usersData ? renderAdminUsersCard() : renderMyPermissionsCard()}
    `;

    bindEvents();
  }

  function bindEvents() {
    document.getElementById("btn-recheck-services")?.addEventListener("click", async () => {
      const btn = document.getElementById("btn-recheck-services");
      if (btn) { btn.disabled = true; btn.textContent = "检测中……"; }
      try {
        statusData = await EcomAPI.get("/api/settings/status?check=true");
        const box = document.getElementById("settings-service-cards");
        if (box) box.innerHTML = renderServiceCards(statusData.services);
        EcomAPI.toast("服务状态已更新", "success");
      } catch (err) {
        EcomAPI.toast("检测失败：" + err.message, "error");
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "重新检测"; }
      }
    });

    document.getElementById("btn-set-save-autonomy")?.addEventListener("click", async () => {
      try {
        const level = document.getElementById("set-autonomy").value;
        await EcomAPI.post("/api/control-plane/autonomy", { autonomy_level: level });
        statusData.autonomy_level = level;
        window.updateTopBarStatus?.(level, statusData.active_policy?.version);
        EcomAPI.toast("全局审批模式已保存", "success");
      } catch (err) {
        EcomAPI.toast(err.message, "error");
      }
    });

    document.querySelectorAll(".btn-set-pv").forEach(btn => {
      btn.addEventListener("click", async () => {
        try {
          const res = await EcomAPI.post("/api/control-plane/policy-versions", { action: "activate", version: btn.dataset.ver });
          statusData.active_policy = res.active_policy;
          statusData.policy_versions = res.policy_versions;
          EcomAPI.toast(`已启用风控规则 ${res.active_policy.version}`, "success");
          paint();
        } catch (err) {
          EcomAPI.toast(err.message, "error");
        }
      });
    });

    document.querySelectorAll(".btn-set-pv-del").forEach(btn => {
      btn.addEventListener("click", async () => {
        try {
          const res = await EcomAPI.post("/api/control-plane/policy-versions", { action: "delete", version: btn.dataset.ver });
          statusData.active_policy = res.active_policy;
          statusData.policy_versions = res.policy_versions;
          EcomAPI.toast(`已删除风控版本 ${btn.dataset.ver}`, "success");
          paint();
        } catch (err) {
          EcomAPI.toast(err.message, "error");
        }
      });
    });

    document.getElementById("btn-set-pv-rollback")?.addEventListener("click", async () => {
      try {
        const res = await EcomAPI.post("/api/control-plane/policy-versions", { action: "rollback" });
        statusData.active_policy = res.active_policy;
        statusData.policy_versions = res.policy_versions;
        EcomAPI.toast(`已恢复风控版本 ${res.active_policy.version}`, "info");
        paint();
      } catch (err) {
        EcomAPI.toast(err.message, "error");
      }
    });

    document.getElementById("btn-set-pv-register")?.addEventListener("click", async () => {
      try {
        const res = await EcomAPI.post("/api/control-plane/policy-versions", {
          action: "register",
          version: document.getElementById("set-pv-name").value.trim(),
          low_max: Number(document.getElementById("set-pv-low").value),
          medium_max: Number(document.getElementById("set-pv-med").value),
          description: "自定义风控门槛",
        });
        statusData.active_policy = res.active_policy;
        statusData.policy_versions = res.policy_versions;
        EcomAPI.toast(`已创建并启用风控版本 ${res.active_policy.version}`, "success");
        paint();
      } catch (err) {
        EcomAPI.toast(err.message, "error");
      }
    });

    document.getElementById("btn-refresh-users")?.addEventListener("click", async () => {
      try {
        usersData = await EcomAPI.get("/api/auth/users");
        paint();
        EcomAPI.toast("账号列表已刷新", "info");
      } catch (err) {
        EcomAPI.toast(err.message, "error");
      }
    });

    document.querySelectorAll(".btn-edit-user").forEach(btn => {
      btn.addEventListener("click", () => {
        editingUserId = Number(btn.dataset.uid);
        paint();
        document.getElementById("settings-perm-editor")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });

    document.querySelectorAll(".btn-del-user").forEach(btn => {
      btn.addEventListener("click", async () => {
        const uid = Number(btn.dataset.uid);
        const uname = btn.dataset.name;
        try {
          const res = await EcomAPI.del(`/api/auth/users/${uid}`);
          if (usersData) usersData.users = res.users || [];
          if (editingUserId === uid) editingUserId = null;
          EcomAPI.toast(`已删除账号 ${uname}`, "success");
          paint();
        } catch (err) {
          EcomAPI.toast(err.message, "error");
        }
      });
    });

    const closeEditor = () => { editingUserId = null; paint(); };
    document.getElementById("btn-cancel-edit-user")?.addEventListener("click", closeEditor);
    document.getElementById("btn-cancel-edit-user-2")?.addEventListener("click", closeEditor);

    document.getElementById("btn-save-user-perms")?.addEventListener("click", async () => {
      const uid = Number(document.getElementById("btn-save-user-perms").dataset.uid);
      const role = document.getElementById("edit-user-role").value;
      const is_active = document.getElementById("edit-user-active").value === "1";
      const display_name = document.getElementById("edit-user-name").value.trim();
      const extra_permissions = Array.from(document.querySelectorAll(".chk-extra-perm:checked")).map(el => el.value);
      try {
        const res = await EcomAPI.put(`/api/auth/users/${uid}/permissions`, {
          role,
          extra_permissions,
          is_active,
          display_name,
        });
        if (usersData) usersData.users = res.users || [];
        editingUserId = null;
        if (uid === me.userId) {
          await window.AppIdentity?.refreshUser();
        }
        EcomAPI.toast(`已保存账号 ${res.user.display_name} 的岗位与权限配置`, "success");
        paint();
      } catch (err) {
        EcomAPI.toast(err.message, "error");
      }
    });
  }

  paint();
};
