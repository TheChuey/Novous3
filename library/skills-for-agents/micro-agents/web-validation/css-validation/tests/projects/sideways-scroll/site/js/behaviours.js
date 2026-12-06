/* behaviours.js: the behaviours of the admin page, each registered with NovousPage.register. Written by Novous (javascript-development) from design/spec.json. */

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

/* tabs: a section's items become tabs; one panel shows at a time, and the arrow keys move between tabs. */
NovousPage.register("tabs", function (NP) {
  NP.$$("[data-np-tabs]").forEach(function (set) {
    var list = NP.$("[role=tablist]", set);
    if (!list) { return; }
    var tabs = NP.$$("[role=tab]", list);
    if (!tabs.length) { return; }
    function panelOf(tab) { return document.getElementById(tab.getAttribute("aria-controls")); }
    function select(chosen, focus) {
      tabs.forEach(function (tab) {
        var on = tab === chosen;
        tab.setAttribute("aria-selected", on ? "true" : "false");
        tab.setAttribute("tabindex", on ? "0" : "-1");
        var panel = panelOf(tab);
        if (panel) { panel.hidden = !on; }
      });
      if (focus) { chosen.focus(); }
    }
    tabs.forEach(function (tab, index) {
      var panel = panelOf(tab);
      if (panel) {
        panel.setAttribute("role", "tabpanel");
        panel.setAttribute("aria-labelledby", tab.id);
        panel.setAttribute("tabindex", "0");
      }
      NP.on(tab, "click", function () { select(tab, false); });
      NP.on(tab, "keydown", function (event) {
        var next = null;
        if (event.key === "ArrowRight") { next = tabs[(index + 1) % tabs.length]; }
        else if (event.key === "ArrowLeft") { next = tabs[(index - 1 + tabs.length) % tabs.length]; }
        else if (event.key === "Home") { next = tabs[0]; }
        else if (event.key === "End") { next = tabs[tabs.length - 1]; }
        if (next) { event.preventDefault(); select(next, true); }
      });
    });
    list.hidden = false;
    set.setAttribute("data-np-ready", "");
    select(tabs.filter(function (tab) { return tab.getAttribute("aria-selected") === "true"; })[0] || tabs[0], false);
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

/* form-validate: fields are checked when they are left and when the form is sent; each problem is shown under
   its field, and the status line says what happened. The page has no server, so nothing is sent. */
NovousPage.register("form-validate", function (NP) {
  function message(field) {
    var validity = field.validity;
    if (!validity || validity.valid) { return ""; }
    if (validity.valueMissing) { return field.type === "checkbox" ? "Please tick this box." : "Please fill in this field."; }
    if (validity.typeMismatch && field.type === "email") { return "Please enter an email address, like name@example.com."; }
    if (validity.typeMismatch && field.type === "url") { return "Please enter a web address, like https://example.com."; }
    return "Please check this value.";
  }
  NP.$$("form[data-np-validate]").forEach(function (form) {
    var status = NP.$("[data-np-form-status]", form);
    var fields = NP.$$("input, select, textarea", form);
    function check(field) {
      var text = message(field);
      var error = NP.$("[data-np-error-for=\"" + field.id + "\"]", form);
      if (text) { field.setAttribute("aria-invalid", "true"); } else { field.removeAttribute("aria-invalid"); }
      if (error) { error.textContent = text; }
      return !text;
    }
    fields.forEach(function (field) {
      NP.on(field, "blur", function () { if (field.value || field.hasAttribute("aria-invalid")) { check(field); } });
      NP.on(field, "input", function () { if (field.hasAttribute("aria-invalid")) { check(field); } });
      NP.on(field, "change", function () { if (field.hasAttribute("aria-invalid")) { check(field); } });
    });
    NP.on(form, "submit", function (event) {
      event.preventDefault();
      var wrong = fields.filter(function (field) { return !check(field); });
      if (wrong.length) {
        status.textContent = wrong.length === 1 ? "One field needs attention." : wrong.length + " fields need attention.";
        status.setAttribute("data-state", "error");
        wrong[0].focus();
        return;
      }
      status.textContent = "Thank you. This page is not connected to a server yet, so nothing was sent.";
      status.setAttribute("data-state", "sent");
      form.reset();
    });
  });
});
