// View 0: Business Overview Dashboard (Clean, Business-Only)
window.Views = window.Views || {};

window.Views.overview = async function renderOverview(root) {
  const data = await EcomAPI.get("/api/overview");
  window.updateTopBarStatus(data.autonomy_level, data.active_policy_version, {
    live_erp_mode: data.live_erp_mode,
    llm_configured: data.llm_configured,
    llm_model: data.llm_model,
  });

  const live = data.live_erp || {};
  const liveCards = live.cards || {};

  const kpiBlock = live.connected ? `
    <div class="grid-4" style="margin-bottom:16px;">
      <div class="kpi-tile">
        <div class="kpi-label">在管 SKU / 可售库存</div>
        <div class="kpi-value" style="color:var(--accent);">${Number(liveCards.sku_count || 0).toLocaleString()} / ${Number(liveCards.inventory_available || 0).toLocaleString()}</div>
        <div class="kpi-meta">总在库 ${Number(liveCards.inventory_quantity || 0).toLocaleString()} 件 · 库存货值 ¥${Number(liveCards.inventory_value_cny || 0).toLocaleString()}</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">紧急补货 / 待审批单据</div>
        <div class="kpi-value" style="color:var(--warning);">${Number(liveCards.urgent_replenishment || 0).toLocaleString()} / ${Number(liveCards.pending_approvals || 0).toLocaleString()}</div>
        <div class="kpi-meta">在途发货 ${Number(liveCards.shipping_quantity || 0).toLocaleString()} 件 · 待采购 ${Number(liveCards.pending_purchase || 0)} 单</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">累计贡献利润（USD）</div>
        <div class="kpi-value" style="color:var(--success);">$${EcomAPI.esc(live.sales_metrics?.[3]?.[1] || "-")}</div>
        <div class="kpi-meta">统计订单 ${Number(live.sales_source_count || 0).toLocaleString()} 单</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">广告 ACOS / 退货单量</div>
        <div class="kpi-value">${EcomAPI.esc(live.ad_metrics?.[2]?.[1] || "-")} / ${Number(live.returns_total || 0).toLocaleString()}</div>
        <div class="kpi-meta">广告 ROAS ${EcomAPI.esc(live.ad_metrics?.[3]?.[1] || "-")} · 花费 ${EcomAPI.esc(live.ad_metrics?.[0]?.[1] || "-")}</div>
      </div>
    </div>
  ` : `
    <div class="grid-4" style="margin-bottom:16px;">
      <div class="kpi-tile">
        <div class="kpi-label">贡献利润</div>
        <div class="kpi-value" style="color:var(--success);">${EcomAPI.esc(data.kpis.baseline_contribution_profit)}</div>
        <div class="kpi-meta">贡献率 ${EcomAPI.esc(data.kpis.baseline_contribution_rate)}</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">广告 ACOS</div>
        <div class="kpi-value" style="color:var(--accent);">${EcomAPI.esc(data.kpis.weighted_acos_demo)}</div>
        <div class="kpi-meta">投放回报概览</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">待处理退货单</div>
        <div class="kpi-value">${data.kpis.rma_open_records}</div>
        <div class="kpi-meta">退货与退款进度追踪</div>
      </div>
      <div class="kpi-tile">
        <div class="kpi-label">待审批事项</div>
        <div class="kpi-value">${data.kpis.pending_approvals}</div>
        <div class="kpi-meta">操作审计记录 ${data.kpis.audit_total_records} 条</div>
      </div>
    </div>
  `;

  root.innerHTML = `
    ${kpiBlock}

    <div class="card">
      <div class="card-header">
        <h2 class="card-title">业务快捷入口</h2>
      </div>
      <div class="flow-strip">
        <div class="flow-node" onclick="window.navigateTo('research')">
          <div class="flow-step-idx">01</div>
          <div class="flow-step-title">选品调研</div>
          <div class="flow-step-desc">市场容量、趋势、竞品差评、FBA 利润与供应商寻源</div>
        </div>
        <div class="flow-node" onclick="window.navigateTo('supply_chain')">
          <div class="flow-step-idx">02</div>
          <div class="flow-step-title">供应链计划</div>
          <div class="flow-step-desc">补货数量测算、供应商比价、采购审批与到货追踪</div>
        </div>
        <div class="flow-node" onclick="window.navigateTo('ads')">
          <div class="flow-step-idx">03</div>
          <div class="flow-step-title">广告与经营</div>
          <div class="flow-step-desc">投放明细下钻、库存盈亏联动与优化实验</div>
        </div>
        <div class="flow-node" onclick="window.navigateTo('profit')">
          <div class="flow-step-idx">04</div>
          <div class="flow-step-title">利润与对账</div>
          <div class="flow-step-desc">订单利润、结算应收对账、采购应付及商业发票</div>
        </div>
        <div class="flow-node" onclick="window.navigateTo('service')">
          <div class="flow-step-idx">05</div>
          <div class="flow-step-title">客服与合规</div>
          <div class="flow-step-desc">辅助回复草稿、退货分析、安全分流与合规预审</div>
        </div>
      </div>
    </div>

    ${live.connected && live.alerts?.length ? `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">低库存预警</h2>
          <button class="btn btn-secondary btn-sm" onclick="window.navigateTo('supply_chain')">前往补货计划 →</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>SKU</th><th>仓库</th><th>批次号</th><th>账面库存</th><th>当前可售</th><th>更新时间</th></tr></thead>
            <tbody>
              ${live.alerts.slice(0, 8).map(a => `
                <tr>
                  <td class="num"><strong>${EcomAPI.esc(a.sku)}</strong></td>
                  <td>${EcomAPI.esc(a.warehouse_name)}</td>
                  <td class="num">${EcomAPI.esc(a.batch_no)}</td>
                  <td class="num">${a.quantity}</td>
                  <td class="num"><strong style="color:var(--danger);">${a.available}</strong></td>
                  <td class="num" style="font-size:12px;color:var(--ink-muted);">${EcomAPI.esc(String(a.updated_at || "").replace("T", " ").slice(0, 19))}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    ` : ""}
  `;
};
