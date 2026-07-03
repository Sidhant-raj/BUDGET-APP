document.addEventListener("DOMContentLoaded", () => {
  const dataEl = document.getElementById("setup-data");
  const data = dataEl ? JSON.parse(dataEl.textContent) : {};

  const budgetInput = document.getElementById("setup-budget");
  const savingsInput = document.getElementById("setup-savings");

  // Prefill with last month's values so "Save" == "same as last month".
  budgetInput.value = data.budget ? Number(data.budget) : "";
  savingsInput.value = data.savings ? Number(data.savings) : "";
  document.getElementById("setup-rec-amt").textContent =
    `${Budgetly.fmt(data.recurring)} / month`;

  document.getElementById("setup-save").addEventListener("click", async () => {
    const budget = Number(budgetInput.value || 0);
    const savings_goal = Number(savingsInput.value || 0);
    if (budget < 0 || savings_goal < 0) {
      Budgetly.toast("Enter valid amounts", true);
      return;
    }
    try {
      await Budgetly.api("/api/setup", {
        method: "POST",
        body: JSON.stringify({ budget, savings_goal }),
      });
      // Switch the dashboard to this month so the user lands on the fresh
      // (empty) month they just set up, not whatever month was in localStorage.
      if (data.month) Budgetly.setMonth(data.month);
      window.location.href = "/";
    } catch (err) {
      Budgetly.toast(err.message, true);
    }
  });
});
