/* story-nav: the book shows one page at a time; Previous and Next, the arrow keys and links to a chapter turn
   the pages, and the progress line says where the reader is. */
NovousPage.register("story-nav", function (NP) {
  NP.$$("[data-np-story]").forEach(function (book) {
    var pages = NP.$$("[data-np-page]", book);
    var nav = NP.$("[data-np-story-nav]", book);
    if (pages.length < 2 || !nav) { return; }
    var previous = NP.$("[data-np-prev]", nav);
    var next = NP.$("[data-np-next]", nav);
    var progress = NP.$("[data-np-progress]", nav);
    var current = 0;
    function indexOf(hash) {
      var id = (hash || "").replace(/^#/, "");
      for (var number = 0; number < pages.length; number += 1) {
        if (id && pages[number].id === id) { return number; }
      }
      return -1;
    }
    function show(index, fromButton) {
      current = Math.max(0, Math.min(pages.length - 1, index));
      pages.forEach(function (page, number) {
        page.hidden = number !== current;
        if (number === current) { page.setAttribute("data-current", ""); } else { page.removeAttribute("data-current"); }
      });
      previous.disabled = current === 0;
      next.disabled = current === pages.length - 1;
      progress.textContent = "Page " + (current + 1) + " of " + pages.length;
      if (fromButton) {
        if (document.activeElement && document.activeElement.disabled) { (current === 0 ? next : previous).focus(); }
        if (book.getBoundingClientRect().top < 0) { book.scrollIntoView({ block: "start" }); }
      }
    }
    nav.hidden = false;
    NP.on(previous, "click", function () { show(current - 1, true); });
    NP.on(next, "click", function () { show(current + 1, true); });
    NP.on(document, "keydown", function (event) {
      var tag = (event.target && event.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || event.altKey || event.ctrlKey || event.metaKey) { return; }
      if (event.key === "ArrowRight") { show(current + 1, false); }
      if (event.key === "ArrowLeft") { show(current - 1, false); }
    });
    NP.on(window, "hashchange", function () {
      var index = indexOf(window.location.hash);
      if (index >= 0) { show(index, false); }
    });
    show(Math.max(indexOf(window.location.hash), 0), false);
  });
});
