/* The map in its own window: the same engine and the same data as the panel.

   The map on the left, the six cards on the right, as the board has it.  The
   window remembers its size and placement the way the health window does, so
   it can live on another monitor; the title bar and the taskbar button read
   "Compass map · <map name>".

   Every card says where its facts come from.  Nothing here sounds. */
(function () {
  "use strict";

  function node(tag, cls, text) {
    var made = document.createElement(tag);
    if (cls) made.className = cls;
    if (text !== undefined && text !== null) made.textContent = text;
    return made;
  }

  var engine = null;
  //: A map he asked for by hand stays until his position moves him off it.
  var chosen = null;

  function card(title, body, source) {
    var box = node("div", "mapcard");
    box.appendChild(node("h3", null, title));
    (Array.isArray(body) ? body : [body]).forEach(function (part) {
      if (part) box.appendChild(part);
    });
    if (source) box.appendChild(node("p", "source", source));
    return box;
  }

  function line(text, cls) { return text ? node("p", cls || null, text) : null; }

  function thisMap(d) {
    var parts = [node("p", "name", d.this_map.line)];
    return card(d.this_map.title, parts, d.this_map.source);
  }

  function position(d) {
    return card(d.position.title, [line(d.position.line, "position")], d.position.source || "");
  }

  function timed(d) {
    var rows = (d.timed.rows || []).map(function (row) {
      var p = node("p", "timed");
      p.appendChild(node("strong", null, row.name));
      p.appendChild(document.createTextNode(" · " + row.when));
      if (row.at && window.compassCountdown) {
        p.appendChild(window.compassCountdown.span(row.at, row.until));
      }
      if (row.where) {
        p.appendChild(document.createTextNode(" · starts at " + row.where));
        if (row.chat_link) {
          p.appendChild(document.createTextNode(" "));
          p.appendChild(window.compassChip.make(row.chat_link));
        }
      }
      return p;
    });
    if (!rows.length) rows = [line(d.timed.empty, "quiet")];
    return card(d.timed.title, rows, d.timed.source);
  }

  function places(d) {
    var parts = (d.places.waypoints || []).map(function (wp) {
      var p = node("p", "waypoint");
      p.appendChild(node("strong", null, wp.name));
      p.appendChild(document.createTextNode(" "));
      p.appendChild(window.compassChip.make(wp.chat_link));
      return p;
    });
    if ((d.places.counts || []).length) {
      parts.push(node("p", "counts", d.places.counts.join(" · ")));
    }
    return card(d.places.title, parts, d.places.source);
  }

  function wvw(d) {
    var rows = (d.wvw.rows || []).map(function (row) {
      return node("p", "objective " + (row.owner || "").toLowerCase(), row.line);
    });
    if (!rows.length) rows = [line(d.wvw.empty, "quiet")];
    return card(d.wvw.title, rows, (d.wvw.rows || []).length ? d.wvw.source : "");
  }

  function pin(d) {
    var parts = [];
    if (d.pin.name) {
      parts.push(node("p", "name", d.pin.name));
      parts.push(line(d.pin.line, "source"));
      if (d.pin.elsewhere) {
        var show = node("button", "btnish", d.pin.elsewhere);
        show.type = "button";
        show.addEventListener("click", function () { chosen = d.pin.map_id; draw(chosen); });
        parts.push(show);
      }
      var clear = node("button", "btnish quiet", d.pin.clear);
      clear.type = "button";
      clear.addEventListener("click", function () {
        fetch("/api/map/pin", { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ clear: true }) })
          .then(function () { draw(); });
      });
      parts.push(clear);
    } else {
      parts.push(line(d.pin.line, "quiet"));
    }
    return card(d.pin.title, parts, d.pin.source);
  }

  /* His trails of the map on screen.  One row each: the colour it is drawn in,
     its name, what it is - "6 points · drawn by clicking on CHINO-DESKTOP, 18
     Sep 14:20" - how long a walk it is, the waypoint it starts from with its
     code, and the three things he can do to it.

     Picking a row picks the trail: the toolbar above the map then acts on it. */
  function trails(d) {
    var said = d.trails || {};
    var words = said.words || {};
    var again = function () { draw(chosen); };
    var picked = window.compassTrails ? window.compassTrails.picked() : null;
    var parts = [];
    (said.rows || []).forEach(function (row) {
      var box = node("div", "trailrow" + (row.shown === false ? " hidden" : "") +
                     (picked && picked.id === row.id ? " picked" : ""));
      var top = node("p", "trailname");
      var swatch = node("span", "trailswatch");
      swatch.style.background = "var(--trail-" + (row.colour || "teal") + ")";
      top.appendChild(swatch);
      var name = node("button", "linkish", row.name);
      name.type = "button";
      name.addEventListener("click", function () {
        window.compassTrails.pick(picked && picked.id === row.id ? null : row);
        again();
      });
      top.appendChild(name);
      box.appendChild(top);
      box.appendChild(node("p", "source", row.line));
      if (row.length) box.appendChild(node("p", "traillength", row.length));
      // The waypoint it starts from, with the code that takes him there: the
      // same chip every waypoint in Compass is copied from.
      if (row.start) {
        var start = node("p", "trailstart");
        start.appendChild(document.createTextNode(row.start.words + " "));
        if (row.start.chat_link) {
          start.appendChild(window.compassChip.make(row.start.chat_link));
        }
        box.appendChild(start);
      }
      var controls = node("p", "trailcontrols");
      var shown = node("button", "btnish switch" + (row.shown === false ? "" : " on"),
                       row.shown === false ? words.hidden : words.shown);
      shown.type = "button";
      shown.addEventListener("click", function () {
        window.compassTrails.post("/api/trails/show",
                                  { id: row.id, shown: row.shown === false }).then(again);
      });
      controls.appendChild(shown);
      var rename = node("button", "btnish", words.rename);
      rename.type = "button";
      rename.addEventListener("click", function () {
        window.compassTrails.pick(row);
        var box2 = document.getElementById("trail-name");
        box2.value = row.name;
        box2.focus();
        box2.select();
      });
      controls.appendChild(rename);
      var gone = node("button", "btnish quiet", words.delete);
      gone.type = "button";
      // Asked once, in the row it is in: nothing in this window pops up.
      gone.addEventListener("click", function () {
        if (gone.dataset.asked !== "yes") {
          gone.dataset.asked = "yes";
          gone.textContent = (words.delete_asks || "").replace("{name}", row.name);
          return;
        }
        window.compassTrails.post("/api/trails/delete", { id: row.id }).then(again);
      });
      controls.appendChild(gone);
      box.appendChild(controls);
      parts.push(box);
    });
    if (!parts.length) parts = [node("p", "quiet", said.empty || "")];
    return card(said.title, parts, said.source);
  }

  function legend(d) {
    // The game's own icon beside each kind, where this machine has loaded them
    // (block 4, section 3.1); the shape stays as the words for one that has not.
    var where = document.getElementById("map-legend");
    where.textContent = "";
    ((d.map && d.map.legend) || []).forEach(function (row) {
      var said = node("span", null);
      if (row.icon) {
        var icon = document.createElement("img");
        icon.className = "mapicon legendicon";
        icon.alt = "";
        icon.addEventListener("error", function () { icon.remove(); });
        icon.src = "/map-icon/" + encodeURIComponent(row.icon);
        said.appendChild(icon);
      }
      said.appendChild(document.createTextNode(row.kind));
      where.appendChild(said);
    });
  }

  //: The stamp of the whole payload drawn last, and whether a whole read is on its way.
  var drawn = { stamp: "", reading: false };

  function draw(mapId) {
    if (drawn.reading) return;                   // one whole read at a time (block 26, 1)
    drawn.reading = true;
    var url = "/api/map" + (mapId ? "?map=" + encodeURIComponent(mapId) : "");
    fetch(url).then(function (r) { drawn.reading = false; return r.json(); }).then(function (d) {
      if (!d || d.error) return;
      drawn.stamp = d.stamp || "";
      var host = document.getElementById("map-picture");
      if (!engine) engine = new window.compassMap.Engine(host, { interactive: true });
      engine.show(d);
      var name = d.this_map.name;
      document.title = d.window_title + (name ? " · " + name : "");
      document.getElementById("map-title").textContent = document.title;
      document.getElementById("map-sub").textContent = d.subline;
      // The way back to his own position, beside the map-choosing control.  It
      // is there only while the map on screen is not the map he is on, it is
      // gone the moment it is, and its words come down in the payload.
      var back = document.getElementById("map-follow");
      if (back) {
        back.hidden = !(d.follow && d.follow.show);
        back.textContent = (d.follow && d.follow.words) || "";
        back.title = (d.follow && d.follow.why) || "";
      }
      // His trails: the toolbar's words, the one he is drawing, and the list.
      // It comes before the engine draws again, because what it hands back is
      // what the engine draws over the tiles.
      if (window.compassTrails) {
        window.compassTrails.show(d, engine, function () { draw(chosen); });
      }
      // The cards are built again only when what they show changed - the trails
      // list, the pin, the map (the payload's stamp) - so an asked Delete stays
      // asked and the second press deletes (block 15, section 4b; list item 95).
      // The live things - his position's line, the timed things, the WvW
      // objectives - are refreshed in place on every read.
      var cards = document.getElementById("map-cards");
      var stamp = String(d.stamp || "") + "|" + String((d.map && d.map.id) || "");
      if (cards.dataset.stamp !== stamp || !cards.childNodes.length) {
        cards.textContent = "";
        cards.dataset.stamp = stamp;
        [trails, thisMap, position, timed, places, wvw, pin].forEach(function (make) {
          var made = make(d);
          made.dataset.card = make.name;
          cards.appendChild(made);
        });
        cards.dataset.built = String((parseInt(cards.dataset.built || "0", 10) || 0) + 1);
      } else {
        [position, timed, wvw].forEach(function (make) {
          var old = cards.querySelector('.mapcard[data-card="' + make.name + '"]');
          if (!old) return;
          var made = make(d);
          made.dataset.card = make.name;
          cards.replaceChild(made, old);
        });
      }
      legend(d);
    }).catch(function () { drawn.reading = false; /* the window says nothing rather than an error */ });
  }

  // "Show this map": every map by name, read once.  It is how a WvW map is
  // reached without standing in one, and it is useful to him besides.
  var byName = {};
  fetch("/api/map/list").then(function (r) { return r.json(); }).then(function (d) {
    var list = document.getElementById("map-names");
    var box = document.getElementById("map-choose");
    if (!list || !box) return;
    box.placeholder = d.label;
    (d.maps || []).forEach(function (m) {
      byName[m.name.toLowerCase()] = m.id;
      var option = document.createElement("option");
      option.value = m.name;
      option.label = m.region;
      list.appendChild(option);
    });
    box.addEventListener("change", function () {
      var id = byName[(box.value || "").trim().toLowerCase()];
      if (id) { chosen = id; draw(id); }
    });
  }).catch(function () { /* the control simply does not appear */ });

  var followButton = document.getElementById("map-follow");
  if (followButton) {
    followButton.addEventListener("click", function () {
      // The map he asked for is forgotten on the server, so the panel on the
      // Command Center comes back to his position at the same moment.
      chosen = null;
      fetch("/api/map/follow", { method: "POST",
                                 headers: { "Content-Type": "application/json" }, body: "{}" })
        .then(function () { draw(); }).catch(function () { draw(); });
    });
  }

  draw();
  // His mark, moved and turned at the pace the light read names: four times a
  // second where the game runs on this PC, once a second for a packet (block 12,
  // section 2) - and the whole payload only when the light read says the map's
  // stamp moved: a pin, a trail, the map, a follow, the minute (block 26, section
  // 3; it was the whole payload once a second).  This page is the map, so it never
  // stops.
  window.compassMap.followHim(function () { return engine; }, function () { return true; },
                              function () { draw(chosen); }, function () { return drawn.stamp; });
  // The engine watches its own box now (block 8, section 7).  This page used to
  // force a re-fit on every window resize, which threw away wherever he had
  // dragged the map to; and a window resize is not the same thing as the map's
  // box changing size, which is what actually matters.
})();
