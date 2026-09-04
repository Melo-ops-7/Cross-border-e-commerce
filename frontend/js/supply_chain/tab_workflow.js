// Supply Chain Subtab 5: E2E Workflow Orchestration & Checkpoint Timeline
window.SupplyChainUI = window.SupplyChainUI || {};

window.SupplyChainUI.renderWorkflowTab = async function renderWorkflowTab(stage, ctx, lastBannerHtml = "") {
  const UI = window.SupplyChainUI;
  const { todayStr, expandedRuns, switchSubtab, getActiveSub } = ctx;

  const [list, liveSc, cpSnap] = await Promise.all([
    EcomAPI.get("/api/supply-chain/runs"),
    EcomAPI.get("/api/live/supply-chain"),
    EcomAPI.get("/api/control-plane/state"),
  ]);
  if (getActiveSub() !== "workflow") return;

  const curId = UI.getActiveIdentity();
  const aprMap = {};
  (cpSnap.approvals || []).forEach(t => { aprMap[t.approval_id] = t; });
  const isLive = Boolean(liveSc.connected && liveSc.live_skus?.length);
  const liveSkus = isLive ? liveSc.live_skus : [];

  const wfSkuOpts = isLive
    ? liveSkus.map(s => {
        const u = String(s.urgency || "").trim();
        const tag = UI.isUrgent(u) ? `[${u}] ` : "";
        const keyVal = s.sku_key || s.sku;
        return `<option value="${EcomAPI.esc(keyVal)}">${EcomAPI.esc(tag + s.sku)}${s.store_name ? ` [${EcomAPI.esc(s.store_name)}]` : ""}（缺口 ${UI.fmtNum(s.net_gap)}）</option>`;
      }).join("")
    : `<option value="store-A_T恤_白_M">store-A_T恤_白_M</option><option value="TEE-RD-S">TEE-RD-S</option>`;

  function buildCheckpointDetail(r) {
    const repCalc = r.replenishment?.calculation;
    const repOk = r.replenishment?.outcome?.status === "ok";
    const procRec = r.procurement?.recommended_supplier;
    const po = r.purchase_order;
    const arr = r.arrival;

    const steps = [
      {
        title: "1. 补货决策",
        done: Boolean(r.replenishment && repOk),
        blocked: Boolean(r.replenishment && !repOk),
        meta: repCalc ? `建议 ${repCalc.suggested_qty} 件 · ¥${Number(repCalc.cargo_value_cny).toLocaleString()}` : (UI.STOP_REASON_LABELS[r.stop_reason] || "待执行"),
      },
      {
        title: "2. 供应商比价",
        done: Boolean(procRec),
        blocked: Boolean(r.procurement && !procRec),
        meta: procRec ? `推荐 ${procRec.supplier_id} · ¥${procRec.price} (${procRec.lead_time_days}天)` : "未到达",
      },
      {
        title: "3. 采购单草稿",
        done: Boolean(po),
        blocked: false,
        meta: po ? `${po.po_id} · ¥${Number(po.total).toLocaleString()}` : "未到达",
      },
      {
        title: "4. 审批与入单",
        done: Boolean(po && po.status === "confirmed"),
        waiting: Boolean(r.status === "PENDING_APPROVAL"),
        blocked: Boolean(r.status === "REJECTED" || r.status === "FAILED" || po?.status === "denied"),
        meta: po?.erp_receipt?.po_number
          ? `已确认 ${po.erp_receipt.po_number}`
          : (po?.approval_id ? `审批单 ${po.approval_id}` : "未到达"),
      },
      {
        title: "5. 到货跟踪",
        done: Boolean(arr),
        blocked: false,
        meta: arr ? `ETA ${arr.eta} · ${arr.status === "arrived" ? "已到货" : "在途"}` : "等待入单后生成",
      },
    ];

    return `
      <div style="padding:12px 14px;background:var(--bg-subtle,#f8fafc);border-radius:10px;border:1px solid var(--border-subtle,#e2e8f0);">
        <div style="display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;margin-bottom:12px;">
          ${steps.map(st => {
            const tone = st.done ? "success" : st.waiting ? "warning" : st.blocked ? "danger" : "neutral";
            const label = st.done ? "已完成" : st.waiting ? "暂停待批" : st.blocked ? "已阻断" : "待到达";
            return `
              <div style="background:#fff;border:1px solid var(--border-subtle,#e2e8f0);border-radius:8px;padding:8px 10px;">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;margin-bottom:4px;">
                  <strong style="font-size:12px;">${EcomAPI.esc(st.title)}</strong>
                  ${EcomAPI.badge(label, tone)}
                </div>
                <div style="font-size:11.5px;color:var(--ink-muted);line-height:1.45;">${EcomAPI.esc(st.meta)}</div>
              </div>
            `;
          }).join("")}
        </div>
        <div class="callout ${r.status === "COMPLETED" ? "callout-success" : r.status === "PENDING_APPROVAL" ? "callout-warning" : "callout-danger"}" style="margin-bottom:0;">
          <strong>完整决策说明：</strong>${EcomAPI.esc(r.explanation || "暂无说明")}
        </div>
      </div>
    `;
  }

  stage.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">发起补货采购流程</h3>
      </div>
      <div class="form-grid">
        <div class="field" style="grid-column: span 2;">
          <label>商品 SKU</label>
          <select id="wf-sku">${wfSkuOpts}</select>
        </div>
        <div class="field"><label>基准日期</label><input type="date" id="wf-date" value="${isLive ? todayStr : "2026-09-16"}" /></div>
        <div class="field">
          <label>当前发起账号</label>
          <div style="padding:7px 10px;border:1px solid var(--border-light);border-radius:8px;background:var(--bg-subtle);font-size:12.5px;display:flex;align-items:center;justify-content:space-between;gap:6px;">
            <strong>${EcomAPI.esc(curId.displayName || curId.label)}（${EcomAPI.esc(curId.label)}）</strong>
            ${EcomAPI.badge(UI.ROLE_LABELS[curId.scRole] || curId.scRole, curId.scRole === "planner" ? "success" : curId.scRole === "buyer" ? "warning" : "neutral")}
          </div>
        </div>
      </div>
      <div class="btn-row" style="align-items:center;">
        <button class="btn btn-primary" id="btn-wf-run">发起采购流程</button>
      </div>
      <div id="wf-last-out" style="margin-top:12px;">${lastBannerHtml}</div>
    </div>

    <div class="card">
      <div class="card-header">
        <h3 class="card-title">采购流程进度（共 ${list.runs.length} 条）</h3>
      </div>
      ${list.runs.length ? `
        <div class="table-wrap">
          <table>
            <thead><tr><th>流程编号</th><th>SKU / 发起岗位</th><th>当前状态</th><th>采购单 / 审批进度</th><th>预计到货</th><th>操作</th></tr></thead>
            <tbody>
              ${list.runs.map(r => {
                const isOpen = expandedRuns.has(r.run_id);
                const aprId = r.purchase_order?.approval_id || "";
                const apr = aprId ? aprMap[aprId] : null;
                const reqs = apr?.required_approvers || [];
                const signed = apr?.approved_by || [];
                const remaining = reqs.filter(x => !signed.includes(x));
                const myApprovers = curId.approverNames || [curId.approverName];
                const canDirectApproveAndResume =
                  r.status === "PENDING_APPROVAL" &&
                  apr &&
                  apr.state === "PENDING" &&
                  (
                    curId.isAdmin ||
                    (remaining.length === 1 && myApprovers.includes(remaining[0]) && curId.scRole === "planner")
                  );
                return `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(r.run_id)}</strong></td>
                    <td>${EcomAPI.esc(r.sku_key)} · ${EcomAPI.badge(UI.ROLE_LABELS[r.actor_role] || r.actor_role, "neutral")}</td>
                    <td>${EcomAPI.badge(UI.RUN_STATE_LABELS[r.status] || r.status, r.status === "COMPLETED" ? "success" : r.status === "PENDING_APPROVAL" ? "warning" : "danger")}</td>
                    <td class="num">
                      ${EcomAPI.esc(r.purchase_order?.erp_receipt?.po_number || r.purchase_order?.po_id || "-")}
                      ${aprId ? `<div style="font-size:11px;color:var(--ink-muted);">${EcomAPI.esc(aprId)}${apr ? ` · ${UI.APR_STATE_LABELS[apr.state] || apr.state}${apr.state === "PENDING" && remaining.length ? `（待 ${remaining.join("+")}）` : ""}` : ""}</div>` : ""}
                    </td>
                    <td class="num">${r.arrival ? `${r.arrival.eta}` : "-"}</td>
                    <td>
                      <div class="btn-row">
                        <button class="btn btn-ghost btn-sm wf-toggle-detail" data-run="${EcomAPI.esc(r.run_id)}">${isOpen ? "收起详情" : "查看详情"}</button>
                        ${r.status === "PENDING_APPROVAL" ? `
                          ${canDirectApproveAndResume ? `<button class="btn btn-success-soft btn-sm wf-apr-resume" data-run="${EcomAPI.esc(r.run_id)}" data-apr="${EcomAPI.esc(aprId)}">${curId.isAdmin ? "管理员批准并续跑" : `批准并续跑`}</button>` : ""}
                          ${apr && apr.state === "PENDING" ? `<button class="btn btn-secondary btn-sm wf-to-apr">前往审批 →</button>` : ""}
                          <button class="btn ${apr && (apr.state === "APPROVED" || apr.state === "EXECUTED") ? "btn-primary" : "btn-secondary"} btn-sm wf-resume-only" data-run="${EcomAPI.esc(r.run_id)}">继续执行</button>
                        ` : ""}
                      </div>
                    </td>
                  </tr>
                  <tr class="wf-detail-row" data-detail-for="${EcomAPI.esc(r.run_id)}" style="display:${isOpen ? "table-row" : "none"};">
                    <td colspan="6" style="padding:10px 12px;background:#fff;">${buildCheckpointDetail(r)}</td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>
      ` : `<div class="callout callout-info" style="margin-bottom:0;">暂无运行中的采购流程，可点击上方按钮发起。</div>`}
    </div>
  `;

  stage.querySelectorAll(".wf-to-apr").forEach(btn => {
    btn.addEventListener("click", () => switchSubtab("control_plane"));
  });

  stage.querySelectorAll(".wf-toggle-detail").forEach(btn => {
    btn.addEventListener("click", () => {
      const rid = btn.dataset.run;
      const row = stage.querySelector(`tr[data-detail-for="${CSS.escape(rid)}"]`);
      if (!row) return;
      if (expandedRuns.has(rid)) {
        expandedRuns.delete(rid);
        row.style.display = "none";
        btn.textContent = "查看详情";
      } else {
        expandedRuns.add(rid);
        row.style.display = "table-row";
        btn.textContent = "收起详情";
      }
    });
  });

  document.getElementById("btn-wf-run")?.addEventListener("click", async () => {
    const idNow = UI.getActiveIdentity();
    const skuVal = document.getElementById("wf-sku").value;
    const dtVal = document.getElementById("wf-date").value;
    const wfIdem = `wf-${skuVal}-${dtVal}`;
    try {
      const res = await EcomAPI.post("/api/supply-chain/workflow/run", {
        sku_key: skuVal,
        as_of: dtVal,
        idempotency_key: wfIdem,
        role: idNow.scRole,
      });
      expandedRuns.add(res.run_id);
      const toastType = res.status === "COMPLETED" ? "success" : res.status === "PENDING_APPROVAL" ? "info" : "warning";
      EcomAPI.toast(`流程状态：${UI.RUN_STATE_LABELS[res.status] || res.status}`, toastType);
      const bannerCls = res.status === "COMPLETED" ? "callout-success" : res.status === "PENDING_APPROVAL" ? "callout-warning" : "callout-danger";
      const banner = `<div class="callout ${bannerCls}" style="margin-bottom:0;"><strong>${EcomAPI.esc(res.run_id)} 执行结果：</strong>${EcomAPI.esc(res.explanation || "")}</div>`;
      await UI.renderWorkflowTab(stage, ctx, banner);
    } catch (err) {
      const outEl = document.getElementById("wf-last-out");
      if (outEl) outEl.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;"><strong>权限拦截（当前角色：${EcomAPI.esc(idNow.label)}）：</strong>${EcomAPI.esc(err.message)}</div>`;
      EcomAPI.toast(err.message, "error");
    }
  });

  stage.querySelectorAll(".wf-apr-resume").forEach(btn => {
    btn.addEventListener("click", async () => {
      const idNow = UI.getActiveIdentity();
      try {
        if (btn.dataset.apr) {
          await EcomAPI.post(`/api/control-plane/approvals/${btn.dataset.apr}/action`, {
            action: "approve",
            approver: idNow.approverName,
          });
        }
        const res = await EcomAPI.post(`/api/supply-chain/workflow/${btn.dataset.run}/resume`, {
          role: idNow.scRole,
          as_of: document.getElementById("wf-date").value,
        });
        expandedRuns.add(res.run_id);
        EcomAPI.toast(`流程已完成 · 采购单 ${res.purchase_order?.erp_receipt?.po_number || "-"}`, "success");
        const banner = `<div class="callout callout-success" style="margin-bottom:0;"><strong>${EcomAPI.esc(res.run_id)} 续跑完成：</strong>${EcomAPI.esc(res.explanation || "")}</div>`;
        await UI.renderWorkflowTab(stage, ctx, banner);
      } catch (err) {
        const outEl = document.getElementById("wf-last-out");
        if (outEl) outEl.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;">${EcomAPI.esc(err.message)}</div>`;
        EcomAPI.toast(err.message, "error");
      }
    });
  });

  stage.querySelectorAll(".wf-resume-only").forEach(btn => {
    btn.addEventListener("click", async () => {
      const idNow = UI.getActiveIdentity();
      try {
        const res = await EcomAPI.post(`/api/supply-chain/workflow/${btn.dataset.run}/resume`, {
          role: idNow.scRole,
          as_of: document.getElementById("wf-date").value,
        });
        expandedRuns.add(res.run_id);
        EcomAPI.toast(`当前状态：${UI.RUN_STATE_LABELS[res.status] || res.status}`, res.status === "COMPLETED" ? "success" : "info");
        await UI.renderWorkflowTab(stage, ctx);
      } catch (err) {
        const outEl = document.getElementById("wf-last-out");
        if (outEl) outEl.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;"><strong>权限或状态拦截（当前身份：${EcomAPI.esc(idNow.label)}）：</strong>${EcomAPI.esc(err.message)}</div>`;
        EcomAPI.toast(err.message, "error");
      }
    });
  });
};
