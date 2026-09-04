// Supply Chain Subtab 6: Approvals, Operation Audit & Clean Policy Settings
window.SupplyChainUI = window.SupplyChainUI || {};

window.SupplyChainUI.renderControlPlaneTab = async function renderControlPlaneTab(stage, ctx) {
  const UI = window.SupplyChainUI;
  const { cpState, getActiveSub } = ctx;

  const state = await EcomAPI.get("/api/control-plane/state");
  if (getActiveSub() !== "control_plane") return;

  window.updateTopBarStatus(state.autonomy_level, state.active_policy.version);

  const curId = UI.getActiveIdentity();
  const af = cpState.auditFilters;
  const myApprovers = curId.approverNames || [curId.approverName];

  stage.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">待审批与历史审批单据（共 ${state.approvals.length} 条）</h3>
        <div class="btn-row" style="align-items:center;">
          ${EcomAPI.badge(`当前账号：${curId.displayName || curId.label}（${curId.label}）`, curId.isAdmin ? "danger" : (curId.category === "approver" ? "success" : "neutral"))}
          ${curId.canManageSettings ? `<button class="btn btn-ghost btn-sm" id="btn-cp-go-settings">审批门槛设置 →</button>` : ""}
        </div>
      </div>
      <div id="cp-apr-feedback" style="margin-bottom:10px;"></div>
      ${state.approvals.length ? `
        <div class="table-wrap">
          <table>
            <thead><tr><th>审批单号</th><th>业务事项</th><th>金额</th><th>审批链</th><th>已签进度</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>
              ${state.approvals.slice(0, 12).map(t => {
                const reqs = t.required_approvers || [];
                const signed = t.approved_by || [];
                const remaining = reqs.filter(r => !signed.includes(r));
                const matchedPending = remaining.find(r => myApprovers.includes(r));
                const alreadySigned = !curId.isAdmin && !matchedPending && reqs.some(r => myApprovers.includes(r) && signed.includes(r));
                const canApproveNow = Boolean(curId.isAdmin || matchedPending);
                return `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(t.approval_id)}</strong></td>
                    <td>${EcomAPI.esc(UI.ACTION_LABELS[t.action_type] || t.action_type)}<div style="font-size:11.5px;color:var(--ink-muted);">${EcomAPI.esc(t.object_ref)}</div></td>
                    <td class="num">${Number(t.amount).toLocaleString()} ${EcomAPI.esc(t.currency)}</td>
                    <td style="font-size:12px;">${EcomAPI.esc(reqs.join(" + ") || "-")}</td>
                    <td style="font-size:12px;">${signed.length ? `${EcomAPI.esc(signed.join(", "))} (${signed.length}/${reqs.length})` : `0/${reqs.length}`}</td>
                    <td>${EcomAPI.badge(UI.APR_STATE_LABELS[t.state] || t.state, t.state === "APPROVED" || t.state === "EXECUTED" ? "success" : t.state === "REJECTED" ? "danger" : "warning")}</td>
                    <td>
                      ${t.state === "PENDING" ? `
                        <div class="btn-row" style="flex-wrap:wrap;gap:6px;align-items:center;">
                          ${canApproveNow ? `
                            <button class="btn btn-primary btn-sm cp-apr-btn" data-id="${EcomAPI.esc(t.approval_id)}" data-act="approve">${curId.isAdmin ? "终审批准" : "批准"}</button>
                            <button class="btn btn-danger-soft btn-sm cp-apr-btn" data-id="${EcomAPI.esc(t.approval_id)}" data-act="reject">驳回</button>
                          ` : alreadySigned ? `
                            ${EcomAPI.badge("本人已签", "success")}
                            <span style="font-size:11.5px;color:var(--ink-muted);">待「${EcomAPI.esc(remaining.join(" / "))}」会签</span>
                          ` : `
                            <span style="font-size:12px;color:var(--ink-muted);">待「${EcomAPI.esc(remaining.join(" / "))}」审批</span>
                          `}
                        </div>
                      ` : `<span style="font-size:12px;color:var(--ink-muted);">${t.state === "APPROVED" ? "已批准 · 可下发采购单" : "已处理"}</span>`}
                    </td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>
      ` : `<div class="callout callout-info" style="margin-bottom:0;">当前暂无待审批单据。</div>`}
    </div>

    <div class="card">
      <div class="card-header">
        <h3 class="card-title">操作审计记录</h3>
        <div class="btn-row" id="cp-audit-summary"></div>
      </div>
      <div class="btn-row" style="margin-bottom:12px;flex-wrap:wrap;gap:8px;align-items:center;">
        <select id="aud-module" style="width:auto;min-width:118px;padding:5px 8px;font-size:12.5px;">
          <option value="">全部模块</option>
          <option value="supply_chain" ${af.source_module === "supply_chain" ? "selected" : ""}>供应链计划</option>
          <option value="ads" ${af.source_module === "ads" ? "selected" : ""}>广告投放</option>
          <option value="control_plane" ${af.source_module === "control_plane" ? "selected" : ""}>审批策略</option>
        </select>
        <select id="aud-action" style="width:auto;min-width:128px;padding:5px 8px;font-size:12.5px;">
          <option value="">全部业务事项</option>
          <option value="create_purchase_order" ${af.action_type === "create_purchase_order" ? "selected" : ""}>创建采购单</option>
          <option value="payment" ${af.action_type === "payment" ? "selected" : ""}>对外付款</option>
          <option value="update_ad_bid" ${af.action_type === "update_ad_bid" ? "selected" : ""}>调整广告出价</option>
          <option value="update_ad_budget" ${af.action_type === "update_ad_budget" ? "selected" : ""}>调整广告预算</option>
          <option value="add_negative_keyword" ${af.action_type === "add_negative_keyword" ? "selected" : ""}>添加否定词</option>
        </select>
        <select id="aud-risk" style="width:auto;min-width:102px;padding:5px 8px;font-size:12.5px;">
          <option value="">全部风险</option>
          <option value="low" ${af.risk_level === "low" ? "selected" : ""}>低风险</option>
          <option value="medium" ${af.risk_level === "medium" ? "selected" : ""}>中风险</option>
          <option value="high" ${af.risk_level === "high" ? "selected" : ""}>高风险</option>
        </select>
        <select id="aud-outcome" style="width:auto;min-width:108px;padding:5px 8px;font-size:12.5px;">
          <option value="">全部结果</option>
          <option value="auto" ${af.outcome === "auto" ? "selected" : ""}>自动执行</option>
          <option value="approval" ${af.outcome === "approval" ? "selected" : ""}>单人审批</option>
          <option value="multi_approval" ${af.outcome === "multi_approval" ? "selected" : ""}>多级会签</option>
          <option value="deny" ${af.outcome === "deny" ? "selected" : ""}>已拒绝</option>
        </select>
        <input type="text" id="aud-obj" value="${EcomAPI.esc(af.object_ref)}" placeholder="搜索对象 / SKU / 供应商…" style="width:185px;padding:5px 8px;font-size:12.5px;" />
        <button class="btn btn-primary btn-sm" id="btn-aud-filter">筛选</button>
        <button class="btn btn-ghost btn-sm" id="btn-aud-reset">重置</button>
      </div>
      <div id="cp-audit-table-box"></div>
      <div id="cp-audit-pagination"></div>
    </div>
  `;

  async function loadAudit(page = cpState.auditPage) {
    cpState.auditPage = page;
    const params = new URLSearchParams();
    Object.entries(cpState.auditFilters).forEach(([k, v]) => {
      if (v) params.set(k, v);
    });
    const qs = params.toString();
    const data = await EcomAPI.get(`/api/control-plane/audit${qs ? "?" + qs : ""}`);
    const sumEl = document.getElementById("cp-audit-summary");
    const boxEl = document.getElementById("cp-audit-table-box");
    const pagEl = document.getElementById("cp-audit-pagination");
    if (!boxEl || !sumEl) return;

    sumEl.innerHTML = [
      EcomAPI.badge(`共 ${data.total} 条`, "neutral"),
      ...Object.entries(data.counts_by_outcome || {}).map(([k, v]) =>
        EcomAPI.badge(`${UI.OUTCOME_LABELS[k] || k}: ${v}`, k === "deny" ? "danger" : k === "auto" ? "success" : "info")
      ),
    ].join("");

    const records = data.records || [];
    if (!records.length) {
      boxEl.innerHTML = `<div class="callout" style="margin-bottom:0;">暂无审计记录。</div>`;
      if (pagEl) pagEl.innerHTML = "";
      return;
    }

    const pageSize = 10;
    const totalPages = Math.max(1, Math.ceil(records.length / pageSize));
    const safePage = Math.min(page, totalPages);
    const slice = records.slice((safePage - 1) * pageSize, safePage * pageSize);

    boxEl.innerHTML = `
      <div class="table-wrap">
        <table>
          <thead><tr><th>时间</th><th>操作人</th><th>模块</th><th>业务事项 / 对象</th><th>金额</th><th>风险</th><th>结果</th><th>版本</th></tr></thead>
          <tbody>
            ${slice.map(r => `
              <tr>
                <td class="num" style="font-size:11.5px;">${EcomAPI.esc(String(r.created_at || "").replace("T", " ").slice(0, 19))}</td>
                <td style="font-size:12px;"><strong>${EcomAPI.esc(r.actor || "-")}</strong></td>
                <td>${EcomAPI.badge(UI.MODULE_LABELS[r.source_module] || r.source_module, "neutral")}</td>
                <td>${EcomAPI.esc(UI.ACTION_LABELS[r.action_type] || r.action_type)} · <span style="color:var(--ink-muted);">${EcomAPI.esc(r.object_ref)}</span></td>
                <td class="num">${Number(r.amount).toLocaleString()} ${EcomAPI.esc(r.currency)}</td>
                <td>${EcomAPI.badge(UI.RISK_LABELS[r.risk_level] || r.risk_level, r.risk_level === "high" ? "danger" : r.risk_level === "medium" ? "warning" : "success")}</td>
                <td>${EcomAPI.badge(UI.OUTCOME_LABELS[r.outcome] || r.outcome, r.outcome === "deny" ? "danger" : r.outcome === "auto" ? "success" : "info")}</td>
                <td class="num">${EcomAPI.esc(r.policy_version)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;

    UI.renderPaginationBar(pagEl, {
      page: safePage,
      totalPages,
      total: records.length,
      pageSize,
      onChange: nextP => loadAudit(nextP),
    });
  }

  loadAudit(cpState.auditPage);

  document.getElementById("btn-aud-filter")?.addEventListener("click", () => {
    cpState.auditFilters = {
      source_module: document.getElementById("aud-module")?.value || "",
      action_type: document.getElementById("aud-action")?.value || "",
      risk_level: document.getElementById("aud-risk")?.value || "",
      outcome: document.getElementById("aud-outcome")?.value || "",
      object_ref: (document.getElementById("aud-obj")?.value || "").trim(),
    };
    loadAudit(1);
  });

  document.getElementById("btn-aud-reset")?.addEventListener("click", () => {
    cpState.auditFilters = { source_module: "", action_type: "", risk_level: "", outcome: "", object_ref: "" };
    ["aud-module", "aud-action", "aud-risk", "aud-outcome", "aud-obj"].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.value = "";
    });
    loadAudit(1);
  });

  document.getElementById("btn-cp-go-settings")?.addEventListener("click", () => {
    window.navigateTo?.("settings");
  });

  stage.querySelectorAll(".cp-apr-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.id;
      const act = btn.dataset.act;
      const idNow = UI.getActiveIdentity();
      const approver = idNow.approverName;
      try {
        await EcomAPI.post(`/api/control-plane/approvals/${id}/action`, {
          action: act,
          approver,
        });
        EcomAPI.toast(
          act === "reject"
            ? `审批单 ${id} 已驳回`
            : `审批单 ${id} 已批准`,
          "success"
        );
        UI.renderControlPlaneTab(stage, ctx);
      } catch (err) {
        const fb = document.getElementById("cp-apr-feedback");
        if (fb) {
          fb.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;">${EcomAPI.esc(err.message)}</div>`;
        }
        EcomAPI.toast(err.message, "error");
      }
    });
  });
};
