/* The Market screen: where the opportunities are.

   Three boxes in the owner's order - his watch list, what is worth flipping
   now, and what changed in the gem store - and every word of them comes down
   in the payload, the way every other screen here works.

   Nothing on this screen sounds and nothing pops up.  It is a list to read
   when he sits down.

   The watch form lives here and is opened from one place: the Item screen's
   own "Watch this item" button.  There was a second door - a search pick while
   this screen was open - and the owner took it out on 15 September: the search
   box does one thing on every screen, and that thing is opening the item. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  var state = { open: false, data: null, form: null, timer: 0, showAll: {}, lights: "" };

  //: The three kinds of condition, as the menu says them.  The keys are the
  //  server's own names for them.
  var KINDS = [
    { key: "enough_buy_orders", label: "enough buy orders to sell a quantity above a price" },
    { key: "buy_orders_at_least", label: "buy orders at or above a price" },
    { key: "listings_at_most", label: "listings at or below a price" },
    { key: "over_my_cost", label: "above my average cost plus a margin" }
  ];

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  // Money the way every other screen writes it: the gold, silver and copper
  // each carry their own mark, so a column of them reads down.
  function money(copper) {
    var wrap = document.createDocumentFragment();
    var left = Math.abs(Math.round(copper || 0));
    var gold = Math.floor(left / 10000), silver = Math.floor((left % 10000) / 100), c = left % 100;
    function part(value, mark, pad) {
      wrap.appendChild(document.createTextNode(pad && value < 10 ? "0" + value : String(value)));
      wrap.appendChild(el("span", mark, mark));
    }
    if (copper < 0) wrap.appendChild(document.createTextNode("-"));
    if (gold) part(gold, "g", false);
    if (gold || silver) part(silver, "s", !!gold);
    part(c, "c", !!(gold || silver));
    return wrap;
  }

  function moneyText(copper) {
    var left = Math.abs(Math.round(copper || 0));
    var gold = Math.floor(left / 10000), silver = Math.floor((left % 10000) / 100), c = left % 100;
    var out = [];
    if (gold) out.push(gold + "g");
    if (gold || silver) out.push((gold && silver < 10 ? "0" : "") + silver + "s");
    out.push(((gold || silver) && c < 10 ? "0" : "") + c + "c");
    return out.join(" ");
  }

  function parseMoney(text) {
    var raw = (text || "").trim().toLowerCase().replace(/,/g, "");
    if (!raw) return null;
    if (/^\d+$/.test(raw)) return parseInt(raw, 10);
    var total = 0, m, re = /(\d+(?:\.\d+)?)\s*([gsc])/g, matched = false;
    while ((m = re.exec(raw))) { matched = true; total += parseFloat(m[1]) * { g: 10000, s: 100, c: 1 }[m[2]]; }
    if (!matched || raw.replace(/(\d+(?:\.\d+)?)\s*([gsc])\s*/g, "")) {
      throw new Error("write the price like 24s 50c, 1g 2s, or a number of copper");
    }
    return Math.round(total);
  }

  // ------------------------------------------------- the one menu control --
  // The current value on the face, one small menu, applies on click.  Opening
  // one closes any other; a click anywhere else closes it.
  var openMenu = null;
  function closeMenu() {
    if (!openMenu) return;
    if (openMenu.menu.parentNode) openMenu.menu.parentNode.removeChild(openMenu.menu);
    if (openMenu.scrim.parentNode) openMenu.scrim.parentNode.removeChild(openMenu.scrim);
    openMenu = null;
  }
  function menu(button, options) {
    button.addEventListener("click", function (e) {
      e.stopPropagation();
      var wasMine = openMenu && openMenu.button === button;
      closeMenu();
      if (wasMine) return;
      var box = el("div", "menu");
      options().forEach(function (o) {
        var row = el("button", "menu-item");
        row.type = "button";
        row.appendChild(el("span", "tick", o.chosen ? "✓" : ""));
        row.appendChild(el("span", "label", o.label));
        row.addEventListener("click", function (ev) { ev.stopPropagation(); closeMenu(); o.pick(); });
        box.appendChild(row);
      });
      var scrim = el("div", "scrim");
      scrim.addEventListener("click", closeMenu);
      document.body.appendChild(scrim);
      button.parentNode.appendChild(box);
      openMenu = { button: button, menu: box, scrim: scrim };
    });
    return button;
  }
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenu(); });

  // ------------------------------------------------------- the watch form --
  // In place, never a pop-up, and the same form from both doors.  It opens on
  // the depth condition pre-filled with what he holds, because that is the one
  // the other two cannot say; the other two are one click away on the menu.
  function watchForm(item, defaults, host, done) {
    defaults = defaults || {};
    var chosen = {
      kind: defaults.units && defaults.price ? "enough_buy_orders" : "buy_orders_at_least",
      price: defaults.price || null,
      units: defaults.units || null,
      margin: 10,
      price_from: defaults.price_from || ""
    };
    var form = el("div", "watchform");
    var head = el("div", "frow");
    head.appendChild(el("label", null, "Watch"));
    head.appendChild(el("span", "what", item.name || ("item " + item.id)));
    form.appendChild(head);

    var kindRow = el("div", "frow");
    kindRow.appendChild(el("label", null, "when"));
    var wrap = el("div", "menuwrap");
    var face = el("button", "btnish", "");
    face.type = "button";
    menu(face, function () {
      return KINDS.map(function (k) {
        return { label: k.label, chosen: k.key === chosen.kind,
                 pick: function () { chosen.kind = k.key; draw(); } };
      });
    });
    wrap.appendChild(face);
    kindRow.appendChild(wrap);
    form.appendChild(kindRow);

    var fields = el("div", "frow");
    form.appendChild(fields);
    var err = el("div", "err");
    form.appendChild(err);

    var buttons = el("div", "btns");
    var save = el("button", "btn", "Watch it");
    save.type = "button";
    var cancel = el("button", "btn quiet", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", function () { shut(); });
    buttons.appendChild(save);
    buttons.appendChild(cancel);
    form.appendChild(buttons);

    function box(label, value, note) {
      var holder = el("span", "fieldwrap");
      holder.appendChild(el("span", "flabel", label));
      var input = el("input", "fbox");
      input.type = "text";
      input.value = value === null || value === undefined ? "" : String(value);
      holder.appendChild(input);
      if (note) holder.appendChild(el("span", "fnote", note));
      fields.appendChild(holder);
      return input;
    }

    var priceBox = null, unitsBox = null, marginBox = null;
    function draw() {
      var words = KINDS.filter(function (k) { return k.key === chosen.kind; })[0];
      face.textContent = (words ? words.label : "") + " ▾";
      fields.innerHTML = "";
      priceBox = unitsBox = marginBox = null;
      if (chosen.kind === "enough_buy_orders") {
        unitsBox = box("how many to sell", chosen.units,
                       defaults.count_note || (defaults.units ? COUNT_IS : ""));
        priceBox = box("above", chosen.price === null ? "" : moneyText(chosen.price),
                       defaults.price_from || "");
      } else if (chosen.kind === "over_my_cost") {
        marginBox = box("per cent above your average cost", chosen.margin,
                        defaults.average ? "you paid " + moneyText(defaults.average) : "");
      } else {
        priceBox = box(chosen.kind === "buy_orders_at_least" ? "buy orders at or above"
                                                            : "listings at or below",
                       chosen.price === null ? "" : moneyText(chosen.price), "");
      }
    }
    draw();

    function shut() {
      if (form.parentNode) form.parentNode.removeChild(form);
      state.form = null;
      if (done) done(false);
    }

    save.addEventListener("click", function () {
      err.textContent = "";
      var body = { item_id: item.id, kind: chosen.kind, price_from: chosen.price_from };
      try {
        if (priceBox) body.price = parseMoney(priceBox.value);
        if (unitsBox) body.units = parseInt((unitsBox.value || "").replace(/,/g, ""), 10);
        if (marginBox) body.margin = parseFloat(marginBox.value);
      } catch (e) { err.textContent = e.message; return; }
      if (priceBox && !body.price) { err.textContent = "A price is needed, in gold, silver and copper."; return; }
      if (unitsBox && !(body.units > 0)) { err.textContent = "How many to sell is needed, and it has to be more than nothing."; return; }
      fetch("/api/watch", { method: "POST", headers: { "Content-Type": "application/json" },
                            body: JSON.stringify(body) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j.error) { err.textContent = j.error; return; }
          if (form.parentNode) form.parentNode.removeChild(form);
          state.form = null;
          if (done) done(true);
          if (state.open) load();
        })
        .catch(function () { err.textContent = "the local server did not answer"; });
    });

    if (state.form && state.form.parentNode) state.form.parentNode.removeChild(state.form);
    state.form = form;
    host.appendChild(form);
    return form;
  }

  // ----------------------------------------------------------- the boxes --
  function cell(column, row, box) {
    var holder = el("span", "m-cell m-" + column.key);
    var value = row[column.key];
    if (column.key === "item") {
      if (row.tag) holder.appendChild(el("span", "tag", row.tag));
      // The one shared control, the same square and border the Drops tab has
      // always drawn (block 11, section 11).
      window.compassIcon.before(holder, row);
      holder.appendChild(el("span", row.rarity ? "rarity-" + row.rarity : null, value || ""));
      return holder;
    }
    if (column.key === "now") {
      if (value) holder.appendChild(el("span", "chip " + (row.met ? "met" : "notyet"), value));
      return holder;
    }
    if (column.key === "check" && value) {
      holder.appendChild(checkNow(row.item_id, value));
      return holder;
    }
    if (column.key === "remove" && value) {
      var button = el("button", "linkish", value);
      button.type = "button";
      button.addEventListener("click", function () { askToRemove(holder, row, box); });
      holder.appendChild(button);
      return holder;
    }
    if (column.money && value !== null && value !== undefined && value !== "") {
      holder.appendChild(money(value));
      if (row[column.key + "_note"]) {
        holder.appendChild(document.createTextNode(" "));
        holder.appendChild(el("span", "muted", row[column.key + "_note"]));
      }
      return holder;
    }
    holder.textContent = value === null || value === undefined ? "" : String(value);
    return holder;
  }

  // Two requests to the game for one item, at the moment he asks.  The answer
  // is the window's own: nothing is written to the recorder's archive, and it
  // is kept only until the next sweep overtakes it.
  function checkNow(itemId, words) {
    var button = el("button", "linkish", words);
    button.type = "button";
    button.addEventListener("click", function () {
      var said = button.textContent;
      button.textContent = "reading…";
      button.disabled = true;
      fetch("/api/check-now", { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ item_id: itemId }) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j && j.ok) { load(); return; }
          // A read that did not happen keeps the figures it had and says why,
          // in place: an empty row would be worse than an old one.
          button.disabled = false;
          button.textContent = said;
          var line = button.parentNode;
          if (line) {
            var note = el("div", "checkfailed", (j && (j.problem || j.error)) || "the API did not answer");
            line.appendChild(note);
          }
        })
        .catch(function () {
          button.disabled = false;
          button.textContent = said;
        });
    });
    return button;
  }

  // In place, never a pop-up: a dialog over the list hides the row he is
  // deciding about.
  function askToRemove(holder, row, box) {
    holder.innerHTML = "";
    holder.appendChild(el("span", "asks", box.remove_asks || "Remove?"));
    var yes = el("button", "linkish", "Yes");
    yes.type = "button";
    yes.addEventListener("click", function () {
      fetch("/api/watch/remove", { method: "POST", headers: { "Content-Type": "application/json" },
                                   body: JSON.stringify({ id: row.id }) })
        .then(function () { load(); });
    });
    var no = el("button", "linkish", "No");
    no.type = "button";
    no.addEventListener("click", function () { load(); });
    holder.appendChild(yes);
    holder.appendChild(no);
  }

  function rowNode(box, row) {
    var line = el("div", "mrow" + (row.tone ? " " + row.tone : ""));
    box.columns.forEach(function (column) { line.appendChild(cell(column, row, box)); });
    return line;
  }

  function boxNode(box) {
    var panel = el("div", "panel");
    panel.id = "market-" + box.key;
    var head = el("div", "panel-head");
    head.appendChild(el("h2", null, box.title));
    head.appendChild(el("div", "subline", box.subline));
    panel.appendChild(head);
    if (box.key === "watch") panel.appendChild(el("div", "formhost"));
    if (box.columns && box.columns.length) {
      var heading = el("div", "mrow head");
      box.columns.forEach(function (column) {
        heading.appendChild(el("span", "m-cell m-" + column.key, column.label));
      });
      panel.appendChild(heading);
    }
    // Ten rows, and the rest behind his own "show".  Every row is already here:
    // showing them is opening a fold, not another question to the server.
    var shown = box.shown || (box.rows || []).length;
    var all = box.rows || [];
    var wide = !!state.showAll[box.key];
    (wide ? all : all.slice(0, shown)).forEach(function (row) {
      panel.appendChild(rowNode(box, row));
    });
    if (box.empty) panel.appendChild(el("div", "empty", box.empty));
    if (box.more && !wide) {
      var fold = el("button", "fold", box.more_words || (box.more + " more"));
      fold.type = "button";
      fold.addEventListener("click", function () {
        state.showAll[box.key] = true;
        render(state.data);
      });
      panel.appendChild(fold);
    }
    if (box.note) panel.appendChild(el("div", "footnote", box.note));
    return panel;
  }

  function render(data) {
    state.data = data;
    $("market-intro").textContent = data.intro || "";
    var boxes = $("market-boxes");
    boxes.innerHTML = "";
    (data.boxes || []).forEach(function (box) { boxes.appendChild(boxNode(box)); });
  }

  // While a box is still being worked out the screen comes back at once with
  // the boxes that are ready and asks again in a moment.  It never sits on a
  // blank: the flips gate is a few seconds after each sweep.
  function askAgainSoon() {
    if (state.timer) window.clearTimeout(state.timer);
    state.timer = window.setTimeout(function () { state.timer = 0; load(); }, 2000);
  }

  function load() {
    return fetch("/api/market").then(function (r) { return r.json(); }).then(function (j) {
      if (!state.open) return;
      if (j.error) { $("market-intro").textContent = j.error; return; }
      render(j);
      if ((j.boxes || []).some(function (b) { return b.working; })) askAgainSoon();
    }).catch(function () {});
  }

  // Safe to sell is what he holds, less what he has held back, less what his
  // projects have claimed.  While the plans are being worked out again the
  // count stands on the last claims worked out and says so; until any have been
  // worked out at all there is no count, and it says that instead of offering
  // everything he holds (block 7, section 4).
  var COUNT_IS = "your safe-to-sell count";
  var COUNT_OLDER = "your safe-to-sell count · from the claims as they were, being worked out again";
  var COUNT_NONE = "your projects have not been planned yet, so there is no count yet";

  function defaultsFrom(payload) {
    var cost = (payload.position_tab || {}).cost || {};
    var committed = (payload.position_tab || {}).committed || {};
    var none = payload.safe_to_sell === null || payload.safe_to_sell === undefined;
    return { units: none ? 0 : payload.safe_to_sell, price: cost.break_even || null,
             average: cost.average || null,
             count_note: none ? COUNT_NONE : (committed.reserved_older ? COUNT_OLDER : COUNT_IS),
             price_from: cost.break_even ? "your break-even" : "" };
  }

  // The first door: the button beside the Item screen's price tiles.  It opens
  // for the item on screen, whichever screen asked.
  function openFormForItem(payload, host, done) {
    closeForm();
    return watchForm(payload.item, defaultsFrom(payload), host, done);
  }

  // ...and closing it is the Item screen's business too: opening another item
  // takes the form off the page and gives the button back (block 10, section 5).
  function closeForm() {
    if (state.form && state.form.parentNode) state.form.parentNode.removeChild(state.form);
    state.form = null;
  }

  // ``lights`` is a box key: the Command Center's quiet line opens this screen
  // straight at the box its half is about, and marks it for a moment so he can
  // see which one he was sent to.
  function open(lights) {
    state.lights = typeof lights === "string" ? lights : "";
    window.compassScreens.show("market");
    load().then(function () {
      if (!state.lights) return;
      var box = $("market-" + state.lights);
      state.lights = "";
      if (!box) return;
      box.classList.add("lit");
      box.scrollIntoView({ block: "start" });
      window.setTimeout(function () { box.classList.remove("lit"); }, 2500);
    });
  }

  // Told by the one function that decides which screen is shown, so what this
  // module thinks it is doing cannot drift from what is on the page.
  function shown(name) { state.open = name === "market"; }

  $("nav-market").addEventListener("click", function () { open(); });
  window.compassMarket = { open: open, shown: shown, reload: load,
                           openFormForItem: openFormForItem, closeForm: closeForm };
})();
