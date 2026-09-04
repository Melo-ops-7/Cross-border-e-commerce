// View 2: Supply Chain Planning & Governance Orchestrator
// Modular subtab views live under frontend/js/supply_chain/*.js
window.Views = window.Views || {};

window.Views.supply_chain = async function renderSupplyChain(root) {
  let activeSub = "replenishment";
  const todayStr = new Date().toISOString().slice(0, 10);

  const pendingContext = {
    procurement: null,
    execution: null,
  };
  const expandedRuns = new Set();
  const cpState = {
    cmpAmount: 4800,
    cmpAction: "create_purchase_order",
    auditFilters: {
      source_module: "",
      action_type: "",
      risk_level: "",
      outcome: "",
      object_ref: "",
    },
    auditPage: 1,
  };

  function switchSubtab(targetTab) {
    activeSub = targetTab;
    root.querySelectorAll("#sc-tabs .subtab").forEach(b => {
      b.classList.toggle("active", b.dataset.tab === targetTab);
    });
    renderSub();
  }

  const ctx = {
    todayStr,
    pendingContext,
    expandedRuns,
    cpState,
    getActiveSub: () => activeSub,
    switchSubtab,
  };

  if (window._scIdentityHandler) {
    window.removeEventListener("ecom:identity-changed", window._scIdentityHandler);
  }
  window._scIdentityHandler = () => {
    if (document.getElementById("sc-stage")) {
      renderSub();
    }
  };
  window.addEventListener("ecom:identity-changed", window._scIdentityHandler);

  let showRulesGuide = false;

  root.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
      <div class="subtabs" id="sc-tabs" style="margin-bottom:0;">
        <button class="subtab active" data-tab="replenishment">补货建议</button>
        <button class="subtab" data-tab="procurement">供应商比价</button>
        <button class="subtab" data-tab="execution">采购单执行</button>
        <button class="subtab" data-tab="arrivals">到货跟踪</button>
        <button class="subtab" data-tab="workflow">采购流程</button>
        <button class="subtab" data-tab="control_plane">审批与审计</button>
      </div>
      <button class="btn btn-ghost btn-sm" id="btn-sc-rules-help">? 规则说明</button>
    </div>
    <div id="sc-rules-drawer" style="display:none;margin-bottom:14px;">
      <div class="card" style="background:var(--bg-subtle);margin-bottom:0;">
        <div class="card-header" style="margin-bottom:8px;">
          <h3 class="card-title">供应链补货与采购审批规则</h3>
          <button class="btn btn-ghost btn-sm" id="btn-sc-rules-close">收起</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;font-size:12.5px;color:var(--ink-secondary);">
          <div><strong>1. 补货风控：</strong>缺销量、箱规非法、超预算等异常会自动拦截，不会按默认值盲目建单。</div>
          <div><strong>2. 供应商比价：</strong>先过滤停用/过期/不满足 MOQ 的供应商，再按价格、交期、质量与起订量加权推荐。</div>
          <div><strong>3. 采购单与防重：</strong>采购单价严格绑定所选供应商有效报价，并自动执行幂等校验，防止重复下单。</div>
          <div><strong>4. 审批与权限：</strong>按金额自动匹配单级或多级会签，未获批准前禁止下发，所有动作自动记入操作审计。</div>
        </div>
      </div>
    </div>
    <div id="sc-stage"></div>
  `;

  document.getElementById("btn-sc-rules-help")?.addEventListener("click", () => {
    showRulesGuide = !showRulesGuide;
    const el = document.getElementById("sc-rules-drawer");
    if (el) el.style.display = showRulesGuide ? "block" : "none";
  });
  document.getElementById("btn-sc-rules-close")?.addEventListener("click", () => {
    showRulesGuide = false;
    const el = document.getElementById("sc-rules-drawer");
    if (el) el.style.display = "none";
  });

  root.querySelectorAll("#sc-tabs .subtab").forEach(btn => {
    btn.addEventListener("click", () => switchSubtab(btn.dataset.tab));
  });

  async function renderSub() {
    const stage = document.getElementById("sc-stage");
    if (!stage) return;
    stage.innerHTML = `<div class="card loading-box">加载中……</div>`;
    const UI = window.SupplyChainUI || {};
    if (activeSub === "replenishment") await UI.renderReplenishmentTab(stage, ctx);
    else if (activeSub === "procurement") await UI.renderProcurementTab(stage, ctx);
    else if (activeSub === "execution") await UI.renderExecutionTab(stage, ctx);
    else if (activeSub === "arrivals") await UI.renderArrivalsTab(stage, ctx);
    else if (activeSub === "workflow") await UI.renderWorkflowTab(stage, ctx);
    else if (activeSub === "control_plane") await UI.renderControlPlaneTab(stage, ctx);
  }

  renderSub();
};
