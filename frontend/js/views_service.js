// View 5: Service, Returns & Compliance (Clean 4-Tab Business Workbench · Live Lingxing Read-Only)
window.Views = window.Views || {};

window.Views.service = async function renderService(root) {
  let activeSub = "workbench";
  let showRulesGuide = false;
  const todayStr = new Date().toISOString().slice(0, 10);
  let lastDraftResult = null;

  const RETURN_STATE_LABELS = {
    draft: "草稿",
    authorized: "已授权",
    received: "仓库已收货",
    refunded: "已退款",
    cancelled: "已取消",
  };
  const REFUND_EV_LABELS = {
    not_refunded: "未退款",
    refunded: "已退款",
    partial_refund: "部分退款",
    pending: "待核实",
  };
  const KIND_LABELS = {
    cs_draft: "客服草稿",
    "3c_safety_escalation": "3C 安全升级",
  };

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

  const [rma, kbStatusInit, liveSvc] = await Promise.all([
    EcomAPI.get("/api/service/rma-overview"),
    EcomAPI.get("/data-lab/knowledge/status"),
    EcomAPI.get("/api/live/service"),
  ]);

  let kbStatus = kbStatusInit;

  root.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
      <div class="subtabs" id="svc-tabs" style="margin-bottom:0;">
        <button class="subtab active" data-tab="workbench">客服回复工作台</button>
        <button class="subtab" data-tab="rma">退货单与根因分析</button>
        <button class="subtab" data-tab="triage">专项分流与合规预审</button>
        <button class="subtab" data-tab="knowledge">售后政策知识库</button>
      </div>
      <button class="btn btn-ghost btn-sm" id="btn-svc-rules-help">? 规则说明</button>
    </div>

    <div id="svc-rules-drawer" style="display:none;margin-bottom:14px;">
      <div class="card" style="background:var(--bg-subtle);margin-bottom:0;">
        <div class="card-header" style="margin-bottom:8px;">
          <h3 class="card-title">客服、退货与合规防护规则</h3>
          <button class="btn btn-ghost btn-sm" id="btn-svc-rules-close">收起</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;font-size:12.5px;color:var(--ink-secondary);">
          <div><strong>1. 安全与防注入优先：</strong>3C 发热/冒烟/起火等安全信号优先直转产品安全升级，禁止输出拆机指导；自动识别提示注入与隐私脱敏。</div>
          <div><strong>2. 政策引用与承诺边界：</strong>仅引用当前生效且核验支持的政策条款；无适用规则时自动转人工，不生成未经授权的退款承诺。</div>
          <div><strong>3. 退货四数字分离：</strong>申请退货数、仓库实收数、可售入库数与实退金额独立核算；低样本或缺失履约基数时不误判退货率。</div>
          <div><strong>4. 版本留痕与预审边界：</strong>历史回复结论锁定当时规则版本，发布新政策不改写旧记录；合规预审输出待确认清单，最终由合规负责人确认。</div>
        </div>
      </div>
    </div>

    <div id="svc-stage"></div>
  `;

  document.getElementById("btn-svc-rules-help")?.addEventListener("click", () => {
    showRulesGuide = !showRulesGuide;
    const el = document.getElementById("svc-rules-drawer");
    if (el) el.style.display = showRulesGuide ? "block" : "none";
  });
  document.getElementById("btn-svc-rules-close")?.addEventListener("click", () => {
    showRulesGuide = false;
    const el = document.getElementById("svc-rules-drawer");
    if (el) el.style.display = "none";
  });

  function switchSub(tabKey) {
    activeSub = tabKey;
    root.querySelectorAll("#svc-tabs .subtab").forEach(b => {
      b.classList.toggle("active", b.dataset.tab === tabKey);
    });
    renderSub();
  }

  root.querySelectorAll("#svc-tabs .subtab").forEach(btn => {
    btn.addEventListener("click", () => switchSub(btn.dataset.tab));
  });

  async function renderSub() {
    const stage = document.getElementById("svc-stage");
    if (!stage) return;
    stage.innerHTML = `<div class="card loading-box">加载中……</div>`;
    if (activeSub === "workbench") await renderWorkbenchTab(stage);
    else if (activeSub === "rma") await renderRmaTab(stage);
    else if (activeSub === "triage") await renderTriageComplianceTab(stage);
    else if (activeSub === "knowledge") await renderKnowledgeTab(stage);
  }

  // =========================================================================
  // Tab 1: 客服回复工作台
  // =========================================================================
  async function renderWorkbenchTab(stage) {
    const metricsData = await EcomAPI.get("/api/service/metrics");
    if (activeSub !== "workbench") return;

    const hasLiveOrders = Boolean(liveSvc.connected && liveSvc.orders_sample?.length);

    stage.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">客服回复辅助工作台</h2>
          ${EcomAPI.badge("人工审核后复制发送至 Seller Central", "neutral")}
        </div>

        <div class="form-grid">
          <div class="field" style="grid-column: span 2;">
            <label>关联订单</label>
            <select id="svc-ord">
              ${hasLiveOrders ? `
                ${liveSvc.orders_sample.map(o => `<option value="${EcomAPI.esc(o.order_sn)}">${EcomAPI.esc(o.order_sn)} · ${EcomAPI.esc(o.store_name || "业务订单")} (${EcomAPI.esc(o.amount)} ${EcomAPI.esc(o.currency)})</option>`).join("")}
              ` : `
                <option value="ORD-2026-8801" selected>ORD-2026-8801 · 纯棉圆领 T 恤 (红/M码 · $39.98)</option>
                <option value="ORD-2026-8820">ORD-2026-8820 · 65W 氮化镓快充头 ($29.99)</option>
              `}
            </select>
          </div>
          <div class="field">
            <label>回复语言</label>
            <select id="svc-lang">
              <option value="zh">中文回复</option>
              <option value="en">English Reply</option>
            </select>
          </div>
          <div class="field">
            <label>处理日期</label>
            <input type="date" id="svc-asof" value="${todayStr}" />
          </div>
        </div>

        <div class="field" style="margin-bottom:10px;">
          <label>买家消息原文</label>
          <textarea id="svc-msg" rows="3" placeholder="粘贴买家在亚马逊站内信发来的消息……">这件衣服 M 码偏小，胸围有点紧，想退货换大一码。</textarea>
        </div>
        <div class="btn-row">
          <button class="btn btn-primary" id="btn-gen-draft">生成回复草稿</button>
        </div>

        <div id="svc-draft-out" style="margin-top:14px;"></div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">客服处理统计</h3>
        </div>
        <div id="svc-metrics-box"></div>
      </div>

      <div class="card" id="svc-history-card">
        <div class="card-header">
          <h3 class="card-title">近期处理记录</h3>
        </div>
        <div id="svc-history-box"></div>
      </div>
    `;

    function drawMetricsAndHistory(md) {
      const mBox = document.getElementById("svc-metrics-box");
      const hBox = document.getElementById("svc-history-box");
      if (mBox && md?.metrics) {
        const cq = md.metrics.core_quality;
        const sp = md.metrics.safety_and_privacy_separate_tracking;
        mBox.innerHTML = `
          <div class="grid-4">
            <div class="kpi-tile"><div class="kpi-label">已生成草稿</div><div class="kpi-value">${cq.total_drafts_generated}</div><div class="kpi-meta">人工审核后发送</div></div>
            <div class="kpi-tile"><div class="kpi-label">政策依据核验率</div><div class="kpi-value" style="color:var(--success);">${cq.citation_support_rate_pct}%</div><div class="kpi-meta">条款有效且匹配</div></div>
            <div class="kpi-tile"><div class="kpi-label">3C 安全升级</div><div class="kpi-value" style="color:var(--danger);">${cq.safety_escalations_triggered}</div><div class="kpi-meta">已直转安全专员</div></div>
            <div class="kpi-tile"><div class="kpi-label">风险拦截 / 隐私脱敏</div><div class="kpi-value">${sp.prompt_injections_blocked + sp.unauthorized_commitments_prevented} / ${sp.pii_redactions_applied}</div><div class="kpi-meta">越权退款 0 次</div></div>
          </div>
        `;
      }
      if (hBox) {
        const hist = md?.conclusion_history || [];
        hBox.innerHTML = hist.length ? `
          <div class="table-wrap">
            <table>
              <thead><tr><th>记录编号</th><th>订单号</th><th>类型</th><th>采用政策版本</th><th>处理日期</th><th>记录时间</th></tr></thead>
              <tbody>
                ${hist.slice(0, 10).map(h => `
                  <tr>
                    <td class="num"><strong>${EcomAPI.esc(h.conclusion_id)}</strong></td>
                    <td class="num">${EcomAPI.esc(h.order_no)}</td>
                    <td>${EcomAPI.badge(KIND_LABELS[h.kind] || h.kind, h.kind === "3c_safety_escalation" ? "danger" : "info")}</td>
                    <td style="font-size:12px;">${(h.rule_versions_used || []).map(v => `<code>${EcomAPI.esc(v)}</code>`).join(" ") || "-"}</td>
                    <td class="num">${EcomAPI.esc(h.as_of)}</td>
                    <td class="num" style="font-size:11.5px;">${EcomAPI.esc(String(h.recorded_at || "").replace("T", " ").replace("Z", ""))}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        ` : `<div style="font-size:12.5px;color:var(--ink-muted);">暂无处理记录。生成回复草稿或安全升级后将自动留痕。</div>`;
      }
    }

    function drawDraft(out) {
      const box = document.getElementById("svc-draft-out");
      if (!box) return;
      if (!out) {
        box.innerHTML = "";
        return;
      }

      if (out.status === "rule_conflict_stop") {
        box.innerHTML = `
          <div class="callout callout-danger" style="margin-bottom:0;">
            <strong>政策规则冲突，已转人工处理：</strong>存在多条生效条款冲突，请人工核实后再回复。
          </div>
        `;
        return;
      }

      if (out.status === "escalate_human") {
        const ofEsc = out.order_facts;
        box.innerHTML = `
          ${out.injection_guard?.injection_detected ? `<div class="callout callout-danger"><strong>检测到异常指令，已自动拦截：</strong>${EcomAPI.esc(out.injection_guard.handling)}</div>` : ""}
          ${ofEsc ? `
            <div class="grid-4" style="margin-bottom:10px;">
              <div class="kpi-tile"><div class="kpi-label">订单号 / 站点</div><div class="kpi-value" style="font-size:15px;">${EcomAPI.esc(ofEsc.order_no)}</div><div class="kpi-meta">${EcomAPI.esc(ofEsc.site)} 站 · ${EcomAPI.esc(ofEsc.order_date)}</div></div>
              <div class="kpi-tile"><div class="kpi-label">商品 / SKU</div><div class="kpi-value" style="font-size:14px;">${EcomAPI.esc(ofEsc.sku)}</div><div class="kpi-meta">${EcomAPI.esc(ofEsc.product_name)}</div></div>
              <div class="kpi-tile"><div class="kpi-label">数量 / 金额</div><div class="kpi-value" style="font-size:15px;">${ofEsc.qty} 件 · ${EcomAPI.esc(ofEsc.amount)} ${EcomAPI.esc(ofEsc.currency)}</div><div class="kpi-meta">签收日：${EcomAPI.esc(ofEsc.delivered_date)}</div></div>
              <div class="kpi-tile"><div class="kpi-label">处理方式</div><div class="kpi-value" style="font-size:14px;color:var(--warning);">转人工核查</div><div class="kpi-meta">${EcomAPI.esc(ofEsc.fulfillment_status)}</div></div>
            </div>
          ` : ""}
          <div class="callout callout-warning" style="margin-bottom:0;">
            <strong>${EcomAPI.esc(out.review_action || "需人工核实政策后回复")}</strong>
            <div style="margin-top:6px;">${EcomAPI.esc(out.reason || "当前订单条件暂无匹配生效政策，请人工核对后回复。")}</div>
            ${(out.missing_evidence || []).length ? `<ul class="md-ul" style="margin-top:6px;margin-bottom:0;">${out.missing_evidence.map(ev => `<li>${EcomAPI.esc(ev)}</li>`).join("")}</ul>` : ""}
          </div>
        `;
        return;
      }

      const of = out.order_facts;
      box.innerHTML = `
        ${out.injection_guard?.injection_detected ? `<div class="callout callout-danger"><strong>检测到异常指令，已自动拦截：</strong>${EcomAPI.esc(out.injection_guard.handling)}</div>` : ""}
        ${out.status === "safety_escalation" ? `<div class="callout callout-danger"><strong>3C 安全预警 · 立即转人工处理：</strong>${EcomAPI.esc(out.safety_triage?.recommended_response_boundary || "")}</div>` : ""}
        ${out.pii_redacted_types?.length ? `<div class="callout callout-info"><strong>已自动隐去买家隐私信息（${EcomAPI.esc(out.pii_redacted_types.join(" / "))}）</strong></div>` : ""}

        ${of ? `
          <div class="grid-4" style="margin-bottom:10px;">
            <div class="kpi-tile"><div class="kpi-label">订单号 / 站点</div><div class="kpi-value" style="font-size:15px;">${EcomAPI.esc(of.order_no)}</div><div class="kpi-meta">${EcomAPI.esc(of.site)} 站 · 下单 ${EcomAPI.esc(of.order_date)}</div></div>
            <div class="kpi-tile"><div class="kpi-label">商品 / SKU</div><div class="kpi-value" style="font-size:14px;">${EcomAPI.esc(of.sku)}</div><div class="kpi-meta">${EcomAPI.esc(of.product_name)}</div></div>
            <div class="kpi-tile"><div class="kpi-label">数量 / 实付金额</div><div class="kpi-value" style="font-size:15px;">${of.qty} 件 · ${EcomAPI.esc(of.amount)} ${EcomAPI.esc(of.currency)}</div><div class="kpi-meta">退款回执：${of.refund_receipt ? EcomAPI.esc(of.refund_receipt) : "暂无"}</div></div>
            <div class="kpi-tile"><div class="kpi-label">履约状态</div><div class="kpi-value" style="font-size:13.5px;">${EcomAPI.esc(of.fulfillment_status)}</div><div class="kpi-meta">${out.conclusion_record ? `留痕 ${out.conclusion_record.conclusion_id}` : ""}</div></div>
          </div>
        ` : ""}

        <div class="callout ${out.status === "safety_escalation" ? "callout-warning" : "callout-success"}">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <strong>处理建议：${EcomAPI.esc(out.review_action || "-")}</strong>
            ${out.draft_text && (out.status === "safety_escalation" || (out.citations || []).every(c => c.supported)) ? `<button class="btn btn-secondary btn-sm" id="btn-copy-draft">一键复制草稿</button>` : ""}
          </div>
          <div class="report-box" style="margin-top:8px;background:#ffffff;">${EcomAPI.esc(out.draft_text || out.reason || "")}</div>
        </div>

        ${((out.citations || []).length || (out.missing_evidence || []).length) ? `
          <div class="grid-2" style="margin-top:10px;font-size:12.5px;">
            <div>
              <strong>依据政策：</strong>
              <div style="margin-top:4px;">
                ${(out.citations || []).map(c => EcomAPI.badge(`${c.source} · ${c.section} (${c.version || ""})`, c.supported ? "success" : "danger")).join(" ") || `<span style="color:var(--ink-muted);">无</span>`}
              </div>
            </div>
            <div>
              <strong>待补充信息：</strong>
              ${(out.missing_evidence || []).length ? `<ul class="md-ul" style="margin-top:4px;margin-bottom:0;">${out.missing_evidence.map(ev => `<li>${EcomAPI.esc(ev)}</li>`).join("")}</ul>` : `<div style="color:var(--ink-muted);margin-top:4px;">无</div>`}
            </div>
          </div>
        ` : ""}
      `;

      document.getElementById("btn-copy-draft")?.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(out.draft_text || "");
          EcomAPI.toast("回复草稿已复制", "success");
        } catch {
          EcomAPI.toast("请手动选中复制草稿内容", "warning");
        }
      });
    }

    drawMetricsAndHistory(metricsData);
    drawDraft(lastDraftResult);

    document.getElementById("btn-gen-draft")?.addEventListener("click", async () => {
      const box = document.getElementById("svc-draft-out");
      if (box) box.innerHTML = `<div class="loading-box" style="padding:18px;">正在生成回复草稿……</div>`;
      const out = await EcomAPI.post(
        "/api/service/draft",
        {
          order_no: document.getElementById("svc-ord").value,
          customer_message: document.getElementById("svc-msg").value,
          target_language: document.getElementById("svc-lang").value,
          as_of: document.getElementById("svc-asof").value || todayStr,
        }
      );
      lastDraftResult = out;
      if (activeSub !== "workbench") return;
      drawDraft(out);
      const refreshedMetrics = await EcomAPI.get("/api/service/metrics");
      if (activeSub === "workbench") drawMetricsAndHistory(refreshedMetrics);
    });
  }

  // =========================================================================
  // Tab 2: 退货单与根因分析 (Real Lingxing Returns + Root Cause Slicing)
  // =========================================================================
  async function renderRmaTab(stage) {
    const isLive = Boolean(liveSvc.connected);
    const slicing = rma.root_cause_slicing || {};

    stage.innerHTML = `
      ${isLive ? `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">退货单列表（共 ${Number(liveSvc.returns_total || 0).toLocaleString()} 条）</h3>
            <div class="btn-row">
              <input type="text" id="live-ret-filter" placeholder="搜索退货单号 / 订单 / SKU / 原因…" style="width:240px;padding:5px 10px;font-size:12.5px;" />
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>退货单号 / 关联订单</th>
                  <th>SKU / 申请数</th>
                  <th>退货原因</th>
                  <th>退款金额（申请 / 授权 / 实退）</th>
                  <th>状态 / 核验</th>
                  <th>关键节点日期</th>
                </tr>
              </thead>
              <tbody id="live-ret-tbody"><tr><td colspan="6" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 1 页……</td></tr></tbody>
            </table>
          </div>
          <div id="live-ret-pagination"></div>
        </div>
      ` : `
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">退货单记录</h3>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>RMA / 订单号</th><th>阶段</th><th>SKU / 尺码 / 批次</th><th>申请 / 实收</th><th>退款状态</th><th>质检与入库处置</th></tr></thead>
              <tbody>
                ${(rma.rma_records || []).map(rec => {
                  const ln = rec.lines?.[0] || {};
                  return `
                    <tr>
                      <td class="num"><strong>${EcomAPI.esc(rec.rma_id)}</strong><div style="font-size:11px;color:var(--ink-muted);">${EcomAPI.esc(rec.order_no)}</div></td>
                      <td>${EcomAPI.badge(rec.lifecycle?.stage || "-", "info")}</td>
                      <td style="font-size:12px;"><strong>${EcomAPI.esc(ln.sku || "-")}</strong> · ${EcomAPI.esc(ln.size || "-")} · ${EcomAPI.esc(ln.batch || "-")}</td>
                      <td class="num">${ln.qty_requested ?? 0} / <strong>${ln.qty_received ?? 0}</strong></td>
                      <td style="font-size:12px;">${EcomAPI.badge(rec.refund_action, rec.refund_action === "refunded" ? "success" : "warning")} ${rec.refund_amount} ${EcomAPI.esc(rec.currency)}</td>
                      <td style="font-size:12px;">${EcomAPI.esc(ln.inspection_result || "-")} · ${EcomAPI.esc(ln.restock_action || "-")}</td>
                    </tr>
                  `;
                }).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `}

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">退货根因分布（按款式 / 尺码 / 批次 / 站点）</h3>
          ${EcomAPI.badge(`共 ${slicing.slice_count || 0} 组切片`, "info")}
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>款式 / 尺码 / 批次 / 站点</th><th>退货 / 实收</th><th>买家反馈摘要与排查建议</th></tr></thead>
            <tbody>
              ${(slicing.slices || []).map(sl => {
                const chain = (slicing.evidence_chains || []).find(ec => sl.samples.some(sp => sp.rma_id === ec.rma_id));
                return `
                  <tr>
                    <td style="font-size:12.5px;"><strong>${EcomAPI.esc(sl.style)}</strong><div style="color:var(--ink-muted);font-size:11.5px;">尺码 ${EcomAPI.esc(sl.size)} · 批次 ${EcomAPI.esc(sl.batch)} · ${EcomAPI.esc(sl.site)}</div></td>
                    <td class="num">${sl.returned_qty} / ${sl.received_qty}</td>
                    <td style="font-size:12.5px;">
                      <div>「${EcomAPI.esc(chain?.review_excerpt || "-")}」</div>
                      <div style="color:var(--accent);margin-top:3px;font-size:12px;">建议核查：${EcomAPI.esc(chain?.next_investigation || "-")}</div>
                    </td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;

    if (isLive) {
      let retQuery = "";
      const pageSize = 10;

      async function loadLiveReturns(page = 1, q = retQuery) {
        retQuery = q;
        const tbody = document.getElementById("live-ret-tbody");
        const pagEl = document.getElementById("live-ret-pagination");
        if (!tbody) return;
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--ink-muted);padding:18px;">正在加载第 ${page} 页……</td></tr>`;
        try {
          const data = await EcomAPI.get(
            `/api/live/service/returns?page=${page}&page_size=${pageSize}&q=${encodeURIComponent(q)}`
          );
          if (!document.getElementById("live-ret-tbody")) return;
          const items = data.items || [];
          tbody.innerHTML = items.map(r => `
            <tr>
              <td class="num"><strong>${EcomAPI.esc(r.return_no)}</strong><div style="font-size:11px;color:var(--ink-muted);">订单 ${EcomAPI.esc(r.order_sn)} · ${EcomAPI.esc(r.store_name)}</div></td>
              <td class="num">${EcomAPI.esc(r.skus)} × ${r.qty_requested}</td>
              <td style="font-size:12px;max-width:260px;">${EcomAPI.esc(r.reason)}</td>
              <td class="num" style="font-size:11.5px;">
                申 ${EcomAPI.esc(r.refund_requested)} / 授 ${EcomAPI.esc(r.refund_authorized ?? "待核实")} / <strong>实 ${EcomAPI.esc(r.refund_actual ?? "待核实")}</strong> ${EcomAPI.esc(r.currency)}
              </td>
              <td>
                ${EcomAPI.badge(RETURN_STATE_LABELS[r.state] || r.state, r.state === "refunded" ? "success" : r.state === "cancelled" ? "neutral" : "warning")}
                <div style="font-size:11px;color:var(--ink-muted);margin-top:2px;">${EcomAPI.esc(REFUND_EV_LABELS[r.evidence_status] || r.evidence_status)}</div>
              </td>
              <td class="num" style="font-size:11px;color:var(--ink-muted);">
                建 ${EcomAPI.esc(r.created_at)} · 授 ${EcomAPI.esc(r.authorized_at)}<br/>
                收 ${EcomAPI.esc(r.received_at)} · 退 ${EcomAPI.esc(r.refunded_at)}
              </td>
            </tr>
          `).join("") || `<tr><td colspan="6" style="text-align:center;color:var(--ink-muted);padding:18px;">无匹配退货单</td></tr>`;

          renderPaginationBar(pagEl, {
            page: data.page || page,
            totalPages: data.total_pages || 1,
            total: data.total || 0,
            pageSize,
            onChange: nextP => loadLiveReturns(nextP, retQuery),
          });
        } catch (err) {
          if (document.getElementById("live-ret-tbody")) {
            tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--danger);padding:16px;">加载失败：${EcomAPI.esc(err.message)}</td></tr>`;
          }
        }
      }

      loadLiveReturns(1, "");
      let rtTimer = null;
      document.getElementById("live-ret-filter")?.addEventListener("input", e => {
        clearTimeout(rtTimer);
        rtTimer = setTimeout(() => loadLiveReturns(1, e.target.value), 300);
      });
    }
  }

  // =========================================================================
  // Tab 3: 专项分流与合规预审 (Apparel Check, 3C Triage, Compliance Pre-Check)
  // =========================================================================
  async function renderTriageComplianceTab(stage) {
    stage.innerHTML = `
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">服装尺码偏差核查</h3>
          </div>
          <div class="form-grid">
            <div class="field"><label>商品款式</label><input type="text" id="ap-style" value="基础纯棉圆领T恤" /></div>
            <div class="field"><label>尺码</label><input type="text" id="ap-size" value="M" /></div>
            <div class="field"><label>履约件数</label><input type="number" id="ap-ful" value="200" min="1" /></div>
            <div class="field"><label>退货件数</label><input type="number" id="ap-ret" value="28" min="0" /></div>
            <div class="field"><label>标注胸围 (cm)</label><input type="number" id="ap-chart" value="104" step="0.5" /></div>
            <div class="field"><label>实测胸围 (cm)</label><input type="number" id="ap-meas" value="98.5" step="0.5" /></div>
          </div>
          <div class="btn-row" style="margin-bottom:10px;">
            <button class="btn btn-primary btn-sm" id="btn-ap-run">开始核查</button>
          </div>
          <div id="ap-out"></div>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">3C 客诉分流评估</h3>
          </div>
          <div class="form-grid">
            <div class="field"><label>产品型号</label><input type="text" id="c3-model" value="65W 氮化镓快充头" /></div>
            <div class="field"><label>生产批次</label><input type="text" id="c3-batch" value="E202607" /></div>
            <div class="field"><label>销售地区</label><input type="text" id="c3-reg" value="US" /></div>
            <div class="field"><label>已排查记录</label><input type="text" id="c3-log" value="已核对插座电压 110V" /></div>
            <div class="field" style="grid-column: span 2;"><label>使用情境</label><input type="text" id="c3-sc" value="充电 15 分钟出现明显发热与异味" /></div>
            <div class="field" style="grid-column: span 2;"><label>买家反馈内容</label><input type="text" id="c3-msg" value="充电器发热冒烟了，请问怎么处理？" /></div>
          </div>
          <div class="btn-row" style="margin-bottom:10px;">
            <button class="btn btn-primary btn-sm" id="btn-c3-run">执行分流</button>
          </div>
          <div id="c3-out"></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">商品上架合规材料预审</h3>
        </div>
        <div class="form-grid" style="margin-bottom:10px;">
          <div class="field">
            <label>目标市场</label>
            <select id="comp-reg">
              <option value="EU">欧盟 EU</option>
              <option value="US">美国 US</option>
            </select>
          </div>
          <div class="field" style="grid-column: span 2;">
            <label>商品属性特征（逗号分隔）</label>
            <input type="text" id="comp-feat" value="电子, 65W 氮化镓充电器, USB-C" />
          </div>
          <div class="field">
            <label>核查日期</label>
            <input type="date" id="comp-asof" value="${todayStr}" />
          </div>
        </div>

        <div style="padding:10px 12px;background:var(--bg-subtle);border:1px solid var(--border-light);border-radius:8px;margin-bottom:12px;">
          <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">勾选当前已准备材料：</div>
          <div class="checkbox-row" style="margin-bottom:0;flex-wrap:wrap;gap:12px;">
            <label><input type="checkbox" class="comp-mat" data-code="CE_DOC" data-valid="2027-12-31" data-reg="EU" checked /> CE 符合性声明 (EU)</label>
            <label><input type="checkbox" class="comp-mat" data-code="ROHS_REPORT" data-valid="2027-12-31" data-reg="EU" checked /> RoHS 检测报告 (EU)</label>
            <label><input type="checkbox" class="comp-mat" data-code="WEEE_REG" data-valid="2027-12-31" data-reg="EU" /> WEEE 环保注册 (EU)</label>
            <label><input type="checkbox" class="comp-mat" data-code="EU_REP" data-valid="2027-12-31" data-reg="EU" /> 欧代信息 EU_REP (EU)</label>
            <label><input type="checkbox" class="comp-mat" data-code="FCC_SDOC" data-valid="2027-12-31" data-reg="US" /> FCC SDoC 声明 (US)</label>
            <label><input type="checkbox" class="comp-mat" data-code="UL_SAFETY" data-valid="2027-12-31" data-reg="US" /> UL 安全检测报告 (US)</label>
            <label><input type="checkbox" class="comp-mat" data-code="EU_TEXTILE_LABEL" data-valid="2027-12-31" data-reg="EU" /> 欧盟纺织成分标签 (EU)</label>
            <label><input type="checkbox" class="comp-mat" data-code="FTC_CARE_LABEL" data-valid="2027-12-31" data-reg="US" /> 美国 FTC 洗水护理标 (US)</label>
          </div>
        </div>

        <div class="btn-row" style="margin-bottom:12px;">
          <button class="btn btn-primary btn-sm" id="btn-comp-run">开始预审</button>
        </div>
        <div id="comp-out"></div>
      </div>
    `;

    async function runApparel() {
      const res = await EcomAPI.post("/api/service/apparel-case", {
        style: document.getElementById("ap-style").value,
        size: document.getElementById("ap-size").value,
        fulfilled_qty: Number(document.getElementById("ap-ful").value || 200),
        returned_qty: Number(document.getElementById("ap-ret").value || 0),
        size_chart_chest_cm: Number(document.getElementById("ap-chart").value || 104),
        measured_chest_cm: Number(document.getElementById("ap-meas").value || 98.5),
      });
      const box = document.getElementById("ap-out");
      if (!box) return;
      const card = res.textile_evidence_card || {};
      box.innerHTML = `
        <div class="callout ${Math.abs(res.deviation_cm) >= 3 ? "callout-warning" : "callout-info"}" style="margin-bottom:10px;">
          <strong>退货率 ${EcomAPI.esc(res.return_rate?.display_rate)} · 实测偏差 ${res.deviation_cm} cm</strong>
          <div style="margin-top:4px;font-size:12.5px;">${EcomAPI.esc(res.analysis)}</div>
        </div>
        <div style="font-size:12px;color:var(--ink-secondary);">
          <strong>建议取证项：</strong>${(card.allowed_fields || []).map(f => EcomAPI.badge(f, "neutral")).join(" ")}
        </div>
      `;
    }

    async function run3C() {
      const res = await EcomAPI.post("/api/service/3c-triage", {
        model_name: document.getElementById("c3-model").value,
        batch: document.getElementById("c3-batch").value,
        region: document.getElementById("c3-reg").value,
        usage_scenario: document.getElementById("c3-sc").value,
        customer_message: document.getElementById("c3-msg").value,
        troubleshooting_log: document.getElementById("c3-log").value,
      });
      const box = document.getElementById("c3-out");
      if (!box) return;
      const catLabel = { safety: "安全事件 · 紧急升级", malfunction: "设备故障", compatibility: "兼容性咨询" }[res.category] || res.category;
      const tone = res.category === "safety" ? "danger" : res.category === "malfunction" ? "warning" : "info";
      box.innerHTML = `
        <div class="callout callout-${tone}" style="margin-bottom:0;">
          <div style="margin-bottom:6px;"><strong>分流结果：${EcomAPI.esc(catLabel)}</strong> · 负责人：${EcomAPI.esc(res.escalation_owner || "售后专员")}</div>
          <div style="font-size:12.5px;">${EcomAPI.esc(res.recommended_response_boundary || "")}</div>
        </div>
      `;
    }

    async function runCompliance() {
      const region = document.getElementById("comp-reg").value;
      const feats = document.getElementById("comp-feat").value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
      const asOf = document.getElementById("comp-asof").value || todayStr;
      const submitted = [];
      stage.querySelectorAll(".comp-mat:checked").forEach(chk => {
        submitted.push({
          code: chk.dataset.code,
          valid_to: chk.dataset.valid,
          region: chk.dataset.reg,
          document_ref: `DOC-${chk.dataset.code}`,
        });
      });
      const res = await EcomAPI.post("/api/service/compliance-precheck", {
        product_features: feats,
        sales_region: region,
        submitted_materials: submitted,
        as_of: asOf,
      });
      const box = document.getElementById("comp-out");
      if (!box) return;
      box.innerHTML = `
        <div class="callout ${res.status === "insufficient" ? "callout-warning" : "callout-success"}" style="margin-bottom:10px;">
          <strong>预审结论：${EcomAPI.esc(res.status_label)}</strong> · 最终确认：<strong>${EcomAPI.esc(res.confirmer)}</strong>（建议完成日期 ${EcomAPI.esc(res.due_date)}）
        </div>
        <div class="grid-4">
          <div class="kpi-tile"><div class="kpi-label">已齐备材料</div><div class="kpi-value" style="font-size:18px;color:var(--success);">${res.verified_items.length}</div><div class="kpi-meta">${EcomAPI.esc(res.verified_items.map(i => i.code).join(", ") || "无")}</div></div>
          <div class="kpi-tile"><div class="kpi-label">缺失材料</div><div class="kpi-value" style="font-size:18px;color:var(--danger);">${res.missing_items.length}</div><div class="kpi-meta">${EcomAPI.esc(res.missing_items.map(i => i.name).join("；") || "无")}</div></div>
          <div class="kpi-tile"><div class="kpi-label">过期材料</div><div class="kpi-value" style="font-size:18px;color:var(--warning);">${res.expired_items.length}</div><div class="kpi-meta">${EcomAPI.esc(res.expired_items.map(i => i.code).join("；") || "无")}</div></div>
          <div class="kpi-tile"><div class="kpi-label">地区不符</div><div class="kpi-value" style="font-size:18px;color:var(--danger);">${res.inconsistent_items.length}</div><div class="kpi-meta">${EcomAPI.esc(res.inconsistent_items.map(i => i.code).join("；") || "无")}</div></div>
        </div>
      `;
    }

    document.getElementById("btn-ap-run")?.addEventListener("click", runApparel);
    document.getElementById("btn-c3-run")?.addEventListener("click", run3C);
    document.getElementById("btn-comp-run")?.addEventListener("click", runCompliance);
  }

  // =========================================================================
  // Tab 4: 售后政策知识库 (Policy Search + Publish New Version)
  // =========================================================================
  async function renderKnowledgeTab(stage) {
    const canPublish = window.AppIdentity?.get()?.kbRole === "teacher";
    stage.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">售后与合规政策检索</h3>
          ${EcomAPI.badge(`当前生效条款 ${kbStatus.published_count} 条`, "info")}
        </div>

        <div class="form-grid" style="margin-bottom:10px;">
          <div class="field" style="grid-column: span 2;"><label>检索关键词</label><input type="text" id="kb-q" value="退货政策" placeholder="输入政策关键词、商品类目或字段名…" /></div>
          <div class="field"><label>生效日期</label><input type="date" id="kb-asof" value="${todayStr}" /></div>
          <div class="field">
            <label>适用地区</label>
            <select id="kb-reg">
              <option value="">全部地区</option>
              <option value="US">美国 US</option>
              <option value="EU">欧盟 EU</option>
            </select>
          </div>
          <div class="field">
            <label>适用类目</label>
            <select id="kb-cat">
              <option value="">全部类目</option>
              <option value="general">通用售后</option>
              <option value="apparel">服装尺码</option>
              <option value="electronics_3c">3C 安全</option>
              <option value="finance">财务字段</option>
            </select>
          </div>
        </div>
        <div class="btn-row" style="margin-bottom:12px;">
          <button class="btn btn-primary btn-sm" id="btn-kb-search">检索政策</button>
        </div>
        <div id="kb-out"></div>
      </div>

      ${canPublish ? `
      <div class="card">
        <details>
          <summary style="cursor:pointer;font-size:13.5px;font-weight:600;color:var(--ink-secondary);user-select:none;">
            + 发布政策新版本
          </summary>
          <div style="margin-top:12px;">
            <div class="form-grid">
              <div class="field"><label>版本号</label><input type="text" id="pub-ver" value="v3.0" /></div>
              <div class="field"><label>政策文件</label><input type="text" id="pub-src" value="amazon_us_return_policy_v3.md" /></div>
              <div class="field"><label>生效起日</label><input type="date" id="pub-from" value="2027-01-01" /></div>
              <div class="field"><label>生效止日</label><input type="date" id="pub-to" value="2027-12-31" /></div>
              <div class="field" style="grid-column: span 2;"><label>条款标题</label><input type="text" id="pub-title" value="Amazon US 退货规则更新" /></div>
              <div class="field" style="grid-column: span 2;"><label>条款正文</label><textarea id="pub-text" rows="2">美国站签收后 30 天内支持退货申请，退款以仓库质检回执为准。</textarea></div>
            </div>
            <div class="btn-row" style="margin-bottom:10px;">
              <button class="btn btn-primary btn-sm" id="btn-pub-rule">发布新版本</button>
            </div>
            <div id="pub-out"></div>
          </div>
        </details>
      </div>
      ` : ""}
    `;

    async function runKbSearch() {
      const res = await EcomAPI.post(
        "/data-lab/knowledge/search",
        {
          query: document.getElementById("kb-q").value,
          limit: 8,
          as_of: document.getElementById("kb-asof").value || todayStr,
          region: document.getElementById("kb-reg").value || null,
          category: document.getElementById("kb-cat").value || null,
        }
      );
      const box = document.getElementById("kb-out");
      if (!box) return;
      box.innerHTML = `
        ${(res.conflicts || []).length ? `
          <div class="callout callout-danger" style="margin-bottom:10px;">
            <strong>检测到生效条款冲突：</strong>
            ${res.conflicts.map(c => `<div style="margin-top:4px;">${EcomAPI.esc(c.topic)}：${EcomAPI.esc(c.reason)}</div>`).join("")}
          </div>
        ` : ""}

        <div class="table-wrap" style="margin-bottom:10px;">
          <table>
            <thead><tr><th>政策文件 / 章节 / 版本</th><th>适用范围与有效期</th><th>条款内容</th></tr></thead>
            <tbody>
              ${res.hits.map(h => `
                <tr>
                  <td><strong>${EcomAPI.esc(h.source)}</strong><div style="font-size:11.5px;color:var(--ink-muted);">${EcomAPI.esc(h.section)} · <code>${EcomAPI.esc(h.version)}</code></div></td>
                  <td style="font-size:11.5px;">${EcomAPI.esc(h.region)} / ${EcomAPI.esc(h.category)}<div class="num" style="color:var(--ink-muted);">${EcomAPI.esc(h.effective_from)} ~ ${EcomAPI.esc(h.effective_to || "长期")}</div></td>
                  <td style="font-size:12.5px;max-width:440px;">${EcomAPI.esc(h.text)}</td>
                </tr>
              `).join("") || `<tr><td colspan="3" style="text-align:center;color:var(--ink-muted);padding:16px;">当前条件下无匹配的生效政策条款</td></tr>`}
            </tbody>
          </table>
        </div>

        ${(res.filtered_out_rules || []).length ? `
          <details>
            <summary style="cursor:pointer;font-size:12px;color:var(--ink-muted);user-select:none;">
              已自动过滤 ${res.filtered_out_rules.length} 条未生效或已过期条款
            </summary>
            <div class="table-wrap" style="margin-top:8px;">
              <table>
                <thead><tr><th>政策文件</th><th>状态</th><th>说明</th></tr></thead>
                <tbody>
                  ${res.filtered_out_rules.map(f => `
                    <tr>
                      <td style="font-size:12px;">${EcomAPI.esc(f.source)}</td>
                      <td>${EcomAPI.badge(f.status || "无效", "neutral")}</td>
                      <td style="font-size:12px;">${EcomAPI.esc(f.reason)}</td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </details>
        ` : ""}
      `;
    }

    runKbSearch();

    document.getElementById("btn-kb-search")?.addEventListener("click", runKbSearch);
    document.getElementById("kb-q")?.addEventListener("keydown", e => {
      if (e.key === "Enter") runKbSearch();
    });

    document.getElementById("btn-pub-rule")?.addEventListener("click", async () => {
      const res = await EcomAPI.post("/api/service/knowledge/publish", {
        source: document.getElementById("pub-src").value,
        title: document.getElementById("pub-title").value,
        section: "§2.1 更新条款",
        text: document.getElementById("pub-text").value,
        version: document.getElementById("pub-ver").value,
        effective_from: document.getElementById("pub-from").value,
        effective_to: document.getElementById("pub-to").value,
        region: "US",
        category: "general",
        topic: "us_return_policy",
      });
      if (res.knowledge_status) kbStatus = res.knowledge_status;
      const box = document.getElementById("pub-out");
      if (box) {
        box.innerHTML = `<div class="callout callout-success" style="margin-bottom:0;">已发布政策版本 <code>${EcomAPI.esc(res.version)}</code>，既有历史处理记录不受影响。</div>`;
      }
      EcomAPI.toast(`已发布政策 ${res.version}`, "success");
      runKbSearch();
    });
  }

  renderSub();
};
