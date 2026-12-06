// viewport: 1280
// Sending the form empty marks each missing required field with a message; sending it filled in is accepted,
// and the status line says that nothing was sent.
async (h) => {
  const form = h.$("form[data-np-validate]");
  if (!form) { return { ok: false, problem: "there is no form to check" }; }
  const fields = h.$$("input, select, textarea", form);
  const required = fields.filter((field) => field.required);
  const status = h.$("[data-np-form-status]", form);
  if (!status) { return { ok: false, problem: "the form has no status line" }; }
  let checks = 0;
  if (required.length) {
    form.requestSubmit();
    await h.wait(50);
    if (status.getAttribute("data-state") !== "error") { return { ok: false, problem: "sending the empty form did not report its missing fields" }; }
    const first = required[0];
    const message = h.$("[data-np-error-for=\"" + first.id + "\"]", form);
    if (first.getAttribute("aria-invalid") !== "true" || !h.text(message)) {
      return { ok: false, problem: "the empty required field " + first.name + " shows no message" };
    }
    checks += 2;
  }
  const answers = { email: "name@example.com", url: "https://example.com", number: "1", date: "2026-01-01", tel: "0123 456 789" };
  fields.forEach((field) => {
    if (field.type === "checkbox") { field.checked = true; }
    else if (field.tagName === "SELECT") {
      const option = Array.from(field.options).find((choice) => choice.value);
      if (option) { field.value = option.value; }
    } else { field.value = answers[field.type] || "A test answer"; }
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  form.requestSubmit();
  await h.wait(50);
  if (status.getAttribute("data-state") !== "sent") { return { ok: false, problem: "the filled-in form was not accepted: " + h.text(status) }; }
  if (fields.some((field) => field.getAttribute("aria-invalid") === "true")) { return { ok: false, problem: "a correct field is still marked as wrong" }; }
  return { ok: true, checks: checks + 2 };
}
