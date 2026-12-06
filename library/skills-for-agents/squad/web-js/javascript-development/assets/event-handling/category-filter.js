/* category-filter: the category buttons show only the products of one category; "All" shows every product. */
NovousPage.register("category-filter", function (NP) {
  NP.$$("[data-np-category-bar]").forEach(function (bar) {
    var section = document.getElementById(bar.getAttribute("data-np-category-bar"));
    if (!section) { return; }
    var chips = NP.$$("[data-np-category]", bar);
    var products = NP.$$("[data-np-category-of]", section);
    bar.hidden = false;
    chips.forEach(function (chip) {
      NP.on(chip, "click", function () {
        var wanted = chip.getAttribute("data-np-category");
        chips.forEach(function (other) { other.setAttribute("aria-pressed", other === chip ? "true" : "false"); });
        products.forEach(function (product) {
          product.hidden = wanted !== "" && product.getAttribute("data-np-category-of") !== wanted;
        });
      });
    });
  });
});
