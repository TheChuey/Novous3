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
