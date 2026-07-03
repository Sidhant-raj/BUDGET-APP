document.addEventListener("DOMContentLoaded", () => {
  const currency = window.__CURRENCY__ || "₹";
  document.getElementById("cur-1").textContent = currency;
  document.getElementById("cur-3").textContent = currency;
  // Keep the shared formatter in sync with the server-provided currency so
  // fmt below (Budgetly.fmt) renders the same symbol as the page chrome.
  Budgetly.setCurrency(currency);
  const fmt = Budgetly.fmt;

  const REC_COLORS = Budgetly.CREATE_COLORS;
  const NEW_ICONS = ["🔁", "💳", "📱", "🏋️", "🚗", "🎓", "🐾", "☂️", "🎵", "📺"];
  const allCats = (window.__ONBOARD_CATEGORIES__ || []).filter((c) => c.kind === "expense");

  const steps = document.querySelectorAll(".onboard-step");
  const dots = document.querySelectorAll(".step-dot");
  const progressFill = document.getElementById("progress-fill");
  let step = 1;
  let rowSeq = 0;

  function showStep(n) {
    step = n;
    steps.forEach((s) => s.classList.toggle("active", Number(s.dataset.step) === n));
    dots.forEach((d) => d.classList.toggle("active", Number(d.dataset.step) === n));
    dots.forEach((d) => d.classList.toggle("done", Number(d.dataset.step) < n));
    progressFill.style.width = `${((n - 1) / 2) * 100}%`;
  }

  // ---- Step 1 ----
  document.getElementById("next-1").addEventListener("click", () => {
    const b = Number(document.getElementById("budget-input").value || 0);
    if (b <= 0) {
      Budgetly.toast("Enter your monthly budget to continue", true);
      return;
    }
    showStep(2);
  });

  // ---- Step 2: recurring builder ----
  const recList = document.getElementById("recurring-list");

  function findCat(name) {
    return allCats.find((c) => c.name.toLowerCase() === String(name).toLowerCase());
  }

  // A row's category state lives on the element via dataset:
  //   data-mode = "existing" | "new"
  //   data-name / data-icon / data-color describe the chosen/new category
  function addRecurringRow(prefill = {}) {
    const id = `rec-${rowSeq++}`;
    const row = document.createElement("div");
    row.className = "recurring-row";
    row.id = id;

    let mode = "existing";
    let chosen = prefill.name ? findCat(prefill.name) : null;
    let newIcon = NEW_ICONS[0];
    let newColor = REC_COLORS[recList.children.length % REC_COLORS.length];

    row.innerHTML = `
      <div class="rec-row-top">
        <div class="rec-cat-picker">
          <button type="button" class="rec-cat-btn"></button>
          <div class="rec-cat-menu hidden"></div>
        </div>
        <button type="button" class="rec-remove" title="Remove">×</button>
      </div>
      <div class="rec-new-fields hidden">
        <input type="text" class="rec-new-name" placeholder="New category name" value="">
        <div class="rec-new-row">
          <input type="text" class="rec-new-icon" maxlength="4" value="${newIcon}" title="Emoji">
          <div class="rec-new-colors">
            ${REC_COLORS.map((c, i) => `<button type="button" class="cat-color-dot ${i === 0 ? "selected" : ""}" data-color="${c}" style="background:${c}"></button>`).join("")}
          </div>
        </div>
      </div>
      <div class="rec-row-bottom">
        <span class="rec-currency">${currency}</span>
        <input type="number" class="rec-amount" min="0" step="0.01" placeholder="Amount" value="${prefill.amount || ""}">
        <input type="number" class="rec-day" min="1" max="31" placeholder="Day" title="Day of month it lands (default: today)" value="${prefill.day || ""}">
        <input type="text" class="rec-desc" placeholder="Note (optional)" value="${prefill.desc || ""}">
      </div>`;

    const catBtn = row.querySelector(".rec-cat-btn");
    const catMenu = row.querySelector(".rec-cat-menu");
    const newFields = row.querySelector(".rec-new-fields");
    const newNameInput = row.querySelector(".rec-new-name");
    const newIconInput = row.querySelector(".rec-new-icon");

    function syncState() {
      if (mode === "new") {
        row.dataset.mode = "new";
        row.dataset.name = newNameInput.value.trim();
        row.dataset.icon = newIconInput.value.trim() || "🔁";
        row.dataset.color = newColor;
      } else if (chosen) {
        row.dataset.mode = "existing";
        row.dataset.name = chosen.name;
        row.dataset.icon = chosen.icon;
        row.dataset.color = chosen.color;
      } else {
        row.dataset.mode = "existing";
        row.dataset.name = "";
      }
    }

    function renderBtn() {
      if (mode === "new") {
        catBtn.innerHTML = `<span class="rec-cat-face" style="--c:${newColor}">${newIconInput.value || "🔁"}</span> <span>New category</span> <span class="rec-cat-arrow">▾</span>`;
        newFields.classList.remove("hidden");
      } else if (chosen) {
        catBtn.innerHTML = `<span class="rec-cat-face" style="--c:${chosen.color}">${chosen.icon}</span> <span>${chosen.name}</span> <span class="rec-cat-arrow">▾</span>`;
        newFields.classList.add("hidden");
      } else {
        catBtn.innerHTML = `<span class="rec-cat-face rec-cat-empty">＋</span> <span class="muted-txt">Choose a category</span> <span class="rec-cat-arrow">▾</span>`;
        newFields.classList.add("hidden");
      }
      syncState();
    }

    function renderMenu() {
      catMenu.innerHTML =
        allCats
          .map((c) => `<button type="button" class="rec-cat-opt ${chosen && chosen.id === c.id && mode === "existing" ? "active" : ""}" data-id="${c.id}"><span class="rec-cat-face" style="--c:${c.color}">${c.icon}</span> ${c.name}</button>`)
          .join("") +
        `<button type="button" class="rec-cat-opt rec-cat-create ${mode === "new" ? "active" : ""}" data-create="1">＋ Create new category</button>`;
      catMenu.querySelectorAll(".rec-cat-opt").forEach((opt) =>
        opt.addEventListener("click", () => {
          if (opt.dataset.create) {
            mode = "new";
            newNameInput.focus();
          } else {
            mode = "existing";
            chosen = allCats.find((c) => c.id === Number(opt.dataset.id));
          }
          catMenu.classList.add("hidden");
          renderBtn();
        })
      );
    }

    catBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      renderMenu();
      catMenu.classList.toggle("hidden");
    });

    newNameInput.addEventListener("input", syncState);
    newIconInput.addEventListener("input", () => { renderBtn(); });
    row.querySelectorAll(".rec-new-colors .cat-color-dot").forEach((dot) =>
      dot.addEventListener("click", () => {
        row.querySelectorAll(".rec-new-colors .cat-color-dot").forEach((d) => d.classList.remove("selected"));
        dot.classList.add("selected");
        newColor = dot.dataset.color;
        renderBtn();
      })
    );

    row.querySelector(".rec-remove").addEventListener("click", () => row.remove());

    recList.appendChild(row);
    renderBtn();
  }

  // One delegated outside-click handler closes any open category menu —
  // rows don't each register (and leak) their own document listener.
  document.addEventListener("click", (e) => {
    document.querySelectorAll(".rec-cat-menu:not(.hidden)").forEach((menu) => {
      if (!menu.closest(".rec-cat-picker").contains(e.target)) menu.classList.add("hidden");
    });
  });

  document.getElementById("add-recurring").addEventListener("click", () => addRecurringRow());

  // Seed the first two rows with the common predefined recurring categories.
  addRecurringRow({ name: "Investment" });
  addRecurringRow({ name: "Housing Rent" });

  document.getElementById("next-2").addEventListener("click", () => {
    const rows = [...document.querySelectorAll(".recurring-row")];
    for (const r of rows) {
      const name = (r.dataset.name || "").trim();
      const amount = Number(r.querySelector(".rec-amount").value || 0);
      if (amount > 0 && !name) {
        Budgetly.toast("Pick or name a category for each recurring amount", true);
        return;
      }
      if (name && amount <= 0 && r.querySelector(".rec-amount").value !== "") {
        Budgetly.toast("Give every recurring spend a valid amount", true);
        return;
      }
    }
    renderSummary();
    showStep(3);
  });

  document.getElementById("back-2").addEventListener("click", () => showStep(1));

  // ---- Step 3: savings + summary ----
  function gatherRecurring() {
    return [...document.querySelectorAll(".recurring-row")]
      .map((r) => ({
        name: (r.dataset.name || "").trim(),
        icon: r.dataset.icon || "🔁",
        color: r.dataset.color || REC_COLORS[0],
        amount: Number(r.querySelector(".rec-amount").value || 0),
        description: r.querySelector(".rec-desc").value.trim(),
        day: Number(r.querySelector(".rec-day").value || 0) || null,
      }))
      .filter((r) => r.name && r.amount > 0);
  }

  function renderSummary() {
    const budget = Number(document.getElementById("budget-input").value || 0);
    const recurring = gatherRecurring();
    const recTotal = recurring.reduce((s, r) => s + r.amount, 0);
    const savings = Number(document.getElementById("savings-input").value || 0);
    const today = new Date();
    const dim = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate();
    const free = Math.max(budget - recTotal - savings, 0);
    const perDay = free / dim;
    document.getElementById("onboard-summary").innerHTML = `
      <div class="sum-row"><span>Monthly budget</span><strong>${fmt(budget)}</strong></div>
      <div class="sum-row"><span>Recurring spends</span><strong>− ${fmt(recTotal)}</strong></div>
      <div class="sum-row"><span>Savings goal</span><strong>− ${fmt(savings)}</strong></div>
      <div class="sum-row sum-highlight"><span>Free for the month</span><strong>${fmt(free)}</strong></div>
      <div class="sum-day">That's about <strong>${fmt(perDay)}</strong> a day you can spend freely.</div>`;
  }

  document.getElementById("savings-input").addEventListener("input", renderSummary);
  document.getElementById("back-3").addEventListener("click", () => showStep(2));

  document.getElementById("finish").addEventListener("click", async () => {
    const budget = Number(document.getElementById("budget-input").value || 0);
    const savings = Number(document.getElementById("savings-input").value || 0);
    const recurring = gatherRecurring();
    try {
      await Budgetly.api("/api/onboarding", {
        method: "POST",
        body: JSON.stringify({ budget, savings_goal: savings, recurring }),
      });
      Budgetly.toast("All set! Taking you to your dashboard…");
      setTimeout(() => (window.location.href = "/"), 700);
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  });

  showStep(1);
  document.getElementById("budget-input").focus();
});
