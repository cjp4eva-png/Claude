/* The Command Center.

   Layout from the owner's board (2026-09-13): Do next on the left; the map's
   reserved space and the gauges on the right; appointments and today's
   checklist underneath, full width.

   Every word on the screen comes down in the payload - this file arranges them
   and never writes one of its own. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  // folds: which trips he had opened, by line number, so the way back from a
  // plan puts the screen down exactly as he left it.
  var state = { data: null, showAll: false, open: null, picked: null, pinPicked: null,
               readingTimer: 0,
                folds: {}, restoreScroll: 0, parkingOpen: false };
  var HAND_OFF = "compass.fromCommand";

  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) {
      return r.json().then(function (j) { j.__status = r.status; return j; });
    });
  }
  function post(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify(body || {}) }).then(function (r) { return r.json(); });
  }
  // Every amount is the one shared display, compass/web/money.js: coins, and
  // the sentences drawn here put through its one pass (block 14, section 3).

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

  // A press answers at once (block 55, section 3; THE list item 201; his 409).  "park here" posted, then asked for the
  // whole Command Center and changed nothing until that answer came - and the post toggles, so his three presses on
  // Large Chest of Vigilance within six seconds on 11 October parked it, took it off and parked it again, while he saw
  // "nothing happens".  Now, the moment he presses: the button shows what the press will make it (opts.now), it takes
  // no second press until the post has answered, the post's own answer sets it (opts.answered), and an answer with an
  // "error" puts it back as it was (opts.back) with the error beside it in muted words; then the whole screen reloads
  // as before.  Every button here that posts goes through this one function.  And a press of the same thing within a
  // second of the last one is no press - whether its button is the one pressed or the one the reload drew - so two
  // presses within a second are one: a post on this PC answers in about ten milliseconds, inside a double click.
  var NO_ANSWER = "The local server did not answer.  Is Compass still running?";
  var ONE_PRESS_MS = 1000;
  var lastPressed = {};
  function press(button, path, body, opts) {
    opts = opts || {};
    if (!button || button.disabled) return null;
    // The same thing: the address and what it names, whichever way the press would turn it (done, on).
    var named = {};
    Object.keys(body || {}).forEach(function (k) { if (k !== "done" && k !== "on") named[k] = body[k]; });
    var thing = path + " " + JSON.stringify(named);
    if (Date.now() - (lastPressed[thing] || 0) < ONE_PRESS_MS) return null;
    lastPressed[thing] = Date.now();
    var was = { text: button.textContent, cls: button.className, title: button.title };
    var said = button.nextSibling;
    if (said && said.classList && said.classList.contains("pressfault")) said.remove();
    button.disabled = true;
    if (opts.now) opts.now();
    function back(words) {
      if (button.tagName === "BUTTON") button.textContent = was.text;
      button.className = was.cls;
      button.title = was.title;
      if (opts.back) opts.back();
      button.disabled = false;
      delete lastPressed[thing];                   // a press that changed nothing may be made again at once
      button.insertAdjacentElement("afterend", el("span", "muted pressfault", " " + words));
    }
    return post(path, body).then(function (answer) {
      if (!answer || answer.error) { back((answer && answer.error) || NO_ANSWER); return; }
      if (opts.answered) opts.answered(answer);
      button.disabled = false;
      return reload();
    }, function () { back(NO_ANSWER); });
  }
  // A row he takes off greys the moment he presses, and is gone when the screen has reloaded.
  function takeOff(line, path, id) {
    return function (e) {
      press(e.currentTarget, path, { id: id }, {
        now: function () { line.classList.add("muted"); },
        back: function () { line.classList.remove("muted"); }
      });
    };
  }

  // The jumper's mark: an up-arrow beside the number of a line that is ahead of
  // higher-priority work.  The clock says "this has a deadline"; the arrow says
  // "and that is why it is up here".
  function jumpArrow() {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "jumparrow");
    svg.setAttribute("width", "14"); svg.setAttribute("height", "18");
    svg.setAttribute("viewBox", "0 0 16 20"); svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor"); svg.setAttribute("stroke-width", "3.4");
    svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round");
    ["M8 18V3", "M2.5 8.5L8 3l5.5 5.5"].forEach(function (d) {
      var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
    });
    svg.setAttribute("aria-label", "ahead of higher-priority work: a time gate");
    return svg;
  }

  // ------------------------------------------------- the search control --
  // The same shape the recipe form uses: what is picked comes off a list, and
  // typing over a pick throws it away.
  function picker(mount, opts) {
    mount.innerHTML = "";
    var box = el("input", "field");
    box.type = "search";
    box.placeholder = opts.placeholder;
    box.setAttribute("aria-label", opts.placeholder);
    var list = el("div", "picklist");
    list.hidden = true;
    mount.appendChild(box);
    mount.appendChild(list);
    var chosen = null, timer = null;
    function shut() { list.hidden = true; list.innerHTML = ""; }
    function look() {
      var typed = box.value.trim();
      if (typed.length < 2) { shut(); return; }
      opts.search(typed).then(function (found) {
        // Every match the server sends, never a cut without a word (block 44, section 1(d); his 277): "rift"
        // showed 8 of its 17 rift maps here, Fireheart Rise among the ones left out, and nothing said more existed.
        var options = found.matches || found;
        list.innerHTML = "";
        if (!options.length) list.appendChild(el("div", "pickrow muted", opts.none || "nothing on the list matches that"));
        options.forEach(function (o) {
          var row = el("button", "pickrow");
          row.type = "button";
          row.appendChild(el("span", "label", o.what));
          if (o.note) row.appendChild(el("span", "note", o.note));
          function pick(e) {
            if (e && e.preventDefault) e.preventDefault();
            chosen = o; box.value = o.what; shut();
            if (opts.onPick) opts.onPick(o);
          }
          row.addEventListener("mousedown", pick);
          row.addEventListener("click", pick);
          list.appendChild(row);
        });
        // The server's own words when it held some back ("and 6 more - type more of the name").
        if (found.more_words) list.appendChild(el("div", "pickrow muted", found.more_words));
        list.hidden = false;
      });
    }
    box.addEventListener("input", function () { chosen = null; clearTimeout(timer); timer = setTimeout(look, 200); });
    box.addEventListener("keydown", function (e) {
      if (e.key === "Escape") shut();
      if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); look(); }
    });
    box.addEventListener("blur", function () { setTimeout(shut, 160); });
    return { value: function () { return chosen; }, typed: function () { return box.value.trim(); },
             clear: function () { chosen = null; box.value = ""; shut(); } };
  }

  function searchFor(typed) {
    return api("/api/command/search?q=" + encodeURIComponent(typed)).then(function (r) {
      return { matches: (r && r.matches) || [], more_words: (r && r.more_words) || "" };
    });
  }

  // ------------------------------------------------------------ Do next --
  function renderDoNext(d) {
    var panel = d.do_next;
    $("cc-do-title").textContent = panel.title;
    $("cc-do-sub").textContent = panel.subline;
    var head = $("cc-head");
    head.innerHTML = "";
    panel.columns.forEach(function (c) { head.appendChild(el("span", "c-" + c.key, c.label)); });
    var mount = $("cc-actions");
    mount.innerHTML = "";
    // Never a blank box: while the plans are read the panel says which one it
    // is on, and the rows appear under it when the reading is done; with no row
    // to show, the server's words say why (block 27, section 6).
    if (d.reading_what) mount.appendChild(el("div", "placeholder", d.reading_what));
    else if (!panel.actions.length && panel.none) mount.appendChild(el("div", "placeholder", panel.none));
    var actions = state.showAll ? panel.actions : panel.actions.slice(0, panel.shown);
    actions.forEach(function (a) {
      var wrap = actionRow(d, a);
      mount.appendChild(wrap);
      if (state.folds[a.number]) showBehind(wrap, a, true);
    });
    // The column headings stand over rows, never over the sentence alone (block 28,
    // section 5): hidden while no row is drawn - no action, or the reading words up
    // with none under them - and shown again with the first row.
    head.hidden = !actions.length;
    var foot = $("cc-foot");
    foot.innerHTML = "";
    if (panel.actions.length > panel.shown) {
      foot.appendChild(el("span", null, state.showAll ? "" : panel.rest));
      foot.appendChild(clicky("linkish", state.showAll ? "show fewer" : panel.view_the_rest, function () {
        state.showAll = !state.showAll;
        renderDoNext(d);
      }, "the rest of what you could do now, in the same order"));
    }
    window.compassMoney.coinsIn($("command"));
  }

  function actionRow(d, a) {
    var wrap = el("div", "ccaction" + (a.working_out ? " working" : ""));
    var row = el("div", "ccrow");
    // One list of columns names the heading's cells and every row's: the
    // heading used to take "c-project" from the payload while the rows wrote
    // "c-proj" themselves (block 12, section 6g).
    var cells = {};
    d.do_next.columns.forEach(function (c) { cells[c.key] = row.appendChild(el("span", "c-" + c.key)); });
    function cell(key) { return cells[key] || el("span"); }
    var number = cell("n");
    number.textContent = String(a.number);
    // Only a line that jumped the wall carries the arrow; the column is the same
    // width either way, so the project chips stay in one column.
    if (a.clock_mark) number.appendChild(jumpArrow());
    var proj = cell("project");
    proj.appendChild(el("span", "prio " + a.priority.toLowerCase(), a.priority));
    proj.appendChild(el("span", null, a.project));
    var what = cell("what");
    // One line, one thing: its picture stands in front of it.  A folded trip
    // names a place rather than a thing and carries none (block 11, section 11).
    window.compassIcon.before(what, a);
    what.appendChild(el("span", null, a.what));
    if (a.show_the) {
      what.appendChild(clicky("fold linkish", a.show_the, function () { showBehind(wrap, a); },
                              "the steps this one trip covers"));
    }
    // The clock goes on every line whose clock is already running, not only the
    // ones that jumped: the mark is about the deadline, not the order.  It sits
    // inside the START NOW chip, on its own line under the name, as on the plan
    // (block 12, section 5c).
    if (a.start_now || a.start_now_at) what.appendChild(window.compassMarks.startNow(a));
    cell("time").textContent = a.time;
    var marked = cell("marked");
    if (a.can_tick) {
      var said = !!a.said_done_at;
      var doneWords = function (on) { return on ? "☑ done today, you said" : d.do_next.tick; };
      var tickButton = clicky("wp" + (said ? " done" : ""), doneWords(said), function () {
        press(tickButton, "/api/projects/done", { name: a.project, step: a.step, done: !said }, {
          now: function () { tickButton.textContent = doneWords(!said); tickButton.classList.toggle("done", !said); },
          answered: function () { said = !said; }
        });
      }, "the API cannot see this one, so tell it yourself");
      marked.appendChild(tickButton);
    } else {
      marked.appendChild(el("span", "muted", a.marked));
    }
    wrap.appendChild(row);

    var why = el("div", "why");
    if (a.where) why.appendChild(el("span", null, a.where));
    (a.waypoints || []).forEach(function (code) {
      why.appendChild(clicky("wp", code, function (e) { copyCode(code, e.target, a.what); },
                             "copy this waypoint, then paste it into chat"));
    });
    if (a.cost) why.appendChild(el("span", null, " · " + a.cost));
    if (a.why) why.appendChild(el("span", null, " · why now: " + a.why));
    why.appendChild(clicky("linkish", d.do_next.plan_link, function () { openPlan(a); },
                           "open " + a.project + "'s plan at this step"));
    wrap.appendChild(why);
    return wrap;
  }

  function showBehind(wrap, a, want) {
    var open = wrap.querySelector(".ccbehind");
    var wanted = want === undefined ? !open : want;
    if (open && !wanted) { open.parentNode.removeChild(open); state.folds[a.number] = false; return; }
    if (open || !wanted) { return; }
    state.folds[a.number] = true;
    var box = el("div", "ccbehind");
    (a.behind || []).forEach(function (b) {
      var line = el("div", "ccbehindrow");
      var step = el("span", "step", b.step);
      line.appendChild(step);
      window.compassIcon.beside(step, b);
      line.appendChild(el("span", "need", b.need.toLocaleString() + " needed, " + b.have.toLocaleString() + " held"));
      line.appendChild(el("span", "get", b.get));
      box.appendChild(line);
      // The parked spots' line only: each spot's words on one line under its name - where it is and what it gives,
      // the very words of its Your list row - muted, in that row's own "detail" class (block 60, section 1).
      if (a.behind_words && b.how) box.appendChild(el("div", "detail", b.how));
    });
    wrap.appendChild(box);
    window.compassMoney.coinsIn(box);
  }

  function copyCode(text, button, cameFrom) {
    // Every waypoint chip on this screen - Do next, appointments, checklist,
    // parking, Your list - copies its code through here, so here is where the
    // pin is placed: one click copies and marks the map, in the panel on the
    // right and in the map's own window at the same moment.
    if (window.compassMap && window.compassMap.place) {
      window.compassMap.place(text, cameFrom || chipContext(button));
    }
    // ...and the copying itself is the one component every screen uses, so the
    // words and the two seconds are the same here as on the map (block 4, 3.6).
    window.compassChip.copy(button, text);
  }

  function chipContext(button) {
    // The name of the thing the chip belongs to, for the pin to say where it
    // came from.  Every chip passes its own name in; this is only the fallback
    // for one added later that forgets to, and it looks for the row's name
    // rather than reading back the line the chip is sitting in.
    var row = button.closest ? button.closest(".srow, .check, .ccaction") : null;
    var name = row ? row.querySelector(".s-name, .name, .c-what") : null;
    var said = name ? (name.textContent || "") : "";
    return said.replace(/\s+/g, " ").trim().slice(0, 60);
  }

  function openPlan(a) {
    // The Projects screen, at that project, at that step - and everything the
    // way back needs to put this screen down as he left it.
    try {
      sessionStorage.setItem(HAND_OFF, JSON.stringify({
        project: a.project, step: a.step, number: a.number,
        showAll: state.showAll, folds: state.folds,
        scroll: window.pageYOffset || document.documentElement.scrollTop || 0
      }));
    } catch (e) { /* a private window keeps nothing */ }
    if (window.compassProjects) {
      history.pushState({ projects: true }, "", "/projects");
      window.compassProjects.open(a.project);
    } else {
      window.location.href = "/projects";
    }
  }

  // ------------------------------------------------- map, and the gauges --
  function renderMap(d) {
    // The panel's own words come from the Command Center's payload; the map
    // itself is drawn by the map engine off /api/map, so the panel and the
    // window cannot show two different things.
    $("cc-map-title").textContent = d.map.title;
    $("cc-map-sub").textContent = d.map.subline;
    var button = $("cc-map-open");
    button.textContent = d.map.button;
    button.onclick = function () {
      // One map window at a time, and the button brings it to the front if it
      // is already open: the same name every time is what does that.
      window.open("/map", "compass-map", "width=1100,height=760").focus();
    };
    if (window.compassMap) window.compassMap.open();
  }

  function renderGauges(d) {
    $("cc-gauges-title").textContent = d.gauges.title;
    $("cc-gauges-sub").textContent = d.gauges.subline;
    var mount = $("cc-gauges");
    mount.innerHTML = "";
    // No bar to draw: the server's words where the bars go (block 27, section 6).
    if (!(d.gauges.bars || []).length && d.gauges.none) mount.appendChild(el("div", "empty", d.gauges.none));
    (d.gauges.bars || []).forEach(function (g) {
      var box = el("div", "gauge");
      var label = el("div", "lbl");
      label.appendChild(el("span", null, g.what));
      label.appendChild(el("span", "of", g.have.toLocaleString() + " of " + g.need.toLocaleString()));
      box.appendChild(label);
      var bar = el("div", "bar");
      var fill = el("div", null);
      fill.style.width = Math.round(g.fraction * 100) + "%";
      bar.appendChild(fill);
      box.appendChild(bar);
      box.appendChild(el("div", "sub", g.sub));
      mount.appendChild(box);
    });
  }

  // ------------------------------------ what the game is stopping --------
  // One row per project: what is shut, the one thing that opens it, and how
  // many steps wait behind it.  A board that lists only what can be done now
  // showed nothing at all of a High project with ninety-six shut steps (block
  // 11, section 9, his item 16).
  function renderShut(d) {
    var shut = d.shut || {};
    var rows = shut.rows || [];
    $("cc-shut-title").textContent = shut.title || "";
    $("cc-shut-sub").textContent = shut.subline || "";
    var mount = $("cc-shut-rows");
    mount.innerHTML = "";
    if (!rows.length) {
      mount.appendChild(el("div", "empty", shut.none || ""));
    } else {
      rows.forEach(function (r) {
        var row = el("div", "ccrow");
        row.appendChild(el("span", "c-project", r.project));
        var what = el("span", "c-what");
        window.compassIcon.before(what, r);
        what.appendChild(el("span", null, r.what + ": " + r.cause
          + (r.behind ? " \u00b7 " + r.behind.toLocaleString() + " step"
                        + (r.behind === 1 ? "" : "s") + " wait behind it" : "")));
        if (r.others && r.others.length) {
          what.appendChild(el("div", "rnote", r.others.join(" \u00b7 ")));
        }
        row.appendChild(what);
        row.appendChild(el("span", "c-n", r.steps.toLocaleString() + " shut"));
        mount.appendChild(row);
      });
    }
    var unknown = $("cc-shut-unknown");
    unknown.textContent = shut.not_known || "";
    unknown.hidden = !shut.not_known;
    $("cc-shut").hidden = false;
  }

  // ------------------------------------ appointments and the checklist ---
  function renderAppointments(d) {
    var a = d.appointments;
    $("cc-appt-title").textContent = a.title;
    $("cc-appt-sub").textContent = a.subline;
    var mount = $("cc-appts");
    mount.innerHTML = "";
    // A row says when it starts and where to go, and nothing else: the owner
    // cut durations from every appointment on 2026-09-13.
    // The box's one waypoint chip: every row's code, the plan rows', his pins' and the tasks' (block 40, section 3).
    function chip(code, row) {
      return clicky("wp", code, function (e) { copyCode(code, e.target, row.what); },
                    "copy this waypoint, then paste it into chat");
    }
    function whereCell(row) {
      var where = el("span", "detail");
      if (row.where) where.appendChild(el("span", null, row.where + " "));
      if (row.waypoint) where.appendChild(chip(row.waypoint, row));
      return where;
    }
    // His pins first, then what his plans need (block 41, section 1a; his "my pin first obviously"): the order of
    // compass.screens.command.rows_in_order, which the overlay's "Next" follows too.
    function drawNeeded() {
      if (!a.needed.length) mount.appendChild(el("div", "empty", a.none_needed));
      a.needed.forEach(function (row) {
        var line = el("div", "check");
        line.appendChild(el("span", "name", row.what));
        line.appendChild(el("span", "state", row.when));
        var detail = whereCell(row);
        detail.appendChild(el("span", null, (row.where || row.waypoint ? " · " : "") + row.why));
        line.appendChild(detail);
        mount.appendChild(line);
      });
    }
    // A row of the picture's own shapes (block 40, section 3): plain sentences drawn from pieces - an item's icon
    // before its name, a waypoint as the code chip - the tick first on a task row (the game's words in the
    // checklist's ok / not-yet colours, or his own tick chip), then the link that takes it off: "unpin" on a pin,
    // "remove" on a row he listed - it takes the row off his list, as Your list's "remove" does (block 56, section 4;
    // the block-55 check's Finding 14).
    var UNPIN = { text: "unpin", title: "take it off the Command Center" };
    var REMOVE = { text: "remove", title: "take it off your list" };
    function pieces(holder, list, row) {
      (list || []).forEach(function (p) {
        if (p.t !== undefined) holder.appendChild(document.createTextNode(p.t));
        else if (p.i) { var drawn = window.compassIcon.make(p.i); if (drawn) holder.appendChild(drawn); }
        else if (p.w) holder.appendChild(chip(p.w, row));
      });
      return holder;
    }
    function shapedRow(row, takeIt, link) {
      var line = el("div", "check");
      var name = el("span", "name");
      if ((row.name || []).length) pieces(name, row.name, row); else name.textContent = row.what;
      line.appendChild(name);
      line.appendChild(el("span", "state", row.when));
      var detail = el("span", "detail");
      var tick = row.tick;
      if (tick && tick.by_api) detail.appendChild(el("span", tick.ok ? "ok" : "notyet", tick.text));
      else if (tick) {
        var ticked = !!tick.ticked;
        var chip = clicky("wp" + (ticked ? " done" : ""), tick.text, function () {
          press(chip, "/api/command/tick", { id: row.id, done: !ticked }, {
            now: function () {
              if (!tick.pressed) return;
              chip.textContent = tick.pressed.text;
              chip.classList.toggle("done", !!tick.pressed.ticked);
            },
            answered: function () { ticked = !ticked; }
          });
        }, "the API cannot see this one, so tell it yourself");
        detail.appendChild(chip);
      }
      if (tick && (row.pieces || []).length) detail.appendChild(document.createTextNode(" "));
      pieces(detail, row.pieces, row);
      detail.appendChild(document.createTextNode(" "));
      detail.appendChild(clicky("linkish", link.text, takeIt(line), link.title));
      line.appendChild(detail);
      return line;
    }
    // "Pinned by you: none yet." only when the box holds nothing of his - no pin and no row he listed (block 56,
    // section 4; his 412): it stood above his three listed chests.
    if (!a.pinned.length && !(a.yours || []).length) mount.appendChild(el("div", "empty", a.none_pinned));
    a.pinned.forEach(function (row) {
      if (row.shape) {
        mount.appendChild(shapedRow(row, function (line) { return takeOff(line, "/api/command/unpin", row.id); },
                                    UNPIN));
        return;
      }
      var line = el("div", "check");
      line.appendChild(el("span", "name", row.what));
      line.appendChild(el("span", "state", row.when));
      var detail = whereCell(row);
      // A boss or a map chest carries the game's own tick beside its time
      // (block 12, section 5b): "world boss · not done today".
      // Done today, its tick in the listed row's green (the checklist's "ok" class; block 58, section 2; his 429).
      var kindWords = (row.where || row.waypoint ? " · " : "") + row.kind;
      if (row.tick && row.done) {
        // Only the game's words green ("done today"), as on the listed row; "read at" stays grey.
        var cut = row.tick.indexOf(" · ");
        detail.appendChild(el("span", null, kindWords + " · "));
        detail.appendChild(el("span", "ok", cut < 0 ? row.tick : row.tick.slice(0, cut)));
        detail.appendChild(el("span", null, (cut < 0 ? "" : row.tick.slice(cut)) + " · pinned by you "));
      } else {
        detail.appendChild(el("span", null, kindWords + (row.tick ? " · " + row.tick : "") + " · pinned by you "));
      }
      detail.appendChild(clicky("linkish", UNPIN.text, takeOff(line, "/api/command/unpin", row.id), UNPIN.title));
      line.appendChild(detail);
      mount.appendChild(line);
    });
    // What he listed himself, after his pins: his own words, ticked by him (the picture's P3 rows 4 and 5).
    (a.yours || []).forEach(function (row) {
      mount.appendChild(shapedRow(row, function (line) { return takeOff(line, "/api/command/remove", row.id); },
                                  REMOVE));
    });
    // Then what his plans need: Compass's suggestion after his own word.
    drawNeeded();
    // What he watches in the gem store: the very lines the store's own "What
    // Appointments will say" shows, made by one function (block 13, 5d).  The
    // part is there only when it has lines.
    if ((a.watched || []).length) {
      mount.appendChild(el("div", "apptwatched", a.watched_title));
      a.watched.forEach(function (row) {
        var line = el("div", "check");
        var name = el("span", "name");
        window.compassIcon.before(name, row);
        name.appendChild(document.createTextNode(row.name));
        line.appendChild(name);
        line.appendChild(el("span", "state", row.when));
        line.appendChild(el("span", "detail", row.rest));
        mount.appendChild(line);
      });
    }
    var pick = picker($("cc-pin"), { placeholder: a.pin_box, search: searchFor,
      onPick: function (o) {
        // The search box holds what he picked and takes no second pick until the pin has answered.
        press($("cc-pin").querySelector("input"), "/api/command/pin", { what: o.what, kind: o.kind, key: o.key },
              { answered: function () { pick.clear(); } });
      } });
    state.pinPicked = pick;
    // His own rows are added here, with the add row that was the checklist's (block 40, section 3).
    $("cc-own-note").textContent = a.note;
    var cadence = $("cc-add-cadence");
    if (!cadence.options.length) {
      ["daily", "weekly", "once"].forEach(function (word) {
        var option = document.createElement("option");
        option.value = word; option.textContent = word;
        cadence.appendChild(option);
      });
    }
    var add = picker($("cc-add"), { placeholder: a.add_box, search: searchFor,
      none: "nothing on the list matches that - your own words are fine" });
    state.picked = add;
    $("cc-add-go").onclick = function () {
      var chosen = add.value();
      var typed = add.typed();
      if (!chosen && !typed) return;
      press($("cc-add-go"), "/api/command/activity", chosen
        ? { what: chosen.what, kind: chosen.kind, key: chosen.key,
            cadence: cadence.value, at: $("cc-add-at").value }
        : { what: typed, cadence: cadence.value, at: $("cc-add-at").value },
        { answered: function () { add.clear(); $("cc-add-at").value = ""; } });
    };
  }

  // ------------------------------------------------------ parking spots --
  // Folded under Your list: the spots that feed a project first, then the rest
  // by what a visit is worth.  No row ever names a character - he decides who
  // stands where.
  function renderParking(d) {
    var box = $("cc-parking");
    if (!box) return;
    var p = (d.checklist || {}).parking;
    box.innerHTML = "";
    if (!p) return;
    var head = el("div", "check");
    head.appendChild(el("span", "name", p.title));
    var control = el("span", "state");
    control.appendChild(clicky("linkish", state.parkingOpen ? p.hide : p.show, function () {
      state.parkingOpen = !state.parkingOpen;
      renderParking(d);
      shareTheColumns();
    }, "the spots on record, and what each one gives"));
    head.appendChild(control);
    head.appendChild(el("span", "detail", p.subline));
    box.appendChild(head);
    if (!state.parkingOpen) return;
    var table = el("div", "spots");
    var header = el("div", "srow head");
    (p.columns || []).forEach(function (c) { header.appendChild(el("span", "s-" + c.key, c.label)); });
    table.appendChild(header);
    (p.rows || []).forEach(function (row) {
      var r = el("div", "srow" + (row.muted ? " muted" : ""));
      // The heading's list of columns names every row's cells too (block 12,
      // section 6g): one list, so a heading and its cells cannot drift apart.
      var cells = {};
      (p.columns || []).forEach(function (c) { cells[c.key] = r.appendChild(el("span", "s-" + c.key)); });
      function cell(key) { return cells[key] || el("span"); }
      cell("name").textContent = row.name;
      var where = cell("where");
      where.textContent = row.where + (row.waypoint ? " " : "");
      if (row.waypoint) {
        where.appendChild(clicky("wp", row.waypoint,
                                 function (e) { copyCode(row.waypoint, e.target, row.name); },
                                 "copy this waypoint, then paste it into chat"));
      }
      var gives = cell("gives");
      gives.textContent = row.gives;
      if (row.also_called) gives.title = "Fast Farming calls it: " + row.also_called;
      cell("often").textContent = row.often || "";
      // Fast Farming's own figure, with his name on the column heading.  Never
      // a nought where he has no figure: that would be a claim he never made.
      cell("worth").appendChild(window.compassMoney.coins(row.worth, { none: "not on his page" }));
      cell("feeds").textContent = row.feeds;
      var park = cell("park");
      if (row.action) {
        var parked = !!row.parked, actions = p.actions || {};
        var look = function (button, on) {
          button.textContent = (on ? actions.parked : actions.park) || button.textContent;
          button.classList.toggle("on", on);
          button.title = on ? "take this spot off your list" : "put this spot on your list, daily";
        };
        var parkButton = clicky("btn small" + (parked ? " on" : ""), row.action, function () {
          press(parkButton, "/api/command/park", { what: row.name }, {
            now: function () { look(parkButton, !parked); },
            answered: function (answer) { parked = !!answer.parked; look(parkButton, parked); }
          });
        }, parked ? "take this spot off your list" : "put this spot on your list, daily");
        park.appendChild(parkButton);
      }
      table.appendChild(r);
    });
    box.appendChild(table);
    window.compassMoney.coinsIn(box);
  }

  function renderChecklist(d) {
    var c = d.checklist;
    $("cc-check-title").textContent = c.title;
    $("cc-check-sub").textContent = c.subline;
    $("cc-game-lists").textContent = c.game_lists;
    $("cc-your-list").textContent = c.your_list;
    var game = $("cc-game-rows");
    game.innerHTML = "";
    (c.rows || []).forEach(function (row) {
      var line = el("div", "check");
      line.appendChild(el("span", "name", row.name));
      var state_ = el("span", "state " + (row.ok ? "ok" : "notyet"), row.state);
      // The reset's short form on one line, its whole sentence on hover (block 41, section 1g).
      if (row.state_whole) state_.title = row.state_whole;
      line.appendChild(state_);
      line.appendChild(el("span", "detail", row.detail));
      game.appendChild(line);
    });
    var yours = $("cc-your-rows");
    yours.innerHTML = "";
    (c.yours || []).forEach(function (row) {
      var line = el("div", "check");
      line.appendChild(el("span", "name", row.name));
      var state_ = el("span", "state");
      if (row.by_api) {
        // What the API says, in its own words: "1 of 4 bosses done this week",
        // not a yes to something he half did.
        state_.appendChild(el("span", row.ok ? "ok" : "notyet", row.state));
      } else if (row.by_the_bags) {
        // A parked spot the bags answered for: its words as a chip, not a button - a press took back a tick he never
        // gave and changed nothing (block 56, section 5; the block-55 check's Finding 3).
        state_.appendChild(el("span", "wp done answered", row.state));
      } else {
        var ticked = !!row.ticked;
        var chip = clicky("wp" + (ticked ? " done" : ""), row.state, function () {
          press(chip, "/api/command/tick", { id: row.id, done: !ticked }, {
            now: function () {
              if (!row.pressed) return;
              chip.textContent = row.pressed.state;
              chip.classList.toggle("done", !!row.pressed.ticked);
            },
            answered: function () { ticked = !ticked; }
          });
        }, "the API cannot see this one, so tell it yourself");
        state_.appendChild(chip);
      }
      line.appendChild(state_);
      var detail = el("span", "detail", row.detail + " ");
      // A parked spot carries the waypoint he copies, on the row itself.
      if (row.waypoint) {
        detail.appendChild(clicky("wp", row.waypoint,
                                  function (e) { copyCode(row.waypoint, e.target, row.name); },
                                  "copy this waypoint, then paste it into chat"));
      }
      detail.appendChild(clicky("linkish", "remove", takeOff(line, "/api/command/remove", row.id),
                                "take it off your list"));
      line.appendChild(detail);
      yours.appendChild(line);
    });
    renderParking(d);
  }

  // The Appointments box and the checklist share their columns (block 42, section 1(d); question 231): ONE variable,
  // --cc-state, as wide as the widest state either box draws and never narrower than --cc-state-least, so every state
  // stands on one line and both boxes' columns start at the same x (app.css: one rule for both grids).  Measured again
  // whenever a box is drawn and whenever the Command Center is shown - a hidden screen measures nothing.
  function shareTheColumns() {
    var screen = $("command");
    if (!screen || screen.hidden || !screen.offsetWidth) return;
    var least = parseFloat(getComputedStyle(screen).getPropertyValue("--cc-state-least")) || 0;
    var widest = least;
    screen.querySelectorAll("#cc-appts > .check > .state, #cc-check-lists .check > .state").forEach(function (one) {
      widest = Math.max(widest, Math.ceil(one.scrollWidth));
    });
    screen.style.setProperty("--cc-state", widest + "px");
    fitTheParkColumn();
  }

  // The Parking spots list's park column as wide as "parked · take it off" on one line at the page's own lettering
  // (block 56, section 6; the block-55 report's Finding 2: its 130 px wrapped it to two lines, 56 px high): measured,
  // never a guess - the words in a hidden button of the parked look, drawn in a park cell - and set as --s-park on the
  // list, so the heading and every row share it.
  function fitTheParkColumn() {
    var table = document.querySelector("#cc-parking .spots");
    var p = ((state.data || {}).checklist || {}).parking;
    var cell = table && table.querySelector(".srow:not(.head) .s-park");
    if (!cell || !p || !table.offsetWidth) return;
    var probe = el("button", "btn small on", (p.actions || {}).parked || "");
    probe.style.position = "absolute";
    probe.style.visibility = "hidden";
    cell.appendChild(probe);
    var wide = Math.ceil(probe.getBoundingClientRect().width);
    probe.remove();
    if (wide > 0) table.style.setProperty("--s-park", wide + "px");
  }

  // ---------------------------------------------------------- the screen --
  // Told by the one function that decides which screen is shown.
  function shown(name) {
    state.showing = name === "command";
    if (state.showing) shareTheColumns();
  }

  // "Since you last looked, 23:00: 2 watch conditions met · nothing new on what
  // you watch in the gem store".  Each part opens its own screen.  Nothing pops
  // up: this line is how he is told (a met watch also sounds, on the PC he plays
  // on, since block 35).
  function renderQuiet(quiet) {
    var line = $("cc-quiet");
    if (!line) return;
    if (!quiet) { line.hidden = true; return; }
    line.innerHTML = "";
    line.hidden = false;
    line.appendChild(el("span", "lead", quiet.lead));
    (quiet.parts || []).forEach(function (part, at) {
      if (at) line.appendChild(el("span", "sep", "·"));
      var link = el("button", "linkish", part.words);
      link.type = "button";
      link.addEventListener("click", function () {
        // The store part opens the Gem store tab with "watched" on (block 13, 5e);
        // the watch part the Item tab, resting on his watch list (block 34, 5).
        var opens = String(part.opens || "");
        if (opens.indexOf("gemstore") === 0 && window.compassGemStore) {
          window.compassGemStore.open({ filter: opens.split(":")[1] || "" });
        } else if (opens === "item:watch-list" && window.compassMarket) {
          window.compassMarket.openWatchList();
        } else if (window.compassMarket) {
          window.compassMarket.open(opens);
        }
      });
      line.appendChild(link);
    });
    line.appendChild(el("span", "muted", "· " + quiet.note));
  }

  function working(on, said) {
    var box = $("cc-working");
    box.hidden = !on;
    if (said !== undefined) box.textContent = said;
  }

  // While the plans are being read the answer comes back at once with the
  // panels that do not need one, and the screen asks again in a moment.  It
  // never sits on a blank waiting: a plan is a minute's work.
  function askAgainSoon() {
    if (state.readingTimer) window.clearTimeout(state.readingTimer);
    state.readingTimer = window.setTimeout(function () {
      state.readingTimer = 0;
      reload();
    }, 2000);
  }

  // Only the newest answer is drawn (block 56, section 2; the block-55 check's Finding 9; his 414).  Every reload
  // carries a number; an answer to an older one is dropped.  A park, then a deliberate second press 1.5 s later: the
  // first reload's answer came back at 45.6 s, after the second's, and was drawn last - "parked · take it off" for a
  // spot no longer on his list.
  var asked = 0;
  function reload() {
    var mine = ++asked;
    return api("/api/command").then(function (d) {
      if (mine !== asked) return;                  // a newer reload was asked since: its answer is the one drawn
      // Rendered whether or not this screen is the one being shown; never
      // shown by arriving.  He may have moved on a minute ago.
      if (d.error) {
        working(true, d.error === "loading"
          ? "Still reading your data." : "Could not work out what to do next: " + d.error);
        askAgainSoon();
        return;
      }
      working(!!d.reading, d.intro || "");
      renderQuiet(d.quiet);
      state.data = d;
      state.stamp = d.stamp || "";
      renderDoNext(d);
      renderMap(d);
      renderGauges(d);
      renderShut(d);
      renderAppointments(d);
      renderChecklist(d);
      window.compassMoney.coinsIn($("command"));
      shareTheColumns();
      if (state.restoreScroll) {
        var back = state.restoreScroll;
        state.restoreScroll = 0;
        window.scrollTo(0, back);
      }
      if (d.reading) askAgainSoon();
    }).catch(function () {
      if (mine === asked) working(true, NO_ANSWER);
    });
  }

  function open() {
    window.compassScreens.show("command");
    var back = null;
    try { back = JSON.parse(sessionStorage.getItem(HAND_OFF) || "null"); } catch (e) { /* ignore */ }
    if (back) {
      // He went to a plan and came back: the same folds, the same "view the
      // rest", the same place on the page.
      state.showAll = !!back.showAll;
      state.folds = back.folds || {};
      state.restoreScroll = back.scroll || 0;
      try { sessionStorage.removeItem(HAND_OFF); } catch (e) { /* ignore */ }
      if (state.data) { renderDoNext(state.data); }
    }
    // Asked again only when something it rests on moved (block 15, section 4a):
    // a priority he had just saved, a project he had just added, move the stamp,
    // so what block 10's section 6 fixed stays fixed - Obsidian Light Pants read
    // HIGH for three minutes once - and a click on a tab where nothing moved
    // draws nothing again.  The quiet line counts from this look either way.
    window.compassStamps.whenMoved("command", state.stamp, function () { return reload(); },
                                   function (said) { if (said && said.quiet) renderQuiet(said.quiet); });
    if (state.restoreScroll) {
      var to = state.restoreScroll;
      state.restoreScroll = 0;
      window.scrollTo(0, to);
    }
  }

  $("nav-command").addEventListener("click", function () {
    history.pushState({ command: true }, "", "/command");
    open();
  });
  window.addEventListener("popstate", function () {
    var path = location.pathname;
    if (path === "/" || path.indexOf("/command") === 0) open();
  });

  window.compassCommand = { open: open, reload: reload, shown: shown };
})();
