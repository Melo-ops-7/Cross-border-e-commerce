// Supply Chain Subtab 1: Replenishment Decision & Live Suggestions
window.SupplyChainUI = window.SupplyChainUI || {};

window.SupplyChainUI.renderReplenishmentTab = async function renderReplenishmentTab(stage, ctx) {
  const UI = window.SupplyChainUI;
  const { todayStr, pendingContext, switchSubtab, getActiveSub } = ctx;

  const liveSc = await EcomAPI.get("/api/live/supply-chain");
  if (getActiveSub() !== "replenishment") return;

  const isLive = Boolean(liveSc.connected && liveSc.live_skus?.length);
  const liveSkus = isLive ? liveSc.live_skus : [];
  const defaultSku = isLive ? (liveSkus[0].sku_key || liveSkus[0].sku) : "TEE-RD-S";
  const defaultDate = isLive ? todayStr : "2026-03-31";
  const defaultKey = isLive ? `rep-${defaultSku}-${todayStr}` : "demo-tee-1";

  const initialCalc = await EcomAPI.post("/api/supply-chain/replenishment", {
    sku_key: defaultSku,
    as_of: defaultDate,
    idempotency_key: defaultKey,
  });
  if (getActiveSub() !== "replenishment") return;

  let lastDecisionData = initialCalc;

  function buildSkuOptions(onlyGap, selectedSku) {
    if (!isLive) {
      return `
        <option value="TEE-RD-S" ${selectedSku === "TEE-RD-S" ? "selected" : ""}>TEE-RD-S（圆领 T 恤 · 红色 S 码）</option>
        <option value="store-A_T恤_白_M" ${selectedSku === "store-A_T恤_白_M" ? "selected" : ""}>store-A_T恤_白_M（圆领 T 恤 · 白色 M 码）</option>
      `;
    }
    const list = onlyGap ? liveSkus.filter(s => Number(s.net_gap) > 0) : liveSkus;
    const finalList = list.length ? list : liveSkus;
    return finalList.map(s => {
      const u = String(s.urgency || "").trim();
      const tag = UI.isUrgent(u) ? `[${u}] ` : "";
      const keyVal = s.sku_key || s.sku;
      const storePart = s.store_name ? ` [${s.store_name}]` : "";
      const namePart = s.product_name ? ` · ${s.product_name}` : "";
      return `<option value="${EcomAPI.esc(keyVal)}" ${keyVal === selectedSku ? "selected" : ""}>${EcomAPI.esc(tag + s.sku + storePart + namePart)}（日销 ${UI.fmtNum(s.daily_sales)} · 缺口 ${UI.fmtNum(s.net_gap)}）</option>`;
    }).join("");
  }

  const liveRepCard = isLive ? `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">补货建议清单（共 ${Number(liveSc.replenishment_total).toLocaleString()} 条 · 在管 ${Number(liveSc.products_total)} SKU）</h3>
        <div class="btn-row">
          <input type="text" id="rep-table-filter" placeholder="搜索 SKU / 店铺…" style="width:210px;padding:5px 10px;font-size:12.5px;" />
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>SKU / 店铺</th><th>紧急度</th><th>日均销量</th><th>本地 / FBA / 在途</th><th>交期+安全</th><th>净缺口</th><th>ERP 建议</th><th>复算建议</th><th>预计断货日</th><th>操作</th></tr></thead>
          <tbody id="rep-live-tbody"><tr><td colspan="10" style="text-align:center;color:var(--ink-muted);padding:18px;">加载第 1 页……</td></tr></tbody>
        </table>
      </div>
      <div id="rep-pagination"></div>
    </div>
  ` : "";

  stage.innerHTML = `
    ${liveRepCard}
    <div class="card" id="rep-calc-card">
      <div class="card-header">
        <h3 class="card-title">单 SKU 补货测算 ${isLive ? EcomAPI.badge(`可选 ${liveSkus.length} 个实时 SKU`, "info") : ""}</h3>
        ${isLive ? `
          <label style="display:flex;align-items:center;gap:6px;font-size:12.5px;color:var(--ink-secondary);cursor:pointer;user-select:none;">
            <input type="checkbox" id="rep-only-gap" />
            仅看有缺口 SKU
          </label>
        ` : ""}
      </div>
      <div class="form-grid">
        <div class="field" style="grid-column: span 2;">
          <label>商品 SKU</label>
          <select id="rep-sku">${buildSkuOptions(false, defaultSku)}</select>
        </div>
        <div class="field"><label>测算基准日</label><input type="date" id="rep-date" value="${defaultDate}" /></div>
        <div class="field"><label>预算上限 (CNY，选填)</label><input type="number" id="rep-budget" placeholder="留空按默认预算 ¥10,000" min="0" step="500" /></div>
      </div>
      <input type="hidden" id="rep-key" value="${EcomAPI.esc(defaultKey)}" />
      <div class="btn-row">
        <button class="btn btn-primary" id="btn-run-rep">计算补货量</button>
        <button class="btn btn-secondary" id="btn-rep-to-proc">用此结果去比价 →</button>
      </div>
      <div id="rep-detail" style="margin-top:14px;"></div>
    </div>
  `;

  function drawRep(data) {
    lastDecisionData = data;
    const detailEl = document.getElementById("rep-detail");
    if (!detailEl) return;
    const dec = data.decision;
    const calc = dec.calculation;
    const inv = dec.inventory_facts;
    const rule = dec.rule;
    const stopCn = UI.STOP_REASON_LABELS[dec.outcome.stop_reason] || dec.outcome.stop_reason;
    const routeText = dec.outcome.status === "ok"
      ? (UI.OUTCOME_LABELS[dec.outcome.approval_route] || dec.outcome.approval_route || "-")
      : `已拦截：${stopCn || "请人工复核"}`;

    detailEl.innerHTML = `
      <div class="grid-4" style="margin-bottom:12px;">
        <div class="kpi-tile"><div class="kpi-label">日均销量 / 目标库存</div><div class="kpi-value" style="font-size:18px;">${calc ? `${calc.daily_avg} / ${calc.target_qty}` : "-"}</div><div class="kpi-meta">预计到仓日 ${calc?.target_arrival_date || "-"}${rule ? ` · 交期 ${rule.lead_time_days}+${rule.safety_days}天` : ""}</div></div>
        <div class="kpi-tile"><div class="kpi-label">净缺口 / 建议补货</div><div class="kpi-value" style="font-size:18px;color:var(--accent);">${calc ? `${calc.net_gap} → ${calc.suggested_qty} 件` : "-"}</div><div class="kpi-meta">有效在途 ${calc?.effective_in_transit ?? 0} 件${rule ? ` · 起订 ${rule.moq}` : ""}</div></div>
        <div class="kpi-tile"><div class="kpi-label">预计货值</div><div class="kpi-value" style="font-size:18px;color:${dec.outcome.status === "ok" ? "var(--success)" : "var(--danger)"};">${calc ? `¥${Number(calc.cargo_value_cny).toLocaleString()}` : "-"}</div><div class="kpi-meta">审批方式：${EcomAPI.esc(routeText)}</div></div>
        <div class="kpi-tile"><div class="kpi-label">当前库存结构</div><div class="kpi-value" style="font-size:15px;">本地 ${inv?.on_hand ?? 0} · FBA ${inv?.fba ?? 0}</div><div class="kpi-meta">预留 ${inv?.reserved ?? 0} · 不可用 ${inv?.unavailable ?? 0}</div></div>
      </div>
      <div class="callout ${dec.outcome.status === "ok" ? "callout-info" : "callout-warning"}" style="margin-bottom:0;"><strong>补货说明：</strong>${EcomAPI.esc(data.explanation)}</div>
    `;
    const toProcBtn = document.getElementById("btn-rep-to-proc");
    if (toProcBtn) {
      const canProceed = dec.outcome.status === "ok" && Number(calc?.suggested_qty || 0) > 0;
      toProcBtn.disabled = !canProceed;
      toProcBtn.title = canProceed ? "携带当前有效建议补货量进入供应商比价" : "当前补货已停止或建议补货量为 0，禁止继续比价采购";
    }
  }
  drawRep(initialCalc);

  async function runCalcForSelected() {
    const skuEl = document.getElementById("rep-sku");
    if (!skuEl) return;
    const sku = skuEl.value;
    const dt = document.getElementById("rep-date")?.value || todayStr;
    const key = document.getElementById("rep-key")?.value || `rep-${sku}-${dt}`;
    const rawBudget = document.getElementById("rep-budget")?.value?.trim();
    const payload = {
      sku_key: sku,
      as_of: dt,
      idempotency_key: key,
    };
    if (rawBudget !== "" && rawBudget != null && Number.isFinite(Number(rawBudget))) {
      payload.budget_override = Number(rawBudget);
    }
    const out = await EcomAPI.post("/api/supply-chain/replenishment", payload);
    drawRep(out);
  }

  document.getElementById("btn-run-rep")?.addEventListener("click", runCalcForSelected);
  document.getElementById("rep-sku")?.addEventListener("change", () => {
    const sku = document.getElementById("rep-sku").value;
    document.getElementById("rep-key").value = `rep-${sku}-${document.getElementById("rep-date").value || todayStr}`;
    runCalcForSelected();
  });

  document.getElementById("rep-only-gap")?.addEventListener("change", e => {
    const sel = document.getElementById("rep-sku");
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = buildSkuOptions(e.target.checked, prev);
    if (!Array.from(sel.options).some(o => o.value === prev) && sel.options.length) {
      sel.selectedIndex = 0;
      document.getElementById("rep-key").value = `rep-${sel.value}-${document.getElementById("rep-date").value || todayStr}`;
      runCalcForSelected();
    }
  });

  document.getElementById("btn-rep-to-proc")?.addEventListener("click", () => {
    const dec = lastDecisionData?.decision;
    const status = dec?.outcome?.status;
    const suggested = Number(dec?.calculation?.suggested_qty || 0);
    if (status !== "ok" || !(suggested > 0)) {
      const stopReason = UI.STOP_REASON_LABELS[dec?.outcome?.stop_reason] || dec?.outcome?.stop_reason || "当前建议补货量为 0";
      EcomAPI.toast(`无法进入比价：补货未通过（${stopReason}），严禁默认补数量继续采购`, "warning");
      return;
    }
    const sku = document.getElementById("rep-sku")?.value || defaultSku;
    pendingContext.procurement = { sku, qty: suggested };
    EcomAPI.toast(`已携带 ${sku}（建议补货 ${suggested} 件）进入供应商比价`, "info");
    switchSubtab("procurement");
  });

  if (isLive) {
    let repQuery = "";
    const pageSize = 10;

    async function loadRepPage(page = 1, q = repQuery) {
      repQuery = q;
      const tbody = document.getElementById("rep-live-tbody");
      const pagEl = document.getElementById("rep-pagination");
      if (!tbody) return;
      tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 ${page} 页……</td></tr>`;
      try {
        const data = await EcomAPI.get(
          `/api/live/supply-chain/replenishment?page=${page}&page_size=${pageSize}&q=${encodeURIComponent(q)}`
        );
        if (!document.getElementById("rep-live-tbody")) return;
        const items = data.items || [];
        tbody.innerHTML = items.map(r => `
          <tr>
            <td><strong class="num">${EcomAPI.esc(r.sku)}</strong><div style="font-size:11.5px;color:var(--ink-muted);">${EcomAPI.esc(r.store_name || r.product_name || "-")}</div></td>
            <td>${EcomAPI.badge(r.urgency || "-", UI.urgencyTone(r.urgency))}</td>
            <td class="num">${r.daily_sales === null || r.daily_sales === undefined ? `<span style="color:var(--warning);font-weight:600;">缺失</span>` : UI.fmtNum(r.daily_sales)}</td>
            <td class="num">${r.local_available} / ${r.fba_available} / ${r.inbound}</td>
            <td class="num">${r.lead_days}+${r.safety_days}天</td>
            <td class="num">${r.net_gap === null || r.net_gap === undefined ? "-" : UI.fmtNum(r.net_gap)}</td>
            <td class="num">${r.erp_suggested_qty ?? "-"}</td>
            <td class="num">${r.agent_status === "stop" || r.agent_suggested_qty === null || r.agent_suggested_qty === undefined ? EcomAPI.badge(UI.STOP_REASON_LABELS[r.agent_stop_reason] || "规则拦截", "warning") : `<strong style="color:var(--accent);">${r.agent_suggested_qty}</strong>`}</td>
            <td class="num" style="font-size:11.5px;">${EcomAPI.esc(r.stockout_date || "-")}</td>
            <td><button class="btn btn-secondary btn-sm rep-pick-btn" data-sku="${EcomAPI.esc(r.sku_key || r.sku)}" data-rawsku="${EcomAPI.esc(r.sku)}" data-store="${EcomAPI.esc(r.store_name || "")}" data-daily="${UI.fmtNum(r.daily_sales)}" data-gap="${UI.fmtNum(r.net_gap)}">测算</button></td>
          </tr>
        `).join("") || `<tr><td colspan="10" style="text-align:center;color:var(--ink-muted);padding:18px;">无匹配记录</td></tr>`;

        tbody.querySelectorAll(".rep-pick-btn").forEach(btn => {
          btn.addEventListener("click", () => {
            const sku = btn.dataset.sku;
            const sel = document.getElementById("rep-sku");
            if (!sel) return;
            if (!Array.from(sel.options).some(o => o.value === sku)) {
              const opt = document.createElement("option");
              opt.value = sku;
              opt.textContent = `${btn.dataset.rawsku || sku}${btn.dataset.store ? " [" + btn.dataset.store + "]" : ""}（日销 ${btn.dataset.daily} · 缺口 ${btn.dataset.gap}）`;
              sel.insertBefore(opt, sel.firstChild);
            }
            sel.value = sku;
            document.getElementById("rep-key").value = `rep-${sku}-${document.getElementById("rep-date").value || todayStr}`;
            runCalcForSelected();
            document.getElementById("rep-calc-card")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          });
        });

        UI.renderPaginationBar(pagEl, {
          page: data.page || page,
          totalPages: data.total_pages || 1,
          total: data.total || 0,
          pageSize,
          onChange: nextP => loadRepPage(nextP, repQuery),
        });
      } catch (err) {
        if (document.getElementById("rep-live-tbody")) {
          tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:var(--danger);padding:16px;">加载失败：${EcomAPI.esc(err.message)}</td></tr>`;
        }
      }
    }

    loadRepPage(1, "");
    let filterTimer = null;
    document.getElementById("rep-table-filter")?.addEventListener("input", e => {
      clearTimeout(filterTimer);
      filterTimer = setTimeout(() => loadRepPage(1, e.target.value), 300);
    });
  }
};
