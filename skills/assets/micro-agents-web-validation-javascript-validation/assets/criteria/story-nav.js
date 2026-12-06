// viewport: 1280
// The book starts on its first page alone; Next and Previous, and the arrow keys, turn the pages, the progress
// line follows, and the buttons stop at the first and last pages.
async (h) => {
  const book = h.$("[data-np-story]");
  const pages = book ? h.$$("[data-np-page]", book) : [];
  if (pages.length < 2) { return { ok: false, problem: "the book has fewer than two pages" }; }
  const nav = h.$("[data-np-story-nav]", book);
  if (!h.visible(nav)) { return { ok: false, problem: "the page buttons are not shown" }; }
  const shown = () => pages.filter((page) => h.visible(page));
  const progress = h.$("[data-np-progress]", nav);
  const next = h.$("[data-np-next]", nav);
  const previous = h.$("[data-np-prev]", nav);
  if (shown().length !== 1 || shown()[0] !== pages[0]) { return { ok: false, problem: "the book does not start on its first page alone" }; }
  if (!previous.disabled) { return { ok: false, problem: "Previous is not disabled on the first page" }; }
  next.click();
  if (shown().length !== 1 || shown()[0] !== pages[1]) { return { ok: false, problem: "Next did not turn to the second page" }; }
  if (!/\b2\b/.test(h.text(progress))) { return { ok: false, problem: "the progress line did not follow the page: " + h.text(progress) }; }
  h.key(document.body, "ArrowLeft");
  if (shown()[0] !== pages[0]) { return { ok: false, problem: "the left arrow key did not turn back a page" }; }
  h.key(document.body, "ArrowRight");
  if (shown()[0] !== pages[1]) { return { ok: false, problem: "the right arrow key did not turn the page" }; }
  for (let turn = 0; turn < pages.length; turn += 1) { next.click(); }
  if (shown()[0] !== pages[pages.length - 1] || !next.disabled) { return { ok: false, problem: "Next does not stop on the last page" }; }
  return { ok: true, checks: 6 };
}
