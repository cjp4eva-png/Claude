/* The Drops tab.

   Everything Black Box recorded, newest first, in the words of the owner's
   board of 2026-09-13.  Every word comes down in the payload; this arranges
   them and never writes one of its own. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, day: "", filter: "", open: false };

  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) { return r.json(); });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function clicky(cls, text, onClick, title) {
    var b = el("button", cls, text);
    b.type = "button";
    if (title) b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }
  // Gold the way every other screen writes it: the same three coins, or a dash
  // when nobody priced the thing.  Never a nought for unknown.
  function money(copper) {
    if (copper === null || copper === undefined) return "";
    var neg = copper < 0, n = Math.abs(copper);
    var g = Math.floor(n / 10000), s = Math.floor((n % 10000) / 100), c = n % 100;
    var out = g ? g.toLocaleString() + "g " + String(s).padStart(2, "0") + "s " + String(c).padStart(2, "0") + "c"
      : s ? s + "s " + String(c).padStart(2, "0") + "c" : c + "c";
    return (neg ? "-" : "") + out;
  }

  function load() {
    var q = [];
    if (state.day) q.push("day=" + encodeURIComponent(state.day));
    if (state.filter) q.push("filter=" + encodeURIComponent(state.filter));
    return api("/api/drops" + (q.length ? "?" + q.join("&") : "")).then(function (d) {
      state.data = d;
      state.day = d.day;
      state.filter = (d.filters.filter(function (f) { return f.on; })[0] || {}).key || "all";
      render(d);
      return d;
    });
  }

  function render(d) {
    $("drops-title").textContent = d.title;
    $("drops-sub").textContent = d.subline;
    var bar = $("drops-filters");
    bar.innerHTML = "";
    d.filters.forEach(function (f) {
      bar.appendChild(clicky("btnish" + (f.on ? " on" : ""), f.label, function () {
        state.filter = f.key;
        load();
      }, "show only these"));
    });
    bar.appendChild(el("span", "spacer"));
    bar.appendChild(el("span", "muted", d.count));

    var head = $("drops-head");
    head.innerHTML = "";
    d.columns.forEach(function (c) { head.appendChild(el("span", "d-" + c.key, c.label)); });

    var body = $("drops-rows");
    body.innerHTML = "";
    if (d.none) { body.appendChild(el("div", "empty", d.none)); return; }
    if (!d.rows.length) { body.appendChild(el("div", "empty", "nothing under this filter " + (d.day_words || ""))); return; }
    d.rows.forEach(function (r) { body.appendChild(rowOf(d, r)); });

    var foot = $("drops-earlier");
    foot.innerHTML = "";
    (d.earlier || []).forEach(function (e) {
      var line = el("div", "day");
      line.appendChild(el("span", null, e.words + " · "));
      line.appendChild(clicky("linkish", e.show, function () { state.day = e.day; load(); },
                              "read that day"));
      foot.appendChild(line);
    });
  }

  function rowOf(d, r) {
    // A move is greyed and says so.  It is in the feed, it is not a drop, and
    // hiding it would be Compass deciding what he may see.
    var row = el("div", "drow" + (r.moved ? " moved" : ""));
    row.appendChild(el("span", "d-time", r.time));
    var icon = el("span", "d-icon" + (r.currency ? "" : " r-" + (r.rarity || "Basic").toLowerCase()));
    if (r.icon) icon.style.backgroundImage = "url(" + r.icon + ")";
    row.appendChild(icon);
    var what = el("span", "d-what");
    var name = el("span", r.currency ? "" : "r-" + (r.rarity || "Basic").toLowerCase() + "-text", r.name);
    if (r.item_id) {
      what.appendChild(clicky("linkish", r.name, function () {
        window.location.href = "/item/" + r.item_id;
      }, "open this item"));
      what.firstChild.className = "linkish r-" + (r.rarity || "Basic").toLowerCase() + "-text";
    } else {
      what.appendChild(name);
    }
    if (r.moved) what.appendChild(el("span", "muted", " · " + d.moved_says));
    if (r.waiting) what.appendChild(el("span", "unconf", " · " + r.waiting));
    row.appendChild(what);
    row.appendChild(el("span", "d-qty", (r.quantity > 0 ? "+" : "") + r.quantity.toLocaleString()));
    row.appendChild(el("span", "d-worth" + (r.worth === null ? " muted" : ""),
                       r.worth === null ? r.worth_text : money(r.worth)));
    row.appendChild(el("span", "d-from muted", r["from"]));
    row.appendChild(el("span", "d-who muted", r.who));
    return row;
  }

  function open() {
    state.open = true;
    ["item", "projects", "command", "welcome", "settings"].forEach(function (id) {
      var box = $(id);
      if (box) box.hidden = true;
    });
    var me = $("drops");
    if (window.compassAlerts) window.compassAlerts.show(false);
    if (me) me.hidden = false;
    ["nav-command", "nav-item", "nav-projects", "nav-settings"].forEach(function (id) {
      var b = $(id);
      if (b) b.classList.remove("on");
    });
    $("nav-drops").classList.add("on");
    document.title = "Drops - GW2 Compass";
    load();
  }

  function show(on) {
    var me = $("drops");
    if (me) me.hidden = !on;
    state.open = !!on;
  }

  $("nav-drops").addEventListener("click", open);
  window.compassDrops = { open: open, show: show, reload: load };
})();
