/* behaviours.js: the behaviours of the landing page, each registered with NovousPage.register. Written by Novous (javascript-development) from design/spec.json. */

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

function broken( {
