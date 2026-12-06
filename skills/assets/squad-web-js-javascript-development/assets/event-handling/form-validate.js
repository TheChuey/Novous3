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
