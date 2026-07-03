document.addEventListener("DOMContentLoaded", () => {
  let donutChart, trendChart;

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  async function loadDonut() {
    const month = Budgetly.getMonth();
    const data = await Budgetly.api(`/api/analytics/by-category?month=${month}`);
    const withSpend = data.filter((c) => c.spent > 0);

    const ctx = document.getElementById("chart-donut");
    if (donutChart) donutChart.destroy();

    if (!withSpend.length) {
      ctx.getContext("2d").clearRect(0, 0, ctx.width, ctx.height);
      renderLeaderboard(data);
      return;
    }

    donutChart = new Chart(ctx, {
      type: "doughnut",
      data: {
        labels: withSpend.map((c) => `${c.icon} ${c.name}`),
        datasets: [
          {
            data: withSpend.map((c) => c.spent),
            backgroundColor: withSpend.map((c) => c.color),
            borderColor: cssVar("--surface"),
            borderWidth: 3,
            hoverOffset: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "68%",
        plugins: {
          legend: {
            position: "bottom",
            labels: { color: cssVar("--text-muted"), boxWidth: 10, padding: 14, font: { size: 11.5 } },
          },
          tooltip: {
            callbacks: { label: (ctx) => ` ${ctx.label}: ${Budgetly.fmt(ctx.parsed)}` },
          },
        },
      },
    });

    renderLeaderboard(data);
  }

  function renderLeaderboard(data) {
    const sorted = [...data].sort((a, b) => b.spent - a.spent);
    const el = document.getElementById("leaderboard-card");
    if (!sorted.some((c) => c.spent > 0)) {
      el.innerHTML = `<p class="empty-state">No spending recorded this month yet.</p>`;
      return;
    }
    el.innerHTML = sorted
      .map(
        (c, i) => `
      <div class="lb-row">
        <span class="lb-rank">#${i + 1}</span>
        <span class="lb-icon">${c.icon}</span>
        <span class="lb-name">${c.name}</span>
        <span class="lb-amt">${Budgetly.fmt(c.spent)}</span>
      </div>`
      )
      .join("");
  }

  async function loadTrend() {
    const data = await Budgetly.api("/api/analytics/trend?months=6");
    const ctx = document.getElementById("chart-trend");
    if (trendChart) trendChart.destroy();

    trendChart = new Chart(ctx, {
      type: "bar",
      data: {
        labels: data.map((d) => Budgetly.monthLabel(d.month).split(" ")[0]),
        datasets: [
          {
            label: "Spent",
            data: data.map((d) => d.spent),
            backgroundColor: cssVar("--coral"),
            borderRadius: 6,
            maxBarThickness: 28,
          },
          {
            label: "Income",
            data: data.map((d) => d.income),
            backgroundColor: cssVar("--teal"),
            borderRadius: 6,
            maxBarThickness: 28,
          },
          {
            label: "Budget",
            data: data.map((d) => d.budget),
            type: "line",
            borderColor: cssVar("--primary"),
            backgroundColor: cssVar("--primary"),
            borderDash: [6, 4],
            tension: 0.35,
            pointRadius: 3,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { color: cssVar("--text-muted"), boxWidth: 10 } },
          tooltip: { callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${Budgetly.fmt(ctx.parsed.y)}` } },
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: cssVar("--text-muted") } },
          y: {
            grid: { color: cssVar("--border") },
            ticks: { color: cssVar("--text-muted"), callback: (v) => Budgetly.fmt(v) },
          },
        },
      },
    });
  }

  async function loadHeatmap() {
    const month = Budgetly.getMonth();
    const data = await Budgetly.api(`/api/analytics/heatmap?month=${month}`);
    const values = Object.values(data);
    const max = values.length ? Math.max(...values) : 0;

    const [y, m] = month.split("-").map(Number);
    const daysInMonth = new Date(y, m, 0).getDate();
    const firstWeekday = new Date(y, m - 1, 1).getDay(); // 0=Sun

    const grid = document.getElementById("heatmap-grid");
    let html = "";
    for (let i = 0; i < firstWeekday; i++) html += `<div class="heat-cell pad"></div>`;

    for (let d = 1; d <= daysInMonth; d++) {
      const dateStr = `${month}-${String(d).padStart(2, "0")}`;
      const val = data[dateStr] || 0;
      let level = 0;
      if (max > 0) {
        const ratio = val / max;
        if (ratio > 0.75) level = 4;
        else if (ratio > 0.5) level = 3;
        else if (ratio > 0.2) level = 2;
        else if (ratio > 0) level = 1;
      }
      html += `<div class="heat-cell heat-${level}" title="${dateStr}: ${Budgetly.fmt(val)}">
        <span style="position:absolute;bottom:2px;right:4px;font-size:9px;opacity:.5">${d}</span>
      </div>`;
    }
    grid.innerHTML = html;
    grid.querySelectorAll(".heat-cell").forEach((c) => (c.style.position = "relative"));
  }

  function refreshAll() {
    loadDonut();
    loadTrend();
    loadHeatmap();
  }

  document.addEventListener("budgetly:monthchange", refreshAll);
  refreshAll();
});
