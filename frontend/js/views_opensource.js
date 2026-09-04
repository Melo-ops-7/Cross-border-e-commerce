// View 6: ERP Integration & Endpoint Management (Clean Business UI)
window.Views = window.Views || {};

window.Views.opensource = async function renderOpenSource(root) {
  const erp = await EcomAPI.get("/api/erp/endpoints");

  root.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <h2 class="card-title">领星 ERP 接口联调（${erp.endpoints.length} 个接口）</h2>
          <p class="card-desc">服务地址：${EcomAPI.esc(erp.base_url)}</p>
        </div>
        <label style="font-size:13px;display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
          <input type="checkbox" id="erp-live-toggle" checked /> 直连远端 ERP（只读查询）
        </label>
      </div>

      <div id="erp-probe-out"></div>

      <div class="table-wrap" style="margin-top:12px;">
        <table>
          <thead><tr><th>#</th><th>业务分类</th><th>接口路径</th><th>功能说明</th><th>关联模块</th><th>操作</th></tr></thead>
          <tbody>
            ${erp.endpoints.map(ep => `
              <tr>
                <td class="num">${ep.index}</td>
                <td>${EcomAPI.badge(ep.category, "neutral")}</td>
                <td class="num"><strong>${EcomAPI.esc(ep.method)}</strong> ${EcomAPI.esc(ep.path)}</td>
                <td>${EcomAPI.esc(ep.description)}</td>
                <td style="font-size:12px;color:var(--ink-muted);">${EcomAPI.esc(ep.module_mapping)}</td>
                <td><button class="btn btn-secondary btn-sm erp-test-btn" data-path="${EcomAPI.esc(ep.path)}">测试</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;

  root.querySelectorAll(".erp-test-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const live = document.getElementById("erp-live-toggle").checked;
      const outBox = document.getElementById("erp-probe-out");
      outBox.innerHTML = `<div class="callout callout-info">正在请求 ${EcomAPI.esc(btn.dataset.path)}……</div>`;
      try {
        const res = await EcomAPI.post("/api/erp/probe", { path: btn.dataset.path, live });
        outBox.innerHTML = `
          <div class="callout ${res.status_code === 200 ? "callout-success" : "callout-warning"}">
            <strong>${EcomAPI.esc(res.endpoint)}</strong> · ${EcomAPI.badge(res.mode === "live" ? "远端实连" : "本地数据", "info")} · HTTP ${res.status_code}
            <pre class="code-block" style="margin-top:8px;">${EcomAPI.esc(JSON.stringify(res.data || res.fallback_data || res, null, 2))}</pre>
          </div>`;
      } catch (err) {
        outBox.innerHTML = `<div class="callout callout-danger">${EcomAPI.esc(err.message)}</div>`;
      }
    });
  });
};
