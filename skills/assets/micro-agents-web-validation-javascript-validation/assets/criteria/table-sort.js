// viewport: 1280
// A click on a column header sorts the rows by that column and marks the header; a second click reverses it.
async (h) => {
  const table = h.$("table[data-np-sort]");
  if (!table || !table.tBodies[0]) { return { ok: false, problem: "there is no sortable table" }; }
  const headers = h.$$("thead th", table);
  let column = headers.findIndex((th) => th.classList.contains("np-num"));
  if (column < 0) { column = 0; }
  const button = h.$("[data-np-sort-col=\"" + column + "\"]", table);
  if (!h.visible(button)) { return { ok: false, problem: "the column headers are not buttons that can be clicked" }; }
  const values = () => Array.from(table.tBodies[0].rows).map((row) => {
    const cell = row.cells[column];
    const value = cell.getAttribute("data-np-value");
    return value !== null && value !== "" ? Number(value) : cell.textContent.trim();
  });
  const inOrder = (list, direction) => list.every((value, index) => index === 0 || direction * (
    typeof value === "number" && typeof list[index - 1] === "number" ? value - list[index - 1]
      : String(value).localeCompare(String(list[index - 1]), undefined, { numeric: true, sensitivity: "base" })) >= 0);
  button.click();
  if (headers[column].getAttribute("aria-sort") !== "ascending") { return { ok: false, problem: "clicking a column header did not mark it as sorted (aria-sort)" }; }
  if (!inOrder(values(), 1)) { return { ok: false, problem: "clicking a column header did not sort the rows in ascending order" }; }
  button.click();
  if (headers[column].getAttribute("aria-sort") !== "descending") { return { ok: false, problem: "a second click did not mark the column as sorted descending" }; }
  if (!inOrder(values(), -1)) { return { ok: false, problem: "a second click did not reverse the order of the rows" }; }
  return { ok: true, checks: 4 };
}
