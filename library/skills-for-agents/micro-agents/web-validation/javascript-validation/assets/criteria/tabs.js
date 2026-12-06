// viewport: 1280
// The tabs are shown with only the first panel; choosing a tab shows its panel alone, and the arrow keys move
// between tabs.
async (h) => {
  const set = h.$("[data-np-tabs]");
  const tabs = set ? h.$$("[role=tab]", set) : [];
  if (tabs.length < 2) { return { ok: false, problem: "there are no tabs" }; }
  if (!h.visible(tabs[0])) { return { ok: false, problem: "the tabs are not shown" }; }
  const panel = (tab) => document.getElementById(tab.getAttribute("aria-controls"));
  if (!panel(tabs[0]) || !h.visible(panel(tabs[0])) || h.visible(panel(tabs[1]))) {
    return { ok: false, problem: "the first tab's panel is not the only one shown" };
  }
  tabs[1].click();
  if (tabs[1].getAttribute("aria-selected") !== "true" || !h.visible(panel(tabs[1])) || h.visible(panel(tabs[0]))) {
    return { ok: false, problem: "choosing the second tab did not show its panel alone" };
  }
  h.key(tabs[1], "ArrowLeft");
  if (tabs[0].getAttribute("aria-selected") !== "true" || document.activeElement !== tabs[0]) {
    return { ok: false, problem: "the left arrow key did not move to the first tab" };
  }
  return { ok: true, checks: 3 };
}
