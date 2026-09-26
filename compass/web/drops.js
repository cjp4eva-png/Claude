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
                // The tick box "use these dates" (block 24, section 7): off when the
                // tab opens - today, and a search across every recorded day; ticked,
                // the two boxes rule the range.  Kept on a return to the tab.
                useDates: false, typing: null, open: false, controls: null, searchedFor: "",
                // How many rows of each day are on the screen: the newest 300, and
                // 300 more at each press of the fold; forgotten whenever a new day
                // or filter arrives, like every other fold.
                shownOf: {},
                // Which question the page asked last: an older answer that lands
                // after a newer one is dropped (block 24, found by section 7's truths:
                // "from" moved to 17 September asked for nine days, "to" a second
                // later for one, and the nine, slower, landed last and were drawn).
                asked: 0,
                // The live feed (block 10, section 9): the newest row this page
                // holds, the keys it has already drawn, and the timer that asks
                // for what has landed since.  Nothing polls unless this PC is
                // where Black Box is writing and this tab is the one showing.
                newest: "", keys: {}, ticking: 0,
                // The timer that asks again while the window is still reading its data.
                again: 0,
                // The question on its way, called off when a newer one is asked.
                calling: null };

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
  // Every amount is the one shared display, compass/web/money.js: coins, and
  // where nothing priced the thing the server's own words, muted - never a
  // nought for unknown (block 14, section 3).

  function load() {
    var q = [];
    // The dates go up only while the tick box is ticked.
    if (state.useDates && state.since) q.push("from=" + encodeURIComponent(state.since));
    if (state.useDates && state.until) q.push("to=" + encodeURIComponent(state.until));
    if (state.filter) q.push("filter=" + encodeURIComponent(state.filter));
    if (state.search) q.push("q=" + encodeURIComponent(state.search));
    if (state.worth) q.push("worth=" + state.worth);
    if (state.useDates) q.push("dates=set");
    var mine = ++state.asked;
    // The question before this one is called off (block 26, section 1): its answer
    // would be dropped anyway, and a search across every day held one of the page's
    // six connections to the window for minutes - each Enter, each date another -
    // until nothing else the page asked could get through.
    if (state.calling) state.calling.abort();
    var calling = typeof AbortController === "function" ? new AbortController() : null;
    state.calling = calling;
    return fetch("/api/drops" + (q.length ? "?" + q.join("&") : ""),
                 { cache: "no-store", signal: calling ? calling.signal : undefined })
      .then(function (r) { return r.json(); }).then(function (d) {
      if (state.calling === calling) state.calling = null;
      if (mine !== state.asked) return state.data;      // a newer question was asked since
      var was = state.data;
      state.data = d;
      state.stamp = d.stamp || "";
      // A new day or a new filter: folded again.  The same day read again
      // keeps the folds he opened (block 15, section 4a).
      if (!was || was.since !== d.since || was.until !== d.until || was.which !== d.which) state.shownOf = {};
      if (state.useDates) {
        state.since = d.since;
        state.until = d.until;
      }
      state.filter = d.which || "all";
      rememberWhatIsOnScreen(d);
      render(d);
      keepUp();
      if (d.working) askAgainSoon();
      return d;
    }, function (e) {
      if (e && e.name === "AbortError") return state.data;   // called off by a newer question
      throw e;
    });
  }

  // No day is built before the data it is judged by (block 25, section 1): while the
  // window is still reading its item data the answer says "being worked out" where
  // the count and the rows go, and the tab asks again in a moment - only while it is
  // the tab showing.  Coming back to it asks again at once, whatever the stamp says:
  // while the window loads, the page puts "Loading your data" back every second, and
  // the tab it opens by its address once the load lands held the waiting words for
  // good (found by the section's own served-window truth).
  function askAgainSoon() {
    if (state.again) window.clearTimeout(state.again);
    state.again = window.setTimeout(function () {
      state.again = 0;
      if (state.open && state.data && state.data.working) load();
    }, 1500);
  }

  // ------------------------------------------------------ the live feed ----
  // Where Black Box is writing on this PC, a drop is on this page within about
  // three seconds of landing: every couple of seconds the page asks for the
  // rows newer than the newest it holds, which is one small query and usually
  // no rows at all.  Nothing is asked while another screen is showing, and
  // nothing is asked at all when the rows come off the NAS copy - that file
  // moves every few hours.
  function rememberWhatIsOnScreen(d) {
    state.keys = {};
    state.newest = "";
    (d.days || []).forEach(function (one) {
      (one.rows || []).forEach(function (r) {
        if (r.key) state.keys[r.key] = true;
        if (r.at && r.at > state.newest) state.newest = r.at;
      });
    });
  }

  function keepUp() {
    if (state.ticking) { window.clearTimeout(state.ticking); state.ticking = 0; }
    var d = state.data;
    if (!d || !d.live || !state.open || !state.newest) return;
    state.ticking = window.setTimeout(askForWhatLanded,
                                      Math.max(1, (d.every_seconds || 2)) * 1000);
  }

  function askForWhatLanded() {
    state.ticking = 0;
    var d = state.data;
    if (!d || !d.live || !state.open) return;
    var q = ["day=" + encodeURIComponent(d.until || d.since),
             "after=" + encodeURIComponent(state.newest)];
    if (state.filter) q.push("which=" + encodeURIComponent(state.filter));
    if (state.search) q.push("search=" + encodeURIComponent(state.search));
    if (state.worth) q.push("at_least=" + state.worth);
    api("/api/drops/since?" + q.join("&")).then(function (fresh) {
      landed(fresh);
      keepUp();
    }).catch(function () { keepUp(); });
  }

  function landed(fresh) {
    var d = state.data;
    if (!d || !fresh || !fresh.rows) return;
    // Today's rows were judged again behind the screen since this page drew them
    // (a read landed: a row waiting may be confirmed now): the kept day is taken
    // whole, as the window holds it - nothing is worked out for this (block 23, 1).
    if (fresh.today_judged && d.today_judged && fresh.today_judged !== d.today_judged) {
      load();
      return;
    }
    var mine = fresh.rows.filter(function (r) { return !r.key || !state.keys[r.key]; });
    if (fresh.newest && fresh.newest > state.newest) state.newest = fresh.newest;
    if (!mine.length) return;
    var day = (d.days || []).filter(function (one) { return one.day === fresh.day; })[0];
    if (!day) {
      // The first row of a new day: the whole tab is read again rather than a
      // heading being written here, because the heading and its counts are the
      // server's words and not this file's.
      load();
      return;
    }
    mine.forEach(function (r) { if (r.key) state.keys[r.key] = true; });
    day.rows = mine.concat(day.rows);
    day.shown = (day.shown || 0) + mine.length;
    day.read = (day.read || 0) + mine.length;
    // What landed goes on top and counts inside the rows already shown: the
    // oldest shown row slides under the fold, whose count grows by one (his
    // words, block 24 section 7: the drops that land count inside the 300).
    // The day's "recorded" number, worked out by the server's one definition (block 25, 4).
    if (fresh.recorded !== null && fresh.recorded !== undefined) day.recorded = fresh.recorded;
    day.drops = (day.drops || 0) + mine.filter(function (r) { return r.kind === "drop"; }).length;
    // The heading and the line above the days are the server's words, worked
    // out from the same rows (block 24, section 7: the line moves too).
    if (fresh.heading) day.heading = fresh.heading;
    if (fresh.read_at) day.read_at = fresh.read_at;
    if (fresh.count && d.since === d.until && d.since === fresh.day) d.count = fresh.count;
    render(d);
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
    // newest 300 of it on the screen with the fold under them: "300 more" (or how
    // many are left), and how many are folded, in the muted colour; each press
    // opens 300 more (block 24, section 7; block 5, section 5).
    (d.days || []).forEach(function (one) {
      if (!one.rows.length) return;
      body.appendChild(el("div", "dayhead", one.heading));
      // 300 shown, or 300 more for each press: a day of fewer rows shows them all,
      // and a drop landing on it adds to them rather than folding one away.
      var first = Math.min(one.rows.length, state.shownOf[one.day] || d.fold_at || one.rows.length);
      one.rows.slice(0, first).forEach(function (r) { body.appendChild(rowOf(d, r)); });
      var folded = one.rows.length - first;
      if (folded > 0) {
        var line = el("div", "foldrow");
        var fold = el("button", "fold",
                      d.more_word.replace("{count}", Math.min(d.fold_at, folded).toLocaleString("en-US")));
        fold.type = "button";
        fold.addEventListener("click", function () {
          state.shownOf[one.day] = first + d.fold_at;
          render(d);
        });
        line.appendChild(fold);
        line.appendChild(el("span", "muted", (one.day === d.today ? d.folded_today : d.folded_that_day)
                                                 .replace("{folded}", folded.toLocaleString("en-US"))));
        body.appendChild(line);
      }
    });
    window.compassMoney.coinsIn($("drops"));
  }

  // The filter row - the two dates, the search box, the worth boxes - is drawn
  // ONCE and kept: a load and the stamp's refresh redraw only the rows under
  // it, so the box keeps his text and its caret (block 19, section 6, his words:
  // "something is deleting what im typing").  The search box never takes a value
  // from the server; it runs when he presses Enter ("it should just wait for me
  // to press enter"), and its own clear cross means no search, at once.  The
  // worth boxes already wait: they answer on "change" (Enter or leaving a box),
  // never on a keystroke.
  function renderControls(d) {
    var box = $("drops-controls");
    if (!box) return;
    if (!state.controls || !box.contains(state.controls.find)) {
      box.innerHTML = "";
      var pickers = [];
      // The tick box before the two date boxes (block 24, section 7): off, the
      // boxes are greyed and show today; ticked, they rule the range and a search
      // stays inside it; unticked again, the tab returns to today.
      var tick = el("label", "tick");
      var ticked = el("input");
      ticked.type = "checkbox";
      ticked.id = "use-these-dates";
      ticked.checked = state.useDates;
      tick.appendChild(ticked);
      tick.appendChild(document.createTextNode(" " + d.use_these_dates));
      ticked.addEventListener("change", function () {
        state.useDates = ticked.checked;
        state.since = state.useDates ? (pickers[0].el.value || d.today) : "";
        state.until = state.useDates ? (pickers[1].el.value || d.today) : "";
        // The boxes follow the tick at once, not when the answer lands.
        pickers.forEach(function (p) {
          p.el.disabled = !state.useDates;
          if (!state.useDates) p.el.value = d.today || "";
        });
        load();
      });
      box.appendChild(tick);
      [["since", d.from_label], ["until", d.to_label]].forEach(function (pair) {
        box.appendChild(el("span", "muted", pair[1]));
        var picker = el("input", "datebox");
        picker.type = "date";
        picker.setAttribute("aria-label", pair[1]);
        picker.addEventListener("change", function () {
          if (!state.useDates) return;
          state[pair[0]] = picker.value;
          load();
        });
        box.appendChild(picker);
        pickers.push({ key: pair[0], el: picker });
      });

      var find = el("input", "searchbox");
      find.type = "search";
      find.placeholder = d.search_label;
      find.value = state.search || "";
      find.setAttribute("aria-label", d.search_label);
      // "search" is what the box itself fires on Enter and on its clear cross.
      find.addEventListener("search", function () { searchNow(find.value); });
      find.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); searchNow(find.value); }
      });
      box.appendChild(find);
      var matched = el("span", "muted matchwords", "");
      box.appendChild(matched);

      box.appendChild(el("span", "spacer"));
      box.appendChild(el("span", "muted", d.worth_label));
      // Money is typed in three boxes, by the one control every screen uses
      // (block 12, section 3b).  Empty is no floor at all.
      box.appendChild(window.compassMoney.make({
        copper: d.at_least, label: d.worth_label,
        onChange: function (copper) { state.worth = copper || 0; load(); }
      }));
      state.controls = { pickers: pickers, find: find, matched: matched };
    }
    var c = state.controls;
    c.pickers.forEach(function (p) {
      p.el.disabled = !state.useDates;
      if (document.activeElement !== p.el) p.el.value = state.useDates ? (d[p.key] || "") : (d.today || "");
    });
    c.matched.textContent = state.searchedFor ? matchWords(d) : "";
  }

  // What the last Enter found: "12 rows match", "1 row matches", "nothing matches".
  function matchWords(d) {
    var n = 0;
    (d.days || []).forEach(function (one) { n += one.rows.length; });
    if (!n) return d.nothing_matches || "nothing matches";
    return n === 1 ? (d.one_matches || "1 row matches")
                   : (d.rows_match || "{n} rows match").replace("{n}", n.toLocaleString("en-US"));
  }

  function searchNow(value) {
    var said = String(value || "").trim();
    if (!said && !state.search) return;     // nothing to clear
    state.search = said;
    state.searchedFor = said;
    load();
  }

  // The item chip: the 26 px icon with its rarity border, and the name in the
  // rarity's colour that opens the item.  One function - the Drops tab's rows
  // and "What the alerts did" on Settings both draw with it (block 19, 6).
  function itemChip(r) {
    // The one shared control, the same piece every other screen uses now
    // (block 11, section 11).  A row with no picture on record keeps its
    // column: the feed's rows are a grid, and a missing square would shift
    // every one of them.
    var icon = window.compassIcon.make({ item_id: r.item_id, icon: r.icon,
                                         rarity: r.currency ? "" : (r.rarity || "Basic"),
                                         currency: !!r.currency, currency_id: r.currency_id || 0 })
            // No picture on record draws no square - and the feed is a grid, so
            // its column is held open by something that draws nothing at all.
            || el("span", "nopic");
    var what = el("span", "d-what");
    // Which thing this row names, so the promise can be counted (block 11,
    // section 11).
    if (r.item_id) what.dataset.item = String(r.item_id);
    else if (r.currency_id) what.dataset.currency = "c" + r.currency_id;
    var name = el("span", r.currency ? "" : "r-" + (r.rarity || "Basic").toLowerCase() + "-text", r.name);
    if (r.item_id) {
      what.appendChild(clicky("linkish", r.name, function () {
        window.location.href = "/item/" + r.item_id;
      }, "open this item"));
      what.firstChild.className = "linkish r-" + (r.rarity || "Basic").toLowerCase() + "-text";
    } else {
      what.appendChild(name);
    }
    return { icon: icon, what: what };
  }

  function rowOf(d, r) {
    // A move is greyed and says so.  It is in the feed, it is not a drop, and
    // hiding it would be Compass deciding what he may see.
    var row = el("div", "drow" + (r.moved ? " moved" : ""));
    var time = el("span", "d-time", r.time);
    // The whole stamp, with its fraction and in UTC (block 16, section 2).
    if (r.time_full) time.title = r.time_full;
    row.appendChild(time);
    var chip = itemChip(r);
    row.appendChild(chip.icon);
    var what = chip.what;
    // Right after the name, the shared chip reading "copy": it puts the name
    // on the clipboard and says "copied" for two seconds.  Its own click never
    // reaches the row's, which opens the item (block 17, section 8).
    if (r.item_id && window.compassChip) {
      what.appendChild(window.compassChip.make(r.name, { label: d.copy_chip || "copy",
                                                          title: d.copy_chip_title || "",
                                                          className: "namecopy" }));
    }
    if (r.moved) what.appendChild(el("span", "muted", " · " + d.moved_says));
    if (r.not_a_drop) what.appendChild(el("span", "muted", " · " + r.not_a_drop));
    if (r.waiting) what.appendChild(el("span", "unconf", " · " + r.waiting));
    // Ours, not Black Box's: the one thing that says whose record a row is.
    if (r.record) what.appendChild(el("span", "ours", " · " + r.record));
    row.appendChild(what);
    row.appendChild(el("span", "d-qty", (r.quantity > 0 ? "+" : "") + r.quantity.toLocaleString()));
    row.appendChild(worthCell(d, r));
    row.appendChild(el("span", "d-from muted", r["from"]));
    var who = el("span", "d-who muted", r.who);
    // A drop heard while the window where he plays was closed: nothing said
    // where he stood, and the map is Compass's own ignorance, in its own box
    // (block 17, section 7).
    if (r.map_not_known) {
      if (r.who) who.appendChild(document.createTextNode(" · "));
      var box = el("span", "notknown", r.map_not_known);
      if (r.map_not_known_why) box.title = r.map_not_known_why;
      who.appendChild(box);
    }
    row.appendChild(who);
    // Magic find at the moment of the drop, or "not recorded" (block 17,
    // section 8): shown, and never used to explain anything.
    row.appendChild(el("span", "d-mf" + (r.magic_find === null || r.magic_find === undefined ? " muted" : ""),
                       r.magic_find_text || ""));
    return row;
  }

  // The worth, drawn as its basis says (block 24, section 1; the picture's page
  // 3): the coins for a buy order; the coins then "vendor" in the muted colour
  // where the vendor's price is the worth; the server's sentence "no buyer
  // waiting · sellers ask ..." in the muted colour where nobody bids; the row's
  // own words where nothing prices it.
  function worthCell(d, r) {
    var worth = el("span", "d-worth" + (r.worth === null ? " muted" : ""));
    if (r.basis === "no buyer") {
      worth.appendChild(window.compassMoney.sentence(r.worth_text));
      return worth;
    }
    worth.appendChild(window.compassMoney.coins(r.worth, { none: r.worth_text }));
    if (r.basis === "vendor" && r.worth !== null) worth.appendChild(el("span", "muted", " " + d.vendor_mark));
    return worth;
  }

  function open() {
    window.compassScreens.show("drops");
    // A tab he comes back to shows as he left it; when something landed since,
    // only what landed is asked for and appended (block 15, section 4a): the
    // whole day is read again only when the day or the filters change.
    // An answer that was still being worked out is never "unchanged": asked again.
    var drawn = state.data && !state.data.working ? state.stamp : "";
    window.compassStamps.whenMoved("drops", drawn, function (stamp) {
      if (state.data && state.newest) {
        state.stamp = stamp || state.stamp;
        return appendWhatLanded();
      }
      return load();
    });
  }

  function appendWhatLanded() {
    var d = state.data;
    if (!d) return load();
    var q = ["day=" + encodeURIComponent(d.until || d.since),
             "after=" + encodeURIComponent(state.newest)];
    if (state.filter) q.push("which=" + encodeURIComponent(state.filter));
    if (state.search) q.push("search=" + encodeURIComponent(state.search));
    if (state.worth) q.push("at_least=" + state.worth);
    return api("/api/drops/since?" + q.join("&")).then(function (fresh) {
      landed(fresh);
      keepUp();
    }).catch(function () { keepUp(); });
  }

  // Told by the one function that decides which screen is shown.  A tab he has
  // left asks for nothing: the timer is dropped when he goes and set again when
  // he comes back.
  function shown(name) {
    state.open = name === "drops";
    if (state.open) {
      keepUp();
      if (state.data && state.data.working) askAgainSoon();
    }
    else if (state.ticking) { window.clearTimeout(state.ticking); state.ticking = 0; }
  }

  // A drop heard on this PC (block 17, section 6): told by the band's held-open
  // question the moment it lands, the page asks for what landed at once -
  // whether or not Black Box writes on this PC.
  function landedNow() {
    if (!state.open || !state.data) return;
    appendWhatLanded();
  }

  $("nav-drops").addEventListener("click", open);
  window.compassDrops = { open: open, shown: shown, reload: load, itemChip: itemChip,
                          // Named so a test can drive the poll without waiting
                          // on a clock it does not own.
                          askNow: askForWhatLanded, landedNow: landedNow };
})();
