/* One hover, for every name that opens more about itself (block 13, section 6g).

   His standing rule: a control used in more than one place is built once.  The
   one hover Compass had lives inside projects.js (the plan's "i"); this is the
   one the gem store uses first, and the one the others move onto later.

   A name is a button - so the mouse AND the keyboard open it - with its box
   beside it.  The box is fixed to the window, never to the row: a box inside a
   table could widen it, or be cut off by a panel that scrolls.  Where it goes
   is worked out when it opens: below the name where there is room, else above,
   and never past the window's edge.  Its words are written the first time it
   is asked for - by the list's own callback, which may ask the window for them
   - not for every row up front.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  function esc(text) {
    return String(text == null ? "" : text).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  /* A name with its hover, as markup: the button carries ``key`` for the callback. */
  function html(name, key, className) {
    return '<span class="hoverwrap"><button type="button" class="hovername' + (className ? " " + className : "") +
      '" data-hover="' + esc(key) + '">' + esc(name) + '</button><span class="hoverbox" role="tooltip"></span></span>';
  }

  function place(wrap) {
    var name = wrap.querySelector(".hovername"), box = wrap.querySelector(".hoverbox");
    if (!name || !box) return;
    var at = name.getBoundingClientRect();
    var width = box.offsetWidth || 480, height = box.offsetHeight || 200;
    var left = Math.max(8, Math.min(at.left, window.innerWidth - width - 8));
    // Below the name where it fits, else above it, else as low as the window
    // lets the whole box be seen.
    var top;
    if (at.bottom + 6 + height <= window.innerHeight - 8) top = at.bottom + 6;
    else if (at.top - 6 - height >= 8) top = at.top - 6 - height;
    else top = Math.max(8, window.innerHeight - height - 8);
    box.style.left = left + "px";
    box.style.top = top + "px";
  }

  /* One set of listeners for every hover inside ``holder``.  ``fill(key, box)``
     writes the box the first time; it may return a promise. */
  function watch(holder, fill) {
    function opening(event) {
      var wrap = event.target && event.target.closest ? event.target.closest(".hoverwrap") : null;
      if (!wrap || !holder.contains(wrap)) return;
      var name = wrap.querySelector(".hovername"), box = wrap.querySelector(".hoverbox");
      wrap.classList.add("open");
      if (box && !box.dataset.filled) {
        box.dataset.filled = "1";
        // A picture in the box changes its height when it arrives: placed again.
        box.addEventListener("load", function () { place(wrap); }, true);
        var said = fill(name.dataset.hover, box);
        if (said && typeof said.then === "function") said.then(function () { place(wrap); });
      }
      place(wrap);
    }
    function closing(event) {
      var wrap = event.target && event.target.closest ? event.target.closest(".hoverwrap") : null;
      if (!wrap) return;
      var next = event.relatedTarget;
      if (next && wrap.contains(next)) return;
      wrap.classList.remove("open");
    }
    holder.addEventListener("mouseover", opening);
    holder.addEventListener("focusin", opening);
    holder.addEventListener("mouseout", closing);
    holder.addEventListener("focusout", closing);
    holder.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      var wrap = event.target && event.target.closest ? event.target.closest(".hoverwrap") : null;
      if (wrap) wrap.classList.remove("open");
    });
  }

  window.compassHover = { html: html, watch: watch, place: place };
})();
