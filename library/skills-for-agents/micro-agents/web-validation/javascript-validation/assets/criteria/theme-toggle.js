// viewport: 1280
// The theme switch is shown; a press chooses the dark theme and changes the page's colours, a second press brings
// back the light theme.
async (h) => {
  const button = h.$("[data-np-theme-toggle]");
  if (!h.visible(button)) { return { ok: false, problem: "the theme switch is not shown" }; }
  const root = document.documentElement;
  const light = getComputedStyle(document.body).backgroundColor;
  button.click();
  await h.wait(50);
  if (root.getAttribute("data-theme") !== "dark") { return { ok: false, problem: "pressing the theme switch did not choose the dark theme" }; }
  if (button.getAttribute("aria-pressed") !== "true") { return { ok: false, problem: "the theme switch does not say it is pressed (aria-pressed)" }; }
  if (getComputedStyle(document.body).backgroundColor === light) { return { ok: false, problem: "the dark theme did not change the page's background colour" }; }
  button.click();
  await h.wait(50);
  if (root.getAttribute("data-theme") !== "light" || getComputedStyle(document.body).backgroundColor !== light) {
    return { ok: false, problem: "pressing the theme switch again did not bring back the light theme" };
  }
  return { ok: true, checks: 4 };
}
