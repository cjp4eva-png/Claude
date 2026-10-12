/* The Market screen, and his watch list.

   The Market: what is worth flipping now, every word of it in the payload, the
   way every other screen here works.  Nothing on it sounds and nothing pops
   up: it is a list to read when he sits down.  The gem store went to a tab of
   its own (block 13), and his watch list to the Item tab (block 34, section 5).

   His watch list lives here too, drawn on the Item tab: its resting content
   with no item open (the watches picture, sheet A1), folded to one line under
   the Item screen with one open (sheet A2).  And the watch form, opened from the
   Item screen's own "Watch this item" and from the Settings tab's "add another
   watch".  There was a door from a search pick while the Market was open - the
   owner took it out on 15 September: the search box does one thing on every
   screen, and that thing is opening the item. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  var state = { open: false, data: null, form: null, timer: 0, showAll: {}, lights: "" };

  // The watch form's words - the four kinds as the menu says them, the boxes'
  // labels, the heading - come down with the item's payload (``watch_form``,
  // compass/screens/watches.py), in the picture's words (block 34, section 4).

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  // Every amount is the one shared display, compass/web/money.js: coins in a
  // cell, and the sentences drawn here put through its one pass (block 14,
  // section 3).  The Market wrote "4g52s07c", letters in coloured spans.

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
  // In place, never a pop-up, and the same form from both doors - the Item
  // screen's "Watch this item" and the Settings tab's "add another watch".  It
  // opens with NO kind chosen (block 34, section 4; the watches picture, sheet
  // D1): the heading, the "when" menu open on the four plain wordings under
  // "choose one", no boxes and no "Watch it" until one is picked, only Cancel.
  // It used to open on the depth kind pre-filled with what he holds, and that
  // pre-fill set his one watch of 19 September on the wrong kind ("it made me set
  // the wrong option").  A picked kind shows its boxes: the second kind's (a
  // listing at or under a price) EMPTY - his break-even is never carried into it
  // (sheet D2); the others
  // keep the pre-fill where it is right, the fourth what he holds and his
  // break-even, as before.
  function watchForm(item, defaults, host, done, words) {
    defaults = defaults || {};
    words = words || {};
    var kinds = words.kinds || [];
    var chosen = { kind: null, price: null, units: defaults.units || null, margin: 10 };
    // A price he typed himself is kept if he changes the kind; the break-even
    // Compass filled in is not his, and goes nowhere it was not asked for.
    var typed = false;
    var form = el("div", "watchform");
    var head = el("div", "frow");
    head.appendChild(el("span", "what", String(words.heading || "").replace("{item}", item.name || ("item " + item.id))));
    form.appendChild(head);

    var kindRow = el("div", "frow");
    kindRow.appendChild(el("label", null, words.when));
    var wrap = el("div", "menuwrap");
    var face = el("button", "btnish", "");
    face.type = "button";
    menu(face, function () {
      return kinds.map(function (k) {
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
    var save = el("button", "btn", words.save);
    save.type = "button";
    var cancel = el("button", "btn quiet", words.cancel);
    cancel.type = "button";
    cancel.addEventListener("click", function () { shut(); });
    buttons.appendChild(cancel);
    form.appendChild(buttons);

    function box(label, value, note, keep) {
      var holder = el("span", "fieldwrap");
      holder.appendChild(el("span", "flabel", label));
      var input = el("input", "fbox");
      input.type = "text";
      input.value = value === null || value === undefined ? "" : String(value);
      input.setAttribute("aria-label", label);
      if (keep) input.addEventListener("input", function () { keep(input.value); });
      holder.appendChild(input);
      if (note) holder.appendChild(el("span", "fnote", note));
      fields.appendChild(holder);
      return input;
    }

    // A price is typed in the three boxes every screen types money in (block
    // 12, section 3b).  ``copper`` is what they open with: what he typed, or the
    // pre-fill of a kind that takes one, or nothing.
    function priceBoxes(label, copper, note) {
      var holder = el("span", "fieldwrap");
      holder.appendChild(el("span", "flabel", label));
      var boxes = window.compassMoney.make({
        copper: copper, label: label,
        onChange: function (said) { chosen.price = said; typed = true; }
      });
      holder.appendChild(boxes);
      if (note) holder.appendChild(el("span", "fnote", note));
      fields.appendChild(holder);
      return boxes;
    }

    // The break-even Compass worked out, for a kind that is right to open on it -
    // and said so beside the boxes, so a figure it filled in is never read as his.
    function filled() { return typed ? chosen.price : (defaults.price || null); }
    function filledNote() { return !typed && defaults.price ? (defaults.price_from || "") : ""; }

    var priceBox = null, unitsBox = null, marginBox = null;
    function draw() {
      var said = kinds.filter(function (k) { return k.key === chosen.kind; })[0];
      face.textContent = (said ? said.label : words.choose) + " ▾";
      fields.innerHTML = "";
      // With nothing chosen the open menu hangs in the room the boxes will take,
      // so it covers nothing (the picture's own layout).
      fields.className = chosen.kind ? "frow" : "formgap";
      priceBox = unitsBox = marginBox = null;
      if (!chosen.kind) {
        if (save.parentNode) buttons.removeChild(save);
        return;
      }
      if (!save.parentNode) buttons.insertBefore(save, cancel);
      if (chosen.kind === "enough_buy_orders") {
        unitsBox = box(words.how_many, chosen.units,
                       defaults.count_note || (defaults.units ? COUNT_IS : ""),
                       function (v) { chosen.units = v; });
        priceBox = priceBoxes(words.at_least, filled(), filledNote());
      } else if (chosen.kind === "over_my_cost") {
        marginBox = box(words.percent, chosen.margin,
                        defaults.average ? String(words.you_paid || "").replace("{money}", window.compassMoney.words(defaults.average)) : "",
                        function (v) { chosen.margin = v; });
      } else if (chosen.kind === "buy_orders_at_least") {
        priceBox = priceBoxes(words.at_least, filled(), filledNote());
      } else {
        // The second kind: empty, never his break-even (sheet D2).
        priceBox = priceBoxes(words.at_most, typed ? chosen.price : null, "");
      }
      window.compassMoney.coinsIn(fields);
    }
    draw();

    function shut() {
      closeMenu();
      if (form.parentNode) form.parentNode.removeChild(form);
      state.form = null;
      if (done) done(false);
    }

    save.addEventListener("click", function () {
      err.textContent = "";
      if (!chosen.kind) return;
      var body = { item_id: item.id, kind: chosen.kind };
      try {
        if (priceBox) body.price = window.compassMoney.read(priceBox);
        if (unitsBox) body.units = parseInt((unitsBox.value || "").replace(/,/g, ""), 10);
        if (marginBox) body.margin = parseFloat(marginBox.value);
      } catch (e) { err.textContent = e.message; return; }
      if (priceBox && !body.price) { err.textContent = words.no_price; return; }
      if (unitsBox && !(body.units > 0)) { err.textContent = words.no_quantity; return; }
      // Where the price came from, kept with the row: his break-even only while the
      // boxes still hold what Compass filled in.
      body.price_from = priceBox && !typed && defaults.price && body.price === defaults.price &&
                        chosen.kind !== "listings_at_most" ? (defaults.price_from || "") : "";
      fetch("/api/watch", { method: "POST", headers: { "Content-Type": "application/json" },
                            body: JSON.stringify(body) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j.error) { err.textContent = j.error; return; }
          closeMenu();
          if (form.parentNode) form.parentNode.removeChild(form);
          state.form = null;
          if (done) done(true);
          if (state.open) load();
          loadList();
        })
        .catch(function () { err.textContent = "the local server did not answer"; });
    });

    if (state.form && state.form.parentNode) state.form.parentNode.removeChild(state.form);
    state.form = form;
    host.appendChild(form);
    // The "when" menu comes first, open (sheet D1).
    if (!chosen.kind && kinds.length) face.click();
    return form;
  }

  // ----------------------------------------------------------- the boxes --
  function cell(column, row, box) {
    var holder = el("span", "m-cell m-" + column.key);
    var value = row[column.key];
    // A figure with something to add says it on its hover: the flips row's "you
    // could do" when the book is recorded to its top levels (block 18, section 2).
    if (row[column.key + "_hover"]) holder.title = row[column.key + "_hover"];
    if (column.key === "item") {
      if (row.tag) holder.appendChild(el("span", "tag", row.tag));
      // The one shared control, the same square and border the Drops tab has
      // always drawn (block 11, section 11).
      window.compassIcon.before(holder, row);
      holder.appendChild(el("span", row.rarity ? "rarity-" + row.rarity : null, value || ""));
      return holder;
    }
    if (column.key === "now") {
      // A watch he switched off says so in its own tone (block 34, section 5).
      if (value) holder.appendChild(el("span", "chip " + (row.tone === "off" ? "off" : row.met ? "met" : "notyet"), value));
      return holder;
    }
    if (column.key === "check" && value) {
      holder.appendChild(checkNow(row.item_id, value, box.reload || load));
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
      holder.appendChild(window.compassMoney.coins(value));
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
  function checkNow(itemId, words, after) {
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
          if (j && j.ok) { (after || load)(); return; }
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
        .then(function () { (box.reload || load)(); });
    });
    var no = el("button", "linkish", "No");
    no.type = "button";
    no.addEventListener("click", function () { (box.reload || load)(); });
    holder.appendChild(yes);
    holder.appendChild(no);
  }

  function rowNode(box, row) {
    var line = el("div", "mrow" + (row.tone ? " " + row.tone : ""));
    box.columns.forEach(function (column) { line.appendChild(cell(column, row, box)); });
    return line;
  }

  // --------------------------------------------- the flips table's controls --
  // Block 12, section 3; the page he tried and approved (the block-11 picture,
  // page 5).  Any head sorts, a second click turns it round; two boxes filter;
  // one button puts it back the way it arrives.  Sorting and the boxes work on
  // every row that passes today, not only the ten on the screen.  His sort and his
  // boxes outlive a redraw after a sweep and another tab, and are remembered on
  // this PC when the window is closed and opened again.
  var FLIPS_KEPT = "compass.flips";

  // The choice between fast and slow flips is remembered with them (block 15,
  // section 3a); "Compass's order, no boxes" leaves it alone.
  function flipsAsKept() {
    var none = { sort: null, down: true, roi: null, each: null, option: "fast" };
    try {
      var raw = window.localStorage.getItem(FLIPS_KEPT);
      if (!raw) return none;
      var said = JSON.parse(raw);
      return { sort: typeof said.sort === "string" ? said.sort : null, down: said.down !== false,
               roi: typeof said.roi === "number" ? said.roi : null,
               each: typeof said.each === "number" ? said.each : null,
               option: said.option === "slow" ? "slow" : "fast" };
    } catch (e) { return none; }
  }

  function keepFlips() {
    try { window.localStorage.setItem(FLIPS_KEPT, JSON.stringify(state.flips)); } catch (e) { /* kept for this visit only */ }
  }

  state.flips = flipsAsKept();

  //: What each head sorts by: the row's own number where its words are text.
  var SORT_BY = { item: "item", buy: "buy", sell: "sell", each: "each", roi: "roi",
                  aday: "aday_n", aweek: "aweek_n", could: "could_n", tied: "tied" };

  function sortValue(row, key) {
    var value = row[SORT_BY[key] || key];
    return value === null || value === undefined ? (key === "item" ? "" : -Infinity) : value;
  }

  function flipsPassing(box) {
    var f = state.flips, rows = (box.rows || []).slice();
    rows = rows.filter(function (row) {
      if (f.roi !== null && !((row.roi || 0) >= f.roi)) return false;
      if (f.each !== null && !((row.each || 0) >= f.each)) return false;
      return true;
    });
    if (f.sort && SORT_BY[f.sort]) {
      rows.sort(function (a, b) {
        var x = sortValue(a, f.sort), y = sortValue(b, f.sort);
        var d = typeof x === "string" ? String(x).localeCompare(String(y)) : x - y;
        if (d === 0) d = (a.item || "").localeCompare(b.item || "");
        return f.down ? -d : d;
      });
    }
    return rows;
  }

  function sortBy(key) {
    if (state.flips.sort === key) state.flips.down = !state.flips.down;
    else { state.flips.sort = key; state.flips.down = key !== "item"; }
    keepFlips();
  }

  function flipsHead(box, redraw) {
    var words = box.controls || {};
    var heading = el("div", "mrow head");
    box.columns.forEach(function (column) {
      var cellNode = el("span", "m-cell m-" + column.key);
      if (!column.label) { heading.appendChild(cellNode); return; }
      function head(key, label) {
        var button = el("button", "sorthead" + (state.flips.sort === key ? " sorted" : ""), label);
        button.type = "button";
        button.dataset.sort = key;
        if (state.flips.sort === key) button.appendChild(el("span", "sortmark", state.flips.down ? " ▾" : " ▴"));
        button.addEventListener("click", function () { sortBy(key); redraw(); });
        return button;
      }
      cellNode.appendChild(head(column.key, column.label));
      if (column.key === "each") {
        cellNode.appendChild(document.createTextNode(" · "));
        cellNode.appendChild(head("roi", words.percent || "%"));
      }
      heading.appendChild(cellNode);
    });
    return heading;
  }

  function flipsLine(box, passing) {
    var words = box.controls || {}, f = state.flips;
    var count = (box.rows || []).length.toLocaleString();
    // The slow option's own line: "{count} slow flips today, none of them on the
    // fast list", then the box and sort clauses as today (block 15, section 3c).
    var said = box.key === "slow" ? (words.slow_passed || "{count} slow flips today").replace("{count}", count)
      : (words.passed || "{count} pass today").replace("{count}", count);
    if (f.roi !== null || f.each !== null) {
      said += " · " + (words.clear || "{count} clear your boxes").replace("{count}", passing.length.toLocaleString());
      if (f.each !== null) said += " " + (words.clear_each || "").replace("{money}", window.compassMoney.words(f.each));
    }
    if (f.sort) {
      var what = f.sort === "roi" ? (words.percent_words || "% return")
        : ((box.columns || []).filter(function (c) { return c.key === f.sort; })[0] || {}).label || f.sort;
      var way = f.sort === "item" ? (f.down ? words.z_to_a : words.a_to_z)
        : (f.down ? words.highest : words.lowest);
      said += " · " + (words.sorted || "sorted by {what}, {way}").replace("{what}", what).replace("{way}", way || "");
    }
    return said;
  }

  function flipsControls(box, redraw) {
    var words = box.controls || {};
    var bar = el("div", "flipbar");
    // The choice first: "show  fast flips  slow flips", the pressed one in the
    // accent like every pressed control (block 15, section 3a).
    bar.appendChild(el("span", "muted", words.show || "show"));
    ["fast", "slow"].forEach(function (option) {
      var button = el("button", "opt" + (state.flips.option === option ? " on" : ""), words[option] || option);
      button.type = "button";
      button.dataset.option = option;
      button.setAttribute("aria-pressed", state.flips.option === option ? "true" : "false");
      button.addEventListener("click", function () {
        if (state.flips.option === option) return;
        state.flips.option = option;
        state.showAll.flips = false;
        keepFlips();
        render(state.data);
      });
      bar.appendChild(button);
    });
    bar.appendChild(el("span", "gapx"));
    bar.appendChild(el("span", "muted", words.roi_before));
    var roi = el("input", "roibox");
    roi.type = "number";
    roi.min = "0";
    roi.step = "1";
    roi.inputMode = "numeric";
    roi.setAttribute("aria-label", words.roi_before + " " + words.roi_after);
    roi.value = state.flips.roi === null ? "" : String(state.flips.roi);
    roi.addEventListener("input", function () {
      var said = parseFloat(roi.value);
      state.flips.roi = roi.value.trim() === "" || isNaN(said) ? null : said;
      keepFlips();
      redraw();
    });
    bar.appendChild(roi);
    bar.appendChild(el("span", "muted", words.roi_after));
    bar.appendChild(el("span", "gapx"));
    bar.appendChild(el("span", "muted", words.each_before));
    // Money is typed in three boxes, by the one control (block 12, section 3b).
    bar.appendChild(window.compassMoney.make({
      copper: state.flips.each, label: words.each_before + " " + words.each_after,
      onChange: function (copper) { state.flips.each = copper || null; keepFlips(); redraw(); }
    }));
    bar.appendChild(el("span", "muted", words.each_after));
    bar.appendChild(el("span", "gapx"));
    var reset = el("button", "linkish", words.reset);
    reset.type = "button";
    reset.addEventListener("click", function () {
      state.flips = { sort: null, down: true, roi: null, each: null, option: state.flips.option };
      state.showAll.flips = false;
      keepFlips();
      render(state.data);
    });
    bar.appendChild(reset);
    return bar;
  }

  function flipsTable(box, host) {
    var words = box.controls || {};
    function redraw() { flipsTable(box, host); }
    host.innerHTML = "";
    host.appendChild(flipsHead(box, redraw));
    var passing = flipsPassing(box);
    var shown = box.shown || 10;
    var wide = !!state.showAll.flips;
    (wide ? passing : passing.slice(0, shown)).forEach(function (row) {
      host.appendChild(rowNode(box, row));
    });
    if (!passing.length && (box.rows || []).length) host.appendChild(el("div", "empty", words.none_clear));
    if (passing.length > shown) {
      var fold = el("button", "fold", wide ? words.fewer
        : (words.more || "{count} more").replace("{count}", (passing.length - shown).toLocaleString()));
      fold.type = "button";
      fold.addEventListener("click", function () { state.showAll.flips = !wide; redraw(); });
      host.appendChild(fold);
    }
    host.appendChild(el("div", "flipsline muted", flipsLine(box, passing)));
    window.compassMoney.coinsIn(host);
  }

  function boxNode(box) {
    var panel = el("div", "panel");
    panel.id = "market-" + box.key;
    var head = el("div", "panel-head");
    head.appendChild(el("h2", null, box.title));
    var sub = el("div", "subline", box.subline);
    head.appendChild(sub);
    panel.appendChild(head);
    if (box.key === "flips" && box.columns && box.columns.length && box.controls) {
      // The slow option in the same table (block 15, section 3): its rows come
      // on demand, about 12,000 of them, and are kept for this pair of sweeps.
      if (state.flips.option === "slow") {
        var slow = slowBoxFor(data_stamp());
        if (slow === null) {
          var waiting = el("div", "fliptable");
          panel.appendChild(flipsControls(box, function () { render(state.data); }));
          panel.appendChild(waiting);
          panel.appendChild(el("div", "empty", box.controls.working || (state.slowWorking || "")));
          return panel;
        }
        box = slow;
        // The slow list's own line: its "as of 14:05, being worked out again"
        // while its walk runs again, whatever the fast list says (block 23, 2).
        sub.textContent = box.subline;
      }
      var host = el("div", "fliptable");
      panel.appendChild(flipsControls(box, function () { flipsTable(box, host); }));
      panel.appendChild(host);
      flipsTable(box, host);
      if (box.empty) panel.appendChild(el("div", "empty", box.empty));
      if (box.note) panel.appendChild(el("div", "footnote", box.note));
      return panel;
    }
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

  // The stamp of the pair of sweeps the screen rests on: the slow rows fetched
  // for it are good until it changes.
  function data_stamp() {
    var d = state.data || {};
    return String(d.prices_at || "") + "|" + String(d.book_at || "");
  }

  // The slow rows for this pair of sweeps, or null while they are being asked
  // for (once); the panel is drawn again when they arrive.
  function slowBoxFor(stamp) {
    var held = state.slow && state.slow.stamp === stamp ? state.slow : null;
    // A list kept while its walk runs again is shown, and asked for again until
    // the new one is in (block 23, section 2).
    if (held && held.box && !held.box.again) return held.box;
    if (held && held.asking) return held.box || null;
    state.slow = { stamp: stamp, asking: true, box: held ? held.box : null };
    fetch("/api/market/slow").then(function (r) { return r.json(); }).then(function (box) {
      if (!state.slow || state.slow.stamp !== stamp) return;
      if (box.working) {
        state.slowWorking = box.empty || "";
        state.slow.asking = false;
        if (state.open) askAgainSoon();
        return;
      }
      state.slow = { stamp: stamp, asking: false, box: box };
      if (box.again && state.open) askAgainSoon();
      if (state.open && state.flips.option === "slow") render(state.data);
    }).catch(function () { if (state.slow) state.slow.asking = false; });
    return held ? held.box : null;
  }

  function render(data) {
    state.data = data;
    state.stamp = data.stamp || state.stamp || "";
    $("market-intro").textContent = data.intro || "";
    var boxes = $("market-boxes");
    boxes.innerHTML = "";
    (data.boxes || []).forEach(function (box) { boxes.appendChild(boxNode(box)); });
    window.compassMoney.coinsIn($("market"));
  }

  // While a box is still being worked out the screen comes back at once with
  // the boxes that are ready and asks again in a moment.  It never sits on a
  // blank: the flips gate is a few seconds after each sweep.  A box served from
  // its kept list while that list is worked out again ("again") is asked for
  // too, until the new one is in; with both lists in, nothing asks (block 23, 2).
  function askAgainSoon() {
    if (state.timer) window.clearTimeout(state.timer);
    state.timer = window.setTimeout(function () { state.timer = 0; load(); }, 2000);
  }

  // Only the newest answer is drawn (block 56, section 2: the Command Center's Finding 9, the same here): the Market
  // asks again after a watch added and a row removed - every ask carries a number, and an answer to an older one is
  // dropped, so a late answer never puts back a row he took off.
  var asked = 0;
  function load() {
    var mine = ++asked;
    return fetch("/api/market").then(function (r) { return r.json(); }).then(function (j) {
      if (mine !== asked) return;                  // a newer ask was made since: its answer is the one drawn
      if (!state.open) return;
      if (j.error) { $("market-intro").textContent = j.error; return; }
      render(j);
      if ((j.boxes || []).some(function (b) { return b.working || b.again; })) askAgainSoon();
    }).catch(function () {});
  }

  // ------------------------------------------------ his watch list, Item tab --
  // Block 34, section 5 (his "A it is" and "yes and yes" of 29 September; the
  // watches picture, sheets A1 and A2): the list is the Item tab's resting
  // content, and with an item opened it folds to one line under the Item
  // screen - the product's own fold - opening in place with the same rows.
  // Every row as the Market's rows were drawn, and under each its sound.
  var list = { data: null, stamp: "", open: false, lights: false };

  function listRows(host, data) {
    var box = { columns: data.columns, remove_asks: data.remove_asks, reload: loadList };
    var head = el("div", "mrow head");
    data.columns.forEach(function (column) { head.appendChild(el("span", "m-cell m-" + column.key, column.label)); });
    host.appendChild(head);
    (data.rows || []).forEach(function (row) {
      host.appendChild(rowNode(box, row));
      host.appendChild(el("div", "wsound muted", row.sound_line));
    });
    if (data.empty) host.appendChild(el("div", "empty", data.empty));
  }

  function drawRest(data) {
    var panel = $("item-watch");
    if (!panel) return;
    panel.innerHTML = "";
    var head = el("div", "panel-head");
    head.appendChild(el("h2", null, data.title));
    head.appendChild(el("div", "subline", data.subline));
    panel.appendChild(head);
    listRows(panel, data);
    window.compassMoney.coinsIn(panel);
  }

  function foldCount(data) { return data.count_words + " · " + (list.open ? data.hide : data.show); }

  function drawFold(data) {
    var panel = $("item-watch-fold");
    if (!panel) return;
    panel.innerHTML = window.compassFold.html({ key: "watch", title: data.fold_title, count: foldCount(data),
                                                open: list.open });
    if (list.open) fillFold(panel.querySelector("details"), data);
    if (!panel.dataset.told) {
      panel.dataset.told = "1";
      window.compassFold.watch(panel, function (key, open, fold) {
        list.open = open;
        var data = list.data;
        if (!data) return;
        fold.querySelector(".fc").textContent = foldCount(data);
        Array.prototype.forEach.call(fold.querySelectorAll(".mrow, .wsound, .subline, .empty"), function (n) {
          n.parentNode.removeChild(n);
        });
        if (open) fillFold(fold, data);
      });
    }
  }

  function fillFold(fold, data) {
    fold.appendChild(el("div", "subline muted", data.subline));
    listRows(fold, data);
    window.compassMoney.coinsIn(fold);
  }

  // The same for his watch list on the Item tab (block 56, section 2): asked again after a watch added or removed.
  var listAsked = 0;
  function loadList() {
    var mine = ++listAsked;
    return fetch("/api/watches", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (j) {
      if (mine !== listAsked) return;              // a newer ask was made since: its answer is the one drawn
      if (j.error) {
        // The data still loading: said in place, and asked again in a moment.
        var said = j.error === "loading" ? (j.stage || "") : j.error;
        [$("item-watch"), $("item-watch-fold")].forEach(function (panel) {
          if (panel) { panel.innerHTML = ""; panel.appendChild(el("div", "empty", said)); }
        });
        window.setTimeout(showList, 2000);
        return;
      }
      list.data = j;
      list.stamp = j.stamp || "";
      drawRest(j);
      drawFold(j);
      if (list.lights) {
        list.lights = false;
        var box = $("item-watch");
        if (box) {
          box.classList.add("lit");
          box.scrollIntoView({ block: "start" });
          window.setTimeout(function () { box.classList.remove("lit"); }, 2500);
        }
      }
    }).catch(function () {});
  }

  // Drawn again only when its stamp moved (block 15, section 4a): a read landed, his list changed,
  // or he asked for a read of one item.
  function showList() {
    return window.compassStamps.whenMoved("watches", list.data ? list.stamp : "", loadList);
  }

  // The Command Center's watch part opens the Item tab resting on the list, and marks it for a
  // moment (block 34, section 5).
  function openWatchList() {
    list.lights = true;
    window.compassScreens.show("welcome");
    return loadList();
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
    return watchForm(payload.item, defaultsFrom(payload), host, done, payload.watch_form);
  }

  // ...and closing it is the Item screen's business too: opening another item
  // takes the form off the page and gives the button back (block 10, section 5).
  function closeForm() {
    // The menu it opened with goes with it, and the scrim that closes the menu.
    closeMenu();
    if (state.form && state.form.parentNode) state.form.parentNode.removeChild(state.form);
    state.form = null;
  }

  // ``lights`` is a box key: the Command Center's quiet line opens this screen
  // straight at the box its half is about, and marks it for a moment so he can
  // see which one he was sent to.
  function open(lights) {
    state.lights = typeof lights === "string" ? lights : "";
    window.compassScreens.show("market");
    function light() {
      if (!state.lights) return;
      var box = $("market-" + state.lights);
      state.lights = "";
      if (!box) return;
      box.classList.add("lit");
      box.scrollIntoView({ block: "start" });
      window.setTimeout(function () { box.classList.remove("lit"); }, 2500);
    }
    // Drawn again only when a sweep, the fold or his watch list moved (block 15, 4a).
    window.compassStamps.whenMoved("market", state.data ? state.stamp : "",
                                   function () { return load().then(light); }, light);
  }

  // Told by the one function that decides which screen is shown, so what this
  // module thinks it is doing cannot drift from what is on the page.  The Item
  // tab, resting or with an item open, carries his watch list.
  function shown(name) {
    state.open = name === "market";
    if ((name === "welcome" || name === "item") && !list.lights) showList();
  }

  $("nav-market").addEventListener("click", function () { open(); });
  window.compassMarket = { open: open, shown: shown, reload: load, watchList: loadList,
                           openWatchList: openWatchList,
                           openFormForItem: openFormForItem, closeForm: closeForm };
})();
