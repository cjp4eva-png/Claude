/* His trails: drawing one by clicking, recording one by walking, and the list.

   Step 6, block 8.  The toolbar's words all come down in the payload, so this
   file decides nothing about what the window says - only what a press does.

   One trail is one walk on one map.  While he is drawing, the map still drags
   and wheel-zooms: a drag is not a click, and only a click that left the map
   where it was adds a point.

   Nothing here sounds and nothing pops up; a stop is named in two boxes under
   the toolbar, and a delete asks in the row it is in. */
(function () {
  "use strict";

  //: How near a click has to land on an existing point to mean that point,
  //  in screen pixels - which is what "click it" means to a hand with a mouse.
  var NEAR = 10;
  //: How often a recording is written down while he walks, so a window that is
  //  closed loses at most this much of the walk (block 8, section 3).
  var WRITE_EVERY_MS = 30000;

  var words = {};
  var engine = null;
  var mapId = null;
  var colours = ["teal"];
  //: How many game units one continent pixel is on the map on screen, and how
  //  fast he runs: what turns a line into "about 2 min on foot".
  var perPixel = 0, perSecond = 294;
  //: The trail being drawn or recorded right now, before it is saved.
  var making = null;
  //: The trail picked off the list: the toolbar acts on it.
  var picked = null;
  //: Whether the next click marks a stop rather than adding a plain point.
  var marking = false;
  //: The walk, while one is being recorded (section 3).
  var walk = null;

  function at(id) { return document.getElementById(id); }

  //: What redraws the list after a write.  Held so a recording that ends by
  //  itself - a waypoint, a portal - can refresh it too.
  var reloadTheList = null;
  function keepTheReload(reload) { reloadTheList = reload || reloadTheList; }

  function say(id, text, title) {
    var el = at(id);
    if (!el) return;
    el.textContent = text || "";
    if (title !== undefined) el.title = title || "";
  }

  function post(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify(body || {}) })
      .then(function (r) { return r.json(); })
      .catch(function () { return { error: "the window could not be reached" }; });
  }

  /* ------------------------------------------------------- the toolbar ---- */

  function wire(reload) {
    var draw = at("trail-draw"), record = at("trail-record"), mark = at("trail-mark");
    if (!draw) return;
    draw.addEventListener("click", function () { start("clicked"); });
    record.addEventListener("click", function () {
      // Stop ends the recording and saves what was walked; a second press
      // starts another walk, because one trail is one walk on one map.
      if (walk) { stopRecording(); save(reload); return; }
      start("walked");
      startRecording();
    });
    mark.addEventListener("click", function () {
      marking = !marking;
      mark.classList.toggle("on", marking);
      if (walk && marking) { markHere(); }
    });
    at("trail-undo").addEventListener("click", undo);
    at("trail-reverse").addEventListener("click", reverse);
    at("trail-loop").addEventListener("click", function () { flip("loop"); });
    at("trail-numbers").addEventListener("click", function () { flip("numbers"); });
    at("trail-erase").addEventListener("click", erase);
    at("trail-save").addEventListener("click", function () { save(reload); });
    at("trail-name").addEventListener("keydown", function (event) {
      if (event.key === "Enter") { event.preventDefault(); save(reload); }
    });
    var name = at("trail-stop-name"), note = at("trail-stop-note");
    [name, note].forEach(function (box) {
      box.addEventListener("keydown", function (event) {
        if (event.key === "Enter") { event.preventDefault(); keepTheStop(); }
      });
    });
  }

  function start(how) {
    making = { map_id: mapId, name: at("trail-name").value || "", colour: colours[0],
               points: [], stops: [], loop: false, numbers: true, made_by: how, id: "" };
    picked = null;
    marking = false;
    at("trail-mark").hidden = false;
    at("trail-mark").classList.remove("on");
    engine.drawingWith(how === "clicked" ? { point: addPoint, finished: finish } : null);
    say("trail-hint", how === "clicked" ? words.hint : words.recording_hint);
    redraw();
  }

  function finish() {
    engine.drawingWith(null);
    say("trail-hint", "");
  }

  function addPoint(x, y) {
    if (!making) return;
    if (marking) {
      var near = nearest(x, y);
      if (near < 0) { making.points.push([x, y]); near = making.points.length - 1; }
      askAboutTheStop(near);
    } else {
      making.points.push([x, y]);
    }
    redraw();
  }

  /* The point he clicked, when he clicked one: an existing point becomes a stop
     rather than gaining a second point on top of itself. */
  function nearest(x, y) {
    var best = -1, howNear = NEAR / (engine.scale || 1);
    (making.points || []).forEach(function (p, i) {
      var away = Math.hypot(p[0] - x, p[1] - y);
      if (away <= howNear) { howNear = away; best = i; }
    });
    return best;
  }

  function askAboutTheStop(index) {
    var box = at("trail-stop-box");
    box.hidden = false;
    box.dataset.at = String(index);
    at("trail-stop-name").value = "";
    at("trail-stop-note").value = "";
    at("trail-stop-name").focus();
  }

  function keepTheStop() {
    var box = at("trail-stop-box");
    var index = parseInt(box.dataset.at, 10);
    if (making && index >= 0) {
      making.stops = (making.stops || []).filter(function (s) { return s.at !== index; });
      making.stops.push({ at: index, name: at("trail-stop-name").value.trim(),
                          note: at("trail-stop-note").value.trim() });
      making.stops.sort(function (a, b) { return a.at - b.at; });
    }
    box.hidden = true;
    marking = false;
    at("trail-mark").classList.remove("on");
    redraw();
  }

  function undo() {
    if (!making || !making.points.length) return;
    var last = making.points.length - 1;
    making.points.pop();
    making.stops = (making.stops || []).filter(function (s) { return s.at !== last; });
    redraw();
  }

  function reverse() {
    if (!making || !making.points.length) return;
    var last = making.points.length - 1;
    making.points.reverse();
    making.stops = (making.stops || []).map(function (s) {
      return { at: last - s.at, name: s.name, note: s.note };
    }).sort(function (a, b) { return a.at - b.at; });
    redraw();
  }

  function flip(which) {
    if (!making) return;
    making[which] = !making[which];
    at("trail-" + which).classList.toggle("on", !!making[which]);
    redraw();
  }

  // The erase button (block 15, section 4b; list item 95).  A drawing under way is cleared,
  // as it always was.  With nothing being drawn and a trail picked, it offers
  // that trail's delete with the same two-press ask, in place - the first press
  // changes its own words, the second deletes.  With nothing drawn and nothing
  // picked it says, in place, what it would take.
  function erase() {
    var button = at("trail-erase");
    if (making && !picked) {
      making.points = [];
      making.stops = [];
      redraw();
      return;
    }
    if (picked) {
      if (button.dataset.asked !== "yes") {
        button.dataset.asked = "yes";
        say("trail-erase", (words.delete_asks || "").replace("{name}", picked.name || ""));
        return;
      }
      var id = picked.id;
      button.dataset.asked = "";
      say("trail-erase", words.erase);
      post("/api/trails/delete", { id: id }).then(function () {
        picked = null;
        making = null;
        if (reload) reload();
      });
      return;
    }
    say("trail-hint", words.erase_nothing || "");
  }

  function redraw() {
    if (!engine) return;
    engine.showTheOneBeingDrawn(making);
    var many = making ? making.points.length : 0;
    at("trail-save").disabled = many < 2;
    at("trail-undo").disabled = !many;
    say("trail-length", many >= 2 ? howLong(making) : "");
  }

  /* How long a walk the trail he is drawing would be, said the same way the
     list says it: the map's own units per continent pixel, the game's own
     running speed, rounded up to the minute. */
  function howLong(trail) {
    var legs = 0;
    for (var i = 1; i < trail.points.length; i++) {
      legs += Math.hypot(trail.points[i][0] - trail.points[i - 1][0],
                         trail.points[i][1] - trail.points[i - 1][1]);
    }
    if (trail.loop && trail.points.length > 1) {
      var first = trail.points[0], last = trail.points[trail.points.length - 1];
      legs += Math.hypot(first[0] - last[0], first[1] - last[1]);
    }
    var minutes = Math.ceil((legs * perPixel) / perSecond / 60);
    return minutes <= 1 ? words.length_short
                        : (words.length || "").replace("{minutes}", minutes);
  }

  // One press at a time (block 56, section 5; the block-55 check's Finding 10): a new trail's save pressed twice
  // before its answer made two trails.  No save while one is out, none within a second of the last; an answer with an
  // error lets it be pressed again at once.  True while a post is out, else the moment the last answer came.
  var ONE_PRESS_MS = 1000;
  var saving = 0;

  function save(reload) {
    if (!making || making.points.length < 2) return;
    if (saving === true || Date.now() - saving < ONE_PRESS_MS) return;
    saving = true;
    making.name = at("trail-name").value.trim() || making.name;
    post("/api/trails", making).then(function (said) {
      if (said && said.error) { saving = 0; say("trail-hint", said.error); return; }
      saving = Date.now();
      making = null;
      marking = false;
      at("trail-mark").hidden = true;
      at("trail-name").value = "";
      engine.drawingWith(null);
      say("trail-hint", "");
      redraw();
      if (reload) reload();
    });
  }

  /* --------------------------------------------- recording by walking ----- */

  function startRecording() {
    walk = { since: Date.now(), written: Date.now(), map: mapId, last: null };
    at("trail-record").textContent = words.stop;
    at("trail-record").classList.add("on");
  }

  function stopRecording(why) {
    walk = null;
    at("trail-record").textContent = words.record;
    at("trail-record").classList.remove("on");
    engine.drawingWith(null);
    if (why) say("trail-hint", why);
  }

  //: How far he has to have moved for a point to be kept, in continent pixels,
  //  and how far is too far to be a walk at all: a waypoint or a portal.
  var MOVED = 4, JUMPED = 300;

  function heard(position, onMap) {
    // Called with every read of the map payload: the position arrives once a
    // second, and a standing character adds nothing at all.
    if (!walk || !making) return;
    if (!position) return;
    if (onMap !== walk.map) { leftTheMap(); return; }
    var here = [position.x, position.y];
    if (walk.last) {
      var away = Math.hypot(here[0] - walk.last[0], here[1] - walk.last[1]);
      if (away > JUMPED) { leftTheMap(); return; }
      if (away < MOVED) return;
    }
    walk.last = here;
    making.points.push(here);
    redraw();
    if (Date.now() - walk.written >= WRITE_EVERY_MS && making.points.length >= 2) {
      walk.written = Date.now();
      keepWhatIsWalkedSoFar();
    }
  }

  function keepWhatIsWalkedSoFar() {
    var name = at("trail-name").value.trim() || making.name;
    post("/api/trails", Object.assign({}, making, { name: name })).then(function (said) {
      // The id comes back on the first write, so the next one changes the same
      // trail rather than making another beside it.
      if (said && said.id) { making.id = said.id; making.name = said.name || making.name; }
      if (reloadTheList) reloadTheList();
    });
  }

  /* A waypoint, a portal, or the game putting him on another map: a trail is one
     walk on one map, so the recording ends and says why.  What was walked up to
     there is kept - it is a real walk, and losing it would be worse. */
  function leftTheMap() {
    stopRecording(words.left_the_map);
    if (making && making.points.length >= 2) keepWhatIsWalkedSoFar();
  }

  function markHere() {
    if (!making || !making.points.length) return;
    askAboutTheStop(making.points.length - 1);
  }

  /* ------------------------------------------------------- what is shown -- */

  function show(d, theEngine, reload) {
    engine = theEngine;
    var said = d.trails || {};
    words = said.words || {};
    colours = said.colours && said.colours.length ? said.colours : colours;
    perPixel = said.units_per_pixel || perPixel;
    perSecond = said.units_per_second || perSecond;
    var wasMap = mapId;
    mapId = d.map ? d.map.id : null;
    if (wasMap === null) wire(reload);
    // A new map while he is drawing: the trail he was drawing belongs to the map
    // he drew it on, so it is left there and the toolbar starts again.
    if (wasMap !== null && wasMap !== mapId && making && !walk) { making = null; }
    if (wasMap !== null && wasMap !== mapId && walk) { leftTheMap(); }
    keepTheReload(reload);
    fill(said);
    if (walk) heard(d.map && d.map.you, mapId);
    redraw();
  }

  function fill(said) {
    if (!at("trail-draw")) return;
    say("trail-draw", words.draw);
    if (!walk) say("trail-record", words.record);
    at("trail-record").disabled = !said.can_record;
    at("trail-record").title = said.why_not_record || "";
    say("trail-mark", words.mark);
    say("trail-undo", words.undo);
    say("trail-reverse", words.reverse);
    say("trail-loop", words.loop);
    say("trail-numbers", words.numbers);
    say("trail-erase", words.erase);
    say("trail-save", words.save);
    at("trail-name").placeholder = words.name || "";
    at("trail-stop-name").placeholder = words.stop_name || "";
    at("trail-stop-note").placeholder = words.stop_note || "";
    at("trail-loop").classList.toggle("on", !!(making && making.loop));
    at("trail-numbers").classList.toggle("on", !(making && !making.numbers));
  }

  window.compassTrails = {
    show: show,
    // For the list card and its controls (section 5).
    post: post,
    pick: function (row) {
      picked = row;
      // A pick is a new question: an erase that was asked about another trail is not.
      at("trail-erase").dataset.asked = "";
      say("trail-erase", words.erase);
      making = row ? JSON.parse(JSON.stringify(row)) : null;
      if (making) { making.map_id = mapId; at("trail-name").value = making.name || ""; }
      marking = false;
      at("trail-mark").hidden = !making;
      engine.drawingWith(null);
      redraw();
    },
    picked: function () { return picked; },
    making: function () { return making; },
  };
})();
