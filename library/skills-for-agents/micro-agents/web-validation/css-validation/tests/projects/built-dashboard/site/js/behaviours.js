/* behaviours.js: the behaviours of the dashboard page, each registered with NovousPage.register. Written by Novous (javascript-development) from design/spec.json. */

/* theme-toggle: the header's switch between the light and dark themes; the choice is remembered. */
NovousPage.register("theme-toggle", function (NP) {
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function current() {
    return root.getAttribute("data-theme") || (media && media.matches ? "dark" : "light");
  }
  NP.$$("[data-np-theme-toggle]").forEach(function (button) {
    function paint() { button.setAttribute("aria-pressed", current() === "dark" ? "true" : "false"); }
    button.hidden = false;
    paint();
    NP.on(button, "click", function () {
      var next = current() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      NP.store.set("theme", next);
      paint();
    });
    if (media && media.addEventListener) { media.addEventListener("change", paint); }
  });
});

/* nav-toggle: the menu button opens and closes the links (the header menu or the sidebar) on small screens. */
NovousPage.register("nav-toggle", function (NP) {
  NP.$$("[data-np-nav-toggle]").forEach(function (button) {
    var target = document.getElementById(button.getAttribute("aria-controls"));
    if (!target) { return; }
    function isOpen() { return button.getAttribute("aria-expanded") === "true"; }
    function set(open) {
      button.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) { target.setAttribute("data-open", ""); } else { target.removeAttribute("data-open"); }
    }
    button.hidden = false;
    NP.on(button, "click", function (event) {
      event.stopPropagation();
      set(!isOpen());
    });
    NP.on(document, "keydown", function (event) {
      if (event.key === "Escape" && isOpen()) { set(false); button.focus(); }
    });
    NP.on(document, "click", function (event) {
      if (isOpen() && !target.contains(event.target)) { set(false); }
    });
    NP.$$("a", target).forEach(function (link) {
      NP.on(link, "click", function () {
        NP.$$("a[aria-current]", target).forEach(function (other) { other.removeAttribute("aria-current"); });
        link.setAttribute("aria-current", "true");
        set(false);
      });
    });
  });
});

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
