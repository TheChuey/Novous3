// viewport: 1280
// The answers start closed; a click on a question opens its answer and says so, a second click closes it.
async (h) => {
  const group = h.$("[data-np-accordion]");
  const buttons = group ? h.$$("button[aria-controls]", group) : [];
  if (!buttons.length) { return { ok: false, problem: "the questions are not buttons" }; }
  const panels = buttons.map((button) => document.getElementById(button.getAttribute("aria-controls")));
  if (panels.some((panel) => !panel)) { return { ok: false, problem: "a question controls no answer (aria-controls)" }; }
  if (panels.some((panel) => h.visible(panel))) { return { ok: false, problem: "the answers are not closed when the page loads" }; }
  buttons[0].click();
  if (buttons[0].getAttribute("aria-expanded") !== "true" || !h.visible(panels[0])) {
    return { ok: false, problem: "clicking a question did not open its answer" };
  }
  buttons[0].click();
  if (buttons[0].getAttribute("aria-expanded") !== "false" || h.visible(panels[0])) {
    return { ok: false, problem: "clicking the question again did not close its answer" };
  }
  return { ok: true, checks: 3 };
}
