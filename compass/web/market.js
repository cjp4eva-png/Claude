/* The Market screen: where the opportunities are.

   Three boxes in the owner's order - his watch list, what is worth flipping
   now, and what changed in the gem store - and every word of them comes down
   in the payload, the way every other screen here works.

   Nothing on this screen sounds and nothing pops up.  It is a list to read
   when he sits down. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  var state = { open: false, data: null };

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

  function cell(column, row) {
    var box = el("span", "m-cell m-" + column.key);
    var value = row[column.key];
    if (column.money && value !== null && value !== undefined && value !== "") {
      box.appendChild(money(value));
      if (row[column.key + "_note"]) {
        box.appendChild(document.createTextNode(" "));
        box.appendChild(el("span", "muted", row[column.key + "_note"]));
      }
      return box;
    }
    box.textContent = value === null || value === undefined ? "" : String(value);
    return box;
  }

  function rowNode(box, row) {
    var line = el("div", "mrow" + (row.tone ? " " + row.tone : ""));
    box.columns.forEach(function (column) { line.appendChild(cell(column, row)); });
    return line;
  }

  function boxNode(box) {
    var panel = el("div", "panel");
    panel.id = "market-" + box.key;
    var head = el("div", "panel-head");
    head.appendChild(el("h2", null, box.title));
    head.appendChild(el("div", "subline", box.subline));
    panel.appendChild(head);
    if (box.columns && box.columns.length) {
      var heading = el("div", "mrow head");
      box.columns.forEach(function (column) {
        heading.appendChild(el("span", "m-cell m-" + column.key, column.label));
      });
      panel.appendChild(heading);
    }
    (box.rows || []).forEach(function (row) { panel.appendChild(rowNode(box, row)); });
    if (box.empty) panel.appendChild(el("div", "empty", box.empty));
    if (box.more) panel.appendChild(el("div", "fold", box.more_words || (box.more + " more")));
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

  function load() {
    fetch("/api/market").then(function (r) { return r.json(); }).then(function (j) {
      if (!state.open) return;
      if (j.error) { $("market-intro").textContent = j.error; return; }
      render(j);
    }).catch(function () {});
  }

  function open() {
    state.open = true;
    ["item", "projects", "command", "welcome", "settings", "drops"].forEach(function (id) {
      var box = $(id);
      if (box) box.hidden = true;
    });
    if (window.compassAlerts) window.compassAlerts.show(false);
    if (window.compassCommand) window.compassCommand.show(false);
    if (window.compassDrops) window.compassDrops.show(false);
    var me = $("market");
    if (me) me.hidden = false;
    ["nav-command", "nav-item", "nav-projects", "nav-settings", "nav-drops"].forEach(function (id) {
      var b = $(id);
      if (b) b.classList.remove("on");
    });
    $("nav-market").classList.add("on");
    document.title = "Market - GW2 Compass";
    load();
  }

  function show(on) {
    var me = $("market");
    if (me) me.hidden = !on;
    state.open = !!on;
  }

  $("nav-market").addEventListener("click", open);
  window.compassMarket = { open: open, show: show, reload: load };
})();
