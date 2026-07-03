document.addEventListener("DOMContentLoaded", () => {
  let categories = [];
  let grid = null;
  let txType = "expense";
  let categorySelect = null;
  let typeSelect = null;

  async function createCategory({ name, icon, color, kind }) {
    return Budgetly.api("/api/categories", {
      method: "POST",
      body: JSON.stringify({ name, icon, color, kind }),
    });
  }

  async function loadCategories() {
    categories = await Budgetly.api("/api/categories");
    const options = [{ value: "", label: "All categories" }, ...categories.map((c) => ({ value: String(c.id), label: `${c.icon} ${c.name}` }))];
    categorySelect = Budgetly.initCustomSelect({
      wrapperEl: document.getElementById("filter-category"),
      options,
      value: "",
      onChange: loadTransactions,
    });
    typeSelect = Budgetly.initCustomSelect({
      wrapperEl: document.getElementById("filter-type"),
      options: [
        { value: "", label: "All types" },
        { value: "expense", label: "Expense" },
        { value: "income", label: "Income" },
      ],
      value: "",
      onChange: loadTransactions,
    });
    if (grid) grid.setCategories(categories);
  }

  function catById(id) {
    return categories.find((c) => c.id === id);
  }

  function updateExportLink() {
    document.getElementById("export-btn").href = `/api/export/csv?month=${Budgetly.getMonth()}`;
  }

  async function loadTransactions() {
    const params = new URLSearchParams({ month: Budgetly.getMonth() });
    const cat = categorySelect ? categorySelect.getValue() : "";
    const type = typeSelect ? typeSelect.getValue() : "";
    const search = document.getElementById("search-input").value;
    if (cat) params.set("category_id", cat);
    if (type) params.set("type", type);
    if (search) params.set("search", search);

    const rows = await Budgetly.api(`/api/transactions?${params.toString()}`);
    const tbody = document.getElementById("tx-tbody");
    const empty = document.getElementById("tx-empty");

    if (!rows.length) {
      tbody.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    tbody.innerHTML = rows
      .map(
        (t) => `
      <tr>
        <td>${t.date}</td>
        <td><span class="tx-cat-chip"><span class="tx-cat-dot" style="background:${t.cat_color}"></span>${t.cat_icon} ${t.cat_name}</span></td>
        <td>${t.description || "<span style='color:var(--text-muted)'>—</span>"}${t.is_recurring ? " 🔁" : ""}</td>
        <td style="text-transform:capitalize">${t.type}</td>
        <td class="right tx-amount ${t.type}">${t.type === "expense" ? "-" : "+"}${Budgetly.fmt(t.amount)}</td>
        <td>
          <div class="row-actions">
            <button class="icon-btn edit-btn" data-id="${t.id}" title="Edit">✎</button>
            <button class="icon-btn del-btn" data-id="${t.id}" title="Delete">🗑</button>
          </div>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll(".edit-btn").forEach((b) =>
      b.addEventListener("click", () => openModal(rows.find((r) => r.id === Number(b.dataset.id))))
    );
    tbody.querySelectorAll(".del-btn").forEach((b) =>
      b.addEventListener("click", () => deleteTx(Number(b.dataset.id)))
    );
  }

  async function deleteTx(id) {
      const ok = await Budgetly.confirm("Delete this transaction? This can't be undone.");
      if (!ok) return;
      await Budgetly.api(`/api/transactions/${id}`, { method: "DELETE" });
      Budgetly.toast("Transaction deleted");
      loadTransactions();
  }

  // ---- Modal ----
  const modal = document.getElementById("tx-modal");

  function setTxType(type) {
    txType = type;
    document.querySelectorAll("#tx-type-toggle .type-btn").forEach((b) =>
      b.classList.toggle("active", b.dataset.type === type)
    );
    if (grid) grid.setKind(type);
  }

  document.querySelectorAll("#tx-type-toggle .type-btn").forEach((btn) =>
    btn.addEventListener("click", () => setTxType(btn.dataset.type))
  );

  function openModal(tx) {
    document.getElementById("tx-modal-title").textContent = tx ? "Edit transaction" : "Add transaction";
    document.getElementById("tx-id").value = tx ? tx.id : "";
    document.getElementById("tx-amount").value = tx ? tx.amount : "";
    document.getElementById("tx-desc").value = tx ? tx.description : "";
    document.getElementById("tx-date").value = tx ? tx.date : Budgetly.todayStr();
    if (!document.getElementById("tx-date")._flatpickr) {
      flatpickr("#tx-date", {
        dateFormat: "Y-m-d",
        allowInput: true,
        monthSelectorType: "static",
        disableMobile: true,
      });
    }

    document.getElementById("tx-recurring").checked = tx ? !!tx.is_recurring : false;

    setTxType(tx ? tx.type : "expense");

    const wrapper = document.getElementById("tx-cat-grid");
    grid = Budgetly.initCategoryGrid({
      wrapperEl: wrapper,
      categories,
      kind: txType,
      selectedId: tx ? tx.category_id : null,
      allowCreate: false,
    });


    modal.classList.remove("hidden");
  }

  document.getElementById("add-tx-btn").addEventListener("click", () => openModal(null));
  document.getElementById("tx-cancel").addEventListener("click", () => modal.classList.add("hidden"));

  document.getElementById("tx-save").addEventListener("click", async () => {
    const id = document.getElementById("tx-id").value;
    const catId = grid ? grid.getValue() : null;
    if (!catId) {
      Budgetly.toast("Pick or create a category first", true);
      return;
    }
    const payload = {
      category_id: catId,
      amount: Number(document.getElementById("tx-amount").value),
      description: document.getElementById("tx-desc").value,
      date: document.getElementById("tx-date").value,
      type: txType,
      is_recurring: document.getElementById("tx-recurring").checked,
    };
    if (!payload.amount || payload.amount <= 0) {
      Budgetly.toast("Enter a valid amount", true);
      return;
    }
    try {
      if (id) {
        await Budgetly.api(`/api/transactions/${id}`, { method: "PUT", body: JSON.stringify(payload) });
        Budgetly.toast("Transaction updated");
      } else {
        await Budgetly.api("/api/transactions", { method: "POST", body: JSON.stringify(payload) });
        Budgetly.toast("Transaction added ✨");
      }
      modal.classList.add("hidden");
      loadTransactions();
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  });

  // document.getElementById("filter-category").addEventListener("change", loadTransactions);
  // document.getElementById("filter-type").addEventListener("change", loadTransactions);
  let searchTimer;
  document.getElementById("search-input").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadTransactions, 250);
  });

  document.addEventListener("budgetly:monthchange", () => {
    updateExportLink();
    loadTransactions();
  });

  loadCategories().then(() => {
    updateExportLink();
    loadTransactions();
  });
});