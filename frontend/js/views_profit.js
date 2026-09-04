// View 3: Profit & Reconciliation (Clean 3-Tab Real-ERP Finance Center)
// Tab 1: 订单利润 | Tab 2: 结算与应收对账 | Tab 3: 应付账款与发票
window.Views = window.Views || {};

window.Views.profit = async function renderProfit(root) {
  let activeSub = "orders_profit";
  let showCaliberGuide = false;

  const COMMON_SKUS = [
    { sku: "TEE-RD-XL", name: "红色圆领 T 恤 XL" },
    { sku: "DRS-BK-M", name: "黑色连衣裙 M" },
    { sku: "SKT-BK-M", name: "黑色针织短裙 M" },
    { sku: "JKT-BK-L", name: "黑色夹克 L" },
    { sku: "PNT-RD-L", name: "红色直筒裤 L" },
    { sku: "HOD-OL-S", name: "橄榄绿连帽衫 S" },
  ];

  function fmtMoney(val, curr = "USD") {
    if (val === null || val === undefined || val === "") {
      return `<span style="color:var(--warning);font-weight:600;">待核实</span>`;
    }
    const sym = { USD: "$", GBP: "£", EUR: "€", CNY: "¥", JPY: "JPY ¥", CAD: "C$" }[String(curr).toUpperCase()] || "";
    return `${sym}${Number(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function statusBadge(status) {
    const s = String(status || "").toLowerCase();
    if (s === "verified" || s === "confirmed") return EcomAPI.badge("已核实", "success");
    if (s === "mismatch") return EcomAPI.badge("核对不一致", "danger");
    if (s === "legacy_unverified") return EcomAPI.badge("历史待核实", "warning");
    if (s === "draft") return EcomAPI.badge("草稿", "neutral");
    if (s === "voided") return EcomAPI.badge("已作废", "danger");
    return EcomAPI.badge(status || "待核实", "warning");
  }

  function invoiceStatusBadge(status) {
    const s = String(status || "").toLowerCase();
    if (s === "confirmed") return EcomAPI.badge("已确认", "success");
    if (s === "draft") return EcomAPI.badge("草稿", "neutral");
    if (s === "voided") return EcomAPI.badge("已作废", "danger");
    return EcomAPI.badge(status || "-", "neutral");
  }

  function renderPager(el, { page, totalPages, total, pageSize, onChange }) {
    if (!el) return;
    if (total <= pageSize) {
      el.innerHTML = total > 0
        ? `<div style="font-size:12px;color:var(--ink-muted);margin-top:10px;">共 ${Number(total).toLocaleString()} 条记录</div>`
        : "";
      return;
    }
    const pages = [];
    if (totalPages <= 7) {
      for (let i = 1; i <= totalPages; i++) pages.push(i);
    } else {
      pages.push(1);
      if (page > 3) pages.push("...");
      for (let i = Math.max(2, page - 1); i <= Math.min(totalPages - 1, page + 1); i++) pages.push(i);
      if (page < totalPages - 2) pages.push("...");
      pages.push(totalPages);
    }
    el.innerHTML = `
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
        </div>
      </div>
    `;
    el.querySelectorAll(".page-btn[data-p]").forEach(btn => {
      btn.addEventListener("click", () => {
        const target = Number(btn.dataset.p);
        if (target >= 1 && target <= totalPages && target !== page) onChange(target);
      });
    });
  }

  root.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
      <div class="subtabs" id="pr-tabs" style="margin-bottom:0;">
        <button class="subtab active" data-tab="orders_profit">订单利润</button>
        <button class="subtab" data-tab="reconcile">结算与应收对账</button>
        <button class="subtab" data-tab="ap_invoices">应付账款与发票</button>
      </div>
      <button class="btn btn-ghost btn-sm" id="btn-pr-caliber-help">? 口径说明</button>
    </div>

    <div id="pr-caliber-drawer" style="display:none;margin-bottom:14px;">
      <div class="card" style="background:var(--bg-subtle);margin-bottom:0;">
        <div class="card-header" style="margin-bottom:8px;">
          <h3 class="card-title">财务核算口径与底线规则</h3>
          <button class="btn btn-ghost btn-sm" id="btn-pr-caliber-close">收起</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;font-size:12.5px;color:var(--ink-secondary);">
          <div><strong>1. 订单利润口径（贡献利润）：</strong>净销售 − 平台与履约费用 − 按逐单历史汇率折算的商品成本；尚未扣除广告费、头程与公司管理费。</div>
          <div><strong>2. 严格隔离原则：</strong>不同币种订单严禁跨币种直接相加；多 SKU 组合单未提供明细成本时不重复归属；缺失成本/费用/汇率的订单自动阻断，绝不补 0。</div>
          <div><strong>3. 结算对账原则：</strong>按订单号、交易类型、币种与账期四维核对订单金额与应收金额；应收核平不代表银行已到账，缺失字段一律标「待核实」。</div>
          <div><strong>4. 多 SKU 汇总：</strong>所有汇总利润率均采用真实金额加权汇总，不使用简单算术平均。</div>
        </div>
      </div>
    </div>

    <div id="pr-stage"></div>
  `;

  document.getElementById("btn-pr-caliber-help")?.addEventListener("click", () => {
    showCaliberGuide = !showCaliberGuide;
    const el = document.getElementById("pr-caliber-drawer");
    if (el) el.style.display = showCaliberGuide ? "block" : "none";
  });
  document.getElementById("btn-pr-caliber-close")?.addEventListener("click", () => {
    showCaliberGuide = false;
    const el = document.getElementById("pr-caliber-drawer");
    if (el) el.style.display = "none";
  });

  root.querySelectorAll("#pr-tabs .subtab").forEach(btn => {
    btn.addEventListener("click", () => {
      root.querySelectorAll("#pr-tabs .subtab").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      activeSub = btn.dataset.tab;
      renderSub();
    });
  });

  async function renderSub() {
    const stage = document.getElementById("pr-stage");
    if (!stage) return;
    stage.innerHTML = `<div class="card loading-box">正在加载财务数据……</div>`;
    if (activeSub === "orders_profit") await renderOrdersProfitTab(stage);
    else if (activeSub === "reconcile") await renderReconcileTab(stage);
    else if (activeSub === "ap_invoices") await renderApInvoicesTab(stage);
  }

  // ============================================================
  // Tab 1: 订单利润 (SKU / 订单利润明细 + 月度业绩汇总)
  // ============================================================
  async function renderOrdersProfitTab(stage) {
    let currentSku = "TEE-RD-XL";
    let currentFrom = "2025-12-01";
    let currentTo = "2025-12-31";
    const detailPageSize = 10;

    stage.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">SKU / 订单利润查询</h2>
        </div>
        <div class="form-grid" style="margin-bottom:10px;">
          <div class="field" style="grid-column: span 2;">
            <label>选择常用 SKU 或输入任意 SKU / 订单号</label>
            <div style="display:flex;gap:6px;">
              <select id="sb-sku-preset" style="width:205px;">
                ${COMMON_SKUS.map(s => `<option value="${s.sku}">${s.sku} · ${s.name}</option>`).join("")}
              </select>
              <input type="text" id="sb-sku-input" value="${currentSku}" placeholder="输入 SKU 或订单号" style="flex:1;" />
            </div>
          </div>
          <div class="field"><label>开始日期</label><input type="date" id="sb-from" value="${currentFrom}" /></div>
          <div class="field"><label>结束日期</label><input type="date" id="sb-to" value="${currentTo}" /></div>
        </div>
        <div class="btn-row">
          <button class="btn btn-primary" id="btn-sb-query">查询利润</button>
          <button class="btn btn-secondary" id="btn-sb-llm">AI 财务解读</button>
        </div>
        <div id="sb-llm-out" style="margin-top:12px;"></div>
      </div>
      <div id="sb-result-box"><div class="card loading-box">正在按逐单历史汇率汇总订单利润……</div></div>
    `;

    // Fetch monthly summary in background once so it renders right alongside SKU profit
    const monthlyPromise = EcomAPI.get("/api/live/profit").catch(() => ({ connected: false }));

    document.getElementById("sb-sku-preset").addEventListener("change", e => {
      document.getElementById("sb-sku-input").value = e.target.value;
      loadBridge();
    });
    document.getElementById("sb-sku-input").addEventListener("keydown", e => {
      if (e.key === "Enter") loadBridge();
    });
    document.getElementById("btn-sb-query").addEventListener("click", loadBridge);

    document.getElementById("btn-sb-llm").addEventListener("click", async () => {
      const box = document.getElementById("sb-llm-out");
      box.innerHTML = `<div class="callout callout-info" style="margin-bottom:0;">正在生成财务解读……</div>`;
      try {
        const res = await EcomAPI.post("/api/live/profit/llm-explain", {
          mode: "sku_bridge",
          sku: document.getElementById("sb-sku-input").value.trim(),
          date_from: document.getElementById("sb-from").value,
          date_to: document.getElementById("sb-to").value,
        });
        if (res.status !== "ok") throw new Error(res.message || "生成失败");
        box.innerHTML = `
          <div class="callout callout-success" style="margin-bottom:0;">
            <strong>AI 财务解读</strong>
            <div class="insight-block" style="margin-top:8px;background:#ffffff;">${EcomAPI.renderMarkdown(res.guarded.sanitized_text)}</div>
          </div>`;
      } catch (err) {
        box.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;">${EcomAPI.esc(err.message)}</div>`;
      }
    });

    async function loadBridge() {
      currentSku = document.getElementById("sb-sku-input").value.trim();
      currentFrom = document.getElementById("sb-from").value;
      currentTo = document.getElementById("sb-to").value;
      const box = document.getElementById("sb-result-box");
      if (!box) return;
      box.innerHTML = `<div class="card loading-box">正在汇总订单利润……</div>`;
      document.getElementById("sb-llm-out").innerHTML = "";

      const [data, monthly] = await Promise.all([
        EcomAPI.get(`/api/live/profit/sku-bridge?sku=${encodeURIComponent(currentSku)}&date_from=${encodeURIComponent(currentFrom)}&date_to=${encodeURIComponent(currentTo)}&limit=100`),
        monthlyPromise,
      ]);
      if (!document.getElementById("sb-result-box")) return;

      if (!data.connected) {
        box.innerHTML = `<div class="callout callout-warning">当前 ERP 业务数据未连接，请在「系统设置」检查数据同步状态。</div>`;
        return;
      }

      const s = data.summary;
      const curr = data.currency || "USD";
      const idChk = data.identity_check || { passed: 0, failed: 0, unverifiable: 0, all_passed: true };
      const blockedMissing = data.missing_economics_count || 0;
      const blockedMultiSku = data.unallocated_multi_sku_count || 0;
      const hasAnomalies = blockedMissing > 0 || blockedMultiSku > 0 || idChk.failed > 0 || !data.is_complete_period;

      const anomalySummaryParts = [];
      if (blockedMissing > 0) anomalySummaryParts.push(`缺成本/费用单 ${blockedMissing} 笔（已剔除）`);
      if (blockedMultiSku > 0) anomalySummaryParts.push(`多 SKU 未分摊单 ${blockedMultiSku} 笔（已隔离防重算）`);
      if (idChk.failed > 0) anomalySummaryParts.push(`结算校验异常 ${idChk.failed} 笔`);
      if (!data.fetch_complete) anomalySummaryParts.push(`当前为部分样本统计`);

      const monthlyCardHtml = monthly && monthly.connected ? `
        <div class="card" style="margin-bottom:0;">
          <div class="card-header" style="margin-bottom:8px;">
            <h3 class="card-title">全店月度利润汇总</h3>
            <span style="font-size:12px;color:var(--ink-muted);">共 ${Number(monthly.profit_source_count || 0).toLocaleString()} 单</span>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>月份</th><th>订单数</th><th>贡献利润 (USD)</th></tr></thead>
              <tbody>
                ${(monthly.profit_summary?.rows || []).slice(0, 8).map(row => `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(row[0])}</strong></td>
                    <td class="num">${Number(row[1] || 0).toLocaleString()}</td>
                    <td class="num" style="color:var(--success);font-weight:700;">$${EcomAPI.esc(row[2])}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      ` : "";

      box.innerHTML = `
        ${hasAnomalies && anomalySummaryParts.length ? `
          <details class="callout ${idChk.failed > 0 ? "callout-danger" : "callout-warning"}" style="margin-bottom:14px;">
            <summary style="cursor:pointer;font-weight:600;">
              异常订单与口径提醒：${EcomAPI.esc(anomalySummaryParts.join(" · "))}（点击展开明细）
            </summary>
            <div style="margin-top:10px;font-size:12.5px;">
              ${data.coverage_note ? `<div style="margin-bottom:8px;">${EcomAPI.esc(data.coverage_note)}</div>` : ""}
              ${blockedMissing > 0 ? `
                <div style="margin-bottom:8px;"><strong>缺成本/费用快照订单（${blockedMissing} 单）：</strong></div>
                <div class="table-wrap" style="margin-bottom:8px;">
                  <table style="background:#ffffff;">
                    <thead><tr><th>订单号</th><th>日期</th><th>状态</th><th>说明</th></tr></thead>
                    <tbody>
                      ${(data.missing_economics_orders || []).slice(0, 10).map(m => `
                        <tr>
                          <td class="num"><strong>${EcomAPI.esc(m.order_sn)}</strong></td>
                          <td class="num">${EcomAPI.esc((m.order_time || "").slice(0, 10))}</td>
                          <td>${EcomAPI.esc(m.status_text)}</td>
                          <td style="font-size:12px;">${EcomAPI.esc(m.reason)}</td>
                        </tr>
                      `).join("")}
                    </tbody>
                  </table>
                </div>
              ` : ""}
              ${blockedMultiSku > 0 ? `
                <div style="margin-bottom:6px;"><strong>多 SKU 未分摊订单（${blockedMultiSku} 单）：</strong></div>
                <div class="table-wrap">
                  <table style="background:#ffffff;">
                    <thead><tr><th>订单号</th><th>包含 SKU</th><th>币种</th><th>说明</th></tr></thead>
                    <tbody>
                      ${(data.unallocated_multi_sku_orders || []).slice(0, 10).map(m => `
                        <tr>
                          <td class="num"><strong>${EcomAPI.esc(m.order_sn)}</strong></td>
                          <td class="num">${EcomAPI.esc((m.skus || []).join(", "))}</td>
                          <td>${EcomAPI.esc(m.currency)}</td>
                          <td style="font-size:12px;">${EcomAPI.esc(m.reason)}</td>
                        </tr>
                      `).join("")}
                    </tbody>
                  </table>
                </div>
              ` : ""}
            </div>
          </details>
        ` : ""}

        ${data.mixed_currency_blocked ? `
          <div class="card" style="border-color:var(--warning-border);background:var(--warning-bg);margin-bottom:14px;">
            <div class="card-header" style="margin-bottom:8px;">
              <h3 class="card-title">多币种订单已按币种分别统计</h3>
              ${EcomAPI.badge(`${(data.currency_groups || []).length} 种币种`, "warning")}
            </div>
            <div class="table-wrap">
              <table style="background:#ffffff;">
                <thead><tr><th>币种</th><th>有效订单</th><th>净销售</th><th>平台/履约费</th><th>商品成本</th><th>贡献利润</th><th>贡献率</th></tr></thead>
                <tbody>
                  ${(data.currency_groups || []).map(g => `
                    <tr>
                      <td><strong>${EcomAPI.esc(g.currency)}</strong></td>
                      <td class="num">${g.order_count}</td>
                      <td class="num">${fmtMoney(g.summary.net_sales, g.currency)}</td>
                      <td class="num">${fmtMoney(g.summary.fee_combined, g.currency)}</td>
                      <td class="num">${fmtMoney(g.summary.cogs_usd, g.currency)}</td>
                      <td class="num"><strong style="color:${g.summary.contribution_profit >= 0 ? "var(--success)" : "var(--danger)"};">${fmtMoney(g.summary.contribution_profit, g.currency)}</strong></td>
                      <td class="num">${g.summary.contribution_rate_pct !== null ? g.summary.contribution_rate_pct + "%" : "-"}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>
        ` : ""}

        <div class="grid-4" style="margin-bottom:14px;">
          <div class="kpi-tile">
            <div class="kpi-label">净销售</div>
            <div class="kpi-value">${data.mixed_currency_blocked ? `<span style="font-size:15px;color:var(--warning);">见分币种表</span>` : fmtMoney(s.net_sales, curr)}</div>
            <div class="kpi-meta">${data.mixed_currency_blocked ? "多币种分开统计" : `销售额 ${fmtMoney(s.gross_sales, curr)} − 退款 ${fmtMoney(s.refund, curr)}`}</div>
          </div>
          <div class="kpi-tile">
            <div class="kpi-label">贡献利润（未扣广告费）</div>
            <div class="kpi-value" style="color:${s.contribution_profit === null ? "var(--warning)" : (s.contribution_profit >= 0 ? "var(--success)" : "var(--danger)")};">${data.mixed_currency_blocked ? `<span style="font-size:15px;">见分币种表</span>` : fmtMoney(s.contribution_profit, curr)}</div>
            <div class="kpi-meta">${data.mixed_currency_blocked ? "按币种独立核算" : `费用 ${fmtMoney(s.fee_combined, curr)} · 成本 ${fmtMoney(s.cogs_usd, curr)}`}</div>
          </div>
          <div class="kpi-tile">
            <div class="kpi-label">贡献利润率</div>
            <div class="kpi-value" style="color:var(--accent);">${s.contribution_rate_pct !== null ? s.contribution_rate_pct + "%" : (data.mixed_currency_blocked ? "分币种看" : "-")}</div>
            <div class="kpi-meta">有效核算 ${data.valid_order_count} 单 / 匹配 ${data.total_matched_in_erp} 单</div>
          </div>
          <div class="kpi-tile">
            <div class="kpi-label">数据完整性</div>
            <div class="kpi-value" style="font-size:18px;color:${data.is_complete_period ? "var(--success)" : "var(--warning)"};">${data.is_complete_period ? "完整周期" : "存在剔除/样本"}</div>
            <div class="kpi-meta">${blockedMissing + blockedMultiSku > 0 ? `已阻断异常单 ${blockedMissing + blockedMultiSku} 笔` : "全部匹配单均参与核算"}</div>
          </div>
        </div>

        <div class="grid-2" style="margin-bottom:14px;">
          <div class="card" style="margin-bottom:0;">
            <h3 class="card-title" style="margin-bottom:10px;">利润构成拆解（${EcomAPI.esc(curr)}）</h3>
            ${data.valid_order_count > 0 && !data.mixed_currency_blocked
              ? EcomCharts.renderWaterfall(data.bridge_steps)
              : `<div class="callout callout-warning" style="margin-bottom:0;">${data.mixed_currency_blocked ? "多币种订单已在上表分币种列示。" : "当前条件下暂无可核算订单。"}</div>`}
          </div>
          ${monthlyCardHtml}
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">逐单利润明细（共 ${data.order_rows.length} 单）</h3>
            <span style="font-size:12px;color:var(--ink-muted);">按各订单交易日历史汇率折算成本</span>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>订单号 / 店铺</th><th>下单日期</th><th>销售额</th><th>平台/履约费</th><th>退款</th><th>结算额</th><th>商品成本</th><th>汇率</th><th>贡献利润</th></tr></thead>
              <tbody id="sb-order-tbody"></tbody>
            </table>
          </div>
          <div id="sb-order-pag"></div>
        </div>
      `;

      function renderOrderPage(p) {
        const tbody = document.getElementById("sb-order-tbody");
        const pagEl = document.getElementById("sb-order-pag");
        if (!tbody) return;
        const rows = data.order_rows || [];
        const totalPages = Math.max(1, Math.ceil(rows.length / detailPageSize));
        const slice = rows.slice((p - 1) * detailPageSize, p * detailPageSize);
        tbody.innerHTML = slice.map(r => `
          <tr>
            <td class="num">
              <strong>${EcomAPI.esc(r.order_sn)}</strong>
              <div style="font-size:11px;color:var(--ink-muted);">${EcomAPI.esc(r.store_name)} · ${EcomAPI.esc(r.status_text)}</div>
            </td>
            <td class="num">${EcomAPI.esc(r.order_time)}</td>
            <td class="num">${fmtMoney(r.gross, r.currency)}</td>
            <td class="num">${fmtMoney(r.fee, r.currency)}</td>
            <td class="num">${r.refund > 0 ? `<strong style="color:var(--danger);">${fmtMoney(r.refund, r.currency)}</strong>` : fmtMoney(0, r.currency)}</td>
            <td class="num">
              ${fmtMoney(r.settlement, r.currency)}
              ${r.settlement_source === "estimated" ? `<div style="font-size:10.5px;color:var(--warning);">估算结算</div>` : ""}
              ${r.identity_status === "failed" ? `<div style="font-size:10.5px;color:var(--danger);">核对异常</div>` : ""}
            </td>
            <td class="num">${fmtMoney(r.cogs_in_currency ?? r.cogs_usd, r.currency)}<div style="font-size:11px;color:var(--ink-muted);">¥${r.cogs_cny.toFixed(2)}</div></td>
            <td class="num">${r.fx_rate ?? "-"}</td>
            <td class="num"><strong style="color:${r.contribution_profit >= 0 ? "var(--success)" : "var(--danger)"};">${fmtMoney(r.contribution_profit, r.currency)}</strong></td>
          </tr>
        `).join("") || `<tr><td colspan="9" style="text-align:center;color:var(--ink-muted);padding:16px;">暂无订单明细</td></tr>`;

        renderPager(pagEl, {
          page: p,
          totalPages,
          total: rows.length,
          pageSize: detailPageSize,
          onChange: nextP => renderOrderPage(nextP),
        });
      }
      renderOrderPage(1);
    }

    loadBridge();
  }

  // ============================================================
  // Tab 2: 结算与应收对账 (全中文财务视图 + 分类聚焦筛查)
  // ============================================================
  async function renderReconcileTab(stage) {
    let activeView = "main";
    let lastData = null;

    stage.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">结算与应收账款对账</h2>
        </div>
        <div class="form-grid" style="margin-bottom:10px;">
          <div class="field"><label>按 SKU 筛选</label><input type="text" id="rc-sku" value="TEE-RD-XL" placeholder="留空查全部，或输如 TEE-RD-XL" /></div>
          <div class="field"><label>按指定订单号查询</label><input type="text" id="rc-order" value="" placeholder="例如 SO-20260916-OPEN-0299" /></div>
          <div class="field"><label>开始日期</label><input type="date" id="rc-from" value="2025-12-01" /></div>
          <div class="field"><label>结束日期</label><input type="date" id="rc-to" value="2025-12-31" /></div>
        </div>
        <div class="btn-row">
          <button class="btn btn-primary" id="btn-rc-run">开始对账</button>
          <button class="btn btn-secondary" id="btn-rc-llm">AI 对账解读</button>
        </div>
        <div id="rc-llm-out" style="margin-top:12px;"></div>
      </div>
      <div id="rc-result-box"><div class="card loading-box">正在核对订单与应收账款……</div></div>
    `;

    function renderReconcileView() {
      const box = document.getElementById("rc-result-box");
      if (!box || !lastData) return;
      const data = lastData;
      const c = data.counts;

      const diffRows = (data.main_rows || []).filter(r => r.diff !== null && r.diff !== undefined && r.diff !== 0);
      const pendingRows = (data.main_rows || []).filter(r => r.category !== "confirmed");

      let tableHtml = "";
      if (activeView === "main" || activeView === "diffs" || activeView === "pending") {
        const rows = activeView === "diffs" ? diffRows : (activeView === "pending" ? pendingRows : (data.main_rows || []));
        tableHtml = `
          <div class="table-wrap">
            <table>
              <thead><tr><th>订单号 / 状态</th><th>订单金额</th><th>应收金额</th><th>对账差额</th><th>已收金额</th><th>冲销 / 未收余额</th><th>核对状态 / 凭证</th><th>核查结论</th></tr></thead>
              <tbody>
                ${rows.map(r => `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(r.order_sn)}</strong><div style="font-size:11px;color:var(--ink-muted);">${EcomAPI.esc(r.order_time)} · ${EcomAPI.esc(r.status_text)} · ${EcomAPI.esc(r.payment_status)}</div></td>
                    <td class="num">${fmtMoney(r.expected_gross, r.currency)}</td>
                    <td class="num">${fmtMoney(r.actual_due, r.currency)}</td>
                    <td class="num">${r.diff === null || r.diff === undefined ? `<span style="color:var(--warning);font-weight:600;">待核实</span>` : (r.diff === 0 ? `<span style="color:var(--success);font-weight:600;">0.00</span>` : `<strong style="color:var(--danger);">${r.diff > 0 ? "+" : ""}${r.diff}</strong>`)}</td>
                    <td class="num">${fmtMoney(r.recorded_paid, r.currency)}</td>
                    <td class="num" style="font-size:12px;">冲销：${fmtMoney(r.reversed_amount, r.currency)}<br/>余额：${fmtMoney(r.balance, r.currency)}</td>
                    <td>${statusBadge(r.evidence_status)}<div style="font-size:11px;color:var(--ink-muted);margin-top:3px;">凭证：${r.voucher_ids.length ? r.voucher_ids.join(", ") : "无"}</div></td>
                    <td style="font-size:12px;">${EcomAPI.badge(r.category === "confirmed" ? "已核实" : "待核查", r.category === "confirmed" ? "success" : "warning")}<div style="margin-top:4px;color:var(--ink-secondary);">${EcomAPI.esc(r.finding)}</div></td>
                  </tr>
                `).join("") || `<tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">当前分类下无记录</td></tr>`}
              </tbody>
            </table>
          </div>
        `;
      } else if (activeView === "refunds") {
        const rows = data.refund_diverted || [];
        tableHtml = `
          <div class="table-wrap">
            <table>
              <thead><tr><th>订单号</th><th>日期</th><th>订单金额</th><th>退款金额</th><th>应收金额</th><th>冲销金额</th><th>核对状态</th><th>说明</th></tr></thead>
              <tbody>
                ${rows.map(rf => `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(rf.order_sn)}</strong></td>
                    <td class="num">${EcomAPI.esc(rf.order_time)}</td>
                    <td class="num">${fmtMoney(rf.gross_expected, rf.currency)}</td>
                    <td class="num"><strong style="color:var(--danger);">-${fmtMoney(rf.refund_amount, rf.currency)}</strong></td>
                    <td class="num">${fmtMoney(rf.ar_due_amount, rf.currency)}</td>
                    <td class="num">${fmtMoney(rf.ar_reversed_amount, rf.currency)}</td>
                    <td>${statusBadge(rf.ar_evidence_status)}</td>
                    <td style="font-size:12px;">${EcomAPI.esc(rf.note)}</td>
                  </tr>
                `).join("") || `<tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">无退款分流记录</td></tr>`}
              </tbody>
            </table>
          </div>
        `;
      } else if (activeView === "missing") {
        const rows = data.missing_economics || [];
        tableHtml = `
          <div class="table-wrap">
            <table>
              <thead><tr><th>订单号</th><th>状态 / 支付</th><th>原始金额（未采用）</th><th>应收金额</th><th>核对状态</th><th>原因说明</th></tr></thead>
              <tbody>
                ${rows.map(m => `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(m.order_sn)}</strong></td>
                    <td>${EcomAPI.esc(m.status_text)} / ${EcomAPI.esc(m.payment_status)}</td>
                    <td class="num">${EcomAPI.esc(m.top_level_amount)} ${EcomAPI.esc(m.currency)}</td>
                    <td class="num">${fmtMoney(m.ar_due_amount, m.currency)}</td>
                    <td>${statusBadge(m.ar_evidence_status)}</td>
                    <td style="font-size:12px;">${EcomAPI.esc(m.reason)}</td>
                  </tr>
                `).join("") || `<tr><td colspan="6" style="text-align:center;color:var(--ink-muted);padding:18px;">无缺费用明细订单</td></tr>`}
              </tbody>
            </table>
          </div>
        `;
      } else if (activeView === "unmatched") {
        const rows = data.unmatched_expected || [];
        tableHtml = `
          <div class="table-wrap">
            <table>
              <thead><tr><th>订单号</th><th>日期</th><th>订单金额</th><th>状态 / 支付</th><th>排查建议</th></tr></thead>
              <tbody>
                ${rows.map(u => `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(u.order_sn)}</strong></td>
                    <td class="num">${EcomAPI.esc(u.order_time)}</td>
                    <td class="num">${fmtMoney(u.expected_gross, u.currency)}</td>
                    <td>${EcomAPI.esc(u.status_text)} / ${EcomAPI.esc(u.payment_status)}</td>
                    <td style="font-size:12px;">${EcomAPI.esc(u.note)}</td>
                  </tr>
                `).join("") || `<tr><td colspan="5" style="text-align:center;color:var(--ink-muted);padding:18px;">所有订单均匹配到应收记录</td></tr>`}
              </tbody>
            </table>
          </div>
        `;
      }

      const viewTabs = [
        { key: "main", label: `全部对账 (${(data.main_rows || []).length})` },
        { key: "diffs", label: `有差额 (${diffRows.length})` },
        { key: "pending", label: `待核查 (${pendingRows.length})` },
        { key: "refunds", label: `退款单 (${(data.refund_diverted || []).length})` },
        { key: "missing", label: `缺明细单 (${(data.missing_economics || []).length})` },
        { key: "unmatched", label: `无应收记录 (${(data.unmatched_expected || []).length})` },
      ];

      box.innerHTML = `
        <div class="grid-4" style="margin-bottom:14px;">
          <div class="kpi-tile"><div class="kpi-label">已核对订单</div><div class="kpi-value">${c.checked_orders}</div><div class="kpi-meta">正常进入主对账 ${c.main_reconciled} 笔</div></div>
          <div class="kpi-tile"><div class="kpi-label">存在金额差额</div><div class="kpi-value" style="color:${c.amount_diffs ? "var(--danger)" : "var(--success)"};">${c.amount_diffs}</div><div class="kpi-meta">${c.amount_diffs ? "请优先排查差额单" : "当前对账金额一致"}</div></div>
          <div class="kpi-tile"><div class="kpi-label">待核查 / 不一致</div><div class="kpi-value" style="color:var(--warning);">${c.needs_verification}</div><div class="kpi-meta">应收核平不等同于资金已到账</div></div>
          <div class="kpi-tile"><div class="kpi-label">退款 / 缺明细 / 无应收</div><div class="kpi-value" style="font-size:20px;">${c.refund_diverted} / ${c.missing_economics} / ${c.unmatched_expected}</div><div class="kpi-meta">${c.row_expansion ? `一对多应收单 ${c.row_expansion} 笔已标注` : "已自动分类隔离"}</div></div>
        </div>

        <div class="card">
          <div class="card-header" style="flex-wrap:wrap;gap:8px;">
            <div class="btn-row">
              ${viewTabs.map(t => `
                <button class="chip-btn rc-view-btn" data-v="${t.key}" style="${activeView === t.key ? "border-color:var(--accent);color:var(--accent);background:var(--accent-soft);font-weight:600;" : ""}">${t.label}</button>
              `).join("")}
            </div>
            ${data.coverage_note ? `<span style="font-size:12px;color:var(--ink-muted);">${EcomAPI.esc(data.coverage_note)}</span>` : ""}
          </div>
          ${tableHtml}
        </div>
      `;

      box.querySelectorAll(".rc-view-btn").forEach(btn => {
        btn.addEventListener("click", () => {
          activeView = btn.dataset.v;
          renderReconcileView();
        });
      });
    }

    async function loadReconcile() {
      const box = document.getElementById("rc-result-box");
      if (!box) return;
      box.innerHTML = `<div class="card loading-box">正在核对订单与应收账款……</div>`;
      document.getElementById("rc-llm-out").innerHTML = "";

      const sku = document.getElementById("rc-sku").value.trim();
      const orderSn = document.getElementById("rc-order").value.trim();
      const dtFrom = document.getElementById("rc-from").value;
      const dtTo = document.getElementById("rc-to").value;

      const qs = `sku=${encodeURIComponent(sku)}&order_sn=${encodeURIComponent(orderSn)}&date_from=${encodeURIComponent(dtFrom)}&date_to=${encodeURIComponent(dtTo)}&limit=20`;
      const data = await EcomAPI.get(`/api/live/profit/reconcile?${qs}`);
      if (!document.getElementById("rc-result-box")) return;

      if (!data.connected) {
        box.innerHTML = `<div class="callout callout-warning">当前 ERP 业务数据未连接，请在「系统设置」检查数据同步状态。</div>`;
        return;
      }
      lastData = data;
      activeView = "main";
      renderReconcileView();
    }

    document.getElementById("btn-rc-run").addEventListener("click", loadReconcile);
    ["rc-sku", "rc-order"].forEach(id => {
      document.getElementById(id)?.addEventListener("keydown", e => {
        if (e.key === "Enter") loadReconcile();
      });
    });

    document.getElementById("btn-rc-llm").addEventListener("click", async () => {
      const box = document.getElementById("rc-llm-out");
      box.innerHTML = `<div class="callout callout-info" style="margin-bottom:0;">正在生成对账解读……</div>`;
      try {
        const res = await EcomAPI.post("/api/live/profit/llm-explain", {
          mode: "reconcile",
          sku: document.getElementById("rc-sku").value.trim(),
          order_sn: document.getElementById("rc-order").value.trim(),
          date_from: document.getElementById("rc-from").value,
          date_to: document.getElementById("rc-to").value,
        });
        if (res.status !== "ok") throw new Error(res.message || "生成失败");
        box.innerHTML = `
          <div class="callout callout-success" style="margin-bottom:0;">
            <strong>AI 对账解读</strong>
            <div class="insight-block" style="margin-top:8px;background:#ffffff;">${EcomAPI.renderMarkdown(res.guarded.sanitized_text)}</div>
          </div>`;
      } catch (err) {
        box.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;">${EcomAPI.esc(err.message)}</div>`;
      }
    });

    loadReconcile();
  }

  // ============================================================
  // Tab 3: 应付账款与发票 (领星真实采购应付 + 商业发票 + 汇率配置)
  // ============================================================
  async function renderApInvoicesTab(stage) {
    let subMode = "payables";
    let apPage = 1;
    let invPage = 1;
    const pageSize = 10;

    stage.innerHTML = `
      <div id="fx-banner-box"></div>
      <div class="card">
        <div class="card-header" style="flex-wrap:wrap;gap:10px;">
          <div class="btn-row">
            <button class="btn btn-primary btn-sm ap-mode-btn" data-m="payables">采购应付账款</button>
            <button class="btn btn-secondary btn-sm ap-mode-btn" data-m="invoices">商业发票登记</button>
          </div>
        </div>

        <div id="ap-filter-bar" style="display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end;margin-bottom:12px;"></div>
        <div id="ap-table-wrap"><div class="loading-box">正在加载……</div></div>
        <div id="ap-pager"></div>
      </div>
    `;

    function updateModeButtons() {
      stage.querySelectorAll(".ap-mode-btn").forEach(btn => {
        const active = btn.dataset.m === subMode;
        btn.classList.toggle("btn-primary", active);
        btn.classList.toggle("btn-secondary", !active);
      });
    }

    function renderFilterBar() {
      const bar = document.getElementById("ap-filter-bar");
      if (!bar) return;
      if (subMode === "payables") {
        bar.innerHTML = `
          <div class="field" style="flex:1;min-width:220px;">
            <label>搜索采购单号或供应商</label>
            <input type="text" id="ap-q" placeholder="例如 PO-AT-2026、广州锦禾……" />
          </div>
          <div class="field" style="width:160px;">
            <label>核对状态</label>
            <select id="ap-status">
              <option value="">全部状态</option>
              <option value="verified">已核实</option>
              <option value="mismatch">核对不一致</option>
              <option value="legacy_unverified">历史待核实</option>
            </select>
          </div>
          <button class="btn btn-primary" id="btn-ap-search" style="height:37px;">查询</button>
        `;
        document.getElementById("btn-ap-search").addEventListener("click", () => loadPayables(1));
        document.getElementById("ap-q").addEventListener("keydown", e => { if (e.key === "Enter") loadPayables(1); });
        document.getElementById("ap-status").addEventListener("change", () => loadPayables(1));
      } else {
        bar.innerHTML = `
          <div class="field" style="flex:1;min-width:220px;">
            <label>搜索发票号、关联单号或往来方</label>
            <input type="text" id="inv-q" placeholder="例如 CI-S-、SO-、客户或供应商名……" />
          </div>
          <div class="field" style="width:130px;">
            <label>发票类型</label>
            <select id="inv-dir">
              <option value="">全部类型</option>
              <option value="sales">销售发票</option>
              <option value="purchase">采购发票</option>
            </select>
          </div>
          <div class="field" style="width:130px;">
            <label>状态</label>
            <select id="inv-status">
              <option value="">全部状态</option>
              <option value="confirmed">已确认</option>
              <option value="draft">草稿</option>
              <option value="voided">已作废</option>
            </select>
          </div>
          <button class="btn btn-primary" id="btn-inv-search" style="height:37px;">查询</button>
        `;
        document.getElementById("btn-inv-search").addEventListener("click", () => loadInvoices(1));
        document.getElementById("inv-q").addEventListener("keydown", e => { if (e.key === "Enter") loadInvoices(1); });
        document.getElementById("inv-dir").addEventListener("change", () => loadInvoices(1));
        document.getElementById("inv-status").addEventListener("change", () => loadInvoices(1));
      }
    }

    function renderFxBanner(rates) {
      const el = document.getElementById("fx-banner-box");
      if (!el) return;
      if (!rates || !rates.length) {
        el.innerHTML = "";
        return;
      }
      el.innerHTML = `
        <div class="card" style="padding:12px 16px;margin-bottom:14px;">
          <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;font-size:13px;">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <strong>当前预算汇率配置</strong>
              ${rates.map(r => `
                <span class="badge badge-info">1 ${EcomAPI.esc(r.base_currency)} = ${r.rate ?? "-"} ${EcomAPI.esc(r.quote_currency)}</span>
                <span style="color:var(--ink-muted);font-size:12px;">生效日期：${EcomAPI.esc(r.effective_date)}${r.reason ? ` · ${EcomAPI.esc(r.reason)}` : ""}</span>
              `).join("")}
            </div>
            <span style="font-size:11.5px;color:var(--ink-muted);">仅作用于未来新单，不追溯修改历史订单汇率</span>
          </div>
        </div>
      `;
    }

    async function loadPayables(page = 1) {
      apPage = page;
      const wrap = document.getElementById("ap-table-wrap");
      const pager = document.getElementById("ap-pager");
      if (!wrap) return;
      wrap.innerHTML = `<div class="loading-box">正在加载采购应付账款……</div>`;
      const q = document.getElementById("ap-q")?.value.trim() || "";
      const st = document.getElementById("ap-status")?.value || "";
      let data;
      try {
        data = await EcomAPI.get(`/api/live/profit/payables?page=${page}&page_size=${pageSize}&q=${encodeURIComponent(q)}&status=${encodeURIComponent(st)}`);
      } catch (err) {
        if (document.getElementById("ap-table-wrap")) {
          wrap.innerHTML = `<div class="callout callout-danger">加载失败：${EcomAPI.esc(err.message)}</div>`;
        }
        return;
      }
      if (!document.getElementById("ap-table-wrap")) return;
      if (!data.connected) {
        wrap.innerHTML = `<div class="callout callout-warning">当前 ERP 业务数据未连接，请在「系统设置」检查数据同步状态。</div>`;
        if (pager) pager.innerHTML = "";
        return;
      }
      wrap.innerHTML = `
        <div class="table-wrap">
          <table>
            <thead><tr><th>采购单号</th><th>供应商</th><th>采购单状态</th><th>订单金额</th><th>应付金额</th><th>已付金额</th><th>未付余额</th><th>核对状态</th></tr></thead>
            <tbody>
              ${(data.items || []).map(r => `
                <tr>
                  <td class="num"><strong>${EcomAPI.esc(r.order_sn)}</strong></td>
                  <td>${EcomAPI.esc(r.counterparty)}</td>
                  <td>${EcomAPI.badge(r.order_status, "neutral")}</td>
                  <td class="num">${fmtMoney(r.ordered_amount, r.currency)}</td>
                  <td class="num">${fmtMoney(r.due_amount, r.currency)}</td>
                  <td class="num">${fmtMoney(r.recorded_paid, r.currency)}</td>
                  <td class="num"><strong style="color:${r.balance > 0 ? "var(--warning)" : "var(--success)"};">${fmtMoney(r.balance, r.currency)}</strong></td>
                  <td>${statusBadge(r.evidence_status)}</td>
                </tr>
              `).join("") || `<tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">无符合条件的应付账款记录</td></tr>`}
            </tbody>
          </table>
        </div>
      `;
      renderPager(pager, {
        page: data.page || page,
        totalPages: data.total_pages || 1,
        total: data.total || 0,
        pageSize,
        onChange: nextP => loadPayables(nextP),
      });
    }

    async function loadInvoices(page = 1) {
      invPage = page;
      const wrap = document.getElementById("ap-table-wrap");
      const pager = document.getElementById("ap-pager");
      if (!wrap) return;
      wrap.innerHTML = `<div class="loading-box">正在加载商业发票……</div>`;
      const q = document.getElementById("inv-q")?.value.trim() || "";
      const dir = document.getElementById("inv-dir")?.value || "";
      const st = document.getElementById("inv-status")?.value || "";
      let data;
      try {
        data = await EcomAPI.get(`/api/live/profit/invoices?page=${page}&page_size=${pageSize}&q=${encodeURIComponent(q)}&direction=${encodeURIComponent(dir)}&status=${encodeURIComponent(st)}`);
      } catch (err) {
        if (document.getElementById("ap-table-wrap")) {
          wrap.innerHTML = `<div class="callout callout-danger">加载失败：${EcomAPI.esc(err.message)}</div>`;
        }
        return;
      }
      if (!document.getElementById("ap-table-wrap")) return;
      if (!data.connected) {
        wrap.innerHTML = `<div class="callout callout-warning">当前 ERP 业务数据未连接，请在「系统设置」检查数据同步状态。</div>`;
        if (pager) pager.innerHTML = "";
        return;
      }
      renderFxBanner(data.exchange_rates);
      wrap.innerHTML = `
        <div class="table-wrap">
          <table>
            <thead><tr><th>发票号</th><th>类型</th><th>关联单号</th><th>往来方</th><th>开票日期</th><th>发票金额</th><th>状态</th><th>商品明细</th></tr></thead>
            <tbody>
              ${(data.items || []).map(r => `
                <tr>
                  <td class="num"><strong>${EcomAPI.esc(r.invoice_no)}</strong></td>
                  <td>${EcomAPI.badge(r.direction === "purchase" ? "采购发票" : "销售发票", r.direction === "purchase" ? "warning" : "info")}</td>
                  <td class="num">${EcomAPI.esc(r.source_order_no)}</td>
                  <td>${EcomAPI.esc(r.counterparty_name)}</td>
                  <td class="num">${EcomAPI.esc(r.issue_date)}</td>
                  <td class="num"><strong>${fmtMoney(r.amount, r.currency)}</strong></td>
                  <td>${invoiceStatusBadge(r.status)}</td>
                  <td style="font-size:12px;color:var(--ink-secondary);max-width:220px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${EcomAPI.esc(r.item_summary)}">${EcomAPI.esc(r.item_summary)}</td>
                </tr>
              `).join("") || `<tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">无符合条件的商业发票</td></tr>`}
            </tbody>
          </table>
        </div>
      `;
      renderPager(pager, {
        page: data.page || page,
        totalPages: data.total_pages || 1,
        total: data.total || 0,
        pageSize,
        onChange: nextP => loadInvoices(nextP),
      });
    }

    stage.querySelectorAll(".ap-mode-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        subMode = btn.dataset.m;
        updateModeButtons();
        renderFilterBar();
        if (subMode === "payables") loadPayables(1);
        else loadInvoices(1);
      });
    });

    updateModeButtons();
    renderFilterBar();
    // Load active exchange rate banner once alongside initial payables page
    EcomAPI.get("/api/live/profit/invoices?page=1&page_size=5").then(d => {
      if (d && d.connected) renderFxBanner(d.exchange_rates);
    }).catch(() => {});
    loadPayables(apPage);
  }

  renderSub();
};
