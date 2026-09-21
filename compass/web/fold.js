/* One fold, for every list that opens and closes (block 13, section 6g).

   His standing rule: a control used in more than one place is built once.
   Compass has three folds of its own (app.js, market.js, projects.js); this is
   the one the gem store uses first, and the one the others move onto later.

   A fold is a title, its count or its words in the muted colour, and - only
   while it is open - what it holds.  What it holds is written when it opens,
   not before: the store has 2,036 things, and a closed fold costs nothing.
   One listener per list tells the list which fold opened or closed, so a list
   that is redrawn keeps the folds he opened.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  function esc(text) {
    return String(text == null ? "" : text).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  /* One fold as markup: { key, title, count, open, nested, body } - body is the
     markup inside, or a function that writes it, asked only when open. */
  function html(fold) {
    var open = !!fold.open;
    var body = "";
    if (open) body = typeof fold.body === "function" ? fold.body() : (fold.body || "");
    return '<details class="foldbox' + (fold.nested ? " nested" : "") + '" data-fold="' + esc(fold.key) + '"' +
      (open ? " open" : "") + '><summary><span class="ft">' + esc(fold.title) + '</span><span class="fc">' +
      esc(fold.count) + "</span></summary>" + body + "</details>";
  }

  /* One listener for every fold inside ``holder``: onToggle(key, open, element). */
  function watch(holder, onToggle) {
    holder.addEventListener("toggle", function (event) {
      var fold = event.target;
      if (!fold || fold.tagName !== "DETAILS" || !fold.dataset.fold) return;
      onToggle(fold.dataset.fold, fold.open, fold);
    }, true);
  }

  window.compassFold = { html: html, watch: watch };
})();
