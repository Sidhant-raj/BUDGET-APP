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

  async function loadSummary() {
    const month = Budgetly.getMonth();
    const s = await Budgetly.api(`/api/summary?month=${month}`);

    document.getElementById("stat-budget").textContent = Budgetly.fmt(s.budget);
    document.getElementById("stat-spent").textContent = Budgetly.fmt(s.spent);
    document.getElementById("stat-recurring").textContent = Budgetly.fmt(s.recurring_remaining);
    document.getElementById("stat-recurring-hint").textContent =
      `of ${Budgetly.fmt(s.recurring_committed)} committed`;
    const recTotal = Number(s.recurring_committed) || 0;
    const recPaid = Number(s.recurring_applied) || 0;
    const recPaidPct = recTotal > 0 ? Math.min((recPaid / recTotal) * 100, 100) : 0;
    document.getElementById("rec-paid-bar").style.width = `${recPaidPct}%`;
    // Remaining = budget − recurring − savings − discretionary spent (the free pool left to spend).
    // Goes negative (and red) when the user overspends past their budget.
    const remEl = document.getElementById("stat-remaining");
    remEl.textContent = Budgetly.fmt(s.remaining_free);
    remEl.classList.toggle("stat-danger", s.remaining_free < 0);
    remEl.classList.toggle("stat-good", s.remaining_free >= 0);
    document.getElementById("stat-percent").textContent = `${s.percent_used}% of budget used`;
    const ringVal = document.getElementById("safe-per-day");
    ringVal.textContent = Budgetly.fmt(s.safe_per_day);
    document.getElementById("days-left-label").textContent = `${s.days_left} day${s.days_left === 1 ? "" : "s"} left`;
    document.getElementById("streak-pill").textContent = `🔥 ${s.streak} day streak`;

    // Daily color-coding: ring colour keys off fixed_daily vs today's spend.
    const statusEl = document.getElementById("day-status-pill");
    const ring = document.getElementById("ring-fill");
    const status = s.day_status || "none";
    statusEl.className = `day-status-pill ${status}`;
    statusEl.textContent = {
      over: `Over today's ₹${Number(s.fixed_daily || 0).toLocaleString()} allowance`,
      same: "On pace today",
      under: "Under today — nice",
      none: "Set a budget to begin",
    }[status];
    ring.className = `ring-fill is-${status}`;
    ringVal.className = `ring-value is-${status}`;

    // Ring fill = how much of today's fixed allowance has been used.
    let frac = 0;
    if (s.fixed_daily > 0) frac = Math.min(s.today_discretionary / s.fixed_daily, 1);
    requestAnimationFrame(() => {
      ring.style.strokeDashoffset = RING_CIRC * (1 - frac);
    });

    renderSavings(s);
    renderRecent(s.recent);
  }

  function renderSavings(s) {
    const stat = document.getElementById("savings-stat");
    // For a finished month the backend rolls leftover budget into savings
    // (saved_this_month = goal + leftover); the current month shows the goal.
    const saved = s.is_past ? s.saved_this_month : s.savings_goal;
    // Hide the savings card entirely if there's nothing to show (optional feature).
    if ((!s.savings_goal || s.savings_goal <= 0) && (!saved || saved <= 0)) {
      stat.style.display = "none";
      return;
    }
    stat.style.display = "";
    document.getElementById("savings-label").textContent =
      s.is_past ? "🎯 Saved this month" : "🎯 Saving this month";
    document.getElementById("stat-savings").textContent = Budgetly.fmt(saved);

    const hint = document.getElementById("savings-hint");
    if (s.is_past && s.leftover_saved > 0) {
      hint.textContent = `${Budgetly.fmt(s.savings_goal)} goal + ${Budgetly.fmt(s.leftover_saved)} leftover added`;
    } else if (s.is_past && saved < s.savings_goal) {
      hint.textContent = "Overspending cut into this month's savings";
    } else {
      hint.textContent = "Set aside from this month's budget";
    }
    // Editing the goal only makes sense for the current month.
    document.getElementById("edit-savings-btn").style.display = s.is_past ? "none" : "";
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

  // ---- Savings modal ----
  const savingsModal = document.getElementById("savings-modal");
  document.getElementById("edit-savings-btn").addEventListener("click", async () => {
    const s = await Budgetly.api("/api/savings");
    document.getElementById("savings-input").value = s.savings_goal || "";
    savingsModal.classList.remove("hidden");
  });
  document.getElementById("savings-cancel").addEventListener("click", () => savingsModal.classList.add("hidden"));
  document.getElementById("savings-save").addEventListener("click", async () => {
    const savings_goal = Number(document.getElementById("savings-input").value || 0);
    await Budgetly.api("/api/savings", {
      method: "POST",
      body: JSON.stringify({ savings_goal }),
    });
    savingsModal.classList.add("hidden");
    Budgetly.toast("Savings goal updated 🎯");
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