// Crisp Zero-Dependency Light-Theme SVG Charts
window.EcomCharts = {
  renderTrendLine(points, title = "月度热度趋势") {
    if (!points || points.length === 0) {
      return `<div class="callout callout-warning">暂无趋势序列数据（Low 置信度）。</div>`;
    }
    const W = 560, H = 210, padL = 40, padR = 18, padT = 24, padB = 34;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const maxV = Math.max(100, ...points.map(p => Number(p.value) || 0));
    const stepX = points.length > 1 ? plotW / (points.length - 1) : plotW;

    const coords = points.map((p, i) => {
      const x = padL + i * stepX;
      const y = padT + plotH - ((Number(p.value) || 0) / maxV) * plotH;
      return { x, y, label: String(p.date).slice(5), val: Number(p.value) || 0 };
    });

    const lineD = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
    const areaD = `${lineD} L${coords[coords.length - 1].x.toFixed(1)},${(padT + plotH).toFixed(1)} L${coords[0].x.toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

    const gridLines = [0, 25, 50, 75, 100].map(v => {
      const y = padT + plotH - (v / maxV) * plotH;
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#e6ebf4" stroke-dasharray="3,3" />
              <text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10" fill="#64748b">${v}</text>`;
    }).join("");

    const dots = coords.map(c =>
      `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3.5" fill="#ffffff" stroke="#2563eb" stroke-width="2" />
       <text x="${c.x.toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="10" fill="#64748b">${c.label}</text>`
    ).join("");

    return `
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;max-height:230px;">
        <defs>
          <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#2563eb" stop-opacity="0.18"/>
            <stop offset="100%" stop-color="#2563eb" stop-opacity="0.01"/>
          </linearGradient>
        </defs>
        <text x="${padL}" y="14" font-size="11.5" font-weight="600" fill="#334155">${window.EcomAPI.esc(title)}</text>
        ${gridLines}
        <path d="${areaD}" fill="url(#trendGrad)" />
        <path d="${lineD}" fill="none" stroke="#2563eb" stroke-width="2.4" stroke-linejoin="round" />
        ${dots}
      </svg>`;
  },

  renderWaterfall(steps) {
    if (!steps || !steps.length) return "";
    const W = 680, H = 250, padL = 44, padR = 16, padT = 26, padB = 56;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    let running = 0;
    const bars = steps.map(s => {
      const val = Number(s.amount) || 0;
      let start = 0, end = val;
      if (s.type === "start") { running = val; start = 0; end = val; }
      else if (s.type === "subtotal" || s.type === "total") { start = 0; end = val; running = val; }
      else { start = running; end = running + val; running = end; }
      return { label: s.label, val, start, end, type: s.type };
    });

    const allVals = bars.flatMap(b => [b.start, b.end, 0]);
    const minV = Math.min(0, ...allVals);
    const maxV = Math.max(100, ...allVals) * 1.1;
    const range = maxV - minV || 1;
    const toY = v => padT + plotH - ((v - minV) / range) * plotH;
    const zeroY = toY(0);
    const colW = plotW / bars.length;
    const barW = Math.min(44, colW * 0.58);

    const colorOf = t => ({ start: "#2563eb", subtotal: "#0ea5e9", deduct: "#f43f5e", total: "#059669" }[t] || "#64748b");

    const rects = bars.map((b, idx) => {
      const cx = padL + idx * colW + colW / 2;
      const x = cx - barW / 2;
      const yTop = Math.min(toY(b.start), toY(b.end));
      const h = Math.max(3, Math.abs(toY(b.start) - toY(b.end)));
      const shortLabel = b.label.split(" ")[0];
      const valText = (b.val >= 0 && b.type === "deduct" ? "+" : "") + b.val.toFixed(0);
      return `
        <rect x="${x.toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="5" fill="${colorOf(b.type)}" opacity="0.88" />
        <text x="${cx.toFixed(1)}" y="${(yTop - 6).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="600" fill="#0f172a">${valText}</text>
        <text x="${cx.toFixed(1)}" y="${H - 28}" text-anchor="middle" font-size="10.5" fill="#475569">${window.EcomAPI.esc(shortLabel)}</text>
      `;
    }).join("");

    return `
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;max-height:260px;">
        <line x1="${padL}" y1="${zeroY.toFixed(1)}" x2="${W - padR}" y2="${zeroY.toFixed(1)}" stroke="#cbd5e1" stroke-width="1.2" />
        ${rects}
      </svg>`;
  },

  renderHorizontalBars(items, maxVal = 100, suffix = "") {
    if (!items || !items.length) return `<div class="callout">暂无数据</div>`;
    return `<div style="display:flex;flex-direction:column;gap:10px;width:100%;">` + items.map(it => {
      const v = Number(it.value) || 0;
      const pct = Math.max(2, Math.min(100, (v / (maxVal || 1)) * 100));
      const color = it.color || "#2563eb";
      return `
        <div>
          <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;">
            <span style="font-weight:600;color:#334155;">${window.EcomAPI.esc(it.label)}</span>
            <span class="num" style="font-weight:700;color:${color};">${v}${suffix}</span>
          </div>
          <div style="height:9px;background:#eef2f8;border-radius:999px;overflow:hidden;">
            <div style="height:100%;width:${pct.toFixed(1)}%;background:${color};border-radius:999px;transition:width 0.3s ease;"></div>
          </div>
        </div>`;
    }).join("") + `</div>`;
  },
};
