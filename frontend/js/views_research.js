// View 1: Product Research (Direct Full 9-Stage Analysis, No Client Cache)
window.Views = window.Views || {};

(function initResearchView() {
  // Keep only the current page's last rendered result in memory so switching sidebar tabs does not blank the screen.
  // Clicking「开始分析」always executes a fresh full 9-stage research request directly.
  let lastFormState = null;
  let lastReportData = null;

  window.Views.research = async function renderResearch(root) {
    const meta = await EcomAPI.get("/api/research/meta");

    const MARKET_CURRENCIES = {
      US: { code: "USD", sym: "$", label: "USD $", fx: 7.2 },
      UK: { code: "GBP", sym: "£", label: "GBP £", fx: 9.2 },
      DE: { code: "EUR", sym: "€", label: "EUR €", fx: 7.8 },
      JP: { code: "JPY", sym: "JPY ¥", label: "JPY ¥", fx: 0.048 },
      CA: { code: "CAD", sym: "C$", label: "CAD C$", fx: 5.2 },
    };

    function curInfo(mp) {
      return MARKET_CURRENCIES[(mp || "US").toUpperCase()] || MARKET_CURRENCIES.US;
    }

    const marketReady = Boolean(meta.searchapi_configured || meta.serpapi_configured || meta.live_search_provider);

    const initInput = lastFormState?.user_input ?? "宠物饮水机";
    const initMarket = lastFormState?.marketplace ?? "US";
    const initPrice = lastFormState?.selling_price ?? "";
    const initCost = lastFormState?.cost_amount ?? "";
    const initCostCurr = lastFormState?.cost_currency ?? "CNY";
    const initFrt = lastFormState?.freight_amount ?? "";
    const initFrtCurr = lastFormState?.freight_currency ?? "CNY";
    const hasAnyCustomInit = [initPrice, initCost, initFrt].some(
      v => v !== "" && v !== null && v !== undefined
    );

    root.innerHTML = `
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">选品分析</h2>
          <div class="btn-row">
            ${marketReady
              ? EcomAPI.badge("实时市场数据", "success")
              : EcomAPI.badge("参考基准模式", "neutral")}
          </div>
        </div>

        <!-- Step 1: Keyword + Marketplace + Full 9-Stage Analysis -->
        <div style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;margin-bottom:10px;">
          <div class="field" style="flex:1;min-width:260px;">
            <label>品类关键词</label>
            <input type="text" id="res-input" value="${EcomAPI.esc(initInput)}" placeholder="输入产品关键词，例如：宠物饮水机、便携露营灯、无线吸尘器……" />
          </div>
          <div class="field" style="width:142px;">
            <label>目标站点（自动联动本币）</label>
            <select id="res-market">
              <option value="US" ${initMarket === "US" ? "selected" : ""}>美国站 US ($)</option>
              <option value="UK" ${initMarket === "UK" ? "selected" : ""}>英国站 UK (£)</option>
              <option value="DE" ${initMarket === "DE" ? "selected" : ""}>德国站 DE (€)</option>
              <option value="JP" ${initMarket === "JP" ? "selected" : ""}>日本站 JP (JPY)</option>
              <option value="CA" ${initMarket === "CA" ? "selected" : ""}>加拿大站 CA (C$)</option>
            </select>
          </div>
          <button class="btn btn-primary" id="btn-run-research" style="height:37px;">开始分析</button>
        </div>

        <!-- Step 2: Optional Gross Margin Inputs (Collapsed by default, 1 clean row of 3 fields) -->
        <details id="res-cost-details" ${hasAnyCustomInit ? "open" : ""} style="margin-bottom:10px;border:1px solid var(--border-subtle,#e2e8f0);border-radius:10px;padding:8px 12px;background:var(--bg-subtle,#f8fafc);">
          <summary style="cursor:pointer;user-select:none;display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px;font-weight:600;color:var(--ink-primary);">
            <span>毛利测算假设（可选 · 仅测算上架毛利，初筛可留空）</span>
            <span class="badge badge-neutral" id="res-custom-count-badge">留空按市场基准估算</span>
          </summary>
          <div style="margin-top:10px;">
            <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-bottom:8px;">
              <div class="field">
                <label id="lbl-res-price">目标售价 (USD $ · 留空取市场中位价)</label>
                <input type="number" id="res-price" step="0.01" value="${EcomAPI.esc(initPrice)}" placeholder="留空取市场中位价" />
              </div>
              <div class="field">
                <label>采购成本（留空按售价 28% 估算）</label>
                <div style="display:flex;gap:5px;">
                  <input type="number" id="res-cost-amt" step="1" value="${EcomAPI.esc(initCost)}" placeholder="系统估算" style="flex:1;min-width:70px;" />
                  <select id="res-cost-curr" style="width:86px;padding:6px 4px;font-size:12px;">
                    <option value="CNY" ${initCostCurr === "CNY" ? "selected" : ""}>CNY ¥</option>
                    <option value="LOCAL" ${initCostCurr === "LOCAL" ? "selected" : ""}>USD $</option>
                  </select>
                </div>
              </div>
              <div class="field">
                <label>头程运费（留空按售价 6% 估算）</label>
                <div style="display:flex;gap:5px;">
                  <input type="number" id="res-frt-amt" step="0.5" value="${EcomAPI.esc(initFrt)}" placeholder="系统估算" style="flex:1;min-width:70px;" />
                  <select id="res-frt-curr" style="width:86px;padding:6px 4px;font-size:12px;">
                    <option value="CNY" ${initFrtCurr === "CNY" ? "selected" : ""}>CNY ¥</option>
                    <option value="LOCAL" ${initFrtCurr === "LOCAL" ? "selected" : ""}>USD $</option>
                  </select>
                </div>
              </div>
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:11.5px;color:var(--ink-muted);">
              <span>口径说明：此处仅测算<strong>上架毛利</strong>（售价 − 采购成本 − 平台佣金 − FBA配送/仓储 − 头程运费 − 关税，规格/税率按默认标准件估算），<strong>不含广告费与退货损耗</strong>。</span>
              <button class="btn btn-ghost btn-sm" id="btn-reset-assumptions" type="button">清空假设</button>
            </div>
          </div>
        </details>
      </div>

      <div id="res-output"></div>
    `;

    function syncCurrencyLabels() {
      const mp = document.getElementById("res-market")?.value || "US";
      const c = curInfo(mp);
      const lbl = document.getElementById("lbl-res-price");
      if (lbl) lbl.textContent = `目标售价 (${c.label} · 留空取市场中位价)`;
      const costOpt = document.querySelector('#res-cost-curr option[value="LOCAL"]');
      if (costOpt) costOpt.textContent = c.label;
      const frtOpt = document.querySelector('#res-frt-curr option[value="LOCAL"]');
      if (frtOpt) frtOpt.textContent = c.label;
    }

    function updateCustomAssumptionsBadge() {
      const ids = ["res-price", "res-cost-amt", "res-frt-amt"];
      const filled = ids.filter(id => (document.getElementById(id)?.value || "").trim() !== "").length;
      const badge = document.getElementById("res-custom-count-badge");
      if (!badge) return;
      if (filled > 0) {
        badge.className = "badge badge-info";
        badge.textContent = `已自定义 ${filled} 项`;
      } else {
        badge.className = "badge badge-neutral";
        badge.textContent = "留空按市场基准估算";
      }
    }

    document.getElementById("res-market").addEventListener("change", syncCurrencyLabels);
    ["res-price", "res-cost-amt", "res-frt-amt"].forEach(id => {
      document.getElementById(id)?.addEventListener("input", updateCustomAssumptionsBadge);
    });
    document.getElementById("btn-reset-assumptions")?.addEventListener("click", () => {
      ["res-price", "res-cost-amt", "res-frt-amt"].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = "";
      });
      updateCustomAssumptionsBadge();
      EcomAPI.toast("已清空自定义成本，恢复初筛估算", "info");
    });
    syncCurrencyLabels();
    updateCustomAssumptionsBadge();

    function parseOptionalNum(id) {
      const raw = (document.getElementById(id)?.value || "").trim();
      if (!raw) return null;
      const n = Number(raw);
      return Number.isFinite(n) ? n : null;
    }

    function collectFormState() {
      return {
        user_input: (document.getElementById("res-input")?.value || "").trim(),
        marketplace: document.getElementById("res-market")?.value || "US",
        live_crawl: true,
        selling_price: parseOptionalNum("res-price"),
        cost_amount: parseOptionalNum("res-cost-amt"),
        cost_currency: document.getElementById("res-cost-curr")?.value || "CNY",
        freight_amount: parseOptionalNum("res-frt-amt"),
        freight_currency: document.getElementById("res-frt-curr")?.value || "CNY",
        force_full_pipeline: true,
        bypass_cache: true,
      };
    }

    function renderEmptyReadyState(outBox) {
      if (!outBox) return;
      outBox.innerHTML = `
        <div class="card" style="text-align:center;padding:34px 20px;">
          <div style="font-size:15px;font-weight:600;color:var(--ink-primary);margin-bottom:6px;">准备就绪，等待发起完整选品调研</div>
          <div style="font-size:13px;color:var(--ink-muted);max-width:520px;margin:0 auto;">
            输入产品关键词并选择目标站点，点击 <strong>「开始分析」</strong> 即可运行完整九步选品调研（自动抓取 Amazon 实时市场数据与 Google Trends 趋势并测算上架毛利）。
          </div>
        </div>
      `;
    }

    document.getElementById("res-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") runAnalysis();
    });

    document.getElementById("btn-run-research").addEventListener("click", () => runAnalysis());

    async function runAnalysis() {
      const outBox = document.getElementById("res-output");
      if (!outBox) return;
      const payload = collectFormState();
      if (!payload.user_input) {
        EcomAPI.toast("请输入产品关键词后再分析", "warning");
        return;
      }
      lastFormState = payload;
      outBox.innerHTML = `<div class="card loading-box">正在执行完整九步选品调研……</div>`;
      try {
        const res = await EcomAPI.post("/api/research/run", payload);
        lastReportData = res;
        if (!document.getElementById("res-output")) return;
        renderResearchResult(outBox, res);
      } catch (err) {
        if (document.getElementById("res-output")) {
          outBox.innerHTML = `<div class="callout callout-danger">${EcomAPI.esc(err.message)}</div>`;
        }
      }
    }

    function renderResearchResult(container, res) {
      if (res.mode === "full_pipeline") {
        const market = res.stage_outputs?.market_overview || {};
        const comp = res.stage_outputs?.competitor || {};
        const score = res.stage_outputs?.score || {};
        const trend = res.stage_outputs?.trend || {};
        const profit = res.stage_outputs?.profit || {};
        const supplier = res.stage_outputs?.supplier || {};
        const review = res.stage_outputs?.review || {};
        const mpCur = curInfo(res.marketplace);
        const sym = profit.currency_symbol || market.currency_symbol || mpCur.sym;
        const curCode = profit.currency || market.currency || mpCur.code;
        const fxCny = profit.fx_to_cny || mpCur.fx;

        const scoreBars = score.score_breakdown
          ? EcomCharts.renderHorizontalBars([
              { label: "市场需求 (30%)", value: score.score_breakdown.market_demand, color: "#2563eb" },
              { label: "趋势走势 (15%)", value: score.score_breakdown.trend, color: "#0ea5e9" },
              { label: "竞争格局 (25%)", value: score.score_breakdown.competition, color: "#6366f1" },
              { label: "盈利能力 (20%)", value: score.score_breakdown.profit, color: "#059669" },
              { label: "供应链条件 (10%)", value: score.score_breakdown.supply_chain, color: "#d97706" },
            ], 100, " 分")
          : `<div class="callout callout-warning">因触发止损规则，综合评分已跳过。</div>`;

        const statusText = { completed: "已完成", aborted: "已止损", skipped: "已跳过", failed: "已降级" };
        const statusColor = { completed: "success", aborted: "danger", skipped: "neutral", failed: "warning" };
        const liveTagLabel = "市场实时数据";

        container.innerHTML = `
          <div class="card">
            <div class="card-header">
              <h3 class="card-title">选品决策分析报告</h3>
              <div class="btn-row">
                <button class="btn btn-secondary btn-sm" id="btn-download-md">下载报告</button>
              </div>
            </div>

            <div id="report-visual-view">
              <div class="exec-banner ${res.aborted ? "aborted" : ""}">
                <div style="display:flex;align-items:center;gap:14px;flex:1;min-width:260px;">
                  <div class="grade-circle grade-${res.aborted ? "STOP" : EcomAPI.esc(score.grade || "C")}">
                    ${res.aborted ? "停" : (score.insufficient_evidence || score.recommendation === "defer" ? "缓" : EcomAPI.esc(score.grade || "-"))}
                    <span>${res.aborted ? "已止损" : (score.insufficient_evidence || score.recommendation === "defer" ? "证据不足" : (score.overall_score ?? "-") + "分")}</span>
                  </div>
                  <div>
                    <div style="font-size:16px;font-weight:700;color:var(--ink-primary);">
                      ${EcomAPI.esc(res.keyword)}（${EcomAPI.esc(res.marketplace)} 站）· ${res.aborted ? "建议暂缓或放弃" : (score.insufficient_evidence || score.recommendation === "defer" ? "证据不足，暂缓决策（" + EcomAPI.esc(score.grade || "D") + " 级）" : "综合评级 " + EcomAPI.esc(score.grade || "-") + " 级")}
                    </div>
                    <div style="font-size:13px;color:var(--ink-secondary);margin-top:4px;">
                      ${EcomAPI.esc(res.aborted ? res.abort_reason : (score.advice || ""))}
                    </div>
                    ${(!res.aborted && !score.insufficient_evidence && (profit.has_unverified_assumptions || score.profit_is_estimated))
                      ? `<div style="font-size:12px;color:#b45309;margin-top:4px;">提示：当前为<strong>上架毛利</strong>估算（不含广告费与退货损耗，且含系统估算成本/默认规格与税率），待核实供应商报价后确认。</div>`
                      : ""}
                  </div>
                </div>
                <div class="btn-row" style="flex-wrap:wrap;justify-content:flex-end;">
                  ${(() => {
                    const recLabel = res.aborted
                      ? "建议放弃"
                      : ({ go: "建议推进", caution: "谨慎评估", defer: "证据不足 · 暂缓决策", abandon: "不建议做" }[score.recommendation] || "待评估");
                    const recTone = res.aborted || score.recommendation === "abandon"
                      ? "danger"
                      : (score.recommendation === "defer" || score.insufficient_evidence || score.recommendation === "caution")
                        ? "warning"
                        : "success";
                    const estBadge = (!res.aborted && !score.insufficient_evidence && (profit.has_unverified_assumptions || score.profit_is_estimated))
                      ? EcomAPI.badge(profit.cost_basis_badge || score.profit_basis_badge || "估算结果 · 待报价确认", "warning")
                      : "";
                    return EcomAPI.badge(recLabel, recTone) + estBadge;
                  })()}
                </div>
              </div>

              <div class="pipeline-steps">
                ${res.stages.map(s => `
                  <div class="step-chip ${EcomAPI.esc(s.status)}">
                    <div class="step-name">${EcomAPI.esc(s.label)}</div>
                    <div class="step-status">${EcomAPI.esc(statusText[s.status] || s.status)}</div>
                  </div>
                `).join("")}
              </div>

              ${(() => {
                const marker = "## 7. AI 选品总监策略点评";
                const idx = (res.report_markdown || "").indexOf(marker);
                if (idx === -1) return "";
                const aiBody = res.report_markdown.slice(idx).replace(/^##\s*7\.\s*[^\n]+/, "## AI 策略点评");
                return `<div class="callout callout-info" style="background:linear-gradient(135deg,#f3f8ff,#ffffff);margin-bottom:16px;">${EcomAPI.renderMarkdown(aiBody)}</div>`;
              })()}

              <div class="grid-2" style="margin-bottom:16px;">
                <div class="insight-block" style="background:#ffffff;">
                  <div class="insight-block-title"><span>搜索热度趋势</span>${EcomAPI.badge({ up: "上升", down: "下行", stable: "平稳" }[trend.direction] || "-", trend.direction === "up" ? "success" : trend.direction === "down" ? "danger" : "info")}</div>
                  ${EcomCharts.renderTrendLine(trend.data || [], `${res.keyword}（${res.marketplace}）`)}
                </div>
                <div class="insight-block" style="background:#ffffff;">
                  <div class="insight-block-title"><span>五维评分拆解</span></div>
                  ${scoreBars}
                </div>
              </div>

              <div class="grid-2" style="margin-bottom:16px;">
                <div class="insight-block" style="background:#ffffff;">
                  <div class="insight-block-title">
                    <span>上架毛利测算与差评改进点</span>
                    <div class="btn-row" id="inline-profit-badges" style="flex-wrap:wrap;justify-content:flex-end;">
                      ${profit.cost_basis_badge
                        ? EcomAPI.badge(profit.cost_basis_badge, profit.cost_basis_badge === "全项手工精算" ? "success" : (profit.cost_basis_badge.includes("已填成本") ? "info" : "warning"))
                        : ""}
                      ${profit.profit_margin !== undefined ? EcomAPI.badge("上架毛利率 " + profit.profit_margin + "%", profit.meets_target ? "success" : "danger") : ""}
                    </div>
                  </div>
                  ${profit.selling_price ? `
                    <div id="inline-profit-kpis">
                      <div class="grid-2" style="margin-bottom:8px;">
                        <div class="kpi-tile">
                          <div class="kpi-label">售价 / 采购成本 (${EcomAPI.esc(curCode)})</div>
                          <div class="kpi-value" style="font-size:16px;">${EcomAPI.esc(sym)}${profit.selling_price} / ${EcomAPI.esc(sym)}${profit.cost_price}</div>
                          <div class="kpi-meta">采购约 CNY ¥${profit.cost_price_cny ?? "-"} · ${EcomAPI.esc(profit.cost_source || "")}</div>
                        </div>
                        <div class="kpi-tile">
                          <div class="kpi-label">单件上架毛利（不含广告与退货）</div>
                          <div class="kpi-value" style="font-size:16px;color:var(--success);">${EcomAPI.esc(sym)}${profit.net_profit}</div>
                          <div class="kpi-meta">约 CNY ¥${profit.net_profit_cny ?? "-"} · 毛利率 ${profit.profit_margin}% · 费用合计 ${EcomAPI.esc(sym)}${profit.total_fees}</div>
                        </div>
                      </div>
                      <div style="font-size:11.5px;color:var(--ink-muted);margin-bottom:8px;">
                        上架费用拆解（1 ${EcomAPI.esc(curCode)}≈${fxCny} CNY）：佣金 ${EcomAPI.esc(sym)}${profit.referral_fee} · FBA配送 ${EcomAPI.esc(sym)}${profit.fba_fulfillment} · 仓储 ${EcomAPI.esc(sym)}${profit.storage_fee} · 头程 ${EcomAPI.esc(sym)}${profit.shipping_freight}（¥${profit.shipping_freight_cny ?? "-"}） · 关税 ${EcomAPI.esc(sym)}${profit.import_duty}（${profit.duty_rate_pct ?? 5}%）。<strong style="color:var(--ink-secondary);">注：此处仅为上架毛利，不含广告费与退货损耗。</strong>
                      </div>
                      ${profit.assumptions_summary?.items?.length ? `
                        <div style="padding:7px 10px;border:1px dashed var(--border-subtle,#cbd5e1);border-radius:8px;background:#fcfdff;margin-bottom:10px;font-size:11.5px;">
                          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 10px;">
                            ${profit.assumptions_summary.items.filter(it => it.key !== "ad_return").map(it => {
                              const tone = it.source_type === "manual" ? "success" : (it.source_type === "live_market" ? "info" : "warning");
                              return `<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                                <span style="color:var(--ink-secondary);">${EcomAPI.esc(it.label)}：<strong>${EcomAPI.esc(it.value)}</strong></span>
                                ${EcomAPI.badge(it.source_label, tone)}
                              </div>`;
                            }).join("")}
                          </div>
                        </div>` : ""}
                    </div>
                    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end;padding:8px 10px;background:var(--bg-subtle);border-radius:8px;margin-bottom:12px;">
                      <div class="field" style="width:92px;"><label style="font-size:11px;">售价(${EcomAPI.esc(sym)})</label><input type="number" id="in-pr-price" value="${profit.selling_price}" step="0.5" style="padding:4px 6px;font-size:12px;" /></div>
                      <div class="field" style="width:96px;"><label style="font-size:11px;">采购成本(¥)</label><input type="number" id="in-pr-cny" value="${profit.cost_price_cny ?? profit.cost_price_cny_est ?? 60}" step="1" style="padding:4px 6px;font-size:12px;" /></div>
                      <div class="field" style="width:96px;"><label style="font-size:11px;">头程运费(¥)</label><input type="number" id="in-pr-frt-cny" value="${profit.shipping_freight_cny ?? 20}" step="1" style="padding:4px 6px;font-size:12px;" /></div>
                      <button class="btn btn-secondary btn-sm" id="btn-inline-recalc" style="height:29px;">重算毛利</button>
                    </div>` : ""}
                  <div style="font-size:12.5px;">
                    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
                      <strong>品类痛点与风险点</strong>
                      ${review.review_mode === "live_reviews"
                        ? EcomAPI.badge(`真实评论原文 · 覆盖 ${Number(review.total_reviews_analyzed || 0).toLocaleString()} 条`, "success")
                        : review.review_mode === "ai_risk_prediction"
                          ? EcomAPI.badge("AI 风险预判 · 未抓评论原文", "warning")
                          : review.review_mode === "empty"
                            ? EcomAPI.badge("暂无评论原文", "neutral")
                            : ""}
                    </div>
                    ${review.top_pain_points?.length ? `
                      <ul class="md-ul" style="margin-bottom:8px;">
                        ${review.top_pain_points.map(p => `<li>${EcomAPI.esc(p.point)}${p.mentions ? `（${Number(p.mentions).toLocaleString()} 次提及）` : ""}</li>`).join("")}
                      </ul>` : `<div style="color:var(--ink-muted);margin-bottom:8px;">未抓取到亚马逊评论原文，暂不输出主观统计。</div>`}
                    ${review.improvement_suggestions?.length ? `
                      <strong>产品改进与打样核查建议：</strong>
                      <ul class="md-ul" style="margin-bottom:${review.review_snippets?.length ? "10px" : "0"};">
                        ${review.improvement_suggestions.map(s => `<li>${EcomAPI.esc(s)}</li>`).join("")}
                      </ul>` : ""}
                    ${review.review_snippets?.length ? `
                      <details style="border:1px solid var(--border-subtle,#e2e8f0);border-radius:8px;padding:7px 10px;background:var(--bg-subtle,#f8fafc);">
                        <summary style="cursor:pointer;user-select:none;font-size:12px;font-weight:600;color:var(--accent);">
                          查看亚马逊真实买家评论原文摘录（${review.review_snippets.length} 条 · Top ${(review.asins || []).length} 竞品）
                        </summary>
                        <div style="margin-top:8px;display:flex;flex-direction:column;gap:8px;">
                          ${review.review_snippets.map(sn => `
                            <div style="background:#ffffff;border:1px solid var(--border-subtle,#e2e8f0);border-radius:6px;padding:7px 9px;font-size:12px;line-height:1.5;">
                              <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:3px;">
                                <span>
                                  ${EcomAPI.badge(sn.asin, "neutral")}
                                  ${EcomAPI.badge(sn.aspect || "评论", sn.sentiment === "negative" ? "danger" : (sn.sentiment === "positive" ? "success" : "info"))}
                                </span>
                                ${sn.link ? `<a href="${EcomAPI.esc(sn.link)}" target="_blank" rel="noopener" style="font-size:11.5px;color:var(--accent);text-decoration:none;">查看原评 ↗</a>` : ""}
                              </div>
                              <div style="color:var(--ink-secondary);">“${EcomAPI.esc(sn.text)}”</div>
                            </div>
                          `).join("")}
                        </div>
                      </details>` : ""}
                  </div>
                </div>

                <div class="insight-block" style="background:#ffffff;">
                  <div class="insight-block-title">
                    <span>候选供应商与寻源参考</span>
                    ${supplier.match_mode === "erp_live"
                      ? EcomAPI.badge("ERP 历史报价", "success")
                      : supplier.match_mode === "ai_industry_belt"
                        ? EcomAPI.badge("AI 产业带估算", "info")
                        : EcomAPI.badge("产业带参考", "neutral")}
                  </div>
                  ${supplier.suppliers?.length ? `
                    <div class="table-wrap">
                      <table>
                        <thead><tr><th>供应商 / 产业带档位</th><th>来源</th><th>参考价</th><th>起订量</th><th>评分</th></tr></thead>
                        <tbody>
                          ${supplier.suppliers.map(s => `
                            <tr>
                              <td>
                                ${s.product_url
                                  ? `<a href="${EcomAPI.esc(s.product_url)}" target="_blank" rel="noopener" style="font-weight:600;color:var(--ink-primary);text-decoration:none;">${EcomAPI.esc(s.name)} ↗</a>`
                                  : `<strong>${EcomAPI.esc(s.name)}</strong>`}
                                <div style="font-size:11.5px;color:var(--ink-muted);">${EcomAPI.esc(s.contact_info)}</div>
                              </td>
                              <td>${EcomAPI.badge(s.platform, s.is_erp_live ? "success" : "neutral")}</td>
                              <td class="num">¥${s.price_cny}</td>
                              <td class="num">${s.min_order_qty}</td>
                              <td class="num">${s.store_rating}</td>
                            </tr>
                          `).join("")}
                        </tbody>
                      </table>
                    </div>` : `<div style="color:var(--ink-muted);font-size:12.5px;">暂无匹配供应商</div>`}
                  ${supplier.search_links?.length ? `
                    <div class="btn-row" style="margin-top:10px;">
                      ${supplier.search_links.map(lk => `<a class="btn btn-secondary btn-sm" href="${EcomAPI.esc(lk.url)}" target="_blank" rel="noopener" style="text-decoration:none;">${EcomAPI.esc(lk.label)} ↗</a>`).join("")}
                    </div>` : ""}
                </div>
              </div>

              ${comp.competitors?.length ? `
                <div class="insight-block" style="background:#ffffff;margin-bottom:16px;">
                  <div class="insight-block-title">
                    <span>亚马逊前排竞品样本（${EcomAPI.esc(res.marketplace)} 站${market.crawl_keyword && market.crawl_keyword !== res.keyword ? ` · 检索词：${EcomAPI.esc(market.crawl_keyword)}` : ""}）</span>
                    <div class="btn-row">
                      ${market.crawl_mode === "live"
                        ? EcomAPI.badge(liveTagLabel, "success")
                        : EcomAPI.badge("基线样本", "neutral")}
                      ${market.crawl_url ? `<a class="btn btn-ghost btn-sm" href="${EcomAPI.esc(market.crawl_url)}" target="_blank" rel="noopener" style="text-decoration:none;">查看原搜索页 ↗</a>` : ""}
                    </div>
                  </div>
                  <div class="table-wrap">
                    <table>
                      <thead><tr><th>ASIN / 商品标题</th><th>售价</th><th>评分</th><th>评论数</th><th>质量分</th></tr></thead>
                      <tbody>
                        ${comp.competitors.slice(0, 6).map(c => `
                          <tr>
                            <td>
                              ${c.product_url
                                ? `<a href="${EcomAPI.esc(c.product_url)}" target="_blank" rel="noopener" style="font-weight:600;color:var(--accent);text-decoration:none;">${EcomAPI.esc(c.asin)} ↗</a>`
                                : `<strong>${EcomAPI.esc(c.asin)}</strong>`}
                              <div style="font-size:12px;color:var(--ink-secondary);max-width:460px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${EcomAPI.esc(c.title)}">${EcomAPI.esc(c.title)}</div>
                            </td>
                            <td class="num">${c.price !== null && c.price !== undefined ? EcomAPI.esc(sym) + c.price : "-"}</td>
                            <td class="num">${c.rating || "-"}</td>
                            <td class="num">${Number(c.review_count || 0).toLocaleString()}</td>
                            <td class="num">${c.listing_quality_score}</td>
                          </tr>
                        `).join("")}
                      </tbody>
                    </table>
                  </div>
                </div>
              ` : ""}

              <details style="margin-bottom:16px;border:1px solid var(--border-subtle,#e2e8f0);border-radius:10px;padding:10px 14px;background:#ffffff;">
                <summary style="cursor:pointer;user-select:none;font-size:13px;font-weight:600;color:var(--ink-secondary);">
                  查看各分析维度数据来源与可信度明细（共 ${res.stages.length} 项）
                </summary>
                <div class="table-wrap" style="margin-top:10px;">
                  <table>
                    <thead><tr><th>分析维度</th><th>状态</th><th>核心结论</th><th>数据来源</th><th>可信度</th><th>更新时间</th></tr></thead>
                    <tbody>
                      ${res.stages.map(s => `
                        <tr>
                          <td><strong>${EcomAPI.esc(s.label)}</strong></td>
                          <td>${EcomAPI.badge(statusText[s.status] || s.status, statusColor[s.status] || "neutral")}</td>
                          <td style="font-size:12.5px;">${EcomAPI.esc(s.evidence)}</td>
                          <td style="font-size:12px;color:var(--ink-muted);">${EcomAPI.esc(s.source)}</td>
                          <td>${EcomAPI.badge({ High: "高", Medium: "中", Low: "低" }[s.confidence] || s.confidence, s.confidence === "High" ? "success" : s.confidence === "Medium" ? "info" : "warning")}</td>
                          <td class="num" style="font-size:11.5px;color:var(--ink-muted);">${EcomAPI.esc(String(s.data_timestamp || "").replace("T", " ").replace("Z", ""))}</td>
                        </tr>
                      `).join("")}
                    </tbody>
                  </table>
                </div>
              </details>

              <h4 class="md-h md-h2">下一步行动建议</h4>
              <div class="action-list">
                <div class="action-step-card"><span class="action-step-num">1</span><strong>索样与验收：</strong>针对高频差评痛点向头部供应商索样并设立出货验收标准。</div>
                <div class="action-step-card"><span class="action-step-num">2</span><strong>试单成本复算：</strong>核实真实起订量、头程运费与目的国税费，确认资金占用。</div>
                <div class="action-step-card"><span class="action-step-num">3</span><strong>转入供应链：</strong>完成目标站点合规确认后，在供应链模块生成首批采购计划。</div>
              </div>
            </div>
          </div>
        `;

        document.getElementById("btn-inline-recalc")?.addEventListener("click", async () => {
          const sp = Number(document.getElementById("in-pr-price")?.value || 29.99);
          const cny = Number(document.getElementById("in-pr-cny")?.value || 60);
          const frtCny = Number(document.getElementById("in-pr-frt-cny")?.value || 20);
          const pOut = await EcomAPI.post("/api/research/profit", {
            selling_price: sp,
            cost_amount: cny,
            cost_currency: "CNY",
            freight_amount: frtCny,
            freight_currency: "CNY",
            marketplace: res.marketplace || "US",
          });
          const ps = pOut.currency_symbol || sym;
          const pc = pOut.currency || curCode;
          const badgeEl = document.getElementById("inline-profit-badges");
          if (badgeEl) {
            const basisTag = pOut.cost_basis_badge
              ? EcomAPI.badge(pOut.cost_basis_badge, pOut.cost_basis_badge === "全项手工精算" ? "success" : "info")
              : "";
            badgeEl.innerHTML =
              basisTag +
              EcomAPI.badge("上架毛利率 " + pOut.profit_margin + "%", pOut.profit_margin >= 25 ? "success" : "danger");
          }
          const kpiEl = document.getElementById("inline-profit-kpis");
          if (kpiEl) {
            kpiEl.innerHTML = `
              <div class="grid-2" style="margin-bottom:8px;">
                <div class="kpi-tile">
                  <div class="kpi-label">售价 / 采购成本 (${EcomAPI.esc(pc)})</div>
                  <div class="kpi-value" style="font-size:16px;">${EcomAPI.esc(ps)}${pOut.selling_price} / ${EcomAPI.esc(ps)}${pOut.cost_price}</div>
                  <div class="kpi-meta">采购 CNY ¥${pOut.cost_price_cny} · 手工重算</div>
                </div>
                <div class="kpi-tile">
                  <div class="kpi-label">单件上架毛利（不含广告与退货）</div>
                  <div class="kpi-value" style="font-size:16px;color:var(--success);">${EcomAPI.esc(ps)}${pOut.net_profit}</div>
                  <div class="kpi-meta">约 CNY ¥${pOut.net_profit_cny} · 毛利率 ${pOut.profit_margin}% · 费用合计 ${EcomAPI.esc(ps)}${pOut.total_fees}</div>
                </div>
              </div>
              <div style="font-size:11.5px;color:var(--ink-muted);margin-bottom:10px;">
                上架费用拆解（1 ${EcomAPI.esc(pc)}≈${pOut.fx_to_cny} CNY）：佣金 ${EcomAPI.esc(ps)}${pOut.referral_fee} · FBA配送 ${EcomAPI.esc(ps)}${pOut.fba_fulfillment}（默认标准件 ${pOut.weight_lb} lb） · 仓储 ${EcomAPI.esc(ps)}${pOut.storage_fee} · 头程 ${EcomAPI.esc(ps)}${pOut.shipping_freight}（¥${pOut.shipping_freight_cny}） · 关税 ${EcomAPI.esc(ps)}${pOut.import_duty}（${pOut.duty_rate_pct}%）。<strong style="color:var(--ink-secondary);">注：此处仅为上架毛利，不含广告费与退货损耗。</strong>
              </div>`;
          }
          EcomAPI.toast("上架毛利已按新参数重算", "success");
        });

        document.getElementById("btn-download-md")?.addEventListener("click", () => {
          const blob = new Blob([res.report_markdown], { type: "text/markdown;charset=utf-8" });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = `选品调研报告_${res.keyword}_${res.marketplace}.md`;
          a.click();
        });
      } else {
        container.innerHTML = `
          <div class="card">
            <div class="card-header"><h3 class="card-title">分析结果</h3></div>
            <div class="insight-block" style="background:#ffffff;">${EcomAPI.renderMarkdown(res.answer_markdown || "")}</div>
          </div>
        `;
      }
    }

    // Never auto-run analysis on page open; show last in-memory result if already run in this session, else wait for click.
    if (lastReportData) {
      renderResearchResult(document.getElementById("res-output"), lastReportData);
    } else {
      renderEmptyReadyState(document.getElementById("res-output"));
    }
  };
})();
