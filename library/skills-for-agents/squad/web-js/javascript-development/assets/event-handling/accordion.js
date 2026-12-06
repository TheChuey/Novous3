/* accordion: each question opens and closes its answer; all start closed once the page has loaded. */
NovousPage.register("accordion", function (NP) {
  NP.$$("[data-np-accordion]").forEach(function (group) {
    NP.$$("button[aria-controls]", group).forEach(function (button) {
      var panel = document.getElementById(button.getAttribute("aria-controls"));
      if (!panel) { return; }
      function set(open) {
        button.setAttribute("aria-expanded", open ? "true" : "false");
        panel.hidden = !open;
      }
      set(false);
      NP.on(button, "click", function () { set(button.getAttribute("aria-expanded") !== "true"); });
    });
  });
});
