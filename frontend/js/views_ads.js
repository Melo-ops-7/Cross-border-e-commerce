// View 4: Ads & Operations (Clean 3-Tab Business Workbench · Live Lingxing Read-Only)
window.Views = window.Views || {};

window.Views.ads = async function renderAds(root) {
  let activeSub = "traffic";
  let showRulesGuide = false;

  const trafficState = {
    dimension: "keywords",
    campaignId: null,
    currency: "",
    windowDays: null,
    campaignName: "",
    q: "",
    page: 1,
  };

  function fmtCurrMoney(val, currency) {
    if (val === null || val === undefined) return "-";
    const code = String(currency || "USD").toUpperCase();
    const sym = { USD: "$", CNY: "¥", EUR: "€", GBP: "£", JPY: "JPY ¥", CAD: "C$" }[code] || `${code} `;
    return `${sym}${val}`;
  }

  const DIM_LABELS = {
    keywords: "关键词",
    "search-terms": "搜索词",
    placement: "广告位",
  };
  const PLACEMENT_LABELS = {
    TOP_SEARCH: "搜索结果顶部 (Top of Search)",
    REST_SEARCH: "搜索结果其余位置 (Rest of Search)",
    PRODUCT_PAGES: "商品详情页 (Product Pages)",
  };
  const ACTION_LABELS = {
    update_ad_bid: "调整竞价",
    update_ad_budget: "调整日预算",
    add_negative_keyword: "添加否定词",
  };

  function getActiveActor() {
    if (window.AppIdentity && typeof window.AppIdentity.get === "function") {
      return window.AppIdentity.get().label;
    }
    return "广告运营";
  }

  function fmtMetric(v, suffix = "") {
    if (v === null || v === undefined) {
      return `<span style="color:var(--ink-muted);" title="当前无有效样本/分母">-</span>`;
    }
    return `${v}${suffix}`;
  }

  function renderPaginationBar(container, { page, totalPages, total, pageSize, onChange }) {
    if (!container) return;
    if (total <= pageSize) {
      container.innerHTML = total > 0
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
  }

  const liveAds = await EcomAPI.get("/api/live/ads");

  root.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
      <div class="subtabs" id="ads-tabs" style="margin-bottom:0;">
        <button class="subtab active" data-tab="traffic">投放明细与下钻</button>
        <button class="subtab" data-tab="joint">库存与盈亏决策</button>
        <button class="subtab" data-tab="experiment">优化实验与调优申请</button>
      </div>
      <button class="btn btn-ghost btn-sm" id="btn-ads-rules-help">? 规则说明</button>
    </div>

    <div id="ads-rules-drawer" style="display:none;margin-bottom:14px;">
      <div class="card" style="background:var(--bg-subtle);margin-bottom:0;">
        <div class="card-header" style="margin-bottom:8px;">
          <h3 class="card-title">广告指标与安全操作规则</h3>
          <button class="btn btn-ghost btn-sm" id="btn-ads-rules-close">收起</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;font-size:12.5px;color:var(--ink-secondary);">
          <div><strong>1. 加权与分组隔离：</strong>ACOS / ROAS 等汇总指标按真实花费与销售额加权计算，不同币种与归因窗口（7天/14天）严格分开核算。</div>
          <div><strong>2. 零分母与低样本保护：</strong>无点击或无归因销售时不输出虚假百分比；低点击/低订单词自动标记「低样本」，防止误否定。</div>
          <div><strong>3. 库存联动：</strong>推广决策同步结合可售天数与补货交期，避免低库存盲目加预算导致断货。</div>
          <div><strong>4. 审批边界（L2）：</strong>系统只生成调价、预算或否定词建议单，不自动修改真实广告账户，须经审批后执行。</div>
        </div>
      </div>
    </div>

    <div id="ads-stage"></div>
  `;

  document.getElementById("btn-ads-rules-help")?.addEventListener("click", () => {
    showRulesGuide = !showRulesGuide;
    const el = document.getElementById("ads-rules-drawer");
    if (el) el.style.display = showRulesGuide ? "block" : "none";
  });
  document.getElementById("btn-ads-rules-close")?.addEventListener("click", () => {
    showRulesGuide = false;
    const el = document.getElementById("ads-rules-drawer");
    if (el) el.style.display = "none";
  });

  function switchSub(tabKey) {
    activeSub = tabKey;
    root.querySelectorAll("#ads-tabs .subtab").forEach(b => {
      b.classList.toggle("active", b.dataset.tab === tabKey);
    });
    renderSub();
  }

  root.querySelectorAll("#ads-tabs .subtab").forEach(btn => {
    btn.addEventListener("click", () => switchSub(btn.dataset.tab));
  });

  async function renderSub() {
    const stage = document.getElementById("ads-stage");
    if (!stage) return;
    stage.innerHTML = `<div class="card loading-box">加载中……</div>`;
    if (activeSub === "traffic") await renderTrafficTab(stage);
    else if (activeSub === "joint") await renderJointTab(stage);
    else if (activeSub === "experiment") await renderExperimentTab(stage);
  }

  // =========================================================================
  // Tab 1: 投放明细与下钻 (Live Lingxing KPI + 3-Dimension Drilldown)
  // =========================================================================
  async function renderTrafficTab(stage) {
    const isLive = Boolean(liveAds.connected);
    const liveCampaigns = isLive ? (liveAds.live_campaigns || []) : [];
    const liveQuality = isLive ? liveAds.live_data_quality : null;

    const kpiCard = isLive && liveAds.report_metrics?.length ? `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">广告投放月度汇总（共 ${Number(liveAds.traffic_total || 0).toLocaleString()} 条投放记录）</h2>
        </div>
        <div class="grid-4">
          ${liveAds.report_metrics.map(m => `
            <div class="kpi-tile">
              <div class="kpi-label">${EcomAPI.esc(m[0])}</div>
              <div class="kpi-value" style="font-size:19px;">${EcomAPI.esc(m[1])}</div>
              <div class="kpi-meta">${EcomAPI.esc(m[2])}</div>
            </div>
          `).join("")}
        </div>
      </div>
    ` : "";

    const dqAlertHtml = isLive && liveQuality && !liveQuality.passed && liveQuality.warnings?.length ? `
      <details class="callout callout-warning" style="margin-bottom:14px;">
        <summary style="cursor:pointer;font-weight:600;">
          数据质量提醒：检出 ${liveQuality.warning_count} 项数据异常（点击查看）
        </summary>
        <ul class="md-ul" style="margin-top:8px;margin-bottom:0;font-size:12.5px;">
          ${liveQuality.warnings.map(w => `<li>${EcomAPI.esc(w)}</li>`).join("")}
        </ul>
      </details>
    ` : "";

    const activeCampOptVal = trafficState.campaignId
      ? `${trafficState.campaignId}|${trafficState.currency || ""}|${trafficState.windowDays ?? ""}`
      : "";
    const campOptsHtml = [
      `<option value="">全部活动</option>`,
      ...liveCampaigns.map(c => {
        const grp = c.group_key || `${c.currency || "USD"} · ${c.attribution_window_days ?? 7}d`;
        const optVal = `${c.campaign_id}|${c.currency || ""}|${c.attribution_window_days ?? ""}`;
        return `<option value="${EcomAPI.esc(optVal)}" ${activeCampOptVal === optVal ? "selected" : ""}>#${c.campaign_id} · ${EcomAPI.esc(c.campaign_name)} [${EcomAPI.esc(grp)}]（花费 ${fmtCurrMoney(c.spend, c.currency)}${c.acos_pct !== null ? ` · ACOS ${c.acos_pct}%` : ""}）</option>`;
      }),
    ].join("");

    stage.innerHTML = `
      ${kpiCard}
      ${dqAlertHtml}

      ${isLive ? `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">投放明细与下钻</h3>
            <div class="btn-row">
              <button class="btn ${trafficState.dimension === "keywords" ? "btn-primary" : "btn-secondary"} btn-sm live-dim-btn" data-dim="keywords">关键词</button>
              <button class="btn ${trafficState.dimension === "search-terms" ? "btn-primary" : "btn-secondary"} btn-sm live-dim-btn" data-dim="search-terms">搜索词</button>
              <button class="btn ${trafficState.dimension === "placement" ? "btn-primary" : "btn-secondary"} btn-sm live-dim-btn" data-dim="placement">广告位</button>
            </div>
          </div>

          <div class="btn-row" style="margin-bottom:10px;flex-wrap:wrap;gap:8px;align-items:center;">
            <select id="live-camp-sel" style="padding:5px 8px;font-size:12.5px;max-width:360px;">${campOptsHtml}</select>
            <input type="text" id="live-ad-search" value="${EcomAPI.esc(trafficState.q)}" placeholder="搜索活动 / 关键词 / 搜索词…" style="width:210px;padding:5px 10px;font-size:12.5px;" />
            <button class="btn btn-ghost btn-sm" id="btn-clear-camp" style="display:${trafficState.campaignId ? "inline-flex" : "none"};">返回全部活动</button>
          </div>

          <div id="live-filter-banner" style="margin-bottom:10px;"></div>

          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>广告活动</th>
                  <th id="live-dim-col-head">${EcomAPI.esc(DIM_LABELS[trafficState.dimension])}</th>
                  <th>归因 / 币种</th>
                  <th>曝光 / 点击 / 订单</th>
                  <th>花费 / 销售</th>
                  <th>CTR / CPC / CVR / ACOS / ROAS</th>
                  <th>排查方向</th>
                  <th>下钻</th>
                </tr>
              </thead>
              <tbody id="live-ad-tbody"><tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 1 页……</td></tr></tbody>
            </table>
          </div>
          <div id="live-ad-pagination"></div>
        </div>
      ` : `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">广告投放明细</h3>
            <div class="btn-row">
              <button class="btn btn-primary btn-sm demo-dim-btn" data-dim="keywords">关键词</button>
              <button class="btn btn-secondary btn-sm demo-dim-btn" data-dim="search-terms">搜索词</button>
              <button class="btn btn-secondary btn-sm demo-dim-btn" data-dim="placement">广告位</button>
            </div>
          </div>
          <div id="demo-drill-box"></div>
        </div>
      `}
    `;

    function renderDiagCell(diags, boundary) {
      const first = (diags && diags[0]) || { stage: "-", check_items: [], required_evidence: "-" };
      const showRisk = boundary && boundary.decision === "escalate_human";
      return `
        <div style="font-size:12px;">
          <div><strong>${EcomAPI.esc(first.stage)}</strong></div>
          ${showRisk ? `<div style="margin-top:3px;">${EcomAPI.badge(boundary.risk_type, "danger")}</div>` : ""}
          <details style="margin-top:4px;font-size:11.5px;color:var(--ink-muted);">
            <summary style="cursor:pointer;color:var(--accent);user-select:none;">查看排查建议</summary>
            <div style="margin-top:4px;padding:6px 8px;background:var(--bg-subtle);border-radius:6px;line-height:1.5;">
              <div><strong>排查项：</strong>${EcomAPI.esc((first.check_items || []).join("；"))}</div>
              <div style="margin-top:3px;"><strong>待核查数据：</strong>${EcomAPI.esc(first.required_evidence || "-")}</div>
            </div>
          </details>
        </div>
      `;
    }

    if (!isLive) {
      async function loadDemoDrill(dim = "keywords") {
        const box = document.getElementById("demo-drill-box");
        if (!box) return;
        const d = await EcomAPI.get(`/api/ads/drilldown?dimension=${dim}&campaign_id=CMP-US-CORE&attribution_window_days=7`);
        if (!document.getElementById("demo-drill-box")) return;
        box.innerHTML = `
          <div class="table-wrap">
            <table>
              <thead><tr><th>${EcomAPI.esc(DIM_LABELS[d.dimension] || d.dimension)}</th><th>匹配 / 搜索词</th><th>CTR / CPC / CVR / ACOS / ROAS</th><th>排查方向</th></tr></thead>
              <tbody>
                ${d.rows.map(r => `
                  <tr>
                    <td><strong>${r.dimension_value === null ? "自动投放" : EcomAPI.esc(r.dimension_value)}</strong></td>
                    <td>${EcomAPI.badge(r.match_type, "neutral")}<div style="font-size:11.5px;color:var(--ink-muted);margin-top:2px;">${EcomAPI.esc(r.search_term)}</div></td>
                    <td class="num" style="font-size:12px;">CTR ${fmtMetric(r.metrics.ctr_pct, "%")} · CPC ${fmtMetric(r.metrics.cpc)} · CVR ${fmtMetric(r.metrics.cvr_pct, "%")}<br/><strong>ACOS ${fmtMetric(r.metrics.acos_pct, "%")}</strong> · ROAS ${fmtMetric(r.metrics.roas)}</td>
                    <td>${renderDiagCell(r.diagnostics, r.search_term_boundary)}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        `;
      }
      loadDemoDrill("keywords");
      stage.querySelectorAll(".demo-dim-btn").forEach(btn => {
        btn.addEventListener("click", () => {
          stage.querySelectorAll(".demo-dim-btn").forEach(b => {
            b.classList.toggle("btn-primary", b === btn);
            b.classList.toggle("btn-secondary", b !== btn);
          });
          loadDemoDrill(btn.dataset.dim);
        });
      });
      return;
    }

    const pageSize = 10;

    function updateFilterBanner() {
      const banner = document.getElementById("live-filter-banner");
      const clrBtn = document.getElementById("btn-clear-camp");
      if (clrBtn) clrBtn.style.display = trafficState.campaignId ? "inline-flex" : "none";
      if (!banner) return;
      if (trafficState.campaignId) {
        const parts = [`活动 #${trafficState.campaignId}（${EcomAPI.esc(trafficState.campaignName || "")}）`];
        if (trafficState.currency) parts.push(EcomAPI.esc(trafficState.currency));
        if (trafficState.windowDays !== null && trafficState.windowDays !== undefined) parts.push(`${trafficState.windowDays} 天归因`);
        banner.innerHTML = `
          <div class="callout callout-info" style="margin-bottom:0;padding:8px 12px;font-size:12.5px;">
            <strong>当前锁定下钻：</strong>${parts.join(" · ")}（切换关键词 / 搜索词 / 广告位均保持当前活动范围）
          </div>
        `;
      } else {
        banner.innerHTML = "";
      }
    }

    async function loadLiveTraffic(page = 1) {
      trafficState.page = page;
      const tbody = document.getElementById("live-ad-tbody");
      const pagEl = document.getElementById("live-ad-pagination");
      const colHead = document.getElementById("live-dim-col-head");
      if (colHead) colHead.textContent = DIM_LABELS[trafficState.dimension] || trafficState.dimension;
      if (!tbody) return;
      updateFilterBanner();
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 ${page} 页……</td></tr>`;

      const params = new URLSearchParams({
        dimension: trafficState.dimension,
        page: String(page),
        page_size: String(pageSize),
      });
      if (trafficState.campaignId) params.set("campaign_id", String(trafficState.campaignId));
      if (trafficState.currency) params.set("currency", trafficState.currency);
      if (trafficState.windowDays !== null && trafficState.windowDays !== undefined) {
        params.set("attribution_window_days", String(trafficState.windowDays));
      }
      if (trafficState.q) params.set("q", trafficState.q);

      try {
        const data = await EcomAPI.get(`/api/live/ads/traffic?${params.toString()}`);
        if (!document.getElementById("live-ad-tbody")) return;
        const items = data.items || [];
        tbody.innerHTML = items.map(r => {
          const dimDisplay = r.dimension_value === null
            ? `<span style="color:var(--ink-muted);font-weight:600;">自动投放</span>`
            : EcomAPI.esc(PLACEMENT_LABELS[r.dimension_value] || r.dimension_value);
          return `
            <tr>
              <td style="font-size:12px;">
                <strong>${EcomAPI.esc(r.campaign_name)}</strong>
                <div style="font-size:11px;color:var(--ink-muted);">活动 #${r.campaign_id ?? "-"}</div>
              </td>
              <td>
                <div><strong>${dimDisplay}</strong></div>
                ${r.match_type && r.match_type !== "-" ? `<div style="margin-top:2px;">${EcomAPI.badge(r.match_type, "neutral")}</div>` : ""}
              </td>
              <td class="num" style="font-size:12px;">${r.attribution_window_days ?? "-"}天<div style="color:var(--ink-muted);">${EcomAPI.esc(r.currency || "-")}</div></td>
              <td class="num" style="font-size:12px;">${Number(r.metrics.impressions || 0).toLocaleString()} / ${r.metrics.clicks} / ${r.metrics.attributed_orders}</td>
              <td class="num" style="font-size:12px;">${fmtCurrMoney(r.metrics.spend, r.currency)}<div style="color:var(--ink-muted);">销 ${fmtCurrMoney(r.metrics.attributed_sales, r.currency)}</div></td>
              <td class="num" style="font-size:12px;">
                CTR ${fmtMetric(r.metrics.ctr_pct, "%")} · CPC ${fmtMetric(r.metrics.cpc)} · CVR ${fmtMetric(r.metrics.cvr_pct, "%")}<br/>
                <strong>ACOS ${fmtMetric(r.metrics.acos_pct, "%")}</strong> · ROAS ${fmtMetric(r.metrics.roas)}
                ${r.metrics.low_sample_warning ? `<div style="margin-top:2px;">${EcomAPI.badge("低样本", "warning")}</div>` : ""}
              </td>
              <td>${renderDiagCell(r.diagnostics, r.search_term_boundary)}</td>
              <td>
                ${r.campaign_id ? `<button class="btn btn-secondary btn-sm btn-drill-camp" data-cid="${r.campaign_id}" data-cname="${EcomAPI.esc(r.campaign_name)}" data-curr="${EcomAPI.esc(r.currency || "")}" data-win="${r.attribution_window_days ?? ""}">下钻</button>` : "-"}
              </td>
            </tr>
          `;
        }).join("") || `<tr><td colspan="8" style="text-align:center;color:var(--ink-muted);padding:18px;">当前筛选条件下无投放记录</td></tr>`;

        tbody.querySelectorAll(".btn-drill-camp").forEach(btn => {
          btn.addEventListener("click", () => {
            const cid = Number(btn.dataset.cid);
            const curr = (btn.dataset.curr || "").toUpperCase();
            const win = btn.dataset.win !== "" ? Number(btn.dataset.win) : null;
            trafficState.campaignId = cid;
            trafficState.currency = curr;
            trafficState.windowDays = Number.isFinite(win) ? win : null;
            trafficState.campaignName = btn.dataset.cname || `#${cid}`;
            const optVal = `${cid}|${curr}|${trafficState.windowDays ?? ""}`;
            const sel = document.getElementById("live-camp-sel");
            if (sel) {
              if (!Array.from(sel.options).some(o => o.value === optVal)) {
                const opt = document.createElement("option");
                opt.value = optVal;
                opt.textContent = `#${cid} · ${trafficState.campaignName}`;
                sel.insertBefore(opt, sel.options[1] || null);
              }
              sel.value = optVal;
            }
            loadLiveTraffic(1);
          });
        });

        renderPaginationBar(pagEl, {
          page: data.page || page,
          totalPages: data.total_pages || 1,
          total: data.total || 0,
          pageSize,
          onChange: nextP => loadLiveTraffic(nextP),
        });
      } catch (err) {
        if (document.getElementById("live-ad-tbody")) {
          tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--danger);padding:16px;">加载失败：${EcomAPI.esc(err.message)}</td></tr>`;
        }
      }
    }

    loadLiveTraffic(trafficState.page);

    stage.querySelectorAll(".live-dim-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        trafficState.dimension = btn.dataset.dim;
        stage.querySelectorAll(".live-dim-btn").forEach(b => {
          b.classList.toggle("btn-primary", b === btn);
          b.classList.toggle("btn-secondary", b !== btn);
        });
        loadLiveTraffic(1);
      });
    });

    document.getElementById("live-camp-sel")?.addEventListener("change", e => {
      const val = e.target.value;
      if (!val) {
        trafficState.campaignId = null;
        trafficState.currency = "";
        trafficState.windowDays = null;
        trafficState.campaignName = "";
      } else {
        const [cidStr, currStr, winStr] = val.split("|");
        trafficState.campaignId = cidStr ? Number(cidStr) : null;
        trafficState.currency = (currStr || "").toUpperCase();
        trafficState.windowDays = winStr !== "" && winStr !== undefined ? Number(winStr) : null;
        trafficState.campaignName = e.target.selectedOptions[0]?.textContent || `#${cidStr}`;
      }
      loadLiveTraffic(1);
    });

    document.getElementById("btn-clear-camp")?.addEventListener("click", () => {
      trafficState.campaignId = null;
      trafficState.currency = "";
      trafficState.windowDays = null;
      trafficState.campaignName = "";
      const sel = document.getElementById("live-camp-sel");
      if (sel) sel.value = "";
      loadLiveTraffic(1);
    });

    let searchTimer = null;
    document.getElementById("live-ad-search")?.addEventListener("input", e => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        trafficState.q = e.target.value.trim();
        loadLiveTraffic(1);
      }, 300);
    });
  }

  // =========================================================================
  // Tab 2: 库存与盈亏决策 (Inventory × Ads Joint Decision & Breakeven Cap)
  // =========================================================================
  async function renderJointTab(stage) {
    const stockSkus = liveAds.connected ? (liveAds.live_stock_skus || []) : [];
    const initJoint = await EcomAPI.post("/api/ads/joint-decision", {});
    if (activeSub !== "joint") return;

    const skuPickerHtml = stockSkus.length ? `
      <div class="field" style="grid-column: span 2;">
        <label>选择在管 SKU（自动带入可售天数与交期）</label>
        <select id="jd-live-sku">
          <option value="">— 选择 SKU 带入库存与交期 —</option>
          ${stockSkus.map(s => `
            <option value="${EcomAPI.esc(s.sku)}" data-avail="${s.available_days}" data-lead="${s.lead_days}">
              [${EcomAPI.esc(s.urgency)}] ${EcomAPI.esc(s.sku)}${s.store_name ? ` · ${EcomAPI.esc(s.store_name)}` : ""}（可售 ${s.available_days} 天 · 交期 ${s.lead_days} 天 · 日销 ${s.daily_sales}）
            </option>
          `).join("")}
        </select>
      </div>
    ` : "";

    stage.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">库存与广告投放联动评估</h3>
        </div>
        <div class="form-grid" style="margin-bottom:10px;">
          ${skuPickerHtml}
          <div class="field"><label>商品 SKU</label><input type="text" id="jd-sku" value="TEE-RD-S" /></div>
          <div class="field"><label>广告活动</label><input type="text" id="jd-camp" value="CMP-US-CORE" /></div>
          <div class="field"><label>当前 ACOS (%)</label><input type="number" id="jd-acos" value="12.5" step="0.5" /></div>
          <div class="field"><label>可售库存天数</label><input type="number" id="jd-avail" value="5" min="0" /></div>
          <div class="field"><label>补货交期 (天)</label><input type="number" id="jd-eta" value="18" min="1" /></div>
          <div class="field"><label>广告前毛利率 (%)</label><input type="number" id="jd-margin" value="30" step="1" /></div>
          <div class="field"><label>归因销售额 (USD)</label><input type="number" id="jd-sales" value="1000" step="100" /></div>
          <div class="field">
            <label>经营模式</label>
            <select id="jd-model">
              <option value="dropship">铺货模式</option>
              <option value="fine" selected>精品模式</option>
              <option value="brand">品牌模式</option>
            </select>
          </div>
        </div>
        <div class="btn-row">
          <button class="btn btn-primary btn-sm" id="btn-jd-run">生成决策建议</button>
        </div>
      </div>

      <div id="jd-output-box"></div>
    `;

    function drawJoint(j) {
      const box = document.getElementById("jd-output-box");
      if (!box) return;
      const jc = j.joint_card;
      const br = j.breakeven;
      const bm = j.business_model_advice;
      const highRisk = String(jc.stockout_risk || "").includes("HIGH");
      box.innerHTML = `
        <div class="grid-2">
          <div class="card">
            <div class="card-header">
              <h3 class="card-title">库存 × 广告联合建议（${EcomAPI.esc(jc.sku)}）</h3>
              ${EcomAPI.badge(highRisk ? "高断货风险" : "库存安全", highRisk ? "danger" : "success")}
            </div>
            <div class="callout ${highRisk ? "callout-danger" : "callout-success"}">
              ${EcomAPI.esc(jc.summary)}
            </div>
            <div class="table-wrap">
              <table>
                <thead><tr><th>建议动作</th><th>预期影响</th><th>负责岗位</th></tr></thead>
                <tbody>
                  ${jc.options.map(o => `
                    <tr>
                      <td><strong>${EcomAPI.esc(o.option)}</strong></td>
                      <td style="font-size:12px;">${EcomAPI.esc(o.impact)}</td>
                      <td>${EcomAPI.badge(o.owner, "neutral")}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>

          <div style="display:flex;flex-direction:column;gap:14px;">
            <div class="card" style="margin-bottom:0;">
              <div class="card-header">
                <h3 class="card-title">广告盈亏线与预算参考</h3>
              </div>
              <div class="grid-2" style="margin-bottom:8px;">
                <div class="kpi-tile"><div class="kpi-label">盈亏平衡 ACOS</div><div class="kpi-value" style="font-size:20px;color:var(--accent);">${br.breakeven_acos_pct}%</div><div class="kpi-meta">超过此值广告单笔亏损</div></div>
                <div class="kpi-tile"><div class="kpi-label">建议预算上限</div><div class="kpi-value" style="font-size:20px;color:var(--success);">$${Number(br.budget_cap_usd).toLocaleString()}</div><div class="kpi-meta">按当前归因销售与毛利率估算</div></div>
              </div>
              <div style="font-size:12px;color:var(--ink-muted);">${EcomAPI.esc(br.caveat)}</div>
            </div>

            <div class="card" style="margin-bottom:0;">
              <div class="card-header">
                <h3 class="card-title">当前经营模式策略建议</h3>
                ${EcomAPI.badge(bm.model, "info")}
              </div>
              <div style="font-size:13px;line-height:1.7;">
                <div><strong>核心目标：</strong>${EcomAPI.esc(bm.primary_goal)}</div>
                <div style="margin-top:6px;"><strong>操作重点：</strong>${EcomAPI.esc(bm.decision_framework)}</div>
                <div style="margin-top:6px;"><strong>重点监控：</strong>${EcomAPI.badge(bm.key_guardrail, "warning")}</div>
              </div>
            </div>
          </div>
        </div>
      `;
    }
    drawJoint(initJoint);

    async function runJoint() {
      const res = await EcomAPI.post("/api/ads/joint-decision", {
        campaign_id: document.getElementById("jd-camp")?.value || "CMP-US-CORE",
        sku: document.getElementById("jd-sku")?.value || "TEE-RD-S",
        current_acos_pct: Number(document.getElementById("jd-acos")?.value || 12.5),
        available_days: Number(document.getElementById("jd-avail")?.value || 5),
        replenish_eta_days: Number(document.getElementById("jd-eta")?.value || 18),
        pre_ad_margin_rate_pct: Number(document.getElementById("jd-margin")?.value || 30),
        attributed_sales_usd: Number(document.getElementById("jd-sales")?.value || 1000),
        business_model: document.getElementById("jd-model")?.value || "fine",
      });
      drawJoint(res);
    }

    document.getElementById("btn-jd-run")?.addEventListener("click", runJoint);
    document.getElementById("jd-model")?.addEventListener("change", runJoint);
    document.getElementById("jd-live-sku")?.addEventListener("change", e => {
      const opt = e.target.selectedOptions[0];
      if (!opt || !opt.value) return;
      document.getElementById("jd-sku").value = opt.value;
      document.getElementById("jd-avail").value = opt.dataset.avail ?? 5;
      document.getElementById("jd-eta").value = opt.dataset.lead ?? 14;
      runJoint();
    });
  }

  // =========================================================================
  // Tab 3: 优化实验与调优申请 (Clean Experiment, Search Term Check & Approval Request)
  // =========================================================================
  async function renderExperimentTab(stage) {
    const curActor = getActiveActor();
    stage.innerHTML = `
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">发起广告优化实验单</h3>
          </div>
          <div class="form-grid">
            <div class="field" style="grid-column: span 2;"><label>投放对象</label><input type="text" id="exp-obj" value="CMP-US-CORE / cotton t-shirt men" /></div>
            <div class="field" style="grid-column: span 2;"><label>本次调整内容（每次仅变更单一变量）</label><input type="text" id="exp-main" value="核心词竞价由 $0.50 下调至 $0.45（降幅 10%）" /></div>
            <div class="field"><label>观察周期 (天)</label><input type="number" id="exp-days" value="14" min="3" max="60" /></div>
            <div class="field"><label>预算上限 (USD)</label><input type="number" id="exp-cap" value="300" step="50" /></div>
            <div class="field"><label>核心指标</label><input type="text" id="exp-pm" value="7天归因 ACOS" /></div>
            <div class="field"><label>底线指标</label><input type="text" id="exp-gm" value="贡献利润率 >= 25% 且可售库存 >= 14 天" /></div>
            <div class="field" style="grid-column: span 2;"><label>止损条件</label><input type="text" id="exp-stop" value="连续 3 天花费 > $100 且 ACOS > 35%，或可售库存 < 10 天" /></div>
            <div class="field"><label>负责人</label><input type="text" id="exp-owner" value="广告运营负责人" /></div>
            <div class="field"><label>回退方案</label><input type="text" id="exp-rb" value="恢复原竞价 $0.50" /></div>
          </div>
          <div class="btn-row" style="margin-bottom:12px;">
            <button class="btn btn-primary btn-sm" id="btn-gen-exp">生成实验单</button>
          </div>
          <div id="ads-exp-out"></div>
        </div>

        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="card" style="margin-bottom:0;">
            <div class="card-header">
              <h3 class="card-title">搜索词商标与合规筛查</h3>
            </div>
            <div style="display:flex;gap:8px;margin-bottom:10px;">
              <input type="text" id="st-input" placeholder="输入买家搜索词，筛查竞品商标或禁限词…" style="flex:1;" />
              <button class="btn btn-primary btn-sm" id="btn-st-check">筛查</button>
            </div>
            <div id="st-check-out"></div>
          </div>

          <div class="card" style="margin-bottom:0;">
            <div class="card-header">
              <h3 class="card-title">提交投放调优审批申请</h3>
              ${EcomAPI.badge(`提交人：${curActor}`, "neutral")}
            </div>
            <div class="form-grid">
              <div class="field">
                <label>调优动作</label>
                <select id="l2-action">
                  <option value="update_ad_bid">调整关键词竞价</option>
                  <option value="update_ad_budget">调整活动日预算</option>
                  <option value="add_negative_keyword">添加否定词</option>
                </select>
              </div>
              <div class="field"><label>目标活动</label><input type="text" id="l2-camp" value="CMP-US-CORE" /></div>
              <div class="field"><label>涉及金额 (USD)</label><input type="number" id="l2-amt" value="300" step="50" /></div>
              <div class="field">
                <label>归因窗口</label>
                <select id="l2-win">
                  <option value="7">7 天归因窗口</option>
                  <option value="14">14 天归因窗口</option>
                </select>
              </div>
              <div class="field"><label>当前点击数</label><input type="number" id="l2-clk" value="35" min="0" /></div>
              <div class="field"><label>当前订单数</label><input type="number" id="l2-ord" value="3" min="0" /></div>
              <div class="field" style="grid-column: span 2;"><label>调整说明</label><input type="text" id="l2-desc" value="将核心词竞价由 $0.50 上调至 $0.65" /></div>
            </div>
            <div class="btn-row" style="margin-bottom:10px;">
              <button class="btn btn-primary btn-sm" id="btn-l2-submit">提交审批申请</button>
            </div>
            <div id="ads-l2-out"></div>
          </div>
        </div>
      </div>
    `;

    document.getElementById("btn-gen-exp")?.addEventListener("click", async () => {
      const out = await EcomAPI.post("/api/ads/experiment", {
        target_object: document.getElementById("exp-obj")?.value || "CMP-US-CORE",
        primary_change: document.getElementById("exp-main")?.value || "",
        secondary_changes: [],
        date_window_days: Number(document.getElementById("exp-days")?.value || 14),
        primary_metric: document.getElementById("exp-pm")?.value || "7天归因 ACOS",
        guardrail_metric: document.getElementById("exp-gm")?.value || "",
        budget_cap_usd: Number(document.getElementById("exp-cap")?.value || 300),
        stop_line: document.getElementById("exp-stop")?.value || "",
        owner: document.getElementById("exp-owner")?.value || "广告运营负责人",
        rollback_action: document.getElementById("exp-rb")?.value || "",
      });
      const box = document.getElementById("ads-exp-out");
      if (!box) return;
      if (out.status === "rejected_multi_variable") {
        box.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;">${EcomAPI.esc(out.reason)}</div>`;
        return;
      }
      box.innerHTML = `
        <div class="callout callout-success" style="margin-bottom:0;">
          <div style="margin-bottom:6px;"><strong>实验单已生成：<code>${EcomAPI.esc(out.experiment_id)}</code></strong></div>
          <div style="font-size:12.5px;line-height:1.7;">
            <div><strong>对象：</strong>${EcomAPI.esc(out.object)} · <strong>周期：</strong>${EcomAPI.esc(out.date_window)}</div>
            <div><strong>调整项：</strong>${EcomAPI.esc(out.primary_change)}</div>
            <div><strong>预算上限：</strong>$${out.budget_cap_usd} · <strong>负责人：</strong>${EcomAPI.esc(out.owner)}</div>
            <div><strong>止损条件：</strong>${EcomAPI.esc(out.stop_line)}</div>
            <div><strong>回退方案：</strong>${EcomAPI.esc(out.rollback_action)}</div>
          </div>
        </div>
      `;
    });

    async function runSearchTermCheck() {
      const term = (document.getElementById("st-input")?.value || "").trim();
      if (!term) {
        EcomAPI.toast("请输入需要筛查的搜索词", "warning");
        return;
      }
      const res = await EcomAPI.post("/api/ads/search-term-check", { search_term: term });
      const box = document.getElementById("st-check-out");
      if (!box) return;
      const isEsc = res.decision === "escalate_human";
      box.innerHTML = `
        <div class="callout ${isEsc ? "callout-danger" : "callout-info"}" style="margin-bottom:0;">
          <strong>${isEsc ? "建议转人工复核" : "常规词 · 可由运营评估相关性"}</strong> · ${EcomAPI.badge(res.risk_type, isEsc ? "danger" : "info")}
          <div style="margin-top:4px;font-size:12.5px;">${EcomAPI.esc(res.reason)}</div>
        </div>
      `;
    }

    document.getElementById("btn-st-check")?.addEventListener("click", runSearchTermCheck);
    document.getElementById("st-input")?.addEventListener("keydown", e => {
      if (e.key === "Enter") runSearchTermCheck();
    });

    document.getElementById("btn-l2-submit")?.addEventListener("click", async () => {
      const rawWin = document.getElementById("l2-win")?.value;
      const payload = {
        action_type: document.getElementById("l2-action")?.value || "update_ad_bid",
        campaign_id: document.getElementById("l2-camp")?.value || "CMP-US-CORE",
        amount_usd: Number(document.getElementById("l2-amt")?.value || 300),
        proposed_change: document.getElementById("l2-desc")?.value || "",
        clicks: Number(document.getElementById("l2-clk")?.value || 0),
        orders: Number(document.getElementById("l2-ord")?.value || 0),
        attribution_window_days: rawWin ? Number(rawWin) : null,
        actor: getActiveActor(),
      };
      const res = await EcomAPI.post("/api/ads/action-guard", payload);
      const box = document.getElementById("ads-l2-out");
      if (!box) return;

      if (!res.control_plane_decision) {
        box.innerHTML = `<div class="callout callout-danger" style="margin-bottom:0;">${EcomAPI.esc(res.reason || "参数不完整，已拦截")}</div>`;
        return;
      }

      const cp = res.control_plane_decision;
      box.innerHTML = `
        <div class="callout callout-warning" style="margin-bottom:0;">
          <div><strong>已生成待审批建议单</strong>（不会自动改动广告账户）</div>
          ${res.low_sample_note ? `<div style="margin-top:6px;color:var(--danger);font-size:12.5px;">${EcomAPI.esc(res.low_sample_note)}</div>` : ""}
          <div style="margin-top:6px;font-size:12.5px;">
            动作：${EcomAPI.esc(ACTION_LABELS[payload.action_type] || payload.action_type)}
            ${cp.approval_id ? ` · 审批单号：<code>${EcomAPI.esc(cp.approval_id)}</code>（待「${EcomAPI.esc((cp.required_approvers || []).join(" + "))}」审批）` : ""}
          </div>
          ${cp.approval_id ? `
            <div class="btn-row" style="margin-top:8px;">
              <button class="btn btn-secondary btn-sm" id="btn-ads-go-approval">前往「供应链计划 → 审批与审计」签批 →</button>
            </div>
          ` : ""}
        </div>
      `;
      document.getElementById("btn-ads-go-approval")?.addEventListener("click", () => {
        if (window.navigateTo) window.navigateTo("supply_chain");
      });
      EcomAPI.toast(cp.approval_id ? `已提交审批单 ${cp.approval_id}` : "已提交处理", "info");
    });
  }

  renderSub();
};
