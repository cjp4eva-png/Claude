/* One item icon, everywhere Compass names an item (block 11, section 11).

   The owner: "they need to have their ICONS WITH RARITY BORDER LIKE IN THE DROP
   TAB", and, asked where: "Wherever we name an item".

   The Drops tab had this control and nowhere else did.  It lives here now, and
   the Drops tab uses this one - moved, not copied, so the screens cannot drift
   apart the way the plan's words and the Command Center's once did.

   What it draws: the game's own picture in a small square, bordered in the
   rarity's colour.  A wallet currency shows its picture with no border, because
   a currency has no rarity.  A thing the API gives no picture for shows nothing
   at all - never an empty square.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  /* The rarity's own class, the same names the Drops tab has always used. */
  function rarityClass(rarity) {
    var said = String(rarity || "").toLowerCase();
    return said ? "r-" + said : "";
  }

  /* What a thing looks like, from whatever shape the payload uses.  Every
     screen sends the same three things under the same names; this is the one
     place that knows they can also arrive as item_id/id. */
  function of(thing) {
    var t = thing || {};
    var id = t.item_id;
    if (id === undefined || id === null) id = t.id;
    var money = !!t.currency || !!t.currency_id;
    // A currency is named on a screen like anything else, and is counted like
    // anything else: its key is its currency id, told apart from an item's by
    // the "c" in front of it (block 11, section 11).
    if ((id === undefined || id === null || id === "") && t.currency_id) id = "c" + t.currency_id;
    return { id: (id === undefined || id === null || id === "") ? null : id,
             icon: t.icon || "",
             rarity: money ? "" : (t.rarity || ""),
             currency: money };
  }

  /* The icon itself, or null when the game gives none: a name with no picture
     on record stands on its own. */
  function make(thing) {
    var look = of(thing);
    if (!look.icon) return null;
    var el = document.createElement("span");
    el.className = "gicon" + (look.currency ? " cur" : "")
                 + (rarityClass(look.rarity) ? " " + rarityClass(look.rarity) : "");
    el.style.backgroundImage = "url(" + look.icon + ")";
    if (look.id !== null) el.dataset.iconFor = String(look.id);
    el.setAttribute("aria-hidden", "true");
    return el;
  }

  /* ...and the same icon as markup, for the screens built as HTML strings. */
  function html(thing) {
    var look = of(thing);
    if (!look.icon) return "";
    var said = String(look.icon).replace(/&/g, "&amp;").replace(/"/g, "&quot;");
    return '<span class="gicon' + (look.currency ? " cur" : "")
      + (rarityClass(look.rarity) ? " " + rarityClass(look.rarity) : "")
      + '" aria-hidden="true"'
      + (look.id !== null ? ' data-icon-for="' + String(look.id).replace(/"/g, "") + '"' : "")
      + ' style="background-image:url(' + said + ')"></span>';
  }

  /* The icon in front of a name: called just before the name goes into the
     cell, so it lands immediately in front of it whatever else the cell already
     holds (a clock, a fold).  The cell is marked with the item it names, and
     that mark is what makes the promise countable: every place that names an
     item id carries data-item, and every one of those the game has a picture
     for carries the icon. */
  function before(cell, thing) {
    var look = of(thing);
    if (cell && look.id !== null) {
      if (look.currency) cell.dataset.currency = String(look.id);
      else cell.dataset.item = String(look.id);
    }
    var icon = make(thing);
    if (cell) {
      // A row with no picture keeps the picture's place, so the names in a
      // column all start at the same x (block 11.1, section 2).  The spacer
      // draws nothing at all - it is not an empty square.
      if (icon) {
        cell.appendChild(icon);
      } else {
        var gap = document.createElement("span");
        gap.className = "nopic";
        gap.setAttribute("aria-hidden", "true");
        cell.appendChild(gap);
      }
    }
    return icon;
  }

  /* The same, where the name is its own element in a row that is already
     built: the icon goes in front of it, and the name carries the mark. */
  function beside(nameEl, thing) {
    var look = of(thing);
    if (nameEl && look.id !== null) {
      if (look.currency) nameEl.dataset.currency = String(look.id);
      else nameEl.dataset.item = String(look.id);
    }
    var icon = make(thing);
    if (icon && nameEl && nameEl.parentNode) nameEl.parentNode.insertBefore(icon, nameEl);
    return icon;
  }

  window.compassIcon = { make: make, html: html, before: before, beside: beside, of: of,
                         rarityClass: rarityClass };
})();
