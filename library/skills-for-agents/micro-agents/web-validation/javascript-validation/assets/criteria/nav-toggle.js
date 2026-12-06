// viewport: 375
// On a small screen the links are folded away behind the menu button; the button opens them and says so,
// and Escape closes them again.
async (h) => {
  const button = h.$("[data-np-nav-toggle]");
  if (!h.visible(button)) { return { ok: false, problem: "the menu button is not shown on a small screen" }; }
  const target = document.getElementById(button.getAttribute("aria-controls"));
  if (!target) { return { ok: false, problem: "the menu button controls no element (aria-controls)" }; }
  const link = target.querySelector("a");
  if (!link) { return { ok: false, problem: "the menu holds no links" }; }
  if (h.visible(link)) { return { ok: false, problem: "the links are shown before the menu is opened" }; }
  button.click();
  await h.wait(350);
  if (button.getAttribute("aria-expanded") !== "true") { return { ok: false, problem: "the menu button does not say the menu is open (aria-expanded)" }; }
  if (!h.visible(link)) { return { ok: false, problem: "opening the menu did not show the links" }; }
  h.key(document.body, "Escape");
  await h.wait(350);
  if (button.getAttribute("aria-expanded") !== "false") { return { ok: false, problem: "Escape did not close the menu" }; }
  if (h.visible(link)) { return { ok: false, problem: "closing the menu did not hide the links" }; }
  return { ok: true, checks: 5 };
}
