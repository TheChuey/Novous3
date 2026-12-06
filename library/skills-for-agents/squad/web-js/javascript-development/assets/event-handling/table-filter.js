/* table-filter: typing in the search box shows only the rows that contain every typed word. */
NovousPage.register("table-filter", function (NP) {
  NP.$$("input[data-np-filter]").forEach(function (input) {
    var table = document.getElementById(input.getAttribute("data-np-filter"));
    if (!table || !table.tBodies[0]) { return; }
    var tools = input.closest("[data-np-filter-tools]");
    var count = NP.$("[data-np-filter-count=\"" + table.id + "\"]");
    if (tools) { tools.hidden = false; }
    NP.on(input, "input", function () {
      var words = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
      var rows = Array.prototype.slice.call(table.tBodies[0].rows);
      var shown = 0;
      rows.forEach(function (row) {
        var text = row.textContent.toLowerCase();
        var match = words.every(function (word) { return text.indexOf(word) !== -1; });
        row.hidden = !match;
        if (match) { shown += 1; }
      });
      if (count) { count.textContent = words.length ? "Showing " + shown + " of " + rows.length + " rows" : ""; }
    });
  });
});
