/* The Drops tab.

   Everything Black Box recorded plus our own trading-post trades, newest
   first, in the words of the owner's boards of 2026-09-13 and 2026-09-14.
   Every word comes down in the payload; this arranges them and never writes
   one of its own.

   Four controls: a date range, a kind, a search and a floor on worth.  They
   all go up in the same request, so what comes back has already had all four
   applied and the counts are of what is on screen. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, since: "", until: "", filter: "", search: "", worth: 0,
                datesSet: false, typing: null, open: false,
                // Which days he has opened out past the newest fifty; forgotten
                // whenever a new answer arrives, like every other fold.
                showAllDays: {} };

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
  // Gold the way every other screen writes it: the same three coins, or nothing
  // at all when nobody priced the thing.  Never a nought for unknown.
  function money(copper) {
    if (copper === null || copper === undefined) return "";
    var neg = copper < 0, n = Math.abs(copper);
    var g = Math.floor(n / 10000), s = Math.floor((n % 10000) / 100), c = n % 100;
    var out = g ? g.toLocaleString() + "g " + String(s).padStart(2, "0") + "s " + String(c).padStart(2, "0") + "c"
      : s ? s + "s " + String(c).padStart(2, "0") + "c" : c + "c";
    return (neg ? "-" : "") + out;
  }
  // Three boxes, the way he types a price everywhere else in the game.
  function coins(copper) {
    var n = Math.max(0, copper || 0);
    return { g: Math.floor(n / 10000), s: Math.floor((n % 10000) / 100), c: n % 100 };
  }

  function load() {
    var q = [];
    if (state.since) q.push("from=" + encodeURIComponent(state.since));
    if (state.until) q.push("to=" + encodeURIComponent(state.until));
    if (state.filter) q.push("filter=" + encodeURIComponent(state.filter));
    if (state.search) q.push("q=" + encodeURIComponent(state.search));
    if (state.worth) q.push("worth=" + state.worth);
    if (state.datesSet) q.push("dates=set");
    return api("/api/drops" + (q.length ? "?" + q.join("&") : "")).then(function (d) {
      state.data = d;
      state.showAllDays = {};          // a new answer, a new day: folded again
      state.since = d.since;
      state.until = d.until;
      state.filter = d.which || "all";
      render(d);
      return d;
    });
  }

  // The search runs as he types, a beat behind, so a long word is one request.
  function later(fn) {
    if (state.typing) window.clearTimeout(state.typing);
    state.typing = window.setTimeout(fn, 250);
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

    renderControls(d);

    var head = $("drops-head");
    head.innerHTML = "";
    d.columns.forEach(function (c) { head.appendChild(el("span", "d-" + c.key, c.label)); });

    var body = $("drops-rows");
    body.innerHTML = "";
    // What is missing is said ABOVE what is here, never instead of it: with
    // Black Box unreachable the payload still held thirteen of his own
    // trading-post rows, and the screen used to throw all thirteen away.
    if (d.none) body.appendChild(el("div", "empty", d.none));
    if (d.empty) { body.appendChild(el("div", "empty", d.empty)); return; }
    // Grouped by day, each day with its own heading and its own counts, and the
    // newest fifty of it on the screen with the shared fold under them: a day of
    // his holds hundreds of rows, and no list in Compass scrolls for hundreds
    // (block 5, section 5).
    (d.days || []).forEach(function (one) {
      if (!one.rows.length) return;
      body.appendChild(el("div", "dayhead", one.heading));
      var first = state.showAllDays[one.day] ? one.rows.length : (one.at_first || one.rows.length);
      one.rows.slice(0, first).forEach(function (r) { body.appendChild(rowOf(d, r)); });
      if (one.more && !state.showAllDays[one.day]) {
        var fold = el("button", "fold", one.more_words);
        fold.type = "button";
        fold.addEventListener("click", function () {
          state.showAllDays[one.day] = true;
          render(d);
        });
        body.appendChild(fold);
      }
    });
  }

  function renderControls(d) {
    var box = $("drops-controls");
    if (!box) return;
    box.innerHTML = "";

    [["since", d.from_label], ["until", d.to_label]].forEach(function (pair) {
      box.appendChild(el("span", "muted", pair[1]));
      var picker = el("input", "datebox");
      picker.type = "date";
      picker.value = d[pair[0]] || "";
      picker.setAttribute("aria-label", pair[1]);
      picker.addEventListener("change", function () {
        state[pair[0]] = picker.value;
        // Once he has set a date himself, a search stays inside it.
        state.datesSet = true;
        load();
      });
      box.appendChild(picker);
    });

    var find = el("input", "searchbox");
    find.type = "search";
    find.placeholder = d.search_label;
    find.value = d.search || "";
    find.setAttribute("aria-label", d.search_label);
    find.addEventListener("input", function () {
      later(function () { state.search = find.value.trim(); load(); });
    });
    box.appendChild(find);
    if (d.searched) box.appendChild(el("span", "muted", d.searched));

    box.appendChild(el("span", "spacer"));
    box.appendChild(el("span", "muted", d.worth_label));
    var c = coins(d.at_least);
    var boxes = {};
    ["g", "s", "c"].forEach(function (unit) {
      var one = el("input", "coinbox");
      one.type = "number";
      one.min = "0";
      one.value = c[unit];
      one.setAttribute("aria-label", d.worth_label + " " + unit);
      boxes[unit] = one;
      one.addEventListener("change", function () {
        state.worth = (parseInt(boxes.g.value, 10) || 0) * 10000 +
                      (parseInt(boxes.s.value, 10) || 0) * 100 + (parseInt(boxes.c.value, 10) || 0);
        load();
      });
      box.appendChild(one);
      box.appendChild(el("span", "muted", unit));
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
    // Ours, not Black Box's: the one thing that says whose record a row is.
    if (r.record) what.appendChild(el("span", "ours", " · " + r.record));
    row.appendChild(what);
    row.appendChild(el("span", "d-qty", (r.quantity > 0 ? "+" : "") + r.quantity.toLocaleString()));
    row.appendChild(el("span", "d-worth" + (r.worth === null ? " muted" : ""),
                       r.worth === null ? r.worth_text : money(r.worth)));
    row.appendChild(el("span", "d-from muted", r["from"]));
    row.appendChild(el("span", "d-who muted", r.who));
    return row;
  }

  function open() {
    window.compassScreens.show("drops");
    load();
  }

  // Told by the one function that decides which screen is shown.
  function shown(name) { state.open = name === "drops"; }

  $("nav-drops").addEventListener("click", open);
  window.compassDrops = { open: open, shown: shown, reload: load };
})();
