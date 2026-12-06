// viewport: 1280
// Adding a product twice makes the count 2 and the total twice its price; the cart button opens the drawer,
// Remove empties it, and Escape closes it.
async (h) => {
  const add = h.$("[data-np-add]");
  if (!h.visible(add)) { return { ok: false, problem: "no Add to cart button is shown" }; }
  const count = h.$("[data-np-cart-count]");
  const opener = h.$("[data-np-cart-open]");
  const drawer = h.$("[data-np-cart]");
  if (!count || !opener || !drawer) { return { ok: false, problem: "the cart button, its count or the cart drawer is missing" }; }
  if (!h.visible(opener)) { return { ok: false, problem: "the cart button is not shown" }; }
  add.click();
  add.click();
  if (h.text(count) !== "2") { return { ok: false, problem: "adding a product twice made the count " + h.text(count) + ", not 2" }; }
  const price = Number(add.getAttribute("data-np-price"));
  const total = h.text(h.$("[data-np-cart-total]", drawer));
  if (!total.includes((price * 2).toFixed(2))) { return { ok: false, problem: "the cart total is " + total + ", not twice the price " + price.toFixed(2) }; }
  opener.click();
  if (!h.visible(drawer) || opener.getAttribute("aria-expanded") !== "true") { return { ok: false, problem: "the cart button did not open the cart" }; }
  const remove = h.$("[data-np-cart-items] button", drawer);
  if (!remove) { return { ok: false, problem: "the cart lists no item with a Remove button" }; }
  remove.click();
  if (h.text(count) !== "0") { return { ok: false, problem: "removing the item did not empty the cart" }; }
  h.key(document.body, "Escape");
  if (h.visible(drawer)) { return { ok: false, problem: "Escape did not close the cart" }; }
  return { ok: true, checks: 6 };
}
