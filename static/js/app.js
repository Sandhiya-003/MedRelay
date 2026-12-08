/**
 * MedRelay Core UI Interactions (Vanilla JS)
 * Handles responsive sidebar drawer, notification popover, search shortcut,
 * and Chart.js initialization for the Supply Overview trend chart.
 */

document.addEventListener("DOMContentLoaded", () => {
  initMobileSidebar();
  initNotificationPopover();
  initSearchShortcut();
  initInventoryTrendChart();
  initStockoutTrajectoryChart();
  initMedicineForecastChart();
});

function initMobileSidebar() {
  const sidebar = document.getElementById("mobile-sidebar");
  const backdrop = document.getElementById("mobile-sidebar-backdrop");
  const openBtn = document.getElementById("mobile-menu-open");
  const closeBtn = document.getElementById("mobile-menu-close");

  if (!sidebar || !backdrop || !openBtn) return;

  const setOpen = (isOpen) => {
    sidebar.classList.toggle("-translate-x-full", !isOpen);
    backdrop.classList.toggle("hidden", !isOpen);
    openBtn.setAttribute("aria-expanded", String(isOpen));
    document.body.classList.toggle("overflow-hidden", isOpen);
  };

  openBtn.addEventListener("click", () => setOpen(true));
  if (closeBtn) closeBtn.addEventListener("click", () => setOpen(false));
  backdrop.addEventListener("click", () => setOpen(false));

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !sidebar.classList.contains("-translate-x-full")) {
      setOpen(false);
    }
  });
}

function initNotificationPopover() {
  const toggleBtn = document.getElementById("notification-toggle");
  const popover = document.getElementById("notification-popover");

  if (!toggleBtn || !popover) return;

  const setVisible = (visible) => {
    popover.classList.toggle("hidden", !visible);
    toggleBtn.setAttribute("aria-expanded", String(visible));
  };

  toggleBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    const isHidden = popover.classList.contains("hidden");
    setVisible(isHidden);
  });

  document.addEventListener("click", (event) => {
    if (!popover.classList.contains("hidden") && !popover.contains(event.target)) {
      setVisible(false);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !popover.classList.contains("hidden")) {
      setVisible(false);
    }
  });
}

function initSearchShortcut() {
  const searchInput = document.getElementById("global-search-input");
  if (!searchInput) return;

  document.addEventListener("keydown", (event) => {
    const isModifierSearch = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k";
    const isSlash =
      event.key === "/" &&
      document.activeElement.tagName !== "INPUT" &&
      document.activeElement.tagName !== "TEXTAREA";

    if (isModifierSearch || isSlash) {
      event.preventDefault();
      searchInput.focus();
      searchInput.select();
    }
  });
}

function initInventoryTrendChart() {
  const canvas = document.getElementById("inventory-trend-chart");
  const dataEl = document.getElementById("inventory-trend-data");

  if (!canvas || !dataEl || typeof Chart === "undefined") return;

  let payload;
  try {
    payload = JSON.parse(dataEl.textContent);
  } catch (err) {
    return;
  }

  const ctx = canvas.getContext("2d");

  new Chart(ctx, {
    type: "line",
    data: {
      labels: payload.labels,
      datasets: [
        {
          label: "Daily Units Consumed (Network Total)",
          data: payload.daily_consumption,
          borderColor: "#143D2B",
          backgroundColor: "rgba(20, 61, 43, 0.08)",
          borderWidth: 2,
          pointRadius: 2,
          pointHoverRadius: 4,
          pointBackgroundColor: "#143D2B",
          fill: true,
          tension: 0.2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: {
        mode: "index",
        intersect: false,
      },
      plugins: {
        legend: {
          position: "bottom",
          align: "start",
          labels: {
            boxWidth: 12,
            boxHeight: 2,
            padding: 16,
            color: "#5C6660",
            font: {
              family: "Inter, system-ui, sans-serif",
              size: 11,
              weight: "500",
            },
          },
        },
        tooltip: {
          backgroundColor: "#1A201D",
          titleColor: "#FFFFFF",
          bodyColor: "#E3E6E3",
          padding: 10,
          cornerRadius: 4,
          displayColors: true,
        },
      },
      scales: {
        x: {
          grid: {
            display: false,
          },
          border: {
            color: "#E3E6E3",
          },
          ticks: {
            maxTicksLimit: 8,
            color: "#5C6660",
            font: {
              family: "Inter, system-ui, sans-serif",
              size: 11,
            },
          },
        },
        y: {
          beginAtZero: false,
          grid: {
            color: "#EEF0EE",
          },
          border: {
            display: false,
          },
          ticks: {
            color: "#5C6660",
            font: {
              family: "Inter, system-ui, sans-serif",
              size: 11,
            },
          },
        },
      },
    },
  });
}


function initStockoutTrajectoryChart() {
  const canvas = document.getElementById("stockout-trajectory-chart");
  const dataEl = document.getElementById("stockout-trajectory-data");
  if (!canvas || !dataEl || typeof Chart === "undefined") return;

  let payload;
  try {
    payload = JSON.parse(dataEl.textContent);
  } catch (err) {
    return;
  }

  new Chart(canvas.getContext("2d"), {
    type: "line",
    data: {
      labels: payload.labels,
      datasets: [
        {
          label: "Projected Closing Stock",
          data: payload.closing_stock,
          borderColor: "#143D2B",
          backgroundColor: "rgba(20, 61, 43, 0.08)",
          borderWidth: 2,
          pointRadius: 2,
          fill: true,
          tension: 0.15,
        },
        {
          label: "Safety Stock Threshold",
          data: payload.safety_stock,
          borderColor: "#B91C1C",
          borderWidth: 1.5,
          borderDash: [5, 4],
          pointRadius: 0,
          fill: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: {
          position: "bottom",
          align: "start",
          labels: { boxWidth: 12, boxHeight: 2, color: "#5C6660", font: { size: 11 } },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 8, color: "#5C6660", font: { size: 11 } } },
        y: { beginAtZero: true, grid: { color: "#EEF0EE" }, ticks: { color: "#5C6660", font: { size: 11 } } },
      },
    },
  });
}

function initMedicineForecastChart() {
  const canvas = document.getElementById("medicine-forecast-chart");
  const dataEl = document.getElementById("medicine-forecast-data");
  if (!canvas || !dataEl || typeof Chart === "undefined") return;

  let payload;
  try {
    payload = JSON.parse(dataEl.textContent);
  } catch (err) {
    return;
  }

  new Chart(canvas.getContext("2d"), {
    type: "line",
    data: {
      labels: payload.labels,
      datasets: [
        {
          label: "Historical Actual Consumption",
          data: payload.historical,
          borderColor: "#143D2B",
          backgroundColor: "rgba(20, 61, 43, 0.06)",
          borderWidth: 2,
          pointRadius: 2,
          spanGaps: false,
          tension: 0.2,
        },
        {
          label: "Predicted Daily Consumption",
          data: payload.predicted,
          borderColor: "#2A6F68",
          borderWidth: 2,
          borderDash: [5, 3],
          pointRadius: 2,
          spanGaps: false,
          tension: 0.2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: {
          position: "bottom",
          align: "start",
          labels: { boxWidth: 12, boxHeight: 2, color: "#5C6660", font: { size: 11 } },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 10, color: "#5C6660", font: { size: 11 } } },
        y: { beginAtZero: true, grid: { color: "#EEF0EE" }, ticks: { color: "#5C6660", font: { size: 11 } } },
      },
    },
  });
}
