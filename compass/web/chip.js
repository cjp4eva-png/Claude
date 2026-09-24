/* One chip, everywhere a code is shown (block 4, section 3.6).

   The word "copy" beside a waypoint code is gone: the code itself is the button.
   Clicking it copies it and the chip says "copied" for two seconds, then shows
   the code again.  The same behaviour on the map, in the map's own window, on
   the Command Center and on Projects - one piece of code, so they cannot drift
   apart, and nothing sounds and nothing pops up.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  /* What it says while it is copied, and for how long.  The owner asked for two
     seconds: long enough to read, short enough that the code comes back before
     he looks again. */
  var SAID = "copied";
  var REFUSED = "press Ctrl+C";
  var FOR_MS = 2000;
  var REFUSED_MS = 2500;

  function say(el, words, ms) {
    // A chip with a label of its own - "copy" after a name on the Drops tab
    // (block 17, section 8) - goes back to its label, never to what it copied.
    var was = el.dataset.label || el.dataset.code || el.textContent;
    if (!el.dataset.label) el.dataset.code = was;
    el.textContent = words;
    el.classList.add("copied");
    if (el._chipTimer) clearTimeout(el._chipTimer);
    el._chipTimer = setTimeout(function () {
      el.textContent = was;
      el.classList.remove("copied");
      el._chipTimer = null;
    }, ms);
  }

  /* The clipboard itself.  It can refuse - no permission, no https, an old
     engine - so there is always a second way, and the caller is told which
     happened rather than left to assume it worked. */
  function write(text, done) {
    var code = String(text == null ? "" : text);
    var said = done || function () {};
    function fallback() {
      var box = document.createElement("textarea");
      box.value = code;
      box.setAttribute("readonly", "");
      box.style.position = "fixed";
      box.style.top = "-1000px";
      document.body.appendChild(box);
      box.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      document.body.removeChild(box);
      said(ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(code).then(function () { said(true); }, fallback);
    } else {
      fallback();
    }
  }

  /* A chip that shows a code: it copies, and it says so for two seconds. */
  function copy(el, text) {
    var code = String(text == null ? (el.dataset.code || el.textContent) : text);
    write(code, function (ok) { say(el, ok ? SAID : REFUSED, ok ? FOR_MS : REFUSED_MS); });
  }

  /* One chip element: the code, clickable, with its own listener.  With
     ``label`` it shows the label and copies the code - the Drops tab's "copy"
     after an item's name, which copies the name. */
  function make(code, options) {
    var settings = options || {};
    var el = document.createElement("button");
    el.type = "button";
    el.className = "wp" + (settings.className ? " " + settings.className : "");
    el.textContent = String(settings.label || code || "");
    if (settings.label) el.dataset.label = String(settings.label);
    el.dataset.code = String(code || "");
    el.dataset.chip = "1";
    el.title = settings.title || "click to copy";
    el.addEventListener("click", function (event) {
      event.stopPropagation();
      copy(el, el.dataset.code);
    });
    return el;
  }

  /* ...and the same chip as markup, for the screens built as HTML strings.
     The page's own delegated listener calls copy() when one is clicked. */
  function html(code, className) {
    var said = String(code || "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    return '<button type="button" class="wp' + (className ? " " + className : "")
      + '" data-chip="1" data-code="' + said + '" title="click to copy">' + said + "</button>";
  }

  window.compassChip = {
    make: make,
    html: html,
    copy: copy,
    write: write,
    SAID: SAID,
    FOR_MS: FOR_MS
  };
})();
