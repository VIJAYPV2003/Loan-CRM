// Label table cells so tables can stack into cards on small screens.
document.querySelectorAll("table.stack").forEach((table) => {
  const heads = [...table.querySelectorAll("thead th")].map((th) => th.textContent.trim());
  table.querySelectorAll("tbody tr").forEach((row) => {
    [...row.children].forEach((cell, i) => {
      if (!cell.hasAttribute("colspan")) cell.dataset.label = heads[i] || "";
    });
  });
});

document.querySelectorAll("[data-back]").forEach((button) =>
  button.addEventListener("click", () => history.back())
);

const selectAll = document.querySelector("[data-select-all]");
if (selectAll) {
  selectAll.addEventListener("change", () => {
    document.querySelectorAll('input[name="lead"]').forEach((box) => (box.checked = selectAll.checked));
  });
}
