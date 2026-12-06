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
