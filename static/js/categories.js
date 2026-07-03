document.addEventListener("DOMContentLoaded", () => {
  async function loadCategories() {
    const cats = await Budgetly.api(`/api/categories?month=${Budgetly.getMonth()}`);
    const grid = document.getElementById("cat-grid");
    grid.innerHTML = cats
      .map(
        (c) => `
      <div class="cat-card" data-id="${c.id}">
        <div class="cat-card-icon" style="background:${c.color}22;color:${c.color}">${c.icon}</div>
        <div class="cat-card-name">${c.name}</div>
        <div class="cat-card-meta">
          ${c.kind === "income" ? "Income" : Budgetly.fmt(c.spent) + " spent"}
          ${c.monthly_limit ? " · limit " + Budgetly.fmt(c.monthly_limit) : ""}
        </div>
        ${c.is_predefined ? '<span class="predefined-tag">Default</span>' : ""}
      </div>`
      )
      .join("");

    grid.querySelectorAll(".cat-card").forEach((card) =>
      card.addEventListener("click", () => openModal(cats.find((c) => c.id === Number(card.dataset.id))))
    );
  }

  const modal = document.getElementById("cat-modal");
  const deleteBtn = document.getElementById("cat-delete");

  function openModal(cat) {
    document.getElementById("cat-modal-title").textContent = cat ? "Edit category" : "New category";
    document.getElementById("cat-id").value = cat ? cat.id : "";
    document.getElementById("cat-name").value = cat ? cat.name : "";
    document.getElementById("cat-icon").value = cat ? cat.icon : "🎯";
    document.getElementById("cat-color").value = cat ? cat.color : "#6C5CE7";
    document.getElementById("cat-kind").value = cat ? cat.kind : "expense";
    document.getElementById("cat-limit").value = cat && cat.monthly_limit ? cat.monthly_limit : "";
    deleteBtn.style.display = cat ? "inline-flex" : "none";
    modal.classList.remove("hidden");
  }

  document.getElementById("add-cat-btn").addEventListener("click", () => openModal(null));
  document.getElementById("cat-cancel").addEventListener("click", () => modal.classList.add("hidden"));

  document.getElementById("cat-save").addEventListener("click", async () => {
    const id = document.getElementById("cat-id").value;
    const name = document.getElementById("cat-name").value.trim();
    if (!name) {
      Budgetly.toast("Give the category a name", true);
      return;
    }
    const limitVal = document.getElementById("cat-limit").value;
    const payload = {
      name,
      icon: document.getElementById("cat-icon").value || "🎯",
      color: document.getElementById("cat-color").value,
      monthly_limit: limitVal ? Number(limitVal) : null,
    };
    try {
      if (id) {
        await Budgetly.api(`/api/categories/${id}`, { method: "PUT", body: JSON.stringify(payload) });
        Budgetly.toast("Category updated");
      } else {
        payload.kind = document.getElementById("cat-kind").value;
        await Budgetly.api("/api/categories", { method: "POST", body: JSON.stringify(payload) });
        Budgetly.toast("Category created 🎉");
      }
      modal.classList.add("hidden");
      loadCategories();
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  });

  deleteBtn.addEventListener("click", async () => {
    const id = document.getElementById("cat-id").value;
    if (!id) return;
    const ok = await Budgetly.confirm("Delete this category? Existing transactions will lose this category.");
    if (!ok) return;
    try {
      await Budgetly.api(`/api/categories/${id}`, { method: "DELETE" });
      Budgetly.toast("Category deleted");
      modal.classList.add("hidden");
      loadCategories();
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  });

  // ---- Settings ----
  async function loadSettings() {
    const s = await Budgetly.api("/api/settings");
    document.getElementById("currency-input").value = s.currency || "₹";
  }

  document.getElementById("currency-input").addEventListener("change", async (e) => {
    const val = e.target.value.trim() || "₹";
    Budgetly.setCurrency(val);
    await Budgetly.api("/api/settings", { method: "POST", body: JSON.stringify({ currency: val }) });
    Budgetly.toast("Currency updated — refresh other pages to see it everywhere");
    loadCategories();
  });

  document.getElementById("settings-theme-toggle").addEventListener("click", () => Budgetly.toggleTheme());

  document.addEventListener("budgetly:monthchange", loadCategories);

  loadCategories();
  loadSettings();
});
