// Supply Chain Subtab 2: Supplier Quotes & Weighted Procurement Planning
window.SupplyChainUI = window.SupplyChainUI || {};

window.SupplyChainUI.renderProcurementTab = async function renderProcurementTab(stage, ctx) {
  const UI = window.SupplyChainUI;
  const { pendingContext, switchSubtab, getActiveSub } = ctx;

  const liveSc = await EcomAPI.get("/api/live/supply-chain");
  if (getActiveSub() !== "procurement") return;

  const isLive = Boolean(liveSc.connected && liveSc.quoted_skus?.length);
  const quotedSkus = isLive ? liveSc.quoted_skus : [];
  const handoff = pendingContext.procurement;
  pendingContext.procurement = null;

  const defaultSku = handoff?.sku || (isLive ? quotedSkus[0].sku : "store-A_T恤_白_M");
  const defaultQty = handoff?.qty || 240;

  const initialPlan = await EcomAPI.post("/api/supply-chain/procurement", {
    sku_key: defaultSku,
    required_qty: defaultQty,
  });
  if (getActiveSub() !== "procurement") return;

  let lastPlan = initialPlan;

  const hasDefaultInQuoted = isLive && quotedSkus.some(q => q.sku === defaultSku);
  const extraOptHtml = (isLive && !hasDefaultInQuoted)
    ? `<option value="${EcomAPI.esc(defaultSku)}" selected>${EcomAPI.esc(defaultSku)}（来自补货测算）</option>`
    : "";

  const quoteOptionsHtml = isLive
    ? extraOptHtml + quotedSkus.map(q =>
        `<option value="${EcomAPI.esc(q.sku)}" ${q.sku === defaultSku ? "selected" : ""}>${EcomAPI.esc(q.sku)}${q.product_name ? ` · ${EcomAPI.esc(q.product_name)}` : ""}（${q.quote_count} 家报价 · 最低 ${q.min_price} ${EcomAPI.esc(q.currency)}）</option>`
      ).join("")
    : `<option value="store-A_T恤_白_M" ${defaultSku === "store-A_T恤_白_M" ? "selected" : ""}>store-A_T恤_白_M</option><option value="TEE-RD-S" ${defaultSku === "TEE-RD-S" ? "selected" : ""}>TEE-RD-S</option>`;

  const liveSupHtml = liveSc.connected ? `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">供应商报价单（${liveSc.suppliers_total} 家供应商 · 共 ${Number(liveSc.quotes_total).toLocaleString()} 条报价）</h3>
        <div class="btn-row">
          <input type="text" id="quote-table-filter" placeholder="搜索 SKU / 供应商…" style="width:190px;padding:5px 10px;font-size:12.5px;" />
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>SKU / 报价单号</th><th>供应商</th><th>单价 / 币种</th><th>起订量</th><th>交期</th><th>状态</th><th>操作</th></tr></thead>
          <tbody id="quote-live-tbody"><tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">加载第 1 页……</td></tr></tbody>
        </table>
      </div>
      <div id="quote-pagination"></div>
    </div>
  ` : "";

  stage.innerHTML = `
    ${liveSupHtml}
    <div class="card" id="proc-score-card">
      <div class="card-header">
        <h3 class="card-title">供应商比价与综合评分</h3>
        <div class="btn-row">
          <div id="proc-rec-badge"></div>
          <button class="btn btn-primary btn-sm" id="btn-proc-to-po" style="display:none;">按推荐供应商建采购单 →</button>
        </div>
      </div>

      <div class="form-grid" style="margin-bottom:12px;">
        <div class="field" style="grid-column: span 2;">
          <label>选择比价 SKU</label>
          <select id="proc-sku">${quoteOptionsHtml}</select>
        </div>
        <div class="field">
          <label>计划采购数量</label>
          <input type="number" id="proc-qty" value="${defaultQty}" min="1" />
        </div>
        <div class="field" style="display:flex;align-items:flex-end;">
          <button class="btn btn-primary" id="btn-proc-run" style="height:37px;">重新评分</button>
        </div>
      </div>

      <div id="proc-result-box"></div>
    </div>
  `;

  function drawPlan(plan) {
    lastPlan = plan;
    const badgeEl = document.getElementById("proc-rec-badge");
    const boxEl = document.getElementById("proc-result-box");
    const toPoBtn = document.getElementById("btn-proc-to-po");
    if (!badgeEl || !boxEl) return;

    badgeEl.innerHTML = EcomAPI.badge(
      "推荐：" + (plan.recommended_supplier?.supplier_id || "无"),
      plan.recommended_supplier ? "success" : "warning"
    );
    if (toPoBtn) {
      toPoBtn.style.display = plan.status === "ok" && plan.recommended_supplier ? "inline-flex" : "none";
    }

    if (plan.status !== "ok" || !plan.ranked_suppliers?.length) {
      boxEl.innerHTML = `<div class="callout callout-warning" style="margin-bottom:0;">${EcomAPI.esc(plan.recommendation_reason || UI.STOP_REASON_LABELS[plan.stop_reason] || plan.stop_reason || "当前 SKU 暂无合规供应商报价")}</div>`;
      return;
    }

    boxEl.innerHTML = `
      <div class="callout callout-success"><strong>选商建议：</strong>${EcomAPI.esc(plan.recommendation_reason)}</div>
      <div class="grid-2">
        <div>
          <h4 class="card-title" style="margin-bottom:8px;">合规供应商排名</h4>
          <div class="table-wrap">
            <table>
              <thead><tr><th>供应商</th><th>单价</th><th>交期 / MOQ</th><th>价格分</th><th>交期分</th><th>质量分</th><th>MOQ分</th><th>综合分</th></tr></thead>
              <tbody>
                ${plan.ranked_suppliers.map((s, idx) => `
                  <tr>
                    <td>
                      <strong>${EcomAPI.esc(s.supplier_id)}</strong> ${idx === 0 ? EcomAPI.badge("推荐", "success") : ""}
                      <div style="font-size:11.5px;color:var(--ink-muted);">${EcomAPI.esc(s.name)}</div>
                      ${s.quality_note ? `<div style="font-size:11px;color:var(--warning);margin-top:2px;">质量提示：${EcomAPI.esc(s.quality_note)}</div>` : ""}
                    </td>
                    <td class="num">¥${s.price}</td>
                    <td class="num">${s.lead_time_days}天 / ${s.moq}</td>
                    <td class="num">${s.price_score}</td>
                    <td class="num">${s.lead_time_score}</td>
                    <td class="num">${s.quality_score}</td>
                    <td class="num">${s.moq_score}</td>
                    <td class="num"><strong>${s.total_score}</strong></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
        <div>
          <h4 class="card-title" style="margin-bottom:8px;">综合得分对比</h4>
          ${EcomCharts.renderHorizontalBars(
            plan.ranked_suppliers.map((s, i) => ({ label: `${s.supplier_id} · ${s.name}`, value: s.total_score, color: i === 0 ? "#059669" : "#64748b" })),
            100, " 分"
          )}
          ${plan.excluded_suppliers.length ? `
            <div class="callout callout-danger" style="margin-top:14px;margin-bottom:0;">
              <strong>资质不符已自动排除：</strong>
              ${plan.excluded_suppliers.map(e => `<div>${EcomAPI.esc(e.supplier_id)}（${EcomAPI.esc(e.name)}）：${EcomAPI.esc(e.reason)}</div>`).join("")}
            </div>
          ` : ""}
        </div>
      </div>
    `;
  }
  drawPlan(initialPlan);

  if (handoff) {
    document.getElementById("proc-score-card")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function runProc() {
    const skuEl = document.getElementById("proc-sku");
    if (!skuEl) return;
    const plan = await EcomAPI.post("/api/supply-chain/procurement", {
      sku_key: skuEl.value,
      required_qty: Number(document.getElementById("proc-qty")?.value || 100),
    });
    drawPlan(plan);
  }

  document.getElementById("btn-proc-run")?.addEventListener("click", runProc);
  document.getElementById("proc-sku")?.addEventListener("change", runProc);

  document.getElementById("btn-proc-to-po")?.addEventListener("click", () => {
    const rec = lastPlan?.recommended_supplier;
    if (!rec) return;
    pendingContext.execution = {
      sku: lastPlan.sku_key,
      supplier_id: rec.supplier_id,
      supplier_name: rec.name,
      qty: lastPlan.required_qty,
      unit_price: rec.price,
    };
    EcomAPI.toast(`已带入推荐供应商 ${rec.supplier_id}（¥${rec.price} × ${lastPlan.required_qty}）`, "info");
    switchSubtab("execution");
  });

  if (liveSc.connected) {
    let quoteQuery = "";
    const quotePageSize = 10;

    async function loadQuotesPage(page = 1, q = quoteQuery) {
      quoteQuery = q;
      const tbody = document.getElementById("quote-live-tbody");
      const pagEl = document.getElementById("quote-pagination");
      if (!tbody) return;
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 ${page} 页……</td></tr>`;
      try {
        const data = await EcomAPI.get(
          `/api/live/supply-chain/quotes?page=${page}&page_size=${quotePageSize}&q=${encodeURIComponent(q)}`
        );
        if (!document.getElementById("quote-live-tbody")) return;
        const items = data.items || [];
        tbody.innerHTML = items.map(row => `
          <tr>
            <td class="num"><strong>${EcomAPI.esc(row.sku)}</strong><div style="font-size:11px;color:var(--ink-muted);">${EcomAPI.esc(row.quote_no)}</div></td>
            <td>${EcomAPI.esc(row.supplier_name)} <span style="font-size:11px;color:var(--ink-muted);">(${EcomAPI.esc(row.supplier_code)})</span></td>
            <td class="num"><strong>${EcomAPI.esc(row.unit_price)} ${EcomAPI.esc(row.currency)}</strong></td>
            <td class="num">${row.minimum_quantity}</td>
            <td class="num">${row.lead_days} 天</td>
            <td>${EcomAPI.badge(row.enabled ? "生效中" : "已停用", row.enabled ? "success" : "neutral")}</td>
            <td><button class="btn btn-secondary btn-sm proc-pick-btn" data-sku="${EcomAPI.esc(row.sku)}" data-name="${EcomAPI.esc(row.product_name || "")}">比价</button></td>
          </tr>
        `).join("") || `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">无匹配报价</td></tr>`;

        tbody.querySelectorAll(".proc-pick-btn").forEach(btn => {
          btn.addEventListener("click", () => {
            const sku = btn.dataset.sku;
            const sel = document.getElementById("proc-sku");
            if (!sel) return;
            if (!Array.from(sel.options).some(o => o.value === sku)) {
              const opt = document.createElement("option");
              opt.value = sku;
              opt.textContent = `${sku}${btn.dataset.name ? " · " + btn.dataset.name : ""}`;
              sel.insertBefore(opt, sel.firstChild);
            }
            sel.value = sku;
            runProc();
            document.getElementById("proc-score-card")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          });
        });

        UI.renderPaginationBar(pagEl, {
          page: data.page || page,
          totalPages: data.total_pages || 1,
          total: data.total || 0,
          pageSize: quotePageSize,
          onChange: nextP => loadQuotesPage(nextP, quoteQuery),
        });
      } catch (err) {
        if (document.getElementById("quote-live-tbody")) {
          tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--danger);padding:16px;">加载失败：${EcomAPI.esc(err.message)}</td></tr>`;
        }
      }
    }

    loadQuotesPage(1, "");
    let qTimer = null;
    document.getElementById("quote-table-filter")?.addEventListener("input", e => {
      clearTimeout(qTimer);
      qTimer = setTimeout(() => loadQuotesPage(1, e.target.value), 300);
    });
  }
};
