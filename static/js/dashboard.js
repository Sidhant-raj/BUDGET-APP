document.addEventListener("DOMContentLoaded", () => {
  const RING_CIRC = 2 * Math.PI * 94; // matches r=94 in svg

  let categories = [];
  let grid = null;
  let qaType = "expense";

  async function createCategory({ name, icon, color, kind }) {
    return Budgetly.api("/api/categories", {
      method: "POST",
      body: JSON.stringify({ name, icon, color, kind }),
    });
  }

  function setQaType(type) {
    qaType = type;
    document.querySelectorAll("#qa-type-toggle .type-btn").forEach((b) =>
      b.classList.toggle("active", b.dataset.type === type)
    );
    if (grid) grid.setKind(type);
  }

  document.querySelectorAll("#qa-type-toggle .type-btn").forEach((btn) =>
    btn.addEventListener("click", () => setQaType(btn.dataset.type))
  );

  async function loadCategories() {
    categories = await Budgetly.api(`/api/categories?month=${Budgetly.getMonth()}`);
    const wrapper = document.getElementById("qa-cat-grid");
    if (!grid) {
      grid = Budgetly.initCategoryGrid({
        wrapperEl: wrapper,
        categories,
        kind: qaType,
        allowCreate: false,
      });
    } else {
      grid.setCategories(categories);
    }
  }

  function healthColor(health) {
    return { good: "var(--good)", warning: "var(--warning)", over: "var(--danger)", none: "var(--surface-2)" }[health];
  }

  async function loadSummary() {
    const month = Budgetly.getMonth();
    const s = await Budgetly.api(`/api/summary?month=${month}`);

    document.getElementById("stat-budget").textContent = Budgetly.fmt(s.budget);
    document.getElementById("stat-spent").textContent = Budgetly.fmt(s.spent);
    document.getElementById("stat-remaining").textContent = Budgetly.fmt(s.remaining);
    document.getElementById("stat-percent").textContent = `${s.percent_used}% of budget used`;
    document.getElementById("safe-per-day").textContent = Budgetly.fmt(s.safe_per_day);
    document.getElementById("days-left-label").textContent = `${s.days_left} day${s.days_left === 1 ? "" : "s"} left`;
    document.getElementById("streak-pill").textContent = `🔥 ${s.streak} day streak`;

    const pill = document.getElementById("health-pill");
    pill.className = `health-pill ${s.health}`;
    pill.textContent = { good: "On track", warning: "Getting close", over: "Over budget", none: "No budget set" }[s.health];

    const ring = document.getElementById("ring-fill");
    const pct = Math.min(s.percent_used, 100) / 100;
    ring.style.stroke = healthColor(s.health);
    requestAnimationFrame(() => {
      ring.style.strokeDashoffset = RING_CIRC * (1 - pct);
    });

    renderRecent(s.recent);
  }

  function renderRecent(items) {
    const el = document.getElementById("recent-list");
    if (!items.length) {
      el.innerHTML = `<p class="empty-state">No transactions this month yet. Add one with Quick add 🌱</p>`;
      return;
    }
    el.innerHTML = items
      .map(
        (t) => `
      <div class="recent-row">
        <div class="recent-left">
          <div class="recent-icon" style="background:${t.cat_color}22;color:${t.cat_color}">${t.cat_icon}</div>
          <div>
            <div class="recent-name">${t.description || t.cat_name}</div>
            <div class="recent-meta">${t.cat_name} · ${t.date}</div>
          </div>
        </div>
        <div class="recent-amt ${t.type}">${t.type === "expense" ? "-" : "+"}${Budgetly.fmt(t.amount)}</div>
      </div>`
      )
      .join("");
  }

  async function loadCategoryProgress() {
    const month = Budgetly.getMonth();
    const data = await Budgetly.api(`/api/analytics/by-category?month=${month}`);
    const grid = document.getElementById("category-progress-grid");
    const withActivity = data.filter((c) => c.spent > 0 || c.monthly_limit);
    const list = withActivity.length ? withActivity : data;

    grid.innerHTML = list
      .slice(0, 8)
      .map((c) => {
        const limit = c.monthly_limit;
        const pct = limit ? Math.min((c.spent / limit) * 100, 100) : Math.min((c.spent / Math.max(c.spent, 1)) * 40, 100);
        const over = limit && c.spent > limit;
        return `
        <div class="cat-progress-item">
          <div class="cat-progress-top">
            <span class="cat-progress-name">${c.icon} ${c.name}</span>
            <span class="cat-progress-amt">${Budgetly.fmt(c.spent)}${limit ? " / " + Budgetly.fmt(limit) : ""}</span>
          </div>
          <div class="cat-bar-track">
            <div class="cat-bar-fill" style="width:${pct}%;background:${over ? "var(--danger)" : c.color}"></div>
          </div>
        </div>`;
      })
      .join("");
  }

  // ---- Quick add form ----
  const qaForm = document.getElementById("quickadd-form");
  document.getElementById("qa-date").value = Budgetly.todayStr();
  flatpickr("#qa-date", {
    dateFormat: "Y-m-d",
    allowInput: true,
    monthSelectorType: "static",
    disableMobile: true,
  });

  qaForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const catId = grid ? grid.getValue() : null;
    if (!catId) {
      Budgetly.toast("Pick or create a category first", true);
      return;
    }
    const payload = {
      category_id: catId,
      amount: Number(document.getElementById("qa-amount").value),
      description: document.getElementById("qa-desc").value,
      date: document.getElementById("qa-date").value,
      type: qaType,
      is_recurring: document.getElementById("qa-recurring").checked,
    };
    try {
      await Budgetly.api("/api/transactions", { method: "POST", body: JSON.stringify(payload) });
      Budgetly.toast("Transaction added ✨");
      qaForm.reset();
      document.getElementById("qa-date").value = Budgetly.todayStr();
      setQaType("expense");
      refreshAll();
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  });

  // ---- Budget modal ----
  const modal = document.getElementById("budget-modal");
  document.getElementById("edit-budget-btn").addEventListener("click", async () => {
    const b = await Budgetly.api(`/api/budget?month=${Budgetly.getMonth()}`);
    document.getElementById("budget-input").value = b.amount || "";
    modal.classList.remove("hidden");
  });
  document.getElementById("budget-cancel").addEventListener("click", () => modal.classList.add("hidden"));
  document.getElementById("budget-save").addEventListener("click", async () => {
    const amount = Number(document.getElementById("budget-input").value || 0);
    await Budgetly.api("/api/budget", {
      method: "POST",
      body: JSON.stringify({ month: Budgetly.getMonth(), amount }),
    });
    modal.classList.add("hidden");
    Budgetly.toast("Budget updated 💰");
    refreshAll();
  });

  function refreshAll() {
    loadSummary();
    loadCategoryProgress();
  }

  document.addEventListener("budgetly:monthchange", () => {
    loadCategories();
    refreshAll();
  });

  loadCategories();
  refreshAll();
});