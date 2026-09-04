// Shared constants, formatters, identity helper & pagination bar for Supply Chain views
window.SupplyChainUI = window.SupplyChainUI || {};

Object.assign(window.SupplyChainUI, {
  OUTCOME_LABELS: {
    auto: "自动执行",
    approval: "需单人审批",
    approve_single: "单人审批",
    approve_dual: "双人审批",
    multi_approval: "需多级会签",
    deny: "禁止自动执行",
  },
  RISK_LABELS: { low: "低风险", medium: "中风险", high: "高风险" },
  APR_STATE_LABELS: {
    DRAFT: "草稿",
    PENDING: "待审批",
    APPROVED: "已批准",
    EXECUTED: "已执行",
    REJECTED: "已驳回",
  },
  PO_STATE_LABELS: {
    pending_approval: "待审批",
    confirmed: "已确认入单",
    rejected: "已驳回",
    denied: "策略拦截",
    failed: "下发失败",
  },
  RUN_STATE_LABELS: {
    COMPLETED: "已完成",
    PENDING_APPROVAL: "待审批",
    STOPPED: "已停止",
    REJECTED: "已驳回",
    FAILED: "执行失败",
  },
  ROLE_LABELS: { planner: "计划员", buyer: "采购员", viewer: "只读查看" },
  STOP_REASON_LABELS: {
    missing_sales: "销量缺失，禁止臆测",
    negative_inventory: "库存为负，账实异常",
    invalid_carton: "箱规为 0，无法整箱取整",
    budget_conflict: "货值超预算，不擅自减量",
    idempotency_conflict: "同单号数量冲突，防重拦截",
    no_compliant_supplier: "无合规供应商报价",
    no_replenishment_needed: "当前库存充足，无需补货",
    control_plane_denied: "审批风控策略拦截",
  },
  MODULE_LABELS: {
    supply_chain: "供应链计划",
    ads: "广告投放",
    ads_operations: "广告投放",
    control_plane: "审批测算",
    service: "客服合规",
    profit: "利润对账",
  },
  ACTION_LABELS: {
    create_purchase_order: "创建采购单",
    payment: "对外付款",
    read_inventory: "查询库存",
    update_ad_bid: "调整广告出价",
    update_ad_budget: "调整广告预算",
    add_negative_keyword: "添加否定词",
  },

  fmtNum(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "-";
    return Number(n.toFixed(2)).toString();
  },

  isUrgent(u) {
    return ["急", "紧急", "P0", "高"].includes(String(u || "").trim());
  },

  urgencyTone(u) {
    return window.SupplyChainUI.isUrgent(u) ? "danger" : "info";
  },

  addDays(isoDate, days, fallbackStr) {
    const todayStr = fallbackStr || new Date().toISOString().slice(0, 10);
    const base = new Date(`${isoDate || todayStr}T00:00:00`);
    if (Number.isNaN(base.getTime())) return todayStr;
    base.setDate(base.getDate() + days);
    return base.toISOString().slice(0, 10);
  },

  getActiveIdentity() {
    if (window.AppIdentity && typeof window.AppIdentity.get === "function") {
      return window.AppIdentity.get();
    }
    return {
      id: "planner",
      label: "计划员",
      category: "execution",
      scRole: "planner",
      approverName: "计划员",
      approverNames: [],
      isAdmin: false,
      canManageUsers: false,
      canManageSettings: false,
      desc: "可发起补货与采购流程、审批通过后续跑",
    };
  },

  renderPaginationBar(container, { page, totalPages, total, pageSize, onChange }) {
    if (!container) return;
    const pages = [];
    if (totalPages <= 7) {
      for (let i = 1; i <= totalPages; i++) pages.push(i);
    } else {
      pages.push(1);
      if (page > 3) pages.push("...");
      const start = Math.max(2, page - 1);
      const end = Math.min(totalPages - 1, page + 1);
      for (let i = start; i <= end; i++) pages.push(i);
      if (page < totalPages - 2) pages.push("...");
      pages.push(totalPages);
    }

    container.innerHTML = `
      <div class="pagination-bar">
        <div>共 <strong>${Number(total).toLocaleString()}</strong> 条 · 每页 ${pageSize} 条 · 第 <strong>${page}</strong> / ${totalPages} 页</div>
        <div class="pagination-controls">
          <button class="page-btn" data-p="${page - 1}" ${page <= 1 ? "disabled" : ""}>上一页</button>
          ${pages.map(p =>
            p === "..."
              ? `<span class="page-ellipsis">…</span>`
              : `<button class="page-btn ${p === page ? "active" : ""}" data-p="${p}">${p}</button>`
          ).join("")}
          <button class="page-btn" data-p="${page + 1}" ${page >= totalPages ? "disabled" : ""}>下一页</button>
          <span class="page-jump">
            跳至 <input type="number" class="page-jump-input" min="1" max="${totalPages}" value="${page}" /> 页
          </span>
        </div>
      </div>
    `;

    container.querySelectorAll(".page-btn[data-p]").forEach(btn => {
      btn.addEventListener("click", () => {
        const target = Number(btn.dataset.p);
        if (target >= 1 && target <= totalPages && target !== page) onChange(target);
      });
    });

    const jumpInput = container.querySelector(".page-jump-input");
    if (jumpInput) {
      jumpInput.addEventListener("keydown", e => {
        if (e.key === "Enter") {
          const target = Math.max(1, Math.min(totalPages, Number(jumpInput.value) || 1));
          if (target !== page) onChange(target);
        }
      });
    }
  },
});
