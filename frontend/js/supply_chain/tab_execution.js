// Supply Chain Subtab 3: PO Execution (Local Mock Write + Live Lingxing Read-Only POs)
window.SupplyChainUI = window.SupplyChainUI || {};

window.SupplyChainUI.renderExecutionTab = async function renderExecutionTab(stage, ctx, execBannerHtml = "") {
  const UI = window.SupplyChainUI;
  const { todayStr, pendingContext, switchSubtab, getActiveSub } = ctx;

  const [liveSc, runsData, cpSnapshot] = await Promise.all([
    EcomAPI.get("/api/live/supply-chain"),
    EcomAPI.get("/api/supply-chain/runs"),
    EcomAPI.get("/api/control-plane/state"),
  ]);
  if (getActiveSub() !== "execution") return;

  const isLive = Boolean(liveSc.connected && liveSc.live_skus?.length);
  const liveSkus = isLive ? liveSc.live_skus : [];
  const liveSuppliers = isLive ? (liveSc.suppliers || []) : [];

  const DISABLED_SUP_TOKENS = new Set(["停用", "禁用", "disabled", "inactive", "stopped", "suspended", "expired", "blacklisted"]);
  const ACTIVE_QUOTE_TOKENS = new Set(["effective", "active", "ok", "生效中", "启用", ""]);

  function extractBaseSku(skuKey) {
    const s = String(skuKey || "").trim();
    return s.includes("::") ? s.split("::")[1] : s;
  }

  const supplierNameMap = {};
  const supplierEnabledMap = {};
  if (isLive) {
    if (liveSc.supplier_enabled_map && typeof liveSc.supplier_enabled_map === "object") {
      Object.entries(liveSc.supplier_enabled_map).forEach(([code, ok]) => {
        supplierEnabledMap[String(code).trim()] = Boolean(ok);
      });
    }
    liveSuppliers.forEach(s => {
      const code = String(s.supplier_code || "").trim();
      if (!code) return;
      supplierNameMap[code] = s.name || code;
      if (!(code in supplierEnabledMap)) {
        const st = String(s.status_text || s.status || "").trim().toLowerCase();
        supplierEnabledMap[code] = s.enabled !== false && !DISABLED_SUP_TOKENS.has(st);
      }
    });
  } else {
    supplierNameMap["SUP-B"] = "深圳快反智造厂";
    supplierNameMap["SUP-A"] = "华南低价服饰厂";
    supplierEnabledMap["SUP-B"] = true;
    supplierEnabledMap["SUP-A"] = true;
  }

  // Strictly bind authoritative valid quotes per (baseSku, supplier_code) — NEVER mix SKU lowest cost onto another supplier!
  const validQuotesBySku = {};
  if (isLive) {
    const hasMasterMap = Object.keys(supplierEnabledMap).length > 0;
    const perSkuSup = {};
    (liveSc.quotes || []).forEach(q => {
      const sku = String(q.sku || "").trim();
      const code = String(q.supplier_code || "").trim();
      const price = Number(q.unit_price);
      if (!sku || !code || !Number.isFinite(price) || price <= 0) return;
      if (q.enabled === false) return;
      const qStatus = String(q.status || "effective").trim().toLowerCase();
      if (!ACTIVE_QUOTE_TOKENS.has(qStatus)) return;
      if (hasMasterMap && supplierEnabledMap[code] !== true) return;
      const entry = {
        supplier_code: code,
        supplier_name: q.supplier_name || supplierNameMap[code] || code,
        unit_price: price,
        moq: Math.max(1, Number(q.minimum_quantity) || 1),
        lead_days: Math.max(1, Number(q.lead_days) || 14),
      };
      if (!perSkuSup[sku]) perSkuSup[sku] = {};
      if (!perSkuSup[sku][code] || price < perSkuSup[sku][code].unit_price) {
        perSkuSup[sku][code] = entry;
      }
      if (!supplierNameMap[code]) supplierNameMap[code] = entry.supplier_name;
    });
    Object.entries(perSkuSup).forEach(([sku, bySup]) => {
      validQuotesBySku[sku] = Object.values(bySup).sort(
        (a, b) => a.unit_price - b.unit_price || a.supplier_code.localeCompare(b.supplier_code)
      );
    });
  } else {
    validQuotesBySku["store-A_T恤_白_M"] = [
      { supplier_code: "SUP-B", supplier_name: "深圳快反智造厂", unit_price: 11, moq: 100, lead_days: 7 },
      { supplier_code: "SUP-A", supplier_name: "华南低价服饰厂", unit_price: 10, moq: 120, lead_days: 30 },
    ];
    validQuotesBySku["TEE-RD-S"] = [
      { supplier_code: "SUP-B", supplier_name: "深圳快反智造厂", unit_price: 39, moq: 24, lead_days: 10 },
      { supplier_code: "SUP-A", supplier_name: "华南低价服饰厂", unit_price: 37, moq: 48, lead_days: 28 },
    ];
  }

  function findQuote(skuKey, supCode) {
    const list = validQuotesBySku[extractBaseSku(skuKey)] || [];
    return list.find(q => q.supplier_code === supCode) || null;
  }

  function buildSupplierOptionsState(skuKey, preferredSup, fallbackHandoff = null) {
    const skuQuotes = validQuotesBySku[extractBaseSku(skuKey)] || [];
    const quotedCodes = new Set(skuQuotes.map(q => q.supplier_code));

    const ordered = [];
    skuQuotes.forEach(q => {
      ordered.push({
        code: q.supplier_code,
        label: `${q.supplier_code} · ${q.supplier_name}（有效报价 ¥${q.unit_price} · MOQ ${q.moq}）`,
        quote: q,
      });
    });

    const extraSuppliers = isLive
      ? liveSuppliers
          .filter(s => s.supplier_code && supplierEnabledMap[s.supplier_code] !== false && !quotedCodes.has(s.supplier_code))
          .map(s => ({ code: s.supplier_code, name: s.name || s.supplier_code }))
      : ["SUP-B", "SUP-A"].filter(c => !quotedCodes.has(c)).map(c => ({ code: c, name: supplierNameMap[c] || c }));

    extraSuppliers.forEach(s => {
      ordered.push({
        code: s.code,
        label: `${s.code} · ${s.name}（该 SKU 暂无有效报价）`,
        quote: null,
      });
    });

    if (preferredSup && !ordered.some(o => o.code === preferredSup)) {
      const hName = fallbackHandoff?.supplier_id === preferredSup && fallbackHandoff?.supplier_name
        ? ` · ${fallbackHandoff.supplier_name}`
        : "";
      ordered.unshift({
        code: preferredSup,
        label: `${preferredSup}${hName}`,
        quote: null,
      });
    }

    let chosenSup = "";
    if (preferredSup && quotedCodes.has(preferredSup)) {
      chosenSup = preferredSup;
    } else if (skuQuotes.length > 0) {
      chosenSup = skuQuotes[0].supplier_code;
    } else if (preferredSup) {
      chosenSup = preferredSup;
    } else if (ordered.length > 0) {
      chosenSup = ordered[0].code;
    }

    const matchedQuote = findQuote(skuKey, chosenSup);
    let chosenPrice = matchedQuote ? matchedQuote.unit_price : "";
    if (
      chosenPrice === "" &&
      fallbackHandoff &&
      fallbackHandoff.sku === skuKey &&
      fallbackHandoff.supplier_id === chosenSup &&
      Number(fallbackHandoff.unit_price) > 0
    ) {
      chosenPrice = Number(fallbackHandoff.unit_price);
    }

    const optionsHtml = ordered.map(o =>
      `<option value="${EcomAPI.esc(o.code)}" ${o.code === chosenSup ? "selected" : ""}>${EcomAPI.esc(o.label)}</option>`
    ).join("");

    return { chosenSup, chosenPrice, matchedQuote, optionsHtml };
  }

  function renderPriceHintHtml(skuKey, supCode, quoteObj) {
    if (quoteObj) {
      return `<span style="color:var(--success,#059669);">有效报价：¥${quoteObj.unit_price}（起订量 ${quoteObj.moq} · 交期 ${quoteObj.lead_days} 天）</span>`;
    }
    return `<span style="color:var(--danger,#dc2626);">当前供应商对「${EcomAPI.esc(extractBaseSku(skuKey))}」暂无有效报价，请切换有报价供应商或先维护报价。</span>`;
  }

  const handoff = pendingContext.execution;
  pendingContext.execution = null;

  const skuQtyMap = {};
  if (isLive) {
    liveSkus.forEach(s => {
      const k = s.sku_key || s.sku;
      skuQtyMap[k] = s.agent_suggested_qty || s.moq || 100;
    });
  } else {
    skuQtyMap["store-A_T恤_白_M"] = 240;
    skuQtyMap["TEE-RD-S"] = 72;
  }

  const defaultSku = handoff?.sku || (isLive ? (liveSkus[0].sku_key || liveSkus[0].sku) : "store-A_T恤_白_M");
  const initialSupState = buildSupplierOptionsState(defaultSku, handoff?.supplier_id || "", handoff);
  const defaultSup = initialSupState.chosenSup;
  const defaultPrice = initialSupState.chosenPrice;
  const defaultQty = handoff?.qty || skuQtyMap[defaultSku] || 100;

  const hasSkuInOpts = isLive ? liveSkus.some(s => (s.sku_key || s.sku) === defaultSku) : ["store-A_T恤_白_M", "TEE-RD-S"].includes(defaultSku);
  const extraSkuOpt = !hasSkuInOpts
    ? `<option value="${EcomAPI.esc(defaultSku)}" data-qty="${defaultQty}" selected>${EcomAPI.esc(defaultSku)}（来自比价推荐）</option>`
    : "";
  const skuOpts = extraSkuOpt + (isLive
    ? liveSkus.map(s => {
        const keyVal = s.sku_key || s.sku;
        return `<option value="${EcomAPI.esc(keyVal)}" data-qty="${s.agent_suggested_qty || s.moq}" ${keyVal === defaultSku ? "selected" : ""}>${EcomAPI.esc(s.sku)}${s.store_name ? ` [${EcomAPI.esc(s.store_name)}]` : ""}${s.product_name ? ` · ${EcomAPI.esc(s.product_name)}` : ""}</option>`;
      }).join("")
    : `<option value="store-A_T恤_白_M" data-qty="240" ${defaultSku === "store-A_T恤_白_M" ? "selected" : ""}>store-A_T恤_白_M</option><option value="TEE-RD-S" data-qty="72" ${defaultSku === "TEE-RD-S" ? "selected" : ""}>TEE-RD-S</option>`);

  const supOpts = initialSupState.optionsHtml;

  const approvalById = {};
  (cpSnapshot.approvals || []).forEach(a => { approvalById[a.approval_id] = a; });
  const localPOs = runsData.purchase_orders || [];

  const livePoCard = liveSc.connected ? `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">历史采购单</h3>
        <div class="btn-row">
          <input type="text" id="live-po-filter" placeholder="搜索采购单号 / 供应商 / SKU…" style="width:220px;padding:5px 10px;font-size:12.5px;" />
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>采购单号</th><th>供应商</th><th>商品明细</th><th>金额</th><th>下单日 / 预计到货</th><th>已收 / 待收</th><th>状态</th></tr></thead>
          <tbody id="live-po-tbody"><tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">加载第 1 页……</td></tr></tbody>
        </table>
      </div>
      <div id="live-po-pagination"></div>
    </div>
  ` : "";

  stage.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">新建采购单</h3>
      </div>
      <div class="form-grid">
        <div class="field"><label>商品 SKU</label><select id="po-sku">${skuOpts}</select></div>
        <div class="field"><label>供应商</label><select id="po-sup">${supOpts}</select></div>
        <div class="field"><label>采购数量</label><input type="number" id="po-qty" value="${defaultQty}" min="1" /></div>
        <div class="field">
          <label>采购单价 (CNY)</label>
          <input type="number" id="po-price" value="${defaultPrice}" step="0.5" min="0.01" placeholder="需先选择有有效报价的供应商" />
          <div id="po-price-hint" style="font-size:11.5px;margin-top:4px;line-height:1.4;">${renderPriceHintHtml(defaultSku, defaultSup, initialSupState.matchedQuote)}</div>
        </div>
      </div>
      <div class="btn-row">
        <button class="btn btn-primary" id="btn-create-po-draft">提交采购单</button>
      </div>
      <div id="po-draft-out" style="margin-top:12px;"></div>
    </div>

    <div class="card">
      <div class="card-header">
        <h3 class="card-title">待执行与已下发采购单（共 ${localPOs.length} 笔）</h3>
        <div class="btn-row">
          <button class="btn btn-ghost btn-sm" id="btn-po-go-cp">前往审批与审计 →</button>
        </div>
      </div>
      ${localPOs.length ? `
        <div class="table-wrap">
          <table>
            <thead><tr><th>采购单号</th><th>SKU</th><th>供应商</th><th>数量 × 单价</th><th>采购总额</th><th>关联审批单</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>
              ${localPOs.map(po => {
                const apr = po.approval_id ? approvalById[po.approval_id] : null;
                const aprState = apr?.state || "";
                const confirmedNo = po.erp_receipt?.po_number;
                return `
                  <tr>
                    <td class="num">
                      <strong>${EcomAPI.esc(confirmedNo || po.po_id)}</strong>
                      ${confirmedNo && confirmedNo !== po.po_id ? `<div style="font-size:11px;color:var(--ink-muted);">草稿 ${EcomAPI.esc(po.po_id)}</div>` : ""}
                    </td>
                    <td class="num">${EcomAPI.esc(po.sku_key)}</td>
                    <td>${EcomAPI.esc(po.supplier_id)}</td>
                    <td class="num">${po.qty} × ¥${po.unit_price}</td>
                    <td class="num"><strong>¥${Number(po.total).toLocaleString()}</strong></td>
                    <td class="num">
                      ${po.approval_id ? `<code>${EcomAPI.esc(po.approval_id)}</code> ${aprState ? EcomAPI.badge(UI.APR_STATE_LABELS[aprState] || aprState, aprState === "APPROVED" || aprState === "EXECUTED" ? "success" : aprState === "REJECTED" ? "danger" : "warning") : ""}` : `<span style="color:var(--ink-muted);">免审批</span>`}
                    </td>
                    <td>${EcomAPI.badge(UI.PO_STATE_LABELS[po.status] || po.status, po.status === "confirmed" ? "success" : po.status === "pending_approval" ? "warning" : "danger")}</td>
                    <td>
                      <div class="btn-row">
                        ${po.status === "pending_approval" ? `
                          <button class="btn ${aprState === "APPROVED" ? "btn-primary" : "btn-secondary"} btn-sm po-exec-btn" data-poid="${EcomAPI.esc(po.po_id)}">
                            ${aprState === "APPROVED" ? "确认下发" : "下发采购单"}
                          </button>
                          ${aprState !== "APPROVED" ? `<button class="btn btn-ghost btn-sm po-to-apr-btn">去审批</button>` : ""}
                        ` : po.status === "confirmed" ? `
                          <button class="btn btn-secondary btn-sm po-to-arr-btn">查看到货 →</button>
                        ` : `<span style="font-size:12px;color:var(--ink-muted);">已结束</span>`}
                      </div>
                    </td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>
      ` : `<div class="callout callout-info" style="margin-bottom:0;">暂无待执行采购单，可在上方提交新采购单或在「采购流程」一键发起。</div>`}
      <div id="po-exec-feedback" style="margin-top:10px;">${execBannerHtml}</div>
    </div>

    ${livePoCard}
  `;

  function syncPriceForSelection(skuVal, supVal) {
    const qObj = findQuote(skuVal, supVal);
    const priceEl = document.getElementById("po-price");
    if (priceEl) priceEl.value = qObj ? String(qObj.unit_price) : "";
    const hintEl = document.getElementById("po-price-hint");
    if (hintEl) hintEl.innerHTML = renderPriceHintHtml(skuVal, supVal, qObj);
  }

  // Ensure initial DOM values are synced even in lightweight simulated DOM environments
  const initSkuEl = document.getElementById("po-sku");
  const initSupEl = document.getElementById("po-sup");
  const initPriceEl = document.getElementById("po-price");
  const initQtyEl = document.getElementById("po-qty");
  if (initSkuEl) initSkuEl.value = defaultSku;
  if (initSupEl) initSupEl.value = defaultSup;
  if (initPriceEl) initPriceEl.value = defaultPrice !== "" ? String(defaultPrice) : "";
  if (initQtyEl) initQtyEl.value = String(defaultQty);

  document.getElementById("po-sku")?.addEventListener("change", e => {
    const newSku = e.target.value;
    const curSup = document.getElementById("po-sup")?.value || "";
    const nextState = buildSupplierOptionsState(newSku, curSup, null);
    const supEl = document.getElementById("po-sup");
    if (supEl) {
      supEl.innerHTML = nextState.optionsHtml;
      supEl.value = nextState.chosenSup;
    }
    syncPriceForSelection(newSku, nextState.chosenSup);
    const qtyEl = document.getElementById("po-qty");
    const nextQty = skuQtyMap[newSku] || e.target.selectedOptions?.[0]?.dataset?.qty;
    if (qtyEl && nextQty) qtyEl.value = String(nextQty);
  });

  document.getElementById("po-sup")?.addEventListener("change", e => {
    const curSku = document.getElementById("po-sku")?.value || defaultSku;
    const newSup = e.target.value;
    syncPriceForSelection(curSku, newSup);
  });

  document.getElementById("btn-po-go-cp")?.addEventListener("click", () => switchSubtab("control_plane"));
  stage.querySelectorAll(".po-to-apr-btn").forEach(b => b.addEventListener("click", () => switchSubtab("control_plane")));
  stage.querySelectorAll(".po-to-arr-btn").forEach(b => b.addEventListener("click", () => switchSubtab("arrivals")));

  stage.querySelectorAll(".po-exec-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const curId = UI.getActiveIdentity();
      try {
        const res = await EcomAPI.post(`/api/supply-chain/po/${btn.dataset.poid}/execute`, {
          actor: curId.label,
          role: curId.scRole,
        });
        if (res.status === "confirmed") {
          const msg = `已由「${curId.label}」确认下发采购单 · 单号 ${res.erp_receipt?.po_number || res.po_id}`;
          EcomAPI.toast(msg, "success");
          await UI.renderExecutionTab(stage, ctx, `<div class="callout callout-success" style="margin-bottom:0;"><strong>下发成功：</strong>${EcomAPI.esc(msg)}</div>`);
        } else {
          const reason = res.erp_receipt?.message || "采购单校验未通过，审批单未标记为已执行";
          EcomAPI.toast(`下发未通过：${reason}`, "error");
          await UI.renderExecutionTab(stage, ctx, `<div class="callout callout-danger" style="margin-bottom:0;"><strong>下发被拦截（状态：${EcomAPI.esc(UI.PO_STATE_LABELS[res.status] || res.status)}）：</strong>${EcomAPI.esc(reason)}</div>`);
        }
      } catch (err) {
        const fb = document.getElementById("po-exec-feedback");
        if (fb) {
          fb.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;"><strong>拦截（当前身份：${EcomAPI.esc(curId.label)}）：</strong>${EcomAPI.esc(err.message)}</div>`;
        }
        EcomAPI.toast(err.message, "error");
      }
    });
  });

  document.getElementById("btn-create-po-draft")?.addEventListener("click", async () => {
    const curId = UI.getActiveIdentity();
    const rawPriceStr = (document.getElementById("po-price")?.value || "").trim();
    const unitPrice = Number(rawPriceStr);
    const qtyVal = Number(document.getElementById("po-qty")?.value);

    if (!rawPriceStr || !Number.isFinite(unitPrice) || unitPrice <= 0) {
      EcomAPI.toast("缺少有效单价：请先核实供应商报价并录入大于 0 的采购单价（不再自动填默认价）", "error");
      return;
    }
    if (!Number.isFinite(qtyVal) || qtyVal <= 0) {
      EcomAPI.toast("采购数量必须大于 0", "error");
      return;
    }

    const skuSelected = document.getElementById("po-sku").value;
    const supSelected = document.getElementById("po-sup").value;
    const idemKey = `po-${skuSelected}-${supSelected}-${qtyVal}-${unitPrice}-${todayStr}`;
    try {
      const po = await EcomAPI.post("/api/supply-chain/po/create", {
        sku_key: skuSelected,
        supplier_id: supSelected,
        qty: qtyVal,
        unit_price: unitPrice,
        idempotency_key: idemKey,
        order_date: todayStr,
        actor: curId.label,
        role: curId.scRole,
      });
      if (po.status === "confirmed") {
        const msg = `已自动确认下发采购单：${po.erp_receipt?.po_number || po.po_id}`;
        EcomAPI.toast(msg, "success");
        await UI.renderExecutionTab(stage, ctx, `<div class="callout callout-success" style="margin-bottom:0;"><strong>自动执行成功：</strong>${EcomAPI.esc(msg)}</div>`);
      } else if (po.status === "rejected" || po.status === "denied") {
        const reason = po.erp_receipt?.message || "策略、预算或报价校验未通过";
        EcomAPI.toast(`建单未通过（${UI.PO_STATE_LABELS[po.status] || po.status}）：${reason}`, "error");
        await UI.renderExecutionTab(stage, ctx, `<div class="callout callout-danger" style="margin-bottom:0;"><strong>建单被拦截（${EcomAPI.esc(UI.PO_STATE_LABELS[po.status] || po.status)}）：</strong>${EcomAPI.esc(reason)}</div>`);
      } else {
        const msg = `已由「${curId.label}」提交采购单草稿：${po.po_id}（关联审批单 ${po.approval_id || "待审"}）`;
        EcomAPI.toast(msg, "success");
        await UI.renderExecutionTab(stage, ctx, `<div class="callout callout-info" style="margin-bottom:0;">${EcomAPI.esc(msg)}</div>`);
      }
    } catch (err) {
      const outEl = document.getElementById("po-draft-out");
      if (outEl) {
        outEl.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;"><strong>拦截（当前身份：${EcomAPI.esc(curId.label)}）：</strong>${EcomAPI.esc(err.message)}</div>`;
      }
      EcomAPI.toast(err.message, "error");
    }
  });

  if (liveSc.connected) {
    let poQuery = "";
    const poPageSize = 10;

    async function loadLivePOs(page = 1, q = poQuery) {
      poQuery = q;
      const tbody = document.getElementById("live-po-tbody");
      const pagEl = document.getElementById("live-po-pagination");
      if (!tbody) return;
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 ${page} 页……</td></tr>`;
      try {
        const data = await EcomAPI.get(
          `/api/live/supply-chain/purchase-orders?page=${page}&page_size=${poPageSize}&q=${encodeURIComponent(q)}`
        );
        if (!document.getElementById("live-po-tbody")) return;
        const items = data.items || [];
        tbody.innerHTML = items.map(row => `
          <tr>
            <td class="num"><strong>${EcomAPI.esc(row.order_sn)}</strong><div style="font-size:11px;color:var(--ink-muted);">采购员：${EcomAPI.esc(row.purchase_user)}</div></td>
            <td>${EcomAPI.esc(row.supplier_name)}</td>
            <td style="font-size:12px;">${EcomAPI.esc(row.sku_summary)}</td>
            <td class="num"><strong>${Number(row.amount || 0).toLocaleString()} ${EcomAPI.esc(row.currency)}</strong></td>
            <td class="num" style="font-size:11.5px;">${EcomAPI.esc(row.order_time)}<div style="color:var(--ink-muted);">预计 ${EcomAPI.esc(row.planned_arrival)}</div></td>
            <td class="num">${row.received_qty} / ${row.pending_qty}</td>
            <td>${EcomAPI.badge(row.status_text, String(row.status_text).includes("完") ? "success" : "info")}</td>
          </tr>
        `).join("") || `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">无匹配采购单</td></tr>`;

        UI.renderPaginationBar(pagEl, {
          page: data.page || page,
          totalPages: data.total_pages || 1,
          total: data.total || 0,
          pageSize: poPageSize,
          onChange: nextP => loadLivePOs(nextP, poQuery),
        });
      } catch (err) {
        if (document.getElementById("live-po-tbody")) {
          tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--danger);padding:16px;">加载失败：${EcomAPI.esc(err.message)}</td></tr>`;
        }
      }
    }

    loadLivePOs(1, "");
    let poTimer = null;
    document.getElementById("live-po-filter")?.addEventListener("input", e => {
      clearTimeout(poTimer);
      poTimer = setTimeout(() => loadLivePOs(1, e.target.value), 300);
    });
  }
};
