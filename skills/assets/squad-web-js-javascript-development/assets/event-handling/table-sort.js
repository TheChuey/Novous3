/* table-sort: a click on a column header sorts the rows by that column; a second click reverses the order. */
NovousPage.register("table-sort", function (NP) {
  function key(cell) {
    if (!cell) { return ""; }
    var value = cell.getAttribute("data-np-value");
    if (value !== null && value !== "" && !isNaN(Number(value))) { return Number(value); }
    return cell.textContent.trim();
  }
  NP.$$("table[data-np-sort]").forEach(function (table) {
    var body = table.tBodies[0];
    if (!body) { return; }
    NP.$$("[data-np-sort-col]", table).forEach(function (button) {
      var column = Number(button.getAttribute("data-np-sort-col"));
      var header = button.closest("th");
      NP.on(button, "click", function () {
        var ascending = header.getAttribute("aria-sort") !== "ascending";
        NP.$$("th[aria-sort]", table).forEach(function (other) { other.removeAttribute("aria-sort"); });
        header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
        var rows = Array.prototype.slice.call(body.rows);
        rows.sort(function (a, b) {
          var x = key(a.cells[column]);
          var y = key(b.cells[column]);
          var order = (typeof x === "number" && typeof y === "number") ? x - y
            : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
          return ascending ? order : -order;
        });
        rows.forEach(function (row) { body.appendChild(row); });
      });
    });
  });
});
