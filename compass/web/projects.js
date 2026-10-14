/* The Projects screen.

   Layout from the owner's design session on 2026-09-11; the written-down copy
   is docs/projects-screen-layout.md.  Column widths and headers come down in
   the payload from the one shared column list, so nothing is repeated here.

   One menu control is used everywhere a choice is made: the priority menu, the
   "+N more" tab menu, and anything added later. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { open: "", data: null, showAll: false, from: null,
                restoreScroll: 0, landedOn: null };

  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) {
      return r.json().then(function (j) { j.__status = r.status; return j; });
    });
  }
  function post(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify(body || {}) }).then(function (r) { return r.json(); });
  }
  // A project add's one-press guard (block 56, section 5): the thing being added -> true while its post is out, then
  // the moment its answer came.
  var ONE_PRESS_MS = 1000;
  var adding = {};
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  // Anything clickable is a real button, so it can be reached with the keyboard
  // and read out as a control rather than as decoration.
  function clicky(cls, text, onClick, title) {
    var b = el("button", cls, text);
    b.type = "button";
    if (title) b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }

  // ------------------------------------------------- the one menu control --
  // A list of choices with a tick column.  Opening one closes any other, and a
  // click anywhere else closes it: there is never more than one menu open.
  var openMenu = null;
  function closeMenu() {
    if (!openMenu) return;
    if (openMenu.menu.parentNode) openMenu.menu.parentNode.removeChild(openMenu.menu);
    if (openMenu.scrim.parentNode) openMenu.scrim.parentNode.removeChild(openMenu.scrim);
    openMenu = null;
  }
  function menu(button, options, opts) {
    opts = opts || {};
    button.addEventListener("click", function (e) {
      e.stopPropagation();
      var wasMine = openMenu && openMenu.button === button;
      closeMenu();
      if (wasMine) return;
      var box = el("div", "menu" + (opts.right ? " right" : ""));
      options.forEach(function (o) {
        var row = el("button", "menu-item");
        row.type = "button";
        row.appendChild(el("span", "tick", o.chosen ? "✓" : ""));
        row.appendChild(el("span", "label", o.label));
        if (o.note) row.appendChild(el("span", "note", o.note));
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

  function copyCode(code, button) {
    var said = button.textContent;
    function done(ok) {
      button.textContent = ok ? "copied" : "press Ctrl+C";
      setTimeout(function () { button.textContent = said; }, 1400);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(code).then(function () { done(true); }, function () { done(false); });
      return;
    }
    var box = document.createElement("textarea");
    box.value = code;
    document.body.appendChild(box);
    box.select();
    try { done(document.execCommand("copy")); } catch (e) { done(false); }
    document.body.removeChild(box);
  }

  // ------------------------------------------------------------ the tabs --
  function renderTabs(d) {
    var row = $("proj-tabs");
    row.innerHTML = "";
    d.tabs.forEach(function (t) {
      var b = el("button", "tab-btn" + (t.open ? " on" : ""), t.label);
      b.type = "button";
      // The tooltip says the priority and how far on it is; the tab's own name
      // has to come first, or the button is called "Medium, 0%" by anything
      // that reads the page rather than looks at it.
      b.title = t.label + " - " + t.note;
      b.addEventListener("click", function () { openProject(t.name); });
      row.appendChild(b);
    });
    if (d.folded && d.folded.length) {
      var wrap = el("div", "menuwrap");
      var more = el("button", "tab-btn", "+" + d.folded.length + " more ▾");
      more.type = "button";
      menu(more, d.folded.map(function (t) {
        return { label: t.label, note: t.note, chosen: t.open, pick: function () { openProject(t.name); } };
      }));
      wrap.appendChild(more);
      row.appendChild(wrap);
    }
    row.appendChild(el("div", "spacer"));
    var add = el("button", "btnish", "+ New project");
    add.type = "button";
    add.addEventListener("click", function () { newProject(add); });
    row.appendChild(add);
  }

  // ---------------------------------------------------------- the header --
  function renderHeader(d) {
    var h = d.header, head = $("proj-head");
    head.innerHTML = "";
    if (!h || !h.name) return;
    head.appendChild(el("h1", null, h.name));
    var chip = el("span", "chip " + (h.priority === "High" ? "BLOCKED" : h.priority === "Low" ? "DONE" : "WAITING"), h.chip);
    head.appendChild(chip);
    head.appendChild(el("div", "muted", h.what + (h.started ? ", started " + h.started : "")));
    head.appendChild(el("div", "spacer"));

    var wrap = el("div", "menuwrap");
    var prio = el("button", "btnish", "Priority: " + h.priority + " ▾");
    prio.type = "button";
    menu(prio, (d.priorities || []).map(function (p) {
      return { label: p, chosen: p === h.priority,
               pick: function () { post("/api/projects/priority", { name: h.name, priority: p }).then(reload); } };
    }), { right: true });
    wrap.appendChild(prio);
    head.appendChild(wrap);

    // Cheapest or fastest, beside the priority and in the same menu: what the
    // plan optimises for is his choice, one project at a time.
    var forwrap = el("div", "menuwrap");
    var planfor = el("button", "btnish", "Plan for: " + (h.plan_for || "cheapest") + " ▾");
    planfor.type = "button";
    menu(planfor, (d.plan_for_choices || []).map(function (p) {
      return { label: p, chosen: p === h.plan_for,
               pick: function () { post("/api/projects/plan-for", { name: h.name, plan_for: p }).then(reload); } };
    }), { right: true });
    forwrap.appendChild(planfor);
    head.appendChild(forwrap);

    // Remove asks in place.  The button becomes the question; there is no pop-up.
    var slot = el("span", "asks");
    var remove = el("button", "btnish warn", "Remove");
    remove.type = "button";
    remove.addEventListener("click", function () {
      slot.innerHTML = "";
      slot.appendChild(el("span", null, h.remove_asks));
      var yes = el("button", "btnish warn", "Yes, remove");
      yes.type = "button";
      yes.addEventListener("click", function () {
        post("/api/projects/remove", { name: h.name }).then(function (r) {
          state.open = r.open || ""; reload();
        });
      });
      var no = el("button", "btnish", "No");
      no.type = "button";
      no.addEventListener("click", function () { renderHeader(d); });
      slot.appendChild(yes); slot.appendChild(no);
    });
    slot.appendChild(remove);
    head.appendChild(slot);
  }

  // ------------------------------------------- making it, or buying it ----
  // A project is a statement of intent to make the thing, so the plan is the
  // making route.  He is still owed the other number, on one line above.
  function renderCompare(d) {
    var box = $("proj-compare");
    var text = (d.comparison || {}).text || "";
    box.textContent = text;
    box.hidden = !text;
  }

  // --------------------------------------------------------- the summary --
  function renderBoxes(d) {
    var row = $("proj-boxes");
    row.innerHTML = "";
    (d.summary || []).forEach(function (b) {
      var box = el("div", "box4 tint-" + b.tint);
      box.appendChild(el("h3", null, b.title));
      box.appendChild(el("div", "val", b.value));
      if (b.bar !== undefined && b.bar !== null) {
        var bar = el("div", "bar"), fill = el("div");
        fill.style.width = Math.round(b.bar * 100) + "%";
        bar.appendChild(fill);
        box.appendChild(bar);
      }
      box.appendChild(el("div", "sub", b.sub));
      row.appendChild(box);
    });
  }

  // ------------------------------------------------------------ the plan --
  function cellStyle(cell, column) {
    // A width of "84px" is fixed; anything else is a flex shorthand.
    if (/^[\d.]+px$/.test(column.width)) { cell.style.width = column.width; cell.style.flex = "none"; }
    else cell.style.flex = column.width;
    if (column.numeric) cell.classList.add("n");
  }

  // Which PC read what the plans stand on and when, and the control that reads
  // it again (block 53, sections 3 and 5): "your account as read on
  // CHINO-DESKTOP at 22:41; the game's API is up to about five minutes behind
  // the game, and the bank and material storage can take longer; next read at
  // 22:51" (block 55, section 2).  The game's own delay is said on the board,
  // so pressing it twice in a minute reading the same bags twice is no surprise.
  // The note beside the control is for what a press found.
  function renderAccount(d) {
    var a = d.account || {};
    $("plan-account").textContent = a.line || ("account read " + (a.age || "not recorded"));
    $("plan-account-note").textContent = "";
  }

  // The press reads the account on THIS PC, whichever PC it is, when its
  // settings hold a key (block 53, section 2); the line then names this PC.
  function refreshAccount() {
    var button = $("plan-refresh"), was = button.textContent;
    button.disabled = true;
    button.textContent = "Reading";
    $("plan-account").textContent = "reading the account now";
    post("/api/account/refresh", {})
      .then(function (r) {
        if (!r || r.ok !== true) {
          button.disabled = false;
          button.textContent = was;
          $("plan-account").textContent = "could not read the account";
          $("plan-account-note").textContent = (r && r.problem) || "the local server did not answer";
          return;
        }
        // Every area is recorded as read or not, so a bank that refused says so
        // here rather than quietly showing an empty bank - after the reload,
        // which draws the account line again.
        return reload().then(function () {
          button.disabled = false;
          button.textContent = was;
          if (r.problems && r.problems.length) {
            $("plan-account-note").textContent = r.problems.join("; ");
          }
        });
      })
      .catch(function (e) {
        button.disabled = false;
        button.textContent = was;
        $("plan-account").textContent = "could not read the account";
        $("plan-account-note").textContent = String(e);
      });
  }

  function renderPlan(d) {
    $("plan-title").textContent = "The plan for " + (d.header.name || "");
    renderAccount(d);
    $("plan-sub").textContent = d.subtitle || "";
    var foot = $("plan-foot");
    foot.textContent = d.footnote || "";
    // The plan's own notes, under the gates sentence: one line each, in the
    // plan's order, every note the plan carries and only those (block 52,
    // section 1).  They reached the printed plan and this page's data, and the
    // page drew none of them.
    (d.notes || []).forEach(function (note) { foot.appendChild(el("div", "plannote", note)); });

    var rows = $("plan-rows");
    rows.innerHTML = "";
    var head = el("div", "planrow head");
    d.columns.forEach(function (c) {
      var cell = el("div", "cell muted", c.label);
      cellStyle(cell, c);
      head.appendChild(cell);
    });
    rows.appendChild(head);

    var lines = state.showAll ? d.lines : d.lines.slice(0, d.shown);
    lines.forEach(function (line) { rows.appendChild(planRow(d, line)); });

    var hidden = d.total - lines.length;
    var all = $("plan-all");
    all.hidden = d.total <= d.shown;
    all.textContent = state.showAll ? "show fewer" : "show all " + d.total;
    all.onclick = function () { state.showAll = !state.showAll; renderPlan(d); };
    if (hidden > 0 && !state.showAll) {
      var note = el("div", "planfoot", hidden.toLocaleString() + " more step"
                                 + (hidden === 1 ? "" : "s") + " folded.");
      rows.appendChild(note);
    }
    window.compassMoney.coinsIn($("projects"));
  }

  // The ways fold, under the row it belongs to and across the whole width: the
  // ways are about the step, not about one cell of it.
  function waysFold(d, line, row) {
    var open = row.nextSibling;
    if (open && open.classList && open.classList.contains("waysfold")) {
      open.parentNode.removeChild(open);
      return;
    }
    var box = el("div", "waysfold");
    box.appendChild(el("div", "wayssub", line.ways_sub));
    var head = el("div", "wayrow head");
    // "cost", in whatever it is paid in, and what he holds of it beside it
    // (block 11, section 7).
    ["", "", "cost", "you have", "time", ""].forEach(function (label, i) {
      head.appendChild(el("span", "w" + i + (label ? "" : " blank"), label));
    });
    box.appendChild(head);
    (line.ways || []).forEach(function (way, i) {
      var r = el("div", "wayrow");
      r.appendChild(el("span", "w0", String(i + 1)));
      var what = el("span", "w1");
      // The picture of what this way names, by the one shared icon; a way that
      // names nothing with a picture keeps the place empty (block 12, 5a).
      window.compassIcon.before(what, way.thing || {});
      what.appendChild(el("span", null, way.words));
      if (way.waypoint) {
        what.appendChild(clicky("wp", way.waypoint, function (e) { copyCode(way.waypoint, e.target); },
                                "copy this waypoint, then paste it into chat"));
      } else if (way.no_code) {
        // Why there is no chip here, in the place the chip would have been
        // (block 11, section 7, his item 27).
        what.appendChild(el("span", "wp plain", way.no_code));
      }
      // What the vendor allows and charges follows the chip, so the code sits
      // beside the place it belongs to rather than at the end of the row:
      // "Manfred Njallson, Lion's Arch Aerodrome [&...], 10 a week, for ...".
      if (way.after) what.appendChild(el("span", null, ", " + way.after));
      if (way.short) what.appendChild(el("span", "muted", " \u00b7 " + way.short));
      if (way.too_long) what.appendChild(el("span", "muted", " \u00b7 " + way.too_long));
      r.appendChild(what);
      r.appendChild(el("span", "w2", way.cost));
      r.appendChild(el("span", "w3", way.you_have || ""));
      r.appendChild(el("span", "w4", way.time));
      var pick = el("span", "w5");
      if (way.in_use) {
        pick.appendChild(el("span", "muted", way.state + " \u00b7 "));
        pick.appendChild(clicky("linkish", way.action, function () {
          post("/api/projects/way", { name: d.header.name, step: line.step, key: "" }).then(reload);
        }, "go back to the way Compass works out"));
      } else {
        pick.appendChild(clicky("linkish", way.action, function () {
          post("/api/projects/way", { name: d.header.name, step: line.step, key: way.key,
                                      words: way.words, copper: way.copper, time: way.time }).then(reload);
        }, "plan this step this way until you say otherwise"));
      }
      r.appendChild(pick);
      box.appendChild(r);
    });
    row.parentNode.insertBefore(box, row.nextSibling);
    window.compassMoney.coinsIn(box);
  }

  // Where a hover box goes: under its icon, or above it when there is no room
  // below, and always inside the window.  It is fixed to the window, so
  // opening one changes no size, no scroll bar and no row's position (block
  // 11, section 7).
  function placeTheBox(icon, box) {
    var was = box.style.display;
    box.style.display = "block";
    box.style.visibility = "hidden";
    var at = icon.getBoundingClientRect();
    var size = box.getBoundingClientRect();
    var gap = 6;
    var below = window.innerHeight - at.bottom;
    var top = below >= size.height + gap ? at.bottom + gap : Math.max(gap, at.top - size.height - gap);
    var left = Math.min(Math.max(gap, at.left - size.width + at.width),
                        window.innerWidth - size.width - gap);
    box.style.top = Math.round(top) + "px";
    box.style.left = Math.round(Math.max(gap, left)) + "px";
    box.style.visibility = "";
    box.style.display = was;
  }

  function planRow(d, line) {
    var row = el("div", "planrow");
    // The Command Center hands over a step by name; the row carries it so the
    // plan can be opened at that step rather than at the top.
    if (line.step) row.dataset.step = line.step;
    // A collection opens up into its parts: the collection is the heading and
    // its parts sit under it, so the group reads as one thing on the screen.
    if (line.heading) row.classList.add("heading");
    if (line.group) row.classList.add("part");
    d.columns.forEach(function (c) {
      var cell = el("div", "cell");
      cellStyle(cell, c);
      if (c.key === "state") {
        // NOT KNOWN is two words; a class cannot hold the space (block 11,
        // section 2).
        cell.appendChild(el("span", "chip " + line.state.replace(/\s+/g, "-"), line.state));
      } else if (c.key === "kind") {
        cell.classList.add("kind");
        cell.textContent = line.kind;
      } else if (c.key === "step") {
        cell.classList.add("stepcell");
        if (line.group) cell.classList.add("under");
        // The game's own picture before the name, the one shared control
        // (block 11, section 11).
        window.compassIcon.before(cell, line);
        cell.appendChild(el("span", null, line.step));
        if (line.ways_label) {
          cell.appendChild(clicky("fold linkish", line.ways_label + " \u25be", function () {
            waysFold(d, line, row);
          }, "the ways of getting the rest of this, cheapest by coin"));
        }
        if (line.other_ways) {
          cell.appendChild(clicky("linkish", "other ways ↗", function () { otherWays(d, line); },
                                  "see every way of getting this, and pick one"));
        }
        // Only where nothing anywhere knows how this is made: on every other
        // line a recipe is already on record, and offering it there would ask
        // him to type in what Compass already has.
        if (line.no_recipe && line.item_id) {
          cell.appendChild(clicky("linkish", "record how it is made", function () { otherWays(d, line); },
                                  "the wiki and the addon database do not know this one; tell Compass yourself"));
        }
        // A step whose clock is already running says so on whichever screen he
        // reads, in the same chip, on its own line under the name.  A line that
        // waits for days says how many; one that waits for a clock says the
        // time, because "0 DAYS" is not what a meta waits for.
        if (line.start_now || line.start_now_at) cell.appendChild(window.compassMarks.startNow(line));
      } else if (c.key === "need") {
        cell.textContent = Number(line.need).toLocaleString();
      } else if (c.key === "have") {
        cell.classList.add("muted");
        cell.textContent = Number(line.have).toLocaleString();
      } else if (c.key === "get") {
        cell.textContent = line.get;
        // A row that waits on a step shows its own price, and says so
        // (block 17, section 2): "waits on The Mechanism; its own price 80c".
        if (line.get_hover) cell.title = line.get_hover;
      } else if (c.key === "time") {
        cell.classList.add("muted");
        cell.textContent = line.time;
      } else if (c.key === "how") {
        cell.classList.add("muted");
        cell.appendChild(el("span", null, line.how));
        // The waypoint is the same copyable chip every other screen uses, on
        // the text's centre line.
        (line.waypoints || []).forEach(function (code) {
          cell.appendChild(clicky("wp", code, function (e) {
            copyCode(code, e.target);
          }, "copy this waypoint, then paste it into chat"));
        });
        // Whose recipe this line rests on, and whether anybody has since said
        // something different.  His recipe is the one planned with either way;
        // the sentence only asks him to decide, and compare opens both in place.
        if (line.told_by) cell.appendChild(el("span", "told", line.told_by));
        // What the drop feed saw, and whether the account's reads have caught
        // up.  It never moves the have column: the API stays the truth.
        if (line.seen_in_game) cell.appendChild(el("span", "told seen", line.seen_in_game));
        if (line.disagrees) {
          cell.appendChild(el("span", null, line.disagrees));
          cell.appendChild(el("span", "unconf", " · check in game"));
          cell.appendChild(clicky("linkish", "compare", function () { compareRecipes(d, line, row); },
                                  "see both recipes side by side and say which is right"));
        }
        if (line.unconfirmed) cell.appendChild(el("span", "unconf", " · unconfirmed"));
        // The rest of the explanation, for the row that has more to say than
        // fits on the line (block 11, section 3).  Hover opens it; a click
        // keeps it open, for a screen with no mouse.
        if (line.explain) {
          var wrap = el("span", "whywrap");
          var box = el("span", "whybox", line.explain);
          var icon = clicky("whyicon", "i", function () {
            box.classList.toggle("open");
            if (box.classList.contains("open")) placeTheBox(icon, box);
          }, "the full explanation");
          // Hovering opens it too, and it is placed the same way.
          icon.addEventListener("mouseenter", function () { placeTheBox(icon, box); });
          wrap.appendChild(icon);
          wrap.appendChild(box);
          cell.appendChild(wrap);
        }
        if (line.pinned) {
          cell.appendChild(clicky("wp", "🔒 pinned " + line.pinned.toLocaleString(), function () {
            post("/api/projects/pin", { name: d.header.name, step: line.step, units: 0 }).then(reload);
          }, "these are held for this project whatever the order says; click to unpin"));
        } else if (line.have > 0 && line.state !== "DONE") {
          cell.appendChild(clicky("wp", "🔓 pin " + line.have.toLocaleString(), function () {
            post("/api/projects/pin", { name: d.header.name, step: line.step, units: line.have }).then(reload);
          }, "reserve these to this project, whatever the priority order says"));
        }
        // What another project is holding, named, with the unpin on it.  A line
        // that says "reserved to a project above this one" gives him nothing
        // to act on.
        (line.taken_by || []).forEach(function (held) {
          if (!held.pinned) return;
          cell.appendChild(clicky("wp", "🔒 " + held.units.toLocaleString() + " to " + held.project,
            function () {
              post("/api/projects/pin", { name: held.project, step: line.step, units: 0 }).then(reload);
            },
            "pinned to " + held.project + "; click to unpin and give them back"));
        });
      } else if (c.key === "marked") {
        if (line.can_tick) {
          cell.appendChild(clicky("wp" + (line.said_done_at ? " done" : ""),
            line.said_done_at ? "☑ done today, you said" : "☐ I did this in game",
            function () {
              post("/api/projects/done", { name: d.header.name, step: line.step, done: !line.said_done_at }).then(reload);
            },
            line.said_done_at ? "you said so at " + line.said_done_at
                              : "the API cannot see this one, so tell it yourself"));
        } else {
          cell.appendChild(el("span", "muted", line.marked));
        }
      }
      row.appendChild(cell);
    });
    return row;
  }

  // ----------------------------------------------------- the shared panel --
  function renderShared(d) {
    var s = d.shared || {};
    $("shared-title").textContent = s.title || "Shared work";
    $("shared-sub").textContent = s.subtitle || "";
    var body = $("shared-body");
    body.innerHTML = "";
    var placesMount = $("shared-places");
    if (placesMount) {
      placesMount.innerHTML = "";
      var rows = s.places || [];
      if (rows.length) {
        var head = el("div", "placerow head");
        (s.places_columns || []).forEach(function (label, i) {
          head.appendChild(el("span", "p" + i, label));
        });
        placesMount.appendChild(head);
        rows.forEach(function (p) {
          var r = el("div", "placerow");
          var what = el("span", "p0");
          what.appendChild(el("span", null, p.what));
          if (p.waypoint) {
            what.appendChild(clicky("wp", p.waypoint, function (e) { copyCode(p.waypoint, e.target); },
                                    "copy this waypoint, then paste it into chat"));
          }
          r.appendChild(what);
          r.appendChild(el("span", "p1", p.for_what));
          r.appendChild(el("span", "p2", p.said));
          placesMount.appendChild(r);
        });
      }
    }
    var lines = s.sentences || [];
    if (!lines.length) {
      body.appendChild(el("div", "muted", s.none || ""));
    } else {
      lines.forEach(function (t) { body.appendChild(el("div", null, t)); });
    }
    $("shared-rule").textContent = s.rule || "";
  }

  // ------------------------------------------------ two recipes, compared --
  // Opened in place, under the line that says they disagree: both ingredient
  // lists side by side, and the two answers.  His stays until he says so - this
  // box is the only thing that can stand his recipe down, and only he can.
  function compareRecipes(d, line, row) {
    var already = row.nextSibling;
    if (already && already.classList && already.classList.contains("recipecompare")) {
      already.parentNode.removeChild(already);
      return;
    }
    api("/api/recipes/compare?item_id=" + encodeURIComponent(line.item_id)).then(function (r) {
      if (r.error) return;
      var box = el("div", "recipecompare");
      var mine = el("div", "side");
      mine.appendChild(el("div", "who", r.told_by || "yours"));
      mine.appendChild(el("div", null, r.mine || ""));
      var theirs = el("div", "side");
      theirs.appendChild(el("div", "who", r.source || "theirs"));
      theirs.appendChild(el("div", null, r.theirs || ""));
      var btns = el("div", "btns");
      btns.appendChild(clicky("btn", "use " + (r.source || "theirs") + "'s", function () {
        post("/api/recipes/decide", { output_item_id: line.item_id, keep_mine: false, against: r.source })
          .then(reload);
      }, "stand your recipe down and plan with theirs from now on"));
      btns.appendChild(clicky("btn quiet", "keep mine", function () {
        post("/api/recipes/decide", { output_item_id: line.item_id, keep_mine: true, against: r.source })
          .then(reload);
      }, "yours is right; stop asking about this one"));
      box.appendChild(mine);
      box.appendChild(theirs);
      box.appendChild(btns);
      row.parentNode.insertBefore(box, row.nextSibling);
      window.compassMoney.coinsIn(box);
    });
  }

  // ------------------------------------------- other ways, and coming back --
  // The plan hands the Item screen a reason for being there: which project, and
  // how many are still needed.  Coming back restores the plan as it was.
  function otherWays(d, line) {
    if (!line.item_id) return;
    var context = { project: d.header.name, step: line.step, need: line.short || line.need,
                    // Which item it is about: the band belongs to that one item and
                    // to no other (block 10, section 4).  Without it the context sat
                    // in sessionStorage for the whole visit and the purple band came
                    // up on an Ancient Bone opened from the Market screen, for a
                    // project that had been removed.
                    item_id: String(line.item_id),
                    open: state.open, showAll: state.showAll,
                    scroll: window.scrollY || document.documentElement.scrollTop || 0,
                    title: document.title };
    try { sessionStorage.setItem("compass.fromPlan", JSON.stringify(context)); } catch (e) { /* private window */ }
    window.location.href = "/item/" + line.item_id + "?for=" + encodeURIComponent(d.header.name) +
      "&step=" + encodeURIComponent(line.step) + "&need=" + context.need;
  }

  // ------------------------------------------------------ a new project ----
  // On the page, never a pop-up.  He types on the tabs row where the button
  // was, and the same menu control lists everything that matches - with its
  // type and rarity, so two things of one name are told apart - and never a
  // guess.
  var picking = null;

  function closePicker() {
    if (!picking) return;
    closeMenu();
    if (picking.wrap.parentNode) picking.wrap.parentNode.removeChild(picking.wrap);
    if (picking.button) picking.button.hidden = false;
    picking = null;
  }

  function newProject(button) {
    closePicker();
    var wrap = el("div", "newproj");
    var box = el("input", "newproj-box");
    box.type = "search";
    box.placeholder = "Search any item, collection or skin";
    box.setAttribute("aria-label", "What are you working towards?");
    var said = el("span", "newproj-said muted", "");
    var anchor = el("div", "menuwrap");
    wrap.appendChild(box);
    wrap.appendChild(anchor);
    wrap.appendChild(said);
    button.hidden = true;
    button.parentNode.insertBefore(wrap, button);
    picking = { wrap: wrap, button: button };
    box.focus();

    var timer = null;
    function look() {
      var typed = box.value.trim();
      if (typed.length < 2) { said.textContent = ""; closeMenu(); return; }
      said.textContent = "looking...";
      api("/api/projects/search?q=" + encodeURIComponent(typed)).then(function (r) {
        var found = r.matches || [];
        if (!found.length) {
          said.textContent = "nothing on your account's data matches that";
          closeMenu();
          return;
        }
        said.textContent = found.length + (found.length === 1 ? " match" : " matches");
        anchor.innerHTML = "";
        var opener = el("button", "btnish", "pick one");
        opener.type = "button";
        menu(opener, found.map(function (m) {
          var extra = [m.rarity, m.type].filter(Boolean).join(" ");
          return {
            label: m.name, note: extra,
            pick: function () {
              // One press at a time (block 56, section 5; the block-55 check's Finding 10): no add while one is out,
              // none within a second of the last add of the same thing; an answer with an error lets it be made again.
              var thing = [m.kind, m.name, m.item_id, m.achievement_id].join("|");
              if (adding[thing] === true || Date.now() - (adding[thing] || 0) < ONE_PRESS_MS) return;
              adding[thing] = true;
              post("/api/projects", { name: m.name, kind: m.kind, item_id: m.item_id,
                                      achievement_id: m.achievement_id, quantity: 1 })
                .then(function (res) {
                  if (!res || res.error) { delete adding[thing]; return; }
                  adding[thing] = Date.now();
                  state.open = res.open || m.name;
                  closePicker();
                  reload();
                }, function () { delete adding[thing]; });
            }
          };
        }));
        anchor.appendChild(opener);
        opener.click();
      });
    }

    box.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(look, 220);
    });
    box.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { closePicker(); }
      if (e.key === "Enter") { clearTimeout(timer); look(); }
    });
  }

  // ------------------------------------------------------------- loading --
  function openProject(name) {
    state.open = name;
    state.showAll = false;
    window.compassScreens.show("projects");
    reload();
  }

  function working(on) {
    // The first plan walks the whole cost tree of every project, which takes
    // seconds.  An empty screen for that long looks broken - but a plan that
    // arrives a minute after he has moved on must not take the screen he moved
    // to, which is what this used to do.
    $("proj-working").hidden = !on;
    ["proj-head", "proj-boxes", "plan-rows"].forEach(function (id) {
      $(id).style.opacity = on ? "0.35" : "";
    });
    // "No projects yet." is the answer about the list as it was: while the plans are worked out - right after he adds
    // a project, or one comes from the other PC - the working words stand alone, never above that sentence (block 57,
    // section 5; his 426).  show() draws it again only when the new answer says the list is empty.
    var empty = $("proj-head").querySelector(".proj-empty");
    if (empty && on) empty.hidden = true;
  }

  // Only the newest answer is drawn (block 56, section 2: the Command Center's Finding 9, the same here): every
  // reload - after a tick, a pin, a way picked, a priority, a project added or removed, a tab - carries a number, and
  // an answer to an older one is dropped, so a late answer never puts back what a newer press changed.
  var asked = 0;
  function reload() {
    var mine = ++asked;
    working(true);
    return api("/api/projects" + (state.open ? "?open=" + encodeURIComponent(state.open) : ""))
      .then(function (d) {
        if (mine !== asked) return;                // a newer reload was asked since: its answer is the one drawn
        working(false);
        if (d.error) {
          $("proj-working").hidden = false;
          $("proj-working").textContent = d.error === "loading"
            ? "Still reading your data."
            : "Could not work out the plans: " + d.error;
          return;
        }
        state.data = d;
        state.stamp = d.stamp || "";
        state.open = d.open || "";
        show(d);
        if (d.rebuilding) askAgainSoon();
      })
      .catch(function () {
        if (mine !== asked) return;
        working(false);
        $("proj-working").hidden = false;
        $("proj-working").textContent = "The local server did not answer.  Is Compass still running?";
      });
  }

  // The kept plans are on the screen while they are worked out again behind it
  // (block 22, section 3d): every 3 seconds the one light read says whether the
  // plans' counter moved, and the screen is drawn once when it has - then it
  // stops asking.  Only while this screen is showing; coming back to it asks the
  // same read anyway.
  function counter(stamp) { return String(stamp || "").split("|")[0]; }

  function askAgainSoon() {
    if (state.again) window.clearTimeout(state.again);
    state.again = window.setTimeout(function () {
      state.again = 0;
      if (!state.data || !state.data.rebuilding || window.compassScreens.showing() !== "projects") return;
      api("/api/stamps?showing=projects").then(function (said) {
        var stamp = ((said || {}).stamps || {}).projects || "";
        if (counter(stamp) !== counter(state.stamp)) reload();
        else askAgainSoon();
      }).catch(function () { askAgainSoon(); });
    }, 3000);
  }

  function show(d) {
    $("proj-working").hidden = true;
    if (d.empty && !d.header.name) {
      $("proj-tabs").innerHTML = "";
      renderTabs(d);
      $("proj-head").innerHTML = "";
      $("proj-head").appendChild(el("div", "muted proj-empty", d.empty));
      $("proj-compare").hidden = true;
      $("proj-boxes").innerHTML = "";
      $("plan-rows").innerHTML = "";
      $("plan-sub").textContent = "";
      $("plan-foot").textContent = "";
      $("shared-body").innerHTML = "";
      $("shared-rule").textContent = "";
      // No project: the screen's own sentence alone, never two empty boxes under it
      // (block 27, section 6).
      $("plan-panel").hidden = true;
      $("shared-panel").hidden = true;
      return;
    }
    $("plan-panel").hidden = false;
    $("shared-panel").hidden = false;
    renderTabs(d);
    renderHeader(d);
    renderCompare(d);
    renderBoxes(d);
    renderPlan(d);
    renderShared(d);
    fromCommand(d);
    // Every amount the plan's sentences write - the rows, the ways, the boxes,
    // the banner - drawn as coins by the one pass (block 14, section 3b).
    window.compassMoney.coinsIn($("projects"));
    // The tab in the browser says what is on the screen.  Coming back from an
    // item should not leave it saying "Ancient Bone".
    // Only while this is the screen being shown: a plan that arrives after he
    // has moved on renders into a hidden screen, and must not rename the window.
    if (window.compassScreens.showing() === "projects") {
      document.title = (d.header.name ? d.header.name + " - " : "") + "Projects - GW2 Compass";
    }
    if (state.restoreScroll) {
      var back = state.restoreScroll;
      state.restoreScroll = 0;
      // The rows are in the page by now, and a frame may never come.
      window.scrollTo(0, back);
    }
  }

  $("plan-refresh").addEventListener("click", refreshAccount);

  // The Projects tab in the app bar, and the /projects address.
  $("nav-projects").addEventListener("click", function () {
    history.pushState({ projects: true }, "", "/projects");
    window.compassScreens.show("projects");
    // The plan is read again only when a project, a plan or the prices moved
    // (block 15, section 4a): the rows stay as he left them otherwise.
    window.compassStamps.whenMoved("projects", state.data ? state.stamp : "", function () { return reload(); });
  });
  window.addEventListener("popstate", function () {
    if (location.pathname.indexOf("/projects") === 0) {
      window.compassScreens.show("projects");
      reload();
    }
  });

  // ------------------------------------------ arriving from the Command Center

  var HAND_OFF = "compass.fromCommand";
  var CAME_FROM = "You came from the Command Center";
  var GO_BACK = "back to the Command Center";

  function handOff() {
    try { return JSON.parse(sessionStorage.getItem(HAND_OFF) || "null"); } catch (e) { return null; }
  }

  // He clicked "plan \u2197" on a Do next line: say where he came from, open the
  // plan at that step, and light it for a moment so he can see which one it is.
  function fromCommand(d) {
    var came = handOff();
    var banner = $("fromcommand");
    if (!came) { banner.hidden = true; return; }
    banner.hidden = false;
    $("fromcommand-note").textContent = CAME_FROM + " \u00b7 ";
    $("back-to-command").textContent = GO_BACK;
    if (came.project !== (d.header && d.header.name)) return;   // another tab, same visit
    if (state.landedOn === came.project + "\u0000" + came.step) return;
    var row = findStep(came.step);
    if (!row && !state.showAll && d.total > d.shown) {
      // The step he came for is one of the folded ones: unfold, then land.
      state.showAll = true;
      renderPlan(d);
      row = findStep(came.step);
    }
    if (!row) return;
    state.landedOn = came.project + "\u0000" + came.step;
    state.restoreScroll = 0;                       // the step is where he is going
    light(row);
  }

  function findStep(step) {
    if (!step) return null;
    var rows = $("plan-rows").querySelectorAll(".planrow");
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].dataset.step === step) return rows[i];
    }
    return null;
  }

  function light(row) {
    // At once, not on the next frame: a tab the browser is not painting never
    // gets one, and the step he came for would sit there unlit.
    row.scrollIntoView({ block: "center" });
    row.classList.add("landed");
    setTimeout(function () { row.classList.add("fading"); }, 900);
    setTimeout(function () { row.classList.remove("landed", "fading"); }, 2000);
  }

  $("back-to-command").addEventListener("click", function () {
    // The hand-off is left in place: the Command Center reads it to put itself
    // down as he left it, and clears it once it has.
    state.landedOn = null;
    history.pushState({ command: true }, "", "/");
    if (window.compassCommand) window.compassCommand.open();
    else window.location.href = "/";
  });

  // The banner on the Item screen, when the owner came here from a plan.
  //
  // It is drawn for ONE item: the one he opened from that plan.  ``itemId`` is
  // the item on screen and ``projects`` the projects there are now, both handed
  // in by the Item screen every time it renders; the band goes when another item
  // is opened, and when the project it names is not a project any more (block
  // 10, section 4).
  function banner(itemId, projects) {
    var mine = window.compassPlanContext ? window.compassPlanContext(itemId) : null;
    var forName = mine ? mine.project : "";
    if (forName && projects && projects.indexOf(forName) < 0) forName = "";
    if (!forName) { $("fromplan").hidden = true; return; }
    var need = mine.need || "";
    var step = mine.step || "";
    $("fromplan").hidden = false;
    // He came to pick a way of getting the thing, so open on the tab that lists
    // them rather than on the price history.
    var getmore = document.querySelector('#tabbar button[data-tab="getmore"]');
    if (getmore && !getmore.classList.contains("on")) getmore.click();
    $("back-to-plan").textContent = "← Back to " + forName + "'s plan";
    $("fromplan-note").textContent = "You came here from the plan.  Pick a way to get the " +
      (need ? Number(need).toLocaleString() + " " : "") + step + " " + forName + " still needs, " +
      "and it goes back with you.";
    $("back-to-plan").onclick = function () {
      var saved = null;
      try { saved = JSON.parse(sessionStorage.getItem("compass.fromPlan") || "null"); } catch (e) { /* ignore */ }
      if (saved) {
        state.open = saved.open || forName;
        state.showAll = !!saved.showAll;
        state.restoreScroll = saved.scroll || 0;
      } else {
        state.open = forName;
      }
      history.pushState({ projects: true }, "", "/projects");
      // Show the screen as well as reload it.  Without this the plan was built
      // into a screen nobody could see and the button looked dead on every item
      // (block 10, section 4); the Projects tab above does all three.
      window.compassScreens.show("projects");
      reload();
    };
  }

  if (location.pathname.indexOf("/projects") === 0) {
    var tries = 0;
    (function wait() {
      api("/api/status").then(function (s) {
        // Show the screen as well as build it: a reload on /projects built the
        // plan into a hidden screen and stayed on "Loading your data" (block 13,
        // section 1d).
        if (s.loaded) { window.compassScreens.show("projects"); reload(); return; }
        if (tries++ < 600) setTimeout(wait, 1000);
      }).catch(function () { if (tries++ < 600) setTimeout(wait, 1000); });
    })();
  }
  banner(itemOnScreen());
  window.compassProjects = { reload: reload, open: openProject, banner: banner };

  function itemOnScreen() {
    var found = /^\/item\/(\d+)/.exec(location.pathname);
    return found ? found[1] : "";
  }
})();
