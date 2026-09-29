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
                // The question on its way.  Only his own new question calls it off
                // (block 27, section 1): a landing or a re-judge never does.
                calling: null,
                // The append question on its way, and whether a landing came while it ran;
                // where the window's kept day stood when the page last heard of it
                // (block 29, section 4).
                appending: null, appendAgain: false, seq: -1,
                // The newest judging of today the page has heard of (block 27, section 1):
                // an answer that carries an older one is asked once more.  A drop heard
                // while a question ran, so its answer is joined with what landed.
                judgedSeen: 0, landedWhile: false,
                // What he searched for, while that search runs; when he last pressed a
                // key in the box; the redraw waiting for him to stop; what the filter
                // row and the columns were drawn from; the rows on the tab by what they
                // show (block 26, section 7).
                searching: "", keyAt: 0, later: 0, filtersDrawn: "", columnsDrawn: "", rowNodes: {} };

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

  // His new question: Enter or the clear cross in the search box, a date, the tick box,
  // a filter, the worth boxes, the tab opened.  It calls off the question before it
  // (block 26, section 1): that answer would be dropped anyway, and a search across
  // every day held one of the page's six connections to the window for minutes.
  function ask() { return load(true); }

  // The view asked again, not by him (block 27, section 1): today judged again behind
  // the screen, the window still reading its data.  A question already running is
  // never called off for it - a burst of 248 landings called off 150 questions in a
  // row and none was ever answered (the check of block 26, Finding 1): the running
  // question's answer is asked once more if it carries an older judging of today.
  function askAgain() { return state.calling ? Promise.resolve(state.data) : load(false); }

  function load(his) {
    var q = [];
    // The dates go up only while the tick box is ticked.
    if (state.useDates && state.since) q.push("from=" + encodeURIComponent(state.since));
    if (state.useDates && state.until) q.push("to=" + encodeURIComponent(state.until));
    if (state.filter) q.push("filter=" + encodeURIComponent(state.filter));
    if (state.search) q.push("q=" + encodeURIComponent(state.search));
    if (state.worth) q.push("worth=" + state.worth);
    if (state.useDates) q.push("dates=set");
    var mine = ++state.asked;
    if (his && state.calling) state.calling.abort();
    var calling = typeof AbortController === "function" ? new AbortController() : null;
    state.calling = calling;
    state.landedWhile = false;
    return fetch("/api/drops" + (q.length ? "?" + q.join("&") : ""),
                 { cache: "no-store", signal: calling ? calling.signal : undefined })
      .then(function (r) { return r.json(); }).then(function (d) {
      if (state.calling === calling) state.calling = null;
      if (mine !== state.asked) return state.data;      // a newer question was asked since
      var joined = state.landedWhile;
      state.landedWhile = false;
      state.searching = "";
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
      // The answer never loses a row that landed while it ran (block 27, section 1):
      // what landed after it is asked for, for this view, before it is drawn - the
      // server's rows, heading and count line, joined by their keys.
      var drawn = joined
        ? since(d).then(function (fresh) { if (state.data === d) landed(fresh, true); }, function () {})
        : Promise.resolve();
      return drawn.then(function () {
        if (state.data !== d) return d;
        render(d);
        keepUp();
        if (d.working) askAgainSoon();
        // Today judged again while it ran, after the answer read today: once more.
        if (state.judgedSeen > (d.today_judged || 0) && d.today_judged) askAgain();
        return d;
      });
    }, function (e) {
      if (state.calling === calling) state.calling = null;
      if (e && e.name === "AbortError") return state.data;   // called off by his newer question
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
      if (state.open && state.data && state.data.working) askAgain();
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
    // Where the window's kept day stood when this answer was read (block 29, section 4):
    // the next append question names it, and what changed since - rows that landed, rows
    // a read judged again, rows gone - comes back by key.
    state.seq = typeof d.today_seq === "number" ? d.today_seq : -1;
  }

  function keepUp() {
    if (state.ticking) { window.clearTimeout(state.ticking); state.ticking = 0; }
    var d = state.data;
    if (!d || !d.live || !state.open || !state.newest) return;
    state.ticking = window.setTimeout(askForWhatLanded,
                                      Math.max(1, (d.every_seconds || 2)) * 1000);
  }

  // What landed after the newest row the page holds, for the view it shows - the one
  // question the 2-second poll, the band's "a drop landed" and an answer joined with
  // what landed while it ran all ask.  The server writes the count line for this view
  // - one day, several, or a search across every day - from what is on the page and
  // what landed (block 26, section 7); a view across every recorded day asks about
  // today, where a landing lands (block 27, section 1).  "have" says whether the page
  // holds that day yet: when it does not, the answer brings the day whole, its heading
  // and counts in the server's words.
  function since(d) {
    var day = d.searched ? (d.today || d.until) : (d.until || d.since);
    var have = (d.days || []).some(function (one) { return one.day === day; });
    var q = ["day=" + encodeURIComponent(day), "after=" + encodeURIComponent(state.newest),
             "have=" + (have ? 1 : 0)];
    // The view the page shows, never the question he has just asked (block 31, section
    // 6a): while a search of every day ran, its words went up with the old view's append
    // question and the heading written for the search sat over rows that were not the
    // search's ("today · 49 of 106,140 recorded" over today's unfiltered rows, for the
    // 111 s it ran).  The view keeps its own heading until the search's rows replace it.
    var which = d.which || "", search = d.search || "", worth = d.at_least || 0;
    if (which) q.push("which=" + encodeURIComponent(which));
    if (search) q.push("search=" + encodeURIComponent(search));
    if (worth) q.push("at_least=" + worth);
    q.push("from=" + encodeURIComponent(d.since || ""), "to=" + encodeURIComponent(d.until || ""),
           "shown=" + (d.shown || 0), "drops=" + (d.drops || 0));
    if (d.searched) q.push("every=1");
    if (have && state.seq >= 0) q.push("changed=" + state.seq, "built=" + (d.today_judged || 0));
    return api("/api/drops/since?" + q.join("&"));
  }

  function askForWhatLanded() {
    state.ticking = 0;
    var d = state.data;
    if (!d || !d.live || !state.open) return;
    since(d).then(function (fresh) {
      landed(fresh);
      keepUp();
    }).catch(function () { keepUp(); });
  }

  // What landed, put on the view the page shows (block 27, section 1): on top of its
  // day, or - the first row of a day the page does not have yet - that day whole, at
  // its place among the days, under the heading the server wrote for it.  Nothing here
  // asks the whole tab again: a burst of landings on a new day used to, once per
  // landing, each calling off the one before.  ``later``: the caller draws.
  function landed(fresh, later) {
    var d = state.data;
    if (!d || !fresh || !fresh.rows) return;
    if (state.calling) state.landedWhile = state.landedWhile || fresh.rows.length > 0;
    // Today's rows were judged again behind the screen since this page drew them
    // (a read landed: a row waiting may be confirmed now): the kept day is taken
    // whole, as the window holds it - asked at once, or once after the question that
    // runs (block 23, section 1; block 27, section 1).
    var judged = fresh.today_judged || 0;
    if (judged > state.judgedSeen) state.judgedSeen = judged;
    var rejudged = judged && d.today_judged && judged > d.today_judged;
    if (typeof fresh.seq === "number" && fresh.day_counts && !rejudged) {
      // What changed on today since the page's view of it, by key (block 29, section 4):
      // rows that landed, rows a read judged again, rows gone - and the day's numbers and
      // the two lines in the server's words.  Nothing is added up here.
      if (state.calling) state.landedWhile = state.landedWhile || fresh.rows.length > 0 || (fresh.gone || []).length > 0;
      if (fresh.seq > state.seq) state.seq = fresh.seq;
      if (fresh.newest && fresh.newest > state.newest) state.newest = fresh.newest;
      changedOnTheView(d, fresh, later);
      return;
    }
    var mine = fresh.rows.filter(function (r) { return !r.key || !state.keys[r.key]; });
    if (fresh.newest && fresh.newest > state.newest) state.newest = fresh.newest;
    if (mine.length) onTheView(d, fresh, mine, later);
    // Today brought whole (a day the page did not have): from here the page names where
    // the window's kept day stood when it was read (block 29, section 4).
    if (fresh.whole_day && typeof fresh.seq === "number" && mine.length) state.seq = fresh.seq;
    if (rejudged) askAgain();
  }

  // Today's changes put on the view: the rows gone and the rows changed taken out, the rows
  // that landed or changed put in at their time, newest first; the day's heading and counts
  // and the line above the days as the server wrote them (block 29, section 4).
  function changedOnTheView(d, fresh, later) {
    var day = (d.days || []).filter(function (one) { return one.day === fresh.day; })[0];
    if (!day) return;
    var gone = {}, changed = {};
    (fresh.gone || []).forEach(function (key) { gone[key] = true; delete state.keys[key]; });
    fresh.rows.forEach(function (r) { if (r.key && state.keys[r.key]) changed[r.key] = r; });
    // A row the page holds already, changed, stays where it is (a message's rows keep
    // their order); a row gone goes; a row new to the page goes in at its time.
    var kept = [];
    day.rows.forEach(function (r) {
      if (gone[r.key]) return;
      kept.push(changed[r.key] || r);
    });
    var landedRows = fresh.rows.filter(function (r) { return !changed[r.key]; })
      .sort(function (a, b) { return a.at < b.at ? 1 : a.at > b.at ? -1 : 0; });
    var joined;
    if (!landedRows.length) joined = kept;
    else if (!kept.length || landedRows[landedRows.length - 1].at >= kept[0].at) joined = landedRows.concat(kept);
    else {
      joined = [];
      var i = 0, j = 0;
      while (i < landedRows.length || j < kept.length) {
        if (j >= kept.length || (i < landedRows.length && landedRows[i].at >= kept[j].at)) joined.push(landedRows[i++]);
        else joined.push(kept[j++]);
      }
    }
    day.rows = joined;
    fresh.rows.forEach(function (r) { if (r.key) state.keys[r.key] = true; });
    var counts = fresh.day_counts || {};
    ["shown", "read", "recorded", "drops"].forEach(function (name) {
      if (typeof counts[name] === "number") day[name] = counts[name];
    });
    if (fresh.heading) day.heading = fresh.heading;
    if (fresh.read_at) day.read_at = fresh.read_at;
    if (typeof fresh.shown === "number") d.shown = fresh.shown;
    if (typeof fresh.drops === "number") d.drops = fresh.drops;
    if (fresh.count) d.count = fresh.count;
    if (!later) render(d);
  }

  function onTheView(d, fresh, mine, later) {
    var drops = mine.filter(function (r) { return r.kind === "drop"; }).length;
    mine.forEach(function (r) { if (r.key) state.keys[r.key] = true; });
    var day = (d.days || []).filter(function (one) { return one.day === fresh.day; })[0];
    if (day) {
      day.rows = mine.concat(day.rows);
      day.shown = (day.shown || 0) + mine.length;
      day.read = (day.read || 0) + mine.length;
      // What landed goes on top and counts inside the rows already shown: the
      // oldest shown row slides under the fold, whose count grows by one (his
      // words, block 24 section 7: the drops that land count inside the 300).
      // The day's "recorded" number, worked out by the server's one definition (block 25, 4).
      if (fresh.recorded !== null && fresh.recorded !== undefined) day.recorded = fresh.recorded;
      day.drops = (day.drops || 0) + drops;
      // The heading and the line above the days are the server's words, worked
      // out from the same rows (block 24, section 7: the line moves too).
      if (fresh.heading) day.heading = fresh.heading;
      if (fresh.read_at) day.read_at = fresh.read_at;
    } else {
      // The first rows of a day the page does not have: the day whole, as the server
      // built it - its heading and counts are the server's words (block 27, section 1).
      var whole = fresh.whole_day;
      if (!whole) return;
      day = { day: fresh.day, words: whole.words, heading: whole.heading, rows: mine, shown: mine.length,
              read: whole.read, recorded: whole.recorded, drops: drops, read_at: whole.read_at || "" };
      // Newest first, as the tab orders its days.
      d.days = (d.days || []).concat([day]).sort(function (a, b) { return a.day < b.day ? 1 : a.day > b.day ? -1 : 0; });
      d.empty = "";                                  // a row is on the view now
    }
    d.shown = (d.shown || 0) + mine.length;
    d.drops = (d.drops || 0) + drops;
    // The line above the days moves on every view (block 26, section 7): the server
    // wrote it for this view from what the page had and what landed.
    if (fresh.count && mine.length === fresh.rows.length) d.count = fresh.count;
    if (!later) render(d);
  }

  // The search runs as he types, a beat behind, so a long word is one request.
  function later(fn) {
    if (state.typing) window.clearTimeout(state.typing);
    state.typing = window.setTimeout(fn, 250);
  }

  // Typing never stutters (block 26, section 7; his words of 26 September: "a few
  // letter would appear as i type and then it would lag and THEN the rest show up").
  // Today was judged again behind the screen every one to three minutes, and every
  // answer redrew the filter row and every row on the tab - 1,431 of them - while he
  // typed.  Now an answer that lands while he is typing in the box waits until he
  // stops; the filter row is drawn again only when its buttons change; and a row is
  // made only when it shows something no row on the tab shows already.
  var TYPING_MS = 400;

  function typing() {
    var box = state.controls && state.controls.find;
    return !!box && document.activeElement === box && Date.now() - state.keyAt < TYPING_MS;
  }

  function render(d) {
    if (typing()) {
      if (state.later) window.clearTimeout(state.later);
      state.later = window.setTimeout(function () { state.later = 0; if (state.data) render(state.data); },
                                      TYPING_MS);
      return;
    }
    $("drops-title").textContent = d.title;
    $("drops-sub").textContent = d.subline;
    var bar = $("drops-filters");
    var buttons = JSON.stringify(d.filters);
    if (state.filtersDrawn !== buttons || !$("drops-count")) {
      bar.innerHTML = "";
      d.filters.forEach(function (f) {
        bar.appendChild(clicky("btnish" + (f.on ? " on" : ""), f.label, function () {
          state.filter = f.key;
          ask();
        }, "show only these"));
      });
      bar.appendChild(el("span", "spacer"));
      var count = el("span", "muted");
      count.id = "drops-count";
      bar.appendChild(count);
      state.filtersDrawn = buttons;
    }
    countLine(d);

    renderControls(d);

    var head = $("drops-head");
    var columns = JSON.stringify(d.columns);
    if (state.columnsDrawn !== columns) {
      head.innerHTML = "";
      d.columns.forEach(function (c) { head.appendChild(el("span", "d-" + c.key, c.label)); });
      state.columnsDrawn = columns;
    }

    var body = $("drops-rows");
    // The rows the tab showed last time, by what each shows: one that shows the same
    // thing again is the same node, left where it is.
    var had = state.rowNodes || {};
    var kept = {};
    var made = [];
    var list = [];
    var words = [d.copy_chip, d.copy_chip_title, d.moved_says, d.vendor_mark].join("|");
    function put(node, fresh) { list.push(node); if (fresh) made.push(node); }
    // What is missing is said ABOVE what is here, never instead of it: with
    // Black Box unreachable the payload still held thirteen of his own
    // trading-post rows, and the screen used to throw all thirteen away.
    if (d.none) put(el("div", "empty", d.none), true);
    if (d.empty) put(el("div", "empty", d.empty), true);
    // Grouped by day, each day with its own heading and its own counts, and the
    // newest 300 of it on the screen with the fold under them: "300 more" (or how
    // many are left), and how many are folded, in the muted colour; each press
    // opens 300 more (block 24, section 7; block 5, section 5).
    else (d.days || []).forEach(function (one) {
      if (!one.rows.length) return;
      put(el("div", "dayhead", one.heading), true);
      // 300 shown, or 300 more for each press: a day of fewer rows shows them all,
      // and a drop landing on it adds to them rather than folding one away.
      var first = Math.min(one.rows.length, state.shownOf[one.day] || d.fold_at || one.rows.length);
      one.rows.slice(0, first).forEach(function (r) {
        var shows = words + JSON.stringify(r);
        var same = had[shows] && had[shows].length ? had[shows].pop() : null;
        var node = same || rowOf(d, r);
        (kept[shows] = kept[shows] || []).push(node);
        put(node, !same);
      });
      var folded = one.rows.length - first;
      if (folded > 0) {
        var line = el("div", "foldrow");
        var fold = el("button", "fold",
                      d.more_word.replace("{count}", Math.min(d.fold_at, folded).toLocaleString("en-US")));
        fold.type = "button";
        fold.addEventListener("click", function () {
          state.shownOf[one.day] = first + d.fold_at;
          render(state.data || d);
        });
        line.appendChild(fold);
        line.appendChild(el("span", "muted", (one.day === d.today ? d.folded_today : d.folded_that_day)
                                                 .replace("{folded}", folded.toLocaleString("en-US"))));
        put(line, true);
      }
    });
    state.rowNodes = kept;
    // In place: a node already where it belongs is not touched.
    var at = body.firstChild;
    list.forEach(function (node) {
      if (at === node) { at = at.nextSibling; return; }
      body.insertBefore(node, at);
    });
    while (at) { var next = at.nextSibling; body.removeChild(at); at = next; }
    made.forEach(function (node) { window.compassMoney.coinsIn(node); });
  }

  // The line above the days (block 26, section 7): while a search runs it says so,
  // with his words; then the server's sentence of what was found, or the count.
  function countLine(d) {
    var line = $("drops-count");
    if (!line) return;
    line.textContent = state.searching && d.searching ? d.searching.replace("{q}", state.searching) : d.count;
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
          p.el.classList.toggle("off", !state.useDates);
          if (!state.useDates) p.el.value = d.today || "";
        });
        ask();
      });
      box.appendChild(tick);
      [["since", d.from_label], ["until", d.to_label]].forEach(function (pair) {
        box.appendChild(el("span", "muted", pair[1]));
        var picker = el("input", "datebox");
        picker.type = "date";
        picker.setAttribute("aria-label", pair[1]);
        // A date picked or typed ticks "use these dates" by itself (block 26, section
        // 7): the boxes were greyed and would not take a date until the tick was
        // set, and a date he picked did nothing he could see.
        picker.addEventListener("change", function () {
          if (!picker.value) return;
          if (!state.useDates) {
            state.useDates = true;
            ticked.checked = true;
            pickers.forEach(function (p) { p.el.classList.remove("off"); });
            state.since = pickers[0].el.value || d.today;
            state.until = pickers[1].el.value || d.today;
          }
          state[pair[0]] = picker.value;
          ask();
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
        state.keyAt = Date.now();
        if (e.key === "Enter") { e.preventDefault(); searchNow(find.value); }
      });
      box.appendChild(find);

      box.appendChild(el("span", "spacer"));
      box.appendChild(el("span", "muted", d.worth_label));
      // Money is typed in three boxes, by the one control every screen uses
      // (block 12, section 3b).  Empty is no floor at all.
      box.appendChild(window.compassMoney.make({
        copper: d.at_least, label: d.worth_label,
        onChange: function (copper) { state.worth = copper || 0; ask(); }
      }));
      state.controls = { pickers: pickers, find: find };
    }
    var c = state.controls;
    c.pickers.forEach(function (p) {
      p.el.classList.toggle("off", !state.useDates);
      if (document.activeElement !== p.el) p.el.value = state.useDates ? (d[p.key] || "") : (d.today || "");
    });
  }

  // Enter is said where he looks (block 26, section 7): the count line reads
  // "searching the feed for karmic retribution" at once, and the answer's own
  // sentence when it lands - "76 rows match karmic retribution, 24 to 26 September".
  function searchNow(value) {
    var said = String(value || "").trim();
    if (!said && !state.search) return;     // nothing to clear
    state.search = said;
    state.searching = said;
    if (state.data) countLine(state.data);
    ask();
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
  // 3): the coins for a buy order - and for a wallet currency the plans value, the
  // coins and nothing after them (block 32, section 1); "vendor" in the muted colour
  // BEFORE the coins where the vendor's price is the worth, so every row's coins end
  // at the column's right edge (his words, 28 September: "put the vendor word on the
  // left side of the coin so all the coins line up"); the server's sentence "no buyer
  // waiting · sellers ask ..." in the muted colour where nobody bids; the row's own
  // words where nothing prices it.  A wallet currency of more than the plans can spend
  // today gets the NOT KNOWN box in place of the coins, never a blank (block 33, section 3a).
  function worthCell(d, r) {
    var worth = el("span", "d-worth" + (r.worth === null ? " muted" : ""));
    if (r.basis === "no buyer") {
      worth.appendChild(window.compassMoney.sentence(r.worth_text));
      return worth;
    }
    if (r.basis === "beyond the plans") {           // block 33, section 3a: the box (app.css .notknown), not money.js's muted sentence
      worth.appendChild(el("span", "notknown", r.worth_text));
      return worth;
    }
    if (r.basis === "vendor" && r.worth !== null) worth.appendChild(el("span", "muted", d.vendor_mark + " "));
    worth.appendChild(window.compassMoney.coins(r.worth, { none: r.worth_text }));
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
      return ask();
    });
  }

  // At most one append question on its way (block 29, section 4): a landing while one runs
  // is taken by the next, which asks for everything since - 1,000 landings in 10 s are a
  // handful of questions, never one each.
  function appendWhatLanded() {
    var d = state.data;
    if (!d) return ask();
    if (state.appending) { state.appendAgain = true; return state.appending; }
    state.appendAgain = false;
    var asking = since(d).then(function (fresh) {
      landed(fresh);
      keepUp();
    }).catch(function () { keepUp(); });
    state.appending = asking.then(function () {
      state.appending = null;
      if (state.appendAgain && state.open && state.data) return appendWhatLanded();
    });
    return state.appending;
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

  // Today judged again behind the screen with no landing after it (block 28, section
  // 6): told by the same held question, taken as an append answer with no rows -
  // landed() decides, and the kept day is asked once, at once or after the question
  // that runs.  Neither PC has the 2-second poll (no Black Box live file there), so a
  // row a new read confirmed stayed as it was until the next drop landed.
  function judgedNow(judged) {
    if (!state.open || !state.data) return;
    landed({ rows: [], today_judged: judged });
  }

  $("nav-drops").addEventListener("click", open);
  window.compassDrops = { open: open, shown: shown, reload: ask, itemChip: itemChip,
                          // Named so a test can drive the poll without waiting
                          // on a clock it does not own.
                          askNow: askForWhatLanded, landedNow: landedNow, judgedNow: judgedNow };
})();
