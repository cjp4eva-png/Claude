/* One search box, for every list that is searched (block 13, section 6g).

   His standing rule: a control used in more than one place is built once.
   Compass has three pickers of its own; this is the box the gem store uses
   first, and the one the others move onto later.

   It searches as he types - every letter - and says nothing of its own: the
   list it searches counts what matches.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  /* { placeholder, value, label, onInput(text) } -> the box. */
  function make(options) {
    var settings = options || {};
    var box = document.createElement("input");
    box.type = "search";
    box.className = "searchbox";
    box.placeholder = settings.placeholder || "";
    box.autocomplete = "off";
    box.spellcheck = false;
    box.value = settings.value || "";
    box.setAttribute("aria-label", settings.label || settings.placeholder || "search");
    box.addEventListener("input", function () {
      if (settings.onInput) settings.onInput(box.value);
    });
    return box;
  }

  /* Does ``name`` hold ``text`` anywhere, whatever the case? */
  function holds(name, text) {
    var wanted = String(text || "").trim().toLowerCase();
    return !wanted || String(name || "").toLowerCase().indexOf(wanted) >= 0;
  }

  window.compassSearch = { make: make, holds: holds };
})();
