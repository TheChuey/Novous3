// viewport: 1280
// Typing in the filter box hides the rows without the typed text and keeps the ones with it; clearing it shows
// every row again.
async (h) => {
  const input = h.$("input[data-np-filter]");
  if (!input) { return { ok: false, problem: "there is no filter box" }; }
  if (!h.visible(input)) { return { ok: false, problem: "the filter box is not shown" }; }
  const table = document.getElementById(input.getAttribute("data-np-filter"));
  if (!table || !table.tBodies[0]) { return { ok: false, problem: "the filter box filters no table" }; }
  const rows = Array.from(table.tBodies[0].rows);
  h.type(input, "zq-no-row-has-this");
  if (rows.some((row) => h.visible(row))) { return { ok: false, problem: "typing text that no row has did not hide the rows" }; }
  const words = rows[rows.length - 1].cells[0].textContent.trim().toLowerCase().split(/\s+/);
  const word = words.find((candidate) => candidate && rows.some((row) => !row.textContent.toLowerCase().includes(candidate)));
  let checks = 2;
  if (word) {
    h.type(input, word);
    const shown = rows.filter((row) => h.visible(row));
    if (!shown.length || shown.some((row) => !row.textContent.toLowerCase().includes(word))) {
      return { ok: false, problem: "typing \"" + word + "\" did not show only the rows with it" };
    }
    checks += 1;
  }
  h.type(input, "");
  if (!rows.every((row) => h.visible(row))) { return { ok: false, problem: "clearing the filter box did not show every row again" }; }
  return { ok: true, checks: checks };
}
