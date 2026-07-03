// ---------------------------------------------------------------------------
// Budgetly shared utilities
// ---------------------------------------------------------------------------
const Budgetly = (() => {
  let currency = localStorage.getItem("budgetly_currency") || "₹";
  let currentMonth = null; // resolved once from backend

  function fmt(amount) {
    const n = Number(amount || 0);
    const sign = n < 0 ? "-" : "";
    return `${sign}${currency}${Math.abs(n).toLocaleString(undefined, {
      minimumFractionDigits: 0,
      maximumFractionDigits: 2,
    })}`;
  }

  function setCurrency(c) {
    currency = c || "₹";
    localStorage.setItem("budgetly_currency", currency);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    if (res.status === 401) {
      window.location.href = "/login";
      throw new Error("Not signed in");
    }
    if (!res.ok) {
      let msg = "Something went wrong";
      try {
        const body = await res.json();
        msg = body.detail || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    if (res.status === 204) return null;
    return res.json();
  }

  function toast(msg, isError = false) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.style.background = isError ? "var(--danger)" : "var(--text)";
    el.style.color = isError ? "white" : "var(--bg)";
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function todayStr() {
    return new Date().toISOString().slice(0, 10);
  }

  function monthLabel(monthStr) {
    const [y, m] = monthStr.split("-").map(Number);
    return new Date(y, m - 1, 1).toLocaleString(undefined, { month: "long", year: "numeric" });
  }

  function getMonth() {
    return localStorage.getItem("budgetly_month") || currentMonth || new Date().toISOString().slice(0, 7);
  }

  function setMonth(m) {
    localStorage.setItem("budgetly_month", m);
  }

  // Fetches the list of months that actually have data (transactions or a
  // budget) from the backend. Falls back to just the current month when the
  // user has no data yet, per product requirement.
  async function initMonthSelect() {
    const btn = document.getElementById("month-dropdown-btn");
    const menu = document.getElementById("month-dropdown-menu");
    if (!btn) return;

    let months = [];
    try {
      const res = await api("/api/months");
      months = res.months;
      currentMonth = res.current;
    } catch (_) {
      currentMonth = new Date().toISOString().slice(0, 7);
      months = [currentMonth];
    }
    if (!months.length) months = [currentMonth];

    const saved = localStorage.getItem("budgetly_month");
    let chosen = saved && months.includes(saved) ? saved : (months.includes(currentMonth) ? currentMonth : months[0]);

    function render() {
      btn.textContent = monthLabel(chosen) + " ▾";
      menu.innerHTML = months
        .map((m) => `<button type="button" class="month-option ${m === chosen ? "active" : ""}" data-month="${m}">${monthLabel(m)}</button>`)
        .join("");
      menu.querySelectorAll(".month-option").forEach((opt) =>
        opt.addEventListener("click", () => {
          chosen = opt.dataset.month;
          setMonth(chosen);
          render();
          menu.classList.add("hidden");
          document.dispatchEvent(new CustomEvent("budgetly:monthchange", { detail: chosen }));
        })
      );
    }

    render();
    setMonth(chosen);

    btn.addEventListener("click", () => menu.classList.toggle("hidden"));
    document.addEventListener("click", (e) => {
      if (!document.getElementById("month-dropdown").contains(e.target)) {
        menu.classList.add("hidden");
      }
    });
  }

  function initTheme() {
    const saved = localStorage.getItem("budgetly_theme") || "light";
    document.documentElement.setAttribute("data-theme", saved);
    updateThemeLabel(saved);

    const btn = document.getElementById("theme-toggle");
    if (btn) btn.addEventListener("click", toggleTheme);
  }

  function updateThemeLabel(theme) {
    const icon = document.getElementById("theme-icon");
    const label = document.getElementById("theme-label");
    if (icon) icon.textContent = theme === "dark" ? "☀️" : "🌙";
    if (label) label.textContent = theme === "dark" ? "Light mode" : "Dark mode";
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("budgetly_theme", next);
    updateThemeLabel(next);
    api("/api/settings", { method: "POST", body: JSON.stringify({ theme: next }) }).catch(() => {});
  }

  function confirmDialog(message, { okText = "Delete", title = "Are you sure?" } = {}) {
  return new Promise((resolve) => {
    const modal = document.getElementById("confirm-modal");
    if (!modal) { resolve(window.confirm(message)); return; }

    document.getElementById("confirm-title").textContent = title;
    document.getElementById("confirm-message").textContent = message;
    const okBtn = document.getElementById("confirm-ok");
    const cancelBtn = document.getElementById("confirm-cancel");
    okBtn.textContent = okText;
    modal.classList.remove("hidden");

    function cleanup(result) {
      modal.classList.add("hidden");
      okBtn.removeEventListener("click", onOk);
      cancelBtn.removeEventListener("click", onCancel);
      resolve(result);
    }
    const onOk = () => cleanup(true);
    const onCancel = () => cleanup(false);
    okBtn.addEventListener("click", onOk);
    cancelBtn.addEventListener("click", onCancel);
  });
}

  async function loadCurrency() {
    try {
      const s = await api("/api/settings");
      if (s.currency) setCurrency(s.currency);
    } catch (_) {}
  }

  async function loadUser() {
    try {
      const me = await api("/api/me");
      const nameEl = document.getElementById("user-name");
      const avatarEl = document.getElementById("user-avatar");
      if (nameEl) nameEl.textContent = me.username;
      if (avatarEl) avatarEl.textContent = me.username.slice(0, 1).toUpperCase();
    } catch (_) {}
  }

  function initLogout() {
    const btn = document.getElementById("logout-btn");
    if (!btn) return;
    btn.addEventListener("click", async () => {
      await api("/api/logout", { method: "POST" }).catch(() => {});
      window.location.href = "/login";
    });
  }

  // -------------------------------------------------------------------------
  // Category grid: chips shown directly on screen (no dropdown to open),
  // filtered by expense/income, with inline "+ New category" creation.
  // -------------------------------------------------------------------------
  const CREATE_COLORS = ["#6C5CE7", "#00C896", "#FF6B6B", "#FFB020", "#3AB0FF", "#FF6FA5", "#8FCB4E", "#5C6AC4"];

  function initCustomSelect({ wrapperEl, options, value, onChange, placeholder = "Select" }) {
  let current = value;

  function labelFor(v) {
    const opt = options.find((o) => o.value === v);
    return opt ? opt.label : placeholder;
  }

  wrapperEl.innerHTML = `
    <button type="button" class="custom-select-btn">${labelFor(current)} <span class="custom-select-arrow">▾</span></button>
    <div class="custom-select-menu hidden"></div>`;

  const btn = wrapperEl.querySelector(".custom-select-btn");
  const menu = wrapperEl.querySelector(".custom-select-menu");

  function render() {
    menu.innerHTML = options
      .map((o) => `<button type="button" class="custom-select-opt ${o.value === current ? "active" : ""}" data-value="${o.value}">${o.label}</button>`)
      .join("");
    menu.querySelectorAll(".custom-select-opt").forEach((el) =>
      el.addEventListener("click", () => {
        current = el.dataset.value;
        btn.innerHTML = `${labelFor(current)} <span class="custom-select-arrow">▾</span>`;
        render();
        menu.classList.add("hidden");
        if (onChange) onChange(current);
      })
    );
  }
  render();

  btn.addEventListener("click", () => menu.classList.toggle("hidden"));
  document.addEventListener("click", (e) => {
    if (!wrapperEl.contains(e.target)) menu.classList.add("hidden");
  });

  return {
    getValue: () => current,
    setValue: (v) => { current = v; btn.innerHTML = `${labelFor(current)} <span class="custom-select-arrow">▾</span>`; render(); },
  };
}

  function initCategoryGrid({ wrapperEl, categories, kind, selectedId, onChange, onCreate, allowCreate = true }) {
    let allCats = categories;
    let activeKind = kind;
    let value = selectedId || null;
    let colorPick = CREATE_COLORS[0];

    wrapperEl.innerHTML = `
      <div class="cat-grid"></div>
      ${allowCreate ? `
      <button type="button" class="cat-grid-newbtn">+ New category</button>
      <div class="cat-grid-create hidden">
        <input type="text" class="cgc-name" placeholder="Category name">
        <div class="cgc-row">
          <input type="text" class="cgc-icon" maxlength="4" value="🏷️" title="Emoji">
          <div class="cgc-colors">
            ${CREATE_COLORS.map(
              (c, i) => `<button type="button" class="cat-color-dot ${i === 0 ? "selected" : ""}" data-color="${c}" style="background:${c}"></button>`
            ).join("")}
          </div>
        </div>
        <div class="cgc-actions">
          <button type="button" class="btn-ghost cgc-cancel">Cancel</button>
          <button type="button" class="btn-primary cgc-confirm">Add category</button>
        </div>
      </div>` : ""}`;

    const grid = wrapperEl.querySelector(".cat-grid");
    const newBtn = wrapperEl.querySelector(".cat-grid-newbtn");
    const createBox = wrapperEl.querySelector(".cat-grid-create");
    const nameInput = wrapperEl.querySelector(".cgc-name");
    const iconInput = wrapperEl.querySelector(".cgc-icon");

    function render() {
      const filtered = allCats.filter((c) => c.kind === activeKind);
      grid.innerHTML =
        filtered
          .map(
            (c) => `
        <button type="button" class="cat-grid-chip ${c.id === value ? "selected" : ""}" data-id="${c.id}" style="--chip-color:${c.color}">
          <span class="cat-grid-chip-icon">${c.icon}</span>
          <span class="cat-grid-chip-name">${c.name}</span>
        </button>`
          )
          .join("") || `<p class="cat-picker-empty">No ${activeKind} categories yet — add one below.</p>`;

      grid.querySelectorAll(".cat-grid-chip").forEach((btn) =>
        btn.addEventListener("click", () => {
          const cat = allCats.find((c) => c.id === Number(btn.dataset.id));
          selectCategory(cat);
        })
      );
    }

    function selectCategory(cat, notify = true) {
      value = cat.id;
      render();
      if (notify && onChange) onChange(cat.id);
    }

    function setKind(k) {
      activeKind = k;
      const filtered = allCats.filter((c) => c.kind === activeKind);
      if (filtered.length && !filtered.some((c) => c.id === value)) {
        selectCategory(filtered[0]);
      } else {
        render();
      }
    }

    function setCategories(cats) {
      allCats = cats;
      render();
    }

    function getValue() {
      return value;
    }

    if (allowCreate) {
      newBtn.addEventListener("click", () => {
        createBox.classList.toggle("hidden");
        if (!createBox.classList.contains("hidden")) nameInput.focus();
      });

      wrapperEl.querySelector(".cgc-cancel").addEventListener("click", () => {
        createBox.classList.add("hidden");
        nameInput.value = "";
      });

      wrapperEl.querySelectorAll(".cgc-colors .cat-color-dot").forEach((dot) =>
        dot.addEventListener("click", () => {
          wrapperEl.querySelectorAll(".cgc-colors .cat-color-dot").forEach((d) => d.classList.remove("selected"));
          dot.classList.add("selected");
          colorPick = dot.dataset.color;
        })
      );

      wrapperEl.querySelector(".cgc-confirm").addEventListener("click", async () => {
      const name = nameInput.value.trim();
      if (!name) {
        toast("Give the category a name", true);
        return;
      }
      if (!onCreate) return;
      try {
        const newCat = await onCreate({ name, icon: iconInput.value || "🏷️", color: colorPick, kind: activeKind });
        allCats.push(newCat);
        selectCategory(newCat);
        createBox.classList.add("hidden");
        nameInput.value = "";
      } catch (err) {
        toast(err.message, true);
      }
    });
    }

    const initial = allCats.find((c) => c.id === selectedId && c.kind === activeKind) || allCats.find((c) => c.kind === activeKind);
    if (initial) value = initial.id;
    render();

    return {
      getValue,
      setCategories,
      setKind,
      selectCategory: (id) => {
        const cat = allCats.find((c) => c.id === id);
        if (cat) selectCategory(cat, false);
      },
    };
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initMonthSelect();
    loadCurrency();
    loadUser();
    initLogout();
  });

  // Shared row-cell renderers for the transactions/recurring tables.
  function catChip(t) {
    return `<span class="tx-cat-chip"><span class="tx-cat-dot" style="background:${t.cat_color}"></span>${t.cat_icon} ${t.cat_name}</span>`;
  }

  function amountCell(t) {
    const sign = t.type === "income" ? "+" : "-";
    return `<span class="tx-amount ${t.type}">${sign}${fmt(t.amount)}</span>`;
  }

  return {
    fmt,
    api,
    toast,
    todayStr,
    monthLabel,
    getMonth,
    setMonth,
    setCurrency,
    toggleTheme,
    initCategoryGrid,
    confirm: confirmDialog,
    initCustomSelect,
    catChip,
    amountCell,
    CREATE_COLORS,
  };
})();