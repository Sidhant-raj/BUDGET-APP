document.addEventListener("DOMContentLoaded", () => {
  const STATUS_PILL = {
    completed: `<span class="status-pill completed">✓ Paid</span>`,
    pending: `<span class="status-pill pending">⏳ Upcoming</span>`,
    missed: `<span class="status-pill missed">! Missed</span>`,
  };

  function amt(t) {
    const sign = t.type === "income" ? "+" : "-";
    return `<span class="tx-amount ${t.type}">${sign}${Budgetly.fmt(t.amount)}</span>`;
  }

  async function loadRecurring() {
    const month = Budgetly.getMonth();
    const rows = await Budgetly.api(`/api/recurring?month=${month}`);
    const tbody = document.getElementById("rec-tbody");
    const empty = document.getElementById("rec-empty");

    const total = rows.reduce((s, r) => s + r.amount, 0);
    const paidRows = rows.filter((r) => r.status === "completed");
    const pendingRows = rows.filter((r) => r.status !== "completed");
    const paid = paidRows.reduce((s, r) => s + r.amount, 0);
    const pending = pendingRows.reduce((s, r) => s + r.amount, 0);

    document.getElementById("rec-total").textContent = Budgetly.fmt(total);
    document.getElementById("rec-count").textContent =
      `${rows.length} payment${rows.length === 1 ? "" : "s"}`;
    document.getElementById("rec-paid").textContent = Budgetly.fmt(paid);
    document.getElementById("rec-paid-count").textContent =
      `${paidRows.length} of ${rows.length} done`;
    document.getElementById("rec-pending").textContent = Budgetly.fmt(pending);
    document.getElementById("rec-pending-count").textContent =
      `${pendingRows.length} to go`;

    if (!rows.length) {
      tbody.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    tbody.innerHTML = rows
      .map((r) => {
        // When paid, show the day it was actually paid (e.g. today) with the
        // scheduled day as a muted hint; otherwise show the scheduled day.
        const dateCell = r.paid_date
          ? `${r.paid_date}<span class="rec-was-scheduled">scheduled ${r.scheduled_date}</span>`
          : `${r.scheduled_date}`;
        return `
      <tr>
        <td class="rec-date-cell">${dateCell}</td>
        <td><span class="tx-cat-chip"><span class="tx-cat-dot" style="background:${r.cat_color}"></span>${r.cat_icon} ${r.cat_name}</span></td>
        <td>${r.description || "<span style='color:var(--text-muted)'>—</span>"}</td>
        <td class="right">${amt(r)}</td>
        <td>${STATUS_PILL[r.status]}</td>
        <td>
          <div class="row-actions">
            ${r.status === "completed"
              ? `<button class="btn-ghost rec-unpay-btn" data-id="${r.id}">Mark unpaid</button>`
              : `<button class="btn-ghost rec-pay-btn" data-id="${r.id}">Mark paid</button>`}
          </div>
        </td>
      </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".rec-pay-btn").forEach((b) =>
      b.addEventListener("click", () => markPaid(Number(b.dataset.id)))
    );
    tbody.querySelectorAll(".rec-unpay-btn").forEach((b) =>
      b.addEventListener("click", () => markUnpaid(Number(b.dataset.id)))
    );
  }

  async function markPaid(id) {
    try {
      await Budgetly.api(
        `/api/recurring/${id}/pay?month=${Budgetly.getMonth()}`,
        { method: "POST" }
      );
      Budgetly.toast("Marked as paid ✓");
      loadRecurring();
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  }

  async function markUnpaid(id) {
    try {
      await Budgetly.api(
        `/api/recurring/${id}/unpay?month=${Budgetly.getMonth()}`,
        { method: "POST" }
      );
      Budgetly.toast("Marked as unpaid");
      loadRecurring();
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  }

  document.addEventListener("budgetly:monthchange", loadRecurring);
  loadRecurring();
});
