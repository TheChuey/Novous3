// viewport: 1280
// Choosing a category shows only its products and marks the button; All shows every product again.
async (h) => {
  const bar = h.$("[data-np-category-bar]");
  if (!h.visible(bar)) { return { ok: false, problem: "the category buttons are not shown" }; }
  const section = document.getElementById(bar.getAttribute("data-np-category-bar"));
  if (!section) { return { ok: false, problem: "the category buttons filter no product grid" }; }
  const chips = h.$$("[data-np-category]", bar);
  const products = h.$$("[data-np-category-of]", section);
  const chip = chips.find((candidate) => candidate.getAttribute("data-np-category") !== "");
  const all = chips.find((candidate) => candidate.getAttribute("data-np-category") === "");
  if (!chip || !all) { return { ok: false, problem: "there is no category button, or no All button" }; }
  const wanted = chip.getAttribute("data-np-category");
  chip.click();
  const shown = products.filter((product) => h.visible(product));
  if (!shown.length || shown.some((product) => product.getAttribute("data-np-category-of") !== wanted)) {
    return { ok: false, problem: "choosing " + wanted + " did not show only its products" };
  }
  if (chip.getAttribute("aria-pressed") !== "true") { return { ok: false, problem: "the chosen category button is not marked (aria-pressed)" }; }
  all.click();
  if (products.some((product) => !h.visible(product))) { return { ok: false, problem: "All did not show every product again" }; }
  return { ok: true, checks: 3 };
}
