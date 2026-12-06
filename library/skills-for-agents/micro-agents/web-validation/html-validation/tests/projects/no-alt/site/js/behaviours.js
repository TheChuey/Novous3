/* behaviours.js: the behaviours of the e-commerce page, each registered with NovousPage.register. Written by Novous (javascript-development) from design/spec.json. */

/* theme-toggle: the header's switch between the light and dark themes; the choice is remembered. */
NovousPage.register("theme-toggle", function (NP) {
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function current() {
    return root.getAttribute("data-theme") || (media && media.matches ? "dark" : "light");
  }
  NP.$$("[data-np-theme-toggle]").forEach(function (button) {
    function paint() { button.setAttribute("aria-pressed", current() === "dark" ? "true" : "false"); }
    button.hidden = false;
    paint();
    NP.on(button, "click", function () {
      var next = current() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      NP.store.set("theme", next);
      paint();
    });
    if (media && media.addEventListener) { media.addEventListener("change", paint); }
  });
});

/* nav-toggle: the menu button opens and closes the links (the header menu or the sidebar) on small screens. */
NovousPage.register("nav-toggle", function (NP) {
  NP.$$("[data-np-nav-toggle]").forEach(function (button) {
    var target = document.getElementById(button.getAttribute("aria-controls"));
    if (!target) { return; }
    function isOpen() { return button.getAttribute("aria-expanded") === "true"; }
    function set(open) {
      button.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) { target.setAttribute("data-open", ""); } else { target.removeAttribute("data-open"); }
    }
    button.hidden = false;
    NP.on(button, "click", function (event) {
      event.stopPropagation();
      set(!isOpen());
    });
    NP.on(document, "keydown", function (event) {
      if (event.key === "Escape" && isOpen()) { set(false); button.focus(); }
    });
    NP.on(document, "click", function (event) {
      if (isOpen() && !target.contains(event.target)) { set(false); }
    });
    NP.$$("a", target).forEach(function (link) {
      NP.on(link, "click", function () {
        NP.$$("a[aria-current]", target).forEach(function (other) { other.removeAttribute("aria-current"); });
        link.setAttribute("aria-current", "true");
        set(false);
      });
    });
  });
});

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

/* cart: "Add to cart" puts a product in the cart drawer; the header's count and the drawer's total follow,
   items can be removed, and the cart is kept in this browser for this page. There is no checkout. */
NovousPage.register("cart", function (NP) {
  var drawer = NP.$("[data-np-cart]");
  if (!drawer) { return; }
  var before = drawer.getAttribute("data-np-currency-before") || "";
  var after = drawer.getAttribute("data-np-currency-after") || "";
  var list = NP.$("[data-np-cart-items]", drawer);
  var total = NP.$("[data-np-cart-total]", drawer);
  var empty = NP.$("[data-np-cart-empty]", drawer);
  var closer = NP.$("[data-np-cart-close]", drawer);
  var counts = NP.$$("[data-np-cart-count]");
  var openers = NP.$$("[data-np-cart-open]");
  var buttons = NP.$$("[data-np-add]");
  var known = {};
  buttons.forEach(function (button) { known[button.getAttribute("data-np-add")] = true; });
  var storeKey = "cart:" + window.location.pathname;
  var items = [];
  try { items = JSON.parse(NP.store.get(storeKey) || "[]"); } catch (error) { items = []; }
  items = (Array.isArray(items) ? items : []).filter(function (item) {
    return item && known[item.id] && typeof item.name === "string" && typeof item.price === "number"
      && item.quantity >= 1 && item.quantity === Math.floor(item.quantity);
  });
  function money(value) { return before + value.toFixed(2) + (after ? " " + after : ""); }
  function save() { NP.store.set(storeKey, JSON.stringify(items)); }
  function render() {
    var sum = 0;
    var count = 0;
    list.textContent = "";
    items.forEach(function (item) {
      sum += item.price * item.quantity;
      count += item.quantity;
      var row = document.createElement("li");
      row.className = "np-cart-item";
      var name = document.createElement("span");
      name.className = "np-cart-item-name";
      name.textContent = item.name + (item.quantity > 1 ? " × " + item.quantity : "");
      var price = document.createElement("span");
      price.className = "np-cart-item-price";
      price.textContent = money(item.price * item.quantity);
      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "np-cart-remove";
      remove.textContent = "Remove";
      remove.setAttribute("aria-label", "Remove " + item.name);
      NP.on(remove, "click", function () {
        items = items.filter(function (other) { return other.id !== item.id; });
        save();
        render();
        closer.focus();
      });
      row.appendChild(name);
      row.appendChild(price);
      row.appendChild(remove);
      list.appendChild(row);
    });
    total.textContent = money(sum);
    empty.hidden = items.length > 0;
    counts.forEach(function (badge) { badge.textContent = String(count); });
  }
  function open() {
    drawer.hidden = false;
    openers.forEach(function (button) { button.setAttribute("aria-expanded", "true"); });
    closer.focus();
  }
  function close() {
    drawer.hidden = true;
    openers.forEach(function (button) { button.setAttribute("aria-expanded", "false"); });
    if (openers[0]) { openers[0].focus(); }
  }
  openers.forEach(function (button) {
    button.hidden = false;
    NP.on(button, "click", function () { if (drawer.hidden) { open(); } else { close(); } });
  });
  NP.on(closer, "click", close);
  NP.on(document, "keydown", function (event) { if (event.key === "Escape" && !drawer.hidden) { close(); } });
  buttons.forEach(function (button) {
    var label = button.firstChild;
    button.hidden = false;
    NP.on(button, "click", function () {
      var id = button.getAttribute("data-np-add");
      var found = items.filter(function (item) { return item.id === id; })[0];
      if (found) { found.quantity += 1; } else {
        items.push({ id: id, name: button.getAttribute("data-np-name"), price: Number(button.getAttribute("data-np-price")) || 0, quantity: 1 });
      }
      save();
      render();
      button.setAttribute("data-added", "");
      if (label && label.nodeType === 3) { label.nodeValue = "Added"; }
      window.setTimeout(function () {
        button.removeAttribute("data-added");
        if (label && label.nodeType === 3) { label.nodeValue = "Add to cart"; }
      }, 1200);
    });
  });
  render();
});
