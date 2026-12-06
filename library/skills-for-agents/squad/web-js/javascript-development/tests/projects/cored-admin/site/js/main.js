/* main.js: the page's DOM helpers and the start of each behaviour it needs.
   Written by Novous (javascript-development) from design/spec.json; behaviours.js registers the behaviours. */
(function () {
  "use strict";
  var root = document.documentElement;
  var registry = {};
  var WANTED = ["theme-toggle", "nav-toggle", "tabs", "table-sort", "table-filter", "form-validate"];

  function list(nodes) { return Array.prototype.slice.call(nodes); }

  var NP = window.NovousPage = {
    /* behaviours.js calls register(name, start); start(NP) runs once the page has loaded. */
    register: function (name, start) { registry[name] = start; },
    $: function (selector, scope) { return (scope || document).querySelector(selector); },
    $$: function (selector, scope) { return list((scope || document).querySelectorAll(selector)); },
    on: function (target, type, handler, options) { if (target) { target.addEventListener(type, handler, options || false); } },
    /* the browser's storage, if it allows it; a page works the same without it */
    store: {
      get: function (key) { try { return window.localStorage.getItem("novous:" + key); } catch (error) { return null; } },
      set: function (key, value) { try { window.localStorage.setItem("novous:" + key, value); } catch (error) { /* private mode */ } }
    },
    started: [],
    failed: []
  };

  root.classList.add("np-js");
  var theme = NP.store.get("theme");
  if (theme === "dark" || theme === "light") { root.setAttribute("data-theme", theme); }

  function start() {
    WANTED.forEach(function (name) {
      if (typeof registry[name] !== "function") {
        NP.failed.push(name);
        console.error("Novous page: the behaviour " + name + " is not in behaviours.js");
        return;
      }
      try {
        registry[name](NP);
        NP.started.push(name);
      } catch (error) {
        NP.failed.push(name);
        console.error("Novous page: the behaviour " + name + " did not start: " + error.message);
      }
    });
    /* settle the page's styles first, so rules that wait for data-np-started (a sliding sidebar) do not animate
       the page's first state */
    void root.offsetWidth;
    root.setAttribute("data-np-started", NP.started.join(" "));
  }

  /* main.js and behaviours.js are deferred and run in order, while the document is already "interactive": wait
     for DOMContentLoaded, so every behaviour has registered first (load is the fallback for a late start). */
  var begun = false;
  function begin() { if (!begun) { begun = true; start(); } }
  if (document.readyState === "complete") { window.setTimeout(begin, 0); } else {
    document.addEventListener("DOMContentLoaded", begin);
    window.addEventListener("load", begin);
  }
}());
