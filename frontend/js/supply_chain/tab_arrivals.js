// Supply Chain Subtab 4: Arrivals Tracking (Local PO ETA + Live Lingxing Shipments)
window.SupplyChainUI = window.SupplyChainUI || {};

window.SupplyChainUI.renderArrivalsTab = async function renderArrivalsTab(stage, ctx) {
  const UI = window.SupplyChainUI;
  const { todayStr, switchSubtab, getActiveSub } = ctx;

  const [liveSc, initArr] = await Promise.all([
    EcomAPI.get("/api/live/supply-chain"),
    EcomAPI.get(`/api/supply-chain/arrivals?as_of=${encodeURIComponent(todayStr)}`),
  ]);
  if (getActiveSub() !== "arrivals") return;

  const liveShipCard = liveSc.connected ? `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">发货与在途货件</h3>
        <div class="btn-row">
          <input type="text" id="live-ship-filter" placeholder="搜索货件号 / 仓库 / 跟踪单号…" style="width:230px;padding:5px 10px;font-size:12.5px;" />
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>货件编号 / 名称</th><th>类型 / 承运商</th><th>发货仓 → 目的仓</th><th>物流跟踪号</th><th>预计发货 / 预计到达</th><th>已收货</th><th>货件状态</th></tr></thead>
          <tbody id="live-ship-tbody"><tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">加载第 1 页……</td></tr></tbody>
        </table>
      </div>
      <div id="live-ship-pagination"></div>
    </div>
  ` : "";

  stage.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h3 class="card-title">采购单预计到货（ETA）</h3>
        <div class="btn-row">
          <input type="date" id="arr-as-of" value="${EcomAPI.esc(initArr.as_of || todayStr)}" style="padding:5px 8px;font-size:12.5px;" />
          <button class="btn btn-primary btn-sm" id="btn-arr-refresh">查询</button>
          <button class="btn btn-ghost btn-sm" id="btn-arr-today">今日</button>
        </div>
      </div>
      <div id="arr-local-box"></div>
    </div>

    ${liveShipCard}
  `;

  function drawLocalArrivals(payload) {
    const box = document.getElementById("arr-local-box");
    if (!box) return;
    const list = payload.arrivals || [];
    const arrivedCnt = list.filter(x => x.status === "arrived").length;
    const schedCnt = list.length - arrivedCnt;

    if (!list.length) {
      box.innerHTML = `
        <div class="callout callout-info" style="margin-bottom:0;">
          当前暂无已确认下发的采购单。请在「采购单执行」确认下发采购单，或在「采购流程追踪」完成一次采购流程后，此处将自动追踪预计到货日（ETA = 下单日 + 交期）及到货状态。
          <div class="btn-row" style="margin-top:8px;">
            <button class="btn btn-secondary btn-sm" id="btn-arr-go-wf">前往采购流程追踪 →</button>
            <button class="btn btn-secondary btn-sm" id="btn-arr-go-exec">前往采购单执行 →</button>
          </div>
        </div>
      `;
      document.getElementById("btn-arr-go-wf")?.addEventListener("click", () => switchSubtab("workflow"));
      document.getElementById("btn-arr-go-exec")?.addEventListener("click", () => switchSubtab("execution"));
      return;
    }

    box.innerHTML = `
      <div class="grid-3" style="margin-bottom:12px;">
        <div class="kpi-tile"><div class="kpi-label">观察基准日</div><div class="kpi-value" style="font-size:18px;">${EcomAPI.esc(payload.as_of)}</div><div class="kpi-meta">共追踪 ${list.length} 笔已确认采购单</div></div>
        <div class="kpi-tile"><div class="kpi-label">在途运输中</div><div class="kpi-value" style="font-size:18px;color:var(--warning);">${schedCnt} 笔</div><div class="kpi-meta">观察日早于预计到货日</div></div>
        <div class="kpi-tile"><div class="kpi-label">已按期到货</div><div class="kpi-value" style="font-size:18px;color:var(--success);">${arrivedCnt} 笔</div><div class="kpi-meta">观察日达到或超过 ETA</div></div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>采购单号</th><th>SKU</th><th>供应商</th><th>采购量 / 总额</th><th>下单日</th><th>供应商交期</th><th>预计到货日 (ETA)</th><th>到货状态</th></tr></thead>
          <tbody>
            ${list.map(a => `
              <tr>
                <td class="num"><strong>${EcomAPI.esc(a.po_number)}</strong></td>
                <td class="num">${EcomAPI.esc(a.sku_key)}</td>
                <td>${EcomAPI.esc(a.supplier_id)}</td>
                <td class="num">${a.qty ?? "-"} 件 / ¥${Number(a.total || 0).toLocaleString()}</td>
                <td class="num">${EcomAPI.esc(a.order_date)}</td>
                <td class="num">${a.lead_time_days} 天</td>
                <td class="num"><strong>${EcomAPI.esc(a.eta)}</strong></td>
                <td>${EcomAPI.badge(a.status === "arrived" ? "已到货" : "在途运输中", a.status === "arrived" ? "success" : "warning")}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  drawLocalArrivals(initArr);

  async function refreshLocalArrivals(asOfDate) {
    const dtEl = document.getElementById("arr-as-of");
    if (dtEl) dtEl.value = asOfDate;
    const data = await EcomAPI.get(`/api/supply-chain/arrivals?as_of=${encodeURIComponent(asOfDate)}`);
    drawLocalArrivals(data);
  }

  document.getElementById("btn-arr-refresh")?.addEventListener("click", () => {
    refreshLocalArrivals(document.getElementById("arr-as-of")?.value || todayStr);
  });
  document.getElementById("btn-arr-today")?.addEventListener("click", () => {
    refreshLocalArrivals(todayStr);
  });

  if (liveSc.connected) {
    let shipQuery = "";
    const shipPageSize = 10;

    async function loadLiveShipments(page = 1, q = shipQuery) {
      shipQuery = q;
      const tbody = document.getElementById("live-ship-tbody");
      const pagEl = document.getElementById("live-ship-pagination");
      if (!tbody) return;
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 ${page} 页……</td></tr>`;
      try {
        const data = await EcomAPI.get(
          `/api/live/supply-chain/shipments?page=${page}&page_size=${shipPageSize}&q=${encodeURIComponent(q)}`
        );
        if (!document.getElementById("live-ship-tbody")) return;
        const items = data.items || [];
        tbody.innerHTML = items.map(s => `
          <tr>
            <td class="num"><strong>${EcomAPI.esc(s.shipment_id)}</strong><div style="font-size:11px;color:var(--ink-muted);">${EcomAPI.esc(s.shipment_name)}</div></td>
            <td style="font-size:12px;">${EcomAPI.esc(s.shipment_type)}<div style="color:var(--ink-muted);">${EcomAPI.esc(s.carrier)}</div></td>
            <td style="font-size:12px;">${EcomAPI.esc(s.warehouse_name)} → ${EcomAPI.esc(s.destination)}</td>
            <td class="num" style="font-size:11.5px;">${EcomAPI.esc(s.tracking_no)}</td>
            <td class="num" style="font-size:11.5px;">发 ${EcomAPI.esc(s.expected_ship_date)}<div style="color:var(--ink-muted);">达 ${EcomAPI.esc(s.expected_arrival_date)}</div></td>
            <td class="num">${s.received_qty}</td>
            <td>${EcomAPI.badge(s.status_text, String(s.status_text).includes("完成") || String(s.status_text).includes("签收") ? "success" : "info")}</td>
          </tr>
        `).join("") || `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">无匹配货件</td></tr>`;

        UI.renderPaginationBar(pagEl, {
          page: data.page || page,
          totalPages: data.total_pages || 1,
          total: data.total || 0,
          pageSize: shipPageSize,
          onChange: nextP => loadLiveShipments(nextP, shipQuery),
        });
      } catch (err) {
        if (document.getElementById("live-ship-tbody")) {
          tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--danger);padding:16px;">加载失败：${EcomAPI.esc(err.message)}</td></tr>`;
        }
      }
    }

    loadLiveShipments(1, "");
    let shipTimer = null;
    document.getElementById("live-ship-filter")?.addEventListener("input", e => {
      clearTimeout(shipTimer);
      shipTimer = setTimeout(() => loadLiveShipments(1, e.target.value), 300);
    });
  }
};
