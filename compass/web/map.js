/* The live map: one engine, two places.

   The Command Center's panel is 320 pixels square; the map's own window is as
   big as he drags it.  Both draw from the same /api/map read, so they cannot
   drift: whatever one shows, the other shows, at the same moment.

   The picture is ArenaNet's own tiles at the zoom where the zone is drawn, and
   one continent pixel is one tile pixel there - so a waypoint's coordinate out
   of the game's map data goes straight onto the picture with no second
   coordinate system to get wrong.  On screen the whole zone is shrunk to fit
   when it opens, and the mouse zooms and drags like the game's map, never past
   the tiles' own size.

   Nothing here sounds and nothing pops up. */
(function () {
  "use strict";

  var SHAPES = { "dot": 7, "triangle": 8, "small dot": 4, "diamond": 7 };

  function node(tag, cls, text) {
    var made = document.createElement(tag);
    if (cls) made.className = cls;
    if (text !== undefined && text !== null) made.textContent = text;
    return made;
  }

  /* ------------------------------------------------------------- one map -- */

  function Engine(host, options) {
    this.host = host;
    this.options = options || {};
    this.data = null;
    this.scale = 1;
    this.at = { x: 0, y: 0 };            // continent pixels at the top left
    this.fitted = false;
    this.tiles = {};                      // "x,y" -> the img on the page
    this.build();
  }

  Engine.prototype.build = function () {
    this.host.classList.add("mapengine");
    this.host.textContent = "";
    this.picture = node("div", "mappicture");
    this.marks = node("div", "mapmarks");
    this.host.appendChild(this.picture);
    this.host.appendChild(this.marks);
    this.empty = node("p", "mapempty");
    this.empty.hidden = true;
    this.host.appendChild(this.empty);
    if (this.options.interactive) this.listen();
  };

  Engine.prototype.show = function (data) {
    var wasMap = this.data && this.data.map ? this.data.map.id : null;
    this.data = data;
    if (!data || !data.map || !data.tiles) {
      this.empty.hidden = false;
      this.empty.textContent = (data && data.this_map && data.this_map.note) || "";
      this.picture.textContent = "";
      this.marks.textContent = "";
      return;
    }
    this.empty.hidden = true;
    // The map switching is the thing that has to be obvious: a new zone starts
    // fitted again, and the one he was looking at keeps where he had dragged it.
    if (wasMap !== data.map.id) { this.fitted = false; this.tiles = {}; this.picture.textContent = ""; }
    this.draw();
  };

  Engine.prototype.fit = function () {
    var box = this.host.getBoundingClientRect();
    var rect = this.data.tiles.rect;
    var wide = rect.right - rect.left, tall = rect.bottom - rect.top;
    if (!box.width || !box.height || !wide || !tall) return;
    this.scale = Math.min(box.width / wide, box.height / tall);
    this.at = { x: rect.left - (box.width / this.scale - wide) / 2,
                y: rect.top - (box.height / this.scale - tall) / 2 };
    this.fitted = true;
  };

  Engine.prototype.draw = function () {
    if (!this.data || !this.data.tiles) return;
    if (!this.fitted) this.fit();
    var box = this.host.getBoundingClientRect();
    var size = this.data.tiles.size;
    var self = this;

    this.data.tiles.tiles.forEach(function (tile) {
      var key = tile.x + "," + tile.y;
      var img = self.tiles[key];
      if (!img) {
        img = node("img", "maptile");
        img.alt = "";
        img.loading = "lazy";
        img.dataset.key = key;
        // A tile the service does not have is a dark square with the words on
        // it, never a broken picture and never an error on the page.
        img.addEventListener("error", function () {
          img.classList.add("gone");
          img.replaceWith(self.noTile(tile, size));
          delete self.tiles[key];
        });
        img.src = tile.url;
        self.picture.appendChild(img);
        self.tiles[key] = img;
      }
      self.place(img, tile.left, tile.top, size, size);
    });

    this.marks.textContent = "";
    (this.data.map.places || []).forEach(function (place) {
      self.marks.appendChild(self.mark(place));
    });
    // Where he is, when the playing PC has said so in the last five minutes.
    // Grey after ten seconds: a dot that has stopped moving must not look live.
    if (this.data.map.you) {
      var you = node("div", "mapyou" + (this.data.map.you.stale ? " stale" : ""));
      you.title = this.data.map.you.name || "";
      this.point(you, this.data.map.you.x, this.data.map.you.y);
      this.marks.appendChild(you);
      if (this.data.map.you.name) {
        var who = node("div", "mapyouname", this.data.map.you.name);
        this.point(who, this.data.map.you.x, this.data.map.you.y);
        this.marks.appendChild(who);
      }
    }
    // The one pin, over everything else, when it is on the map being shown.
    if (this.data.map.pin) {
      var pin = node("div", "mappin", "▼");
      pin.title = this.data.map.pin.name || "";
      this.point(pin, this.data.map.pin.x, this.data.map.pin.y);
      this.marks.appendChild(pin);
    }
    if (this.options.onDrawn) this.options.onDrawn(this, box);
  };

  Engine.prototype.noTile = function (tile, size) {
    var said = node("div", "maptile notile", (this.data.tiles.no_tile || "no tile"));
    this.place(said, tile.left, tile.top, size, size);
    this.picture.appendChild(said);
    return said;
  };

  Engine.prototype.place = function (el, left, top, wide, tall) {
    el.style.left = ((left - this.at.x) * this.scale) + "px";
    el.style.top = ((top - this.at.y) * this.scale) + "px";
    el.style.width = (wide * this.scale) + "px";
    el.style.height = (tall * this.scale) + "px";
  };

  Engine.prototype.point = function (el, x, y) {
    el.style.left = ((x - this.at.x) * this.scale) + "px";
    el.style.top = ((y - this.at.y) * this.scale) + "px";
  };

  Engine.prototype.mark = function (place) {
    var self = this;
    if (place.kind === "sector") {
      var name = node("div", "mapsector", (place.name || "").toUpperCase());
      this.point(name, place.x, place.y);
      return name;
    }
    var mark = node("div", "mapmark " + place.kind.replace(/\s+/g, "-"));
    mark.dataset.kind = place.kind;
    mark.title = place.name || place.kind;
    this.point(mark, place.x, place.y);
    if (place.name && (place.kind === "waypoint" || this.options.nameEverything)) {
      var label = node("span", "maplabel", place.name);
      mark.appendChild(label);
    }
    if (place.chat_link) {
      mark.classList.add("copyable");
      mark.addEventListener("click", function (event) {
        event.stopPropagation();
        self.copy(place.chat_link, mark);
      });
    }
    return mark;
  };

  Engine.prototype.copy = function (text, near) {
    // The chat code, on the clipboard, with a word to say it happened. Nothing
    // pops up: the mark says "copied" for a moment and goes back.
    var say = function () {
      near.classList.add("copied");
      setTimeout(function () { near.classList.remove("copied"); }, 1200);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(say, function () {});
      return;
    }
    var box = document.createElement("textarea");
    box.value = text;
    document.body.appendChild(box);
    box.select();
    try { document.execCommand("copy"); say(); } catch (e) { /* nothing to say */ }
    box.remove();
  };

  /* --------------------------------------------------- zoom and drag ----- */

  Engine.prototype.listen = function () {
    var self = this, dragging = null;
    this.host.addEventListener("wheel", function (event) {
      if (!self.data || !self.data.tiles) return;
      event.preventDefault();
      var box = self.host.getBoundingClientRect();
      var atX = self.at.x + (event.clientX - box.left) / self.scale;
      var atY = self.at.y + (event.clientY - box.top) / self.scale;
      var step = event.deltaY < 0 ? 1.2 : 1 / 1.2;
      // Never past the tiles' own size: beyond that the picture is guesswork
      // and the game's own map does not do it either.
      var most = 1, least = self.leastScale();
      self.scale = Math.max(least, Math.min(most, self.scale * step));
      self.at = { x: atX - (event.clientX - box.left) / self.scale,
                  y: atY - (event.clientY - box.top) / self.scale };
      self.draw();
    }, { passive: false });

    this.host.addEventListener("mousedown", function (event) {
      dragging = { x: event.clientX, y: event.clientY, at: { x: self.at.x, y: self.at.y } };
      self.host.classList.add("dragging");
    });
    window.addEventListener("mousemove", function (event) {
      if (!dragging || !self.data) return;
      self.at = { x: dragging.at.x - (event.clientX - dragging.x) / self.scale,
                  y: dragging.at.y - (event.clientY - dragging.y) / self.scale };
      self.draw();
    });
    window.addEventListener("mouseup", function () {
      dragging = null;
      self.host.classList.remove("dragging");
    });
  };

  Engine.prototype.leastScale = function () {
    if (!this.data || !this.data.tiles) return 0.1;
    var box = this.host.getBoundingClientRect();
    var covered = this.data.tiles.covered;
    var wide = covered.right - covered.left, tall = covered.bottom - covered.top;
    if (!wide || !tall) return 0.1;
    return Math.min(box.width / wide, box.height / tall);
  };

  /* --------------------------------------------------------- the panel --- */

  var state = { open: false, data: null, engine: null, timer: null };

  function read(then) {
    fetch("/api/map").then(function (r) { return r.json(); }).then(function (d) {
      if (d && !d.error) { state.data = d; then(d); }
    }).catch(function () { /* the window says nothing rather than an error */ });
  }

  function panel() {
    var host = document.getElementById("cc-map-picture");
    if (!host) return;
    if (!state.engine) state.engine = new Engine(host, { interactive: false });
    read(function (d) {
      var title = document.getElementById("cc-map-title");
      if (title) title.textContent = d.title;
      var sub = document.getElementById("cc-map-sub");
      if (sub) sub.textContent = d.subline;
      state.engine.show(d);
      lines(d);
      var button = document.getElementById("cc-map-open");
      if (button) button.textContent = d.button;
    });
  }

  // Every line the panel shows says where its fact came from, the way every
  // card in the window does.  The panel is 320 pixels wide, so it says it where
  // a line's worth of words will not fit: on the line itself, to rest on.
  function source(el, said) {
    if (said) el.title = said;
    return el;
  }

  function lines(d) {
    var where = document.getElementById("cc-map-lines");
    if (!where) return;
    where.textContent = "";
    where.appendChild(source(node("p", "mapline name", d.this_map.line),
                             d.this_map.source));
    var position = node("p", "mapline position");
    position.appendChild(node("strong", null, d.position.title + ": "));
    position.appendChild(document.createTextNode(d.position.line));
    where.appendChild(source(position, d.position.source));
    // Under the position line, and only while something else holds the screen.
    if (d.follow && d.follow.show) {
      var back = node("p", "mapline follow clickable", d.follow.words);
      back.title = d.follow.why;
      back.addEventListener("click", follow);
      where.appendChild(back);
    }
    (d.timed.rows || []).forEach(function (row) {
      where.appendChild(source(node("p", "mapline timed", row.line), d.timed.source));
    });
    if (!(d.timed.rows || []).length && d.timed.empty) {
      where.appendChild(source(node("p", "mapline timed quiet", d.timed.empty),
                               d.timed.source));
    }
    var pin = node("p", "mapline pin");
    if (d.pin.name) {
      pin.appendChild(node("strong", null, "Pinned: "));
      pin.appendChild(document.createTextNode(d.pin.name + " · " + d.pin.line));
      // A click on the pin's own line clears it, as the board has it.
      pin.className = "mapline pin clickable";
      // What the click does, and where the fact came from: this line is the one
      // that has both to say.
      pin.title = d.pin.clear + (d.pin.source ? " · " + d.pin.source : "");
      pin.addEventListener("click", clear);
    } else {
      pin.textContent = d.pin.line;
      source(pin, d.pin.source);
    }
    where.appendChild(pin);
    if (d.pin.elsewhere) {
      // The pin is on another map: the line says so and asks that map for.
      var far = node("p", "mapline pin elsewhere clickable", d.pin.elsewhere);
      far.addEventListener("click", function () { showPinnedMap(d.pin); });
      where.appendChild(far);
    }
  }

  function place(chatLink, cameFrom) {
    // One pin at a time, and this is the only thing that puts one down: every
    // waypoint chip on the Command Center comes through here, so a second
    // click on another chip moves it rather than adding to it.
    return fetch("/api/map/pin", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_link: chatLink, from: cameFrom || "" }),
    }).then(function (r) { return r.json(); }).then(function (said) {
      panel();
      return said;
    }).catch(function () { return null; });
  }

  function clear() {
    return fetch("/api/map/pin", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clear: true }),
    }).then(function () { panel(); }).catch(function () { return null; });
  }

  function follow() {
    // Back to his own position, in both places at once: the server is where the
    // asked-for map is remembered, so forgetting it there is the whole of it.
    return fetch("/api/map/follow", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    }).then(function () { panel(); }).catch(function () { return null; });
  }

  function showPinnedMap(pin) {
    // Asked for: the pin's map, held until his position changes map again.
    // The server remembers the asking, so the window - which reads the same
    // payload once a second - comes to the same map without being told.
    if (!pin || !pin.map_id) return;
    return fetch("/api/map?map=" + encodeURIComponent(pin.map_id))
      .then(function () { panel(); }).catch(function () { return null; });
  }

  function open() {
    state.open = true;
    panel();
    // The position arrives once a second when it arrives at all, so the panel
    // reads at the same pace.  It stops the moment another screen is shown:
    // nothing on the Command Center reads while it is not being looked at.
    if (!state.timer) {
      state.timer = setInterval(function () {
        if (state.open) { panel(); return; }
        clearInterval(state.timer);
        state.timer = null;
      }, 1000);
    }
  }

  function shown(name) {
    state.open = name === "command";
  }

  window.compassMap = {
    Engine: Engine,
    open: open,
    shown: shown,
    reload: panel,
    read: read,
    lines: lines,
    place: place,
    clear: clear,
    follow: follow,
  };
})();
