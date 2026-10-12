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

   A map whose tiles are only the world-map art (Eternity's Garden) is drawn on
   the wiki's own picture of it instead, placed through a measured fit to its
   waypoints (block 34, section 6): the picture is the ground, everything draws
   on top as on tiles, and it zooms up to the picture's own size.

   Nothing here sounds and nothing pops up. */
(function () {
  "use strict";

  var SHAPES = { "dot": 7, "triangle": 8, "small dot": 4, "diamond": 7 };

  var SVGNS = "http://www.w3.org/2000/svg";
  /* How far apart the chevrons that say which way a trail is walked sit, in
     SCREEN pixels: they keep their size and their spacing however far he zooms,
     the way the icons do, so zooming in shows more of them rather than bigger
     ones.  The Command Center's panel is 320 pixels across and spaces them
     wider, because on a small map every 28 would be a dotted line. */
  var CHEVRON_EVERY = 28, CHEVRON_EVERY_SMALL = 40;
  /* The chevron itself, and the marks at the two ends. */
  var CHEVRON = 4, START_RING = 4.5, END_DOT = 3.5, STOP_DISC = 8;
  /* A tile on its way is asked for again this often, this many times (block 26,
     section 1): the window fetches it in its tile lane and answers at once. */
  var TILE_AGAIN_MS = 3000, TILE_TRIES = 20;
  /* The fan (block 26, section 6; his words of 27 September: "make the fan not stick
     out so far out and the color more visible"): how far ahead it reaches, as a share
     of the width of the map on screen; how strong its wash is at the mark and at its
     edge, where it no longer fades to nothing; and how wide the solid line round its
     edge is (0: none).  Both in the mark's own colour, --map-you. */
  var FAN_REACH = 0.08, FAN_WASH = 0.8, FAN_WASH_EDGE = 0.15, FAN_EDGE_PX = 1.5;
  var fans = 0;

  function node(tag, cls, text) {
    var made = document.createElement(tag);
    if (cls) made.className = cls;
    if (text !== undefined && text !== null) made.textContent = text;
    return made;
  }

  function svg(tag, cls) {
    var made = document.createElementNS(SVGNS, tag);
    if (cls) made.setAttribute("class", cls);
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
    //: Whether he has zoomed or dragged since the last fit.  A window that
    //  changes size re-fits the map - unless he has put it where he wants it,
    //  and then the new size only widens the box he is looking through.
    this.hisView = false;
    this.tiles = {};                      // "x,y" -> the img on the page
    this.gone = {};                       // ...and the ones the service has not got
    this.unsure = {};                     // ...and the ones the internet did not give (block 34, 7)
    //: The Command Center's small map (options.fill, block 34, section 7): the part of the map's
    //  rectangle its picture really covers, in continent pixels, fitted to the frame; and the
    //  map's own ground colour behind it, taken from the picture's edge.
    this.drawnBox = null;
    this.groundColour = "";
    //: How long each pass over the names took, the newest last (block 14, 6a).
    this.namesMs = [];
    Engine.all.push(this);
    this.build();
  }
  //: Every engine on the page: the Command Center's panel and the map window.
  Engine.all = [];

  /* Whether this map is on the screen: its page shown and its box drawn - the
     Command Center's panel is no box while another tab is showing, and a page
     minimised or hidden is not "visible" (block 32, section 3). */
  Engine.prototype.isShown = function () {
    if (document.visibilityState !== "visible") return false;
    var box = this.host.getBoundingClientRect();
    return !!(box.width && box.height);
  };

  /* A tile still on its way is asked for again every few seconds - but only while
     somebody looks (block 32, section 3; THE list item 165): a retry that comes due
     while the map is not shown waits here, and is made when it is shown again.  The
     retries used to go on behind the Market and the Drops tabs - 30 to 113 of the
     map's own tile answers in their stills, 1,563 tile addresses in 40 s on a sealed
     window.  They ask the window, never the internet. */
  Engine.prototype.whenShown = function (again) {
    if (this.isShown()) { again(); return; }
    (this.waiting = this.waiting || []).push(again);
  };

  Engine.prototype.retryWaiting = function () {
    if (!this.waiting || !this.waiting.length || !this.isShown()) return;
    var waiting = this.waiting;
    this.waiting = [];
    waiting.forEach(function (again) { again(); });
  };

  document.addEventListener("visibilitychange", function () {
    Engine.all.forEach(function (engine) { engine.retryWaiting(); });
  });

  Engine.prototype.build = function () {
    this.host.classList.add("mapengine");
    this.host.textContent = "";
    this.picture = node("div", "mappicture");
    // His trails, between the tiles and the places: a trail is drawn over the
    // map and under the waypoints and the icons (block 8, section 4).
    this.lines = svg("svg", "maptrails");
    this.marks = node("div", "mapmarks");
    this.host.appendChild(this.picture);
    this.host.appendChild(this.lines);
    this.host.appendChild(this.marks);
    this.empty = node("p", "mapempty");
    this.empty.hidden = true;
    this.host.appendChild(this.empty);
    if (this.options.interactive) this.listen();
    this.watchTheBox();
  };

  /* The map fills its window again when the window changes size.

     Engine.fit ran once, on the first draw, and nothing watched the box after
     that: maximizing the map window left the tiles at the first fit's size in
     the top-left corner with the rest of the window empty (the owner's second
     screenshot, 18 September).  The panel on the Command Center has the same
     shape when its column changes width.

     What it does NOT do is throw away where he put the map: a wheel or a drag
     says the view is his, and then a resize only re-reads the box so the tiles
     are drawn across the whole of it.  A new map - or a new kind of map - clears
     that, because its rectangle is its own. */
  Engine.prototype.watchTheBox = function () {
    var self = this;
    if (typeof ResizeObserver !== "function") return;
    this.watching = new ResizeObserver(function () { self.boxChanged(); });
    this.watching.observe(this.host);
  };

  Engine.prototype.boxChanged = function () {
    if (!this.data || (!this.data.tiles && !this.data.picture)) return;
    var box = this.host.getBoundingClientRect();
    if (!box.width || !box.height) return;          // hidden: there is nothing to fit to
    this.retryWaiting();                            // shown again: the tile asks that waited
    if (this.was && this.was.width === box.width && this.was.height === box.height) return;
    this.was = { width: box.width, height: box.height };
    if (!this.hisView) this.fitted = false;
    this.draw();
  };

  /* Which of the three things this map is drawn as.  A page that is open when
     the kind changes - the game moved him from a tiled map to a pictured one, or
     a new maps-without-tiles landed and a picture became tiles - has to draw the
     new kind and clear what the old one left, and on 18 September at 04:26 it did
     not: CHINO-DESKTOP's open page went blank and a fresh load drew it (block 7,
     section 5). */
  Engine.prototype.kindOf = function (data) {
    if (!data || !data.map) return "";
    if (data.tiles) return "tiles";
    if (data.picture && data.picture.ground === "wiki") return "wiki";
    return data.picture && data.picture.url ? "picture" : "ground";
  };

  /* A world-art map on its fitted picture (block 34, section 6). */
  Engine.prototype.wikiGround = function () {
    return !!(this.data && !this.data.tiles && this.data.picture && this.data.picture.ground === "wiki" &&
              this.data.picture.fit && this.data.picture.fit.scale_x);
  };

  /* How far in the map may be zoomed: the tiles' own size, or the picture's own size - one picture
     pixel to one screen pixel, never stretched past it. */
  Engine.prototype.mostScale = function () {
    if (this.wikiGround()) {
      var f = this.data.picture.fit;
      return Math.min(f.scale_x, f.scale_y);
    }
    return 1;
  };

  /* Everything the last kind drew, gone: the tiles it kept by key, the picture,
     the sentence, the marks, and the fit, because the new kind's rectangle is
     its own.  The nodes were detached by textContent but still held here, so
     the next draw positioned things that were no longer on the page. */
  Engine.prototype.forget = function () {
    this.fitted = false;
    // ...and where he had put the last map, because this one's rectangle is its
    // own: a new map opens fitted, as it always has (block 8, section 7).
    this.hisView = false;
    this.tiles = {};
    // ...and which tiles the service had not got, because those were this map's.
    this.gone = {};
    this.unsure = {};
    this.picture.textContent = "";
    this.marks.textContent = "";
    // ...and the marks it kept to move rather than make again: they were this
    // map's (block 12, section 2).
    this.placeNodes = {};
    this.youNode = this.youName = this.youTear = this.youFan = this.pinNode = null;
    this.youAt = null;
    this.youLive = null;
    this.mapPicture = null;
    this.noPicture = null;
    this.pictureNote = null;
    // ...and the picture's own box and ground colour, which were this map's (block 34, section 7).
    this.drawnBox = null;
    this.groundColour = "";
    if (this.options.fill) this.host.style.backgroundColor = "";
  };

  Engine.prototype.show = function (data) {
    var wasMap = this.data && this.data.map ? this.data.map.id : null;
    var wasKind = this.kind;
    this.data = data;
    // A map the tile service has no picture of arrives with a picture of its own
    // instead of tiles, or with the sentence that says there is none: either way
    // there is a map to draw (block 4, section 3.7).
    if (!data || !data.map || (!data.tiles && !data.picture)) {
      this.empty.hidden = false;
      this.empty.textContent = (data && data.this_map && data.this_map.note) || "";
      this.kind = "";
      this.forget();
      return;
    }
    this.empty.hidden = true;
    // The map switching is the thing that has to be obvious: a new zone starts
    // fitted again, and the one he was looking at keeps where he had dragged it.
    // A change of kind on the same map counts as a new map to draw: its picture
    // is not its tiles and its rectangle is its own.
    this.kind = this.kindOf(data);
    if (wasMap !== data.map.id || wasKind !== this.kind) { this.forget(); }
    this.draw();
  };

  Engine.prototype.rect = function () {
    var rect = null;
    if (this.data && this.data.tiles) rect = this.data.tiles.rect;
    else rect = (this.data && this.data.picture && this.data.picture.rect) || null;
    // The small map fits the part of the map's rectangle its picture really covers: Mistlock
    // Sanctuary's tiles cover the top left of its rectangle only, and its picture sat in 275 x 280 of
    // the 320 x 320 frame with dark strips at the right and the bottom (block 34, section 7).
    // A ground picture's box is known from its fit before it is drawn: the first fit is its own.
    if (this.options.fill && this.wikiGround()) this.drawnBox = this.groundBox();
    if (rect && this.options.fill && this.drawnBox) {
      var b = this.drawnBox;
      var cut = { left: Math.max(rect.left, b.left), top: Math.max(rect.top, b.top),
                  right: Math.min(rect.right, b.right), bottom: Math.min(rect.bottom, b.bottom) };
      if (cut.right - cut.left > 1 && cut.bottom - cut.top > 1) return cut;
    }
    return rect;
  };

  /* The small map (block 34, section 7): once the tiles have come in - each loaded, or known to be
     one the service has not got - the box they really cover, and the map's own ground colour from
     the tiles along that box's edge; the map is fitted again to the covered part of its rectangle,
     unless he has put it where he wants it. */
  Engine.prototype.settled = function () {
    if (!this.options.fill || !this.data || !this.data.tiles) return;
    var self = this;
    if (this.settleTimer) return;
    this.settleTimer = setTimeout(function () { self.settleTimer = null; self.coverTheFrame(); }, 200);
  };

  Engine.prototype.coverTheFrame = function () {
    if (!this.data || !this.data.tiles) return;
    var size = this.data.tiles.size, self = this, loaded = [], waiting = 0;
    Object.keys(this.tiles).forEach(function (key) {
      var img = self.tiles[key];
      if (img && img.complete && img.naturalWidth && !img.classList.contains("onitsway")) loaded.push(img);
      else waiting += 1;
    });
    // Only once every tile is in - drawn, or known to be one the service has not got: a tile still on
    // its way would make the covered box look smaller than the picture is.
    if (waiting || !loaded.length) return;
    var box = null;
    loaded.forEach(function (img) {
      var left = +img.dataset.left, top = +img.dataset.top;
      if (!box) box = { left: left, top: top, right: left + size, bottom: top + size };
      box.left = Math.min(box.left, left); box.top = Math.min(box.top, top);
      box.right = Math.max(box.right, left + size); box.bottom = Math.max(box.bottom, top + size);
    });
    var edge = loaded.filter(function (img) {
      var left = +img.dataset.left, top = +img.dataset.top;
      return left === box.left || top === box.top || left + size === box.right || top + size === box.bottom;
    });
    this.paintGround(edge, false);
    // ...and one the internet did not give leaves the fit as it is: the picture an outage cut short
    // is not the map's.
    if (Object.keys(this.unsure).length) return;
    var was = this.drawnBox;
    this.drawnBox = box;
    var moved = !was || ["left", "top", "right", "bottom"].some(function (k) { return Math.abs(was[k] - box[k]) > 0.5; });
    if (moved && !this.hisView) { this.fitted = false; this.draw(); }
  };

  /* A ground picture's own box, in continent pixels, from its fit (block 34, section 6). */
  Engine.prototype.groundBox = function () {
    var p = this.data.picture, f = p.fit, size = p.size || {};
    return { left: -f.offset_x / f.scale_x, top: -f.offset_y / f.scale_y,
             right: (-f.offset_x + (size.width || 0)) / f.scale_x,
             bottom: (-f.offset_y + (size.height || 0)) / f.scale_y };
  };

  /* The map's own ground colour behind its picture, where the picture does not reach: the average of
     the picture's edge (a single picture: its outer ring; tiles: the edge tiles, each whole). */
  Engine.prototype.paintGround = function (imgs, ring) {
    if (!this.options.fill || !imgs.length) return;
    var canvas = document.createElement("canvas");
    canvas.width = canvas.height = 16;
    var ctx = canvas.getContext("2d", { willReadFrequently: true });
    var r = 0, g = 0, b = 0, n = 0;
    imgs.forEach(function (img) {
      try {
        ctx.clearRect(0, 0, 16, 16);
        ctx.drawImage(img, 0, 0, 16, 16);
        var d = ctx.getImageData(0, 0, 16, 16).data;
        for (var i = 0; i < d.length; i += 4) {
          var p = i / 4, x = p % 16, y = Math.floor(p / 16);
          if (ring && x !== 0 && x !== 15 && y !== 0 && y !== 15) continue;
          if (d[i + 3] < 128) continue;
          r += d[i]; g += d[i + 1]; b += d[i + 2]; n += 1;
        }
      } catch (e) { /* a picture that cannot be read leaves the ground as it is */ }
    });
    if (!n) return;
    // Measured off the picture, never a colour of the page's own: every colour the page knows is a
    // token in tokens.css; this one is the map's.
    this.groundColour = "#" + [r / n, g / n, b / n].map(function (v) {
      return ("0" + Math.round(v).toString(16)).slice(-2);
    }).join("");
    this.host.style.backgroundColor = this.groundColour;
  };

  Engine.prototype.fit = function () {
    var box = this.host.getBoundingClientRect();
    // Fitted to the frame's inside, its border left out: the 320 x 320 frame is 318 inside, and a
    // fit to 320 put the map 2 px past the frame (block 34, section 7).
    var inside = { width: this.host.clientWidth || box.width, height: this.host.clientHeight || box.height };
    var rect = this.rect();
    if (!rect) return;
    var wide = rect.right - rect.left, tall = rect.bottom - rect.top;
    if (!inside.width || !inside.height || !wide || !tall) return;
    this.scale = Math.min(inside.width / wide, inside.height / tall);
    // A picture as the ground is shown at up to its own size, never stretched past it.
    if (this.wikiGround()) this.scale = Math.min(this.scale, this.mostScale());
    this.at = { x: rect.left - (inside.width / this.scale - wide) / 2,
                y: rect.top - (inside.height / this.scale - tall) / 2 };
    this.fitted = true;
    this.hisView = false;                 // a fit is the map's view, not his
    this.was = { width: box.width, height: box.height };
  };

  Engine.prototype.draw = function () {
    if (!this.data || (!this.data.tiles && !this.data.picture)) return;
    this.retryWaiting();
    if (!this.fitted) this.fit();
    var box = this.host.getBoundingClientRect();
    var self = this;
    if (!this.data.tiles) {
      this.drawPicture();
      // Nothing is drawn on top of a wiki picture: it is a picture of the map as
      // the game draws it, not a tile of the continent, so a place drawn on it
      // would be in the wrong place (block 4, section 3.7).  The places are in
      // the card beside the map, with their codes.
      if (this.data.picture && this.data.picture.places === false) {
        this.marks.textContent = "";
        this.placeNodes = {};
        this.youNode = this.youName = this.youTear = this.youFan = this.pinNode = null;
        this.youAt = null;
        // A trail is in continent pixels, and a wiki picture is not to the grid:
        // a line drawn on it would be in the wrong place, for the same reason a
        // waypoint would be.  Its trails are in the card beside the map.
        while (this.lines.firstChild) this.lines.removeChild(this.lines.firstChild);
        if (this.options.onDrawn) this.options.onDrawn(this, box);
        return;
      }
      this.drawMarks(box);
      return;
    }
    var size = this.data.tiles.size;

    this.data.tiles.tiles.forEach(function (tile) {
      var key = tile.x + "," + tile.y;
      // A tile the service has not got draws NOTHING, and is never asked for
      // again while this map is on the screen.  It used to draw a bordered box
      // with "no tile" written in it, and on a small map most of the view is
      // those: Mistlock Sanctuary's window asks for 121 tiles and the service
      // has 56, so the island sat in a grid of them, in the map window and on
      // the Command Center's panel alike (block 8, section 6).
      //
      // Remembering which ones are gone is what makes that true rather than
      // nearly true: the page draws once a second, and a tile that was only
      // taken off the page came straight back on the next draw, was asked for
      // again, failed again and was taken off again - so the window asked this
      // map's 65 missing tiles of itself every second for ever, and at any
      // instant a freshly-made batch of them was on the screen showing the
      // browser's own broken-picture box.
      if (self.gone[key]) return;
      var img = self.tiles[key];
      if (!img) {
        img = node("img", "maptile");
        img.alt = "";
        img.loading = "lazy";
        img.dataset.key = key;
        var tries = 0;
        // Drawn only once its picture is up (block 27, section 4): between a "no tile
        // yet" and the picture the browser drew its broken-picture frame there - a
        // column and a row of them along the map's edges.  Plain ground meanwhile.
        img.addEventListener("load", function () { img.classList.remove("onitsway"); self.settled(); });
        img.addEventListener("error", function () {
          img.classList.add("onitsway");
          // A tile the window is still fetching from the internet answers "no
          // tile yet" (block 26, section 1): asked for again in a few seconds,
          // never given up on while it is on its way.  "no tile" is gone for good.
          var notYet = (self.data && self.data.tiles && self.data.tiles.not_yet) || "";
          fetch(tile.url, { cache: "no-store" }).then(function (r) {
            if (r.ok) return "here";
            return r.json().then(function (said) { return (said && said.error) || ""; });
          }).catch(function () { return ""; }).then(function (said) {
            if (self.tiles[key] !== img) return;         // the map moved on meanwhile
            tries += 1;
            if ((said === "here" || (notYet && said === notYet)) && tries <= TILE_TRIES) {
              setTimeout(function () {
                // ...made now if the map is on the screen, else when it is shown again.
                self.whenShown(function () {
                  if (self.tiles[key] === img) img.src = tile.url + "?again=" + tries;
                });
              }, said === "here" ? 0 : TILE_AGAIN_MS);
              return;
            }
            self.gone[key] = true;
            // A tile the internet did not give is not one the service has not got: the small map
            // does not fit itself to a picture cut short (block 34, section 7).
            var notNow = (self.data && self.data.tiles && self.data.tiles.not_now) || "";
            if (!said || said === "here" || said === notNow || (notYet && said === notYet)) self.unsure[key] = true;
            img.remove();
            delete self.tiles[key];
            self.settled();
          });
        });
        img.src = tile.url;
        img.dataset.left = String(tile.left);
        img.dataset.top = String(tile.top);
        self.picture.appendChild(img);
        self.tiles[key] = img;
      }
      self.place(img, tile.left, tile.top, size, size);
    });
    this.drawMarks(box);
  };

  /* The wiki's own picture of a map the tile service has none of, laid over the
     map's continent rectangle so every place lands where the picture shows it -
     or, where nobody has a picture either, one sentence and a plain ground
     (block 4, section 3.7). */
  Engine.prototype.drawPicture = function () {
    var said = this.data.picture || {};
    var rect = said.rect;
    if (this.wikiGround()) { this.drawGround(said); return; }
    if (!said.url) {
      if (!this.noPicture || this.noPicture.parentNode !== this.picture) {
        this.picture.textContent = "";
        this.noPicture = node("p", "mapnopicture", said.words || "");
        this.picture.appendChild(this.noPicture);
        this.mapPicture = null;
      }
      this.noPicture.textContent = said.words || "";
      return;
    }
    if (said.words) {
      if (!this.pictureNote || this.pictureNote.parentNode !== this.picture) {
        this.pictureNote = node("p", "mapsaid");
        this.picture.appendChild(this.pictureNote);
      }
      this.pictureNote.textContent = said.words;
    }
    var img = this.mapPicture;
    // The DOM, not only the url: after a change of kind the img this held was
    // detached, and positioning a detached node draws nothing at all.
    if (!img || img.parentNode !== this.picture || img.dataset.url !== said.url) {
      this.picture.textContent = "";
      img = node("img", "mapwiki");
      img.alt = "";
      img.dataset.url = said.url;
      var owner = this;
      img.addEventListener("load", function () { owner.paintGround([img], true); });
      img.src = said.url;
      this.picture.appendChild(img);
      this.mapPicture = img;
      this.noPicture = null;
      if (this.pictureNote) {
        this.picture.appendChild(this.pictureNote);          // over the picture, not under it
      }
    }
    // Drawn at the picture's own size, in the middle of the ground, and never
    // blown up: it used to be stretched across the map's continent rectangle,
    // which turned the wiki's 494 x 529 picture of Mistlock Sanctuary into a
    // blurred wall with nothing on it (block 7, section 5).  A picture larger
    // than the window is brought down to fit, by the stylesheet.
    img.style.left = "";
    img.style.top = "";
    img.style.width = "";
    img.style.height = "";
  };

  /* The wiki's picture of a world-art map as its ground (block 34, section 6), placed through the
     measured fit: picture pixel = scale * continent pixel + offset, so its top left is at continent
     (-offset / scale) and it covers (its size / scale) continent pixels.  Made once and moved like a
     tile; its address carries the picture's version, so the browser keeps it as it keeps tiles. */
  Engine.prototype.drawGround = function (said) {
    var img = this.mapPicture;
    if (!img || img.parentNode !== this.picture || img.dataset.url !== said.url) {
      this.picture.textContent = "";
      img = node("img", "mapground");
      img.alt = "";
      img.decoding = "async";
      img.dataset.url = said.url;
      var self = this;
      // The small map's ground behind it, from the picture's own edge (block 34, section 7).
      img.addEventListener("load", function () { self.paintGround([img], true); });
      img.src = said.url;
      this.picture.appendChild(img);
      this.mapPicture = img;
      this.noPicture = null;
      this.pictureNote = null;
    }
    var f = said.fit, size = said.size || {};
    this.place(img, -f.offset_x / f.scale_x, -f.offset_y / f.scale_y,
               (size.width || 0) / f.scale_x, (size.height || 0) / f.scale_y);
  };

  /* ------------------------------------------------------------- trails --- */

  /* Every trail of this map that is shown, and the one he is drawing right now.

     The line is his, in continent pixels, so it is placed through the engine's
     own coordinates and drags and zooms with the tiles.  What does NOT scale is
     the line's thickness, its chevrons and its stops: those keep their size on
     screen the way the icons do, so a trail is as readable zoomed out as in. */
  Engine.prototype.drawTrails = function (box) {
    var self = this;
    this.lines.setAttribute("viewBox", "0 0 " + Math.max(1, box.width) + " " +
                            Math.max(1, box.height));
    this.lines.setAttribute("width", Math.max(1, box.width));
    this.lines.setAttribute("height", Math.max(1, box.height));
    while (this.lines.firstChild) this.lines.removeChild(this.lines.firstChild);
    var rows = ((this.data.trails && this.data.trails.rows) || []).filter(function (row) {
      return row.shown !== false;
    });
    if (this.beingDrawn && this.beingDrawn.points.length) rows = rows.concat([this.beingDrawn]);
    rows.forEach(function (trail) { self.drawTrail(trail); });
  };

  Engine.prototype.onScreen = function (trail) {
    var self = this;
    var seen = (trail.points || []).map(function (p) {
      return [(p[0] - self.at.x) * self.scale, (p[1] - self.at.y) * self.scale];
    });
    if (trail.loop && seen.length > 1) seen = seen.concat([seen[0]]);
    return seen;
  };

  Engine.prototype.drawTrail = function (trail) {
    var seen = this.onScreen(trail);
    if (!seen.length) return;
    var colour = "var(--trail-" + (trail.colour || "teal") + ")";
    var group = svg("g", "maptrail" + (trail.drawing ? " drawing" : ""));
    this.lines.appendChild(group);
    if (seen.length > 1) {
      var d = seen.map(function (p, i) {
        return (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1);
      }).join(" ");
      // The casing first, so the colour sits on top of it: a 1px dark edge is
      // what keeps a thin line readable on snow and on the sea alike.
      group.appendChild(this.stroke(d, "var(--trail-casing)", 4));
      group.appendChild(this.stroke(d, colour, 2));
      this.chevrons(group, seen);
    }
    // The two ends: a ring where it starts, a dot where it ends.  A loop has no
    // end, because its end is its start.
    group.appendChild(this.ring(seen[0], colour));
    if (!trail.loop && seen.length > 1) {
      group.appendChild(this.dot(seen[seen.length - 1], colour));
    }
    if (trail.numbers !== false && this.options.stopNumbers !== false) {
      this.stops(group, trail, seen);
    }
  };

  Engine.prototype.stroke = function (d, colour, wide) {
    var path = svg("path");
    path.setAttribute("d", d);
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", colour);
    path.setAttribute("stroke-width", wide);
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
    return path;
  };

  /* A small chevron every so many SCREEN pixels along the line, pointing the way
     it is walked.  Walking the polyline rather than each leg is what keeps the
     spacing even across a corner, and why zooming in shows more of them. */
  Engine.prototype.chevrons = function (group, seen) {
    var every = this.options.chevronEvery || CHEVRON_EVERY;
    var left = every / 2;                       // not one right on the start ring
    for (var i = 1; i < seen.length; i++) {
      var ax = seen[i - 1][0], ay = seen[i - 1][1];
      var bx = seen[i][0], by = seen[i][1];
      var run = Math.hypot(bx - ax, by - ay);
      if (!run) continue;
      var ux = (bx - ax) / run, uy = (by - ay) / run;
      var turn = (Math.atan2(uy, ux) * 180) / Math.PI;
      for (var at = left; at <= run; at += every) {
        var x = ax + ux * at, y = ay + uy * at;
        var arrow = svg("path", "trailchevron");
        arrow.setAttribute("d", "M" + (-CHEVRON) + " " + (-CHEVRON) + " L0 0 L" +
                           (-CHEVRON) + " " + CHEVRON);
        arrow.setAttribute("fill", "none");
        arrow.setAttribute("stroke", "var(--trail-chevron)");
        arrow.setAttribute("stroke-width", 1.5);
        arrow.setAttribute("stroke-linecap", "round");
        arrow.setAttribute("stroke-linejoin", "round");
        arrow.setAttribute("transform", "translate(" + x.toFixed(1) + " " + y.toFixed(1) +
                           ") rotate(" + turn.toFixed(1) + ")");
        group.appendChild(arrow);
      }
      left = every - ((run - left) % every);
      if (left > every) left -= every;
    }
  };

  Engine.prototype.ring = function (at, colour) {
    var ring = svg("circle", "trailstart");
    ring.setAttribute("cx", at[0].toFixed(1));
    ring.setAttribute("cy", at[1].toFixed(1));
    ring.setAttribute("r", START_RING);
    ring.setAttribute("fill", "none");
    ring.setAttribute("stroke", colour);
    ring.setAttribute("stroke-width", 2);
    return ring;
  };

  Engine.prototype.dot = function (at, colour) {
    var dot = svg("circle", "trailend");
    dot.setAttribute("cx", at[0].toFixed(1));
    dot.setAttribute("cy", at[1].toFixed(1));
    dot.setAttribute("r", END_DOT);
    dot.setAttribute("fill", colour);
    dot.setAttribute("stroke", "var(--trail-casing)");
    dot.setAttribute("stroke-width", 1);
    return dot;
  };

  /* A stop's number in a small dark disc, with its name and note on hover and on
     a tap - an SVG <title> is what both of those read. */
  Engine.prototype.stops = function (group, trail, seen) {
    (trail.stops || []).forEach(function (stop, i) {
      var at = seen[stop.at];
      if (!at) return;
      var mark = svg("g", "trailstop");
      mark.setAttribute("transform", "translate(" + at[0].toFixed(1) + " " + at[1].toFixed(1) + ")");
      var disc = svg("circle");
      disc.setAttribute("r", STOP_DISC);
      disc.setAttribute("fill", "var(--trail-stop)");
      disc.setAttribute("stroke", "var(--trail-" + (trail.colour || "teal") + ")");
      disc.setAttribute("stroke-width", 1.5);
      mark.appendChild(disc);
      var number = svg("text");
      number.setAttribute("text-anchor", "middle");
      number.setAttribute("dy", "0.35em");
      number.setAttribute("fill", "var(--trail-stop-text)");
      number.textContent = String(i + 1);
      mark.appendChild(number);
      var said = svg("title");
      said.textContent = [stop.name, stop.note].filter(Boolean).join(" · ");
      if (said.textContent) mark.appendChild(said);
      group.appendChild(mark);
    });
  };

  /* The places are kept by who they are and moved, never made again (block 12,
     section 2).  The page draws the whole payload once a second and his mark
     moves four times a second in between, and every mark on the map used to be
     thrown away and made again on every draw, a drag and a zoom included.  A
     place that is new is made; one that has gone is taken off; every other one
     is the node it was, put where the view now says. */
  Engine.prototype.placeKey = function (place) {
    return [place.kind, place.name || "", place.x, place.y, place.icon || "",
            place.chat_link || ""].join("|");
  };

  Engine.prototype.drawMarks = function (box) {
    var self = this;
    this.drawTrails(box);
    var kept = this.placeNodes || {};
    var now = {};
    (this.data.map.places || []).forEach(function (place) {
      var key = self.placeKey(place);
      var made = kept[key];
      if (made && made.parentNode === self.marks) {
        self.point(made, place.x, place.y);
      } else {
        made = self.mark(place);
        self.marks.appendChild(made);
      }
      now[key] = made;
    });
    Object.keys(kept).forEach(function (key) {
      if (!now[key] && kept[key].parentNode) kept[key].parentNode.removeChild(kept[key]);
    });
    this.placeNodes = now;
    // Where he is, when the playing PC has said so in the last five minutes.
    // Grey after ten seconds: a mark that has stopped moving must not look live.
    this.drawYou(this.data.map.you);
    // The one pin, over everything else, when it is on the map being shown.
    if (this.pinNode && this.pinNode.parentNode) this.pinNode.parentNode.removeChild(this.pinNode);
    this.pinNode = null;
    if (this.data.map.pin) {
      var pin = node("div", "mappin", "▼");
      pin.title = this.data.map.pin.name || "";
      this.point(pin, this.data.map.pin.x, this.data.map.pin.y);
      this.marks.appendChild(pin);
      this.pinNode = pin;
    }
    this.placeNames();
    if (this.options.onDrawn) this.options.onDrawn(this, box);
  };

  /* Names that sit on top of each other (block 14, section 6a; list item 67).
     After every draw - a zoom, a drag, a new payload, a resize - one pass places
     the names in his order of 21 September: "1. Your own mark and your pins,
     never hidden. 2. Waypoints, because you travel by them and copy their codes.
     3. Area names. 4. Everything else."  Each is measured in screen pixels; a
     name whose box would overlap one already placed is hidden - not removed -
     and shown again as soon as it fits.  Only names are ever hidden: his mark,
     his pins and every mark's icon stay.  Among waypoints the one nearer his
     position wins; with no position on this map, the one nearer the middle of
     the view.  A hidden waypoint keeps its name in its title.  Names keep their
     screen size however far he zooms, so zooming in makes room.

     What was left (block 15, section 5c; list item 89; block 14's finding 4):
     a name is measured against every mark's icon box as well, never only
     against the other names, so it cannot run under a waypoint's or a vista's
     picture; a name whose box would cross the edge of the map is hidden like an
     overlapping one - it used to be cut off mid-word - and comes back on a zoom
     or a drag like any other; and among the waypoints, one whose name holds
     "Emergency" loses the room to one that does not, however near him it is. */
  Engine.prototype.placeNames = function () {
    if (!this.marks) return;
    var started = window.performance ? window.performance.now() : Date.now();
    var placed = [];
    var host = this.host.getBoundingClientRect();
    // The part of the box that is really on the screen: inside its border.
    var inside = { left: host.left + this.host.clientLeft, top: host.top + this.host.clientTop };
    inside.right = inside.left + this.host.clientWidth;
    inside.bottom = inside.top + this.host.clientHeight;
    function box(el) { return el.getBoundingClientRect(); }
    function over(r, b) { return r.left < b.right && b.left < r.right && r.top < b.bottom && b.top < r.bottom; }
    // Every mark's own box - the game's icon where there is one, the shape
    // where there is not - his mark and his pin: a name never runs under one.
    var marks = [];
    Array.prototype.forEach.call(this.marks.querySelectorAll(".mapmark, .mapyou, .mappin"), function (mark) {
      var r = box(mark);
      if (r.width > 0 && r.height > 0 && over(r, inside)) marks.push({ r: r, el: mark });
    });
    function clear(r, own) {
      var i;
      for (i = 0; i < placed.length; i++) if (over(r, placed[i])) return false;
      for (i = 0; i < marks.length; i++) if (marks[i].el !== own && over(r, marks[i].r)) return false;
      return true;
    }
    function put(el, always, own) {
      if (!el || el.hidden) return;
      var r = box(el);
      if (!(r.width > 0 && r.height > 0)) return;
      // A name wholly outside the view takes no room from one inside it.
      if (r.right <= inside.left || r.left >= inside.right || r.bottom <= inside.top || r.top >= inside.bottom) {
        el.style.visibility = "";
        return;
      }
      // One that would cross the edge is hidden whole rather than cut in half.
      var cut = r.left < inside.left || r.right > inside.right || r.top < inside.top || r.bottom > inside.bottom;
      var fits = always || (!cut && clear(r, own));
      el.style.visibility = fits ? "" : "hidden";
      if (fits) placed.push(r);
    }
    // 1. His own name, always.
    if (this.youName && this.youName.parentNode === this.marks) put(this.youName, true, null);
    // 2. Waypoint names, nearest him first (or the middle of the view); the
    //    emergency waypoints of WvW after every other waypoint.
    var here = { x: host.left + host.width / 2, y: host.top + host.height / 2 };
    if (this.youNode && this.youNode.parentNode === this.marks) {
      var you = box(this.youNode);
      if (you.width > 0) here = { x: you.left + you.width / 2, y: you.top + you.height / 2 };
    }
    var waypoints = [];
    var others = [];
    Array.prototype.forEach.call(this.marks.querySelectorAll(".maplabel"), function (label) {
      var mark = label.parentNode;
      var at = mark.getBoundingClientRect();
      var far = Math.pow(at.left + at.width / 2 - here.x, 2) + Math.pow(at.top + at.height / 2 - here.y, 2);
      var emergency = /\bEmergency\b/.test(label.textContent) ? 1 : 0;
      (/\bwaypoint\b/.test(mark.className) ? waypoints : others).push({ el: label, mark: mark, far: far,
                                                                        emergency: emergency });
    });
    waypoints.sort(function (a, b) { return (a.emergency - b.emergency) || (a.far - b.far); });
    waypoints.forEach(function (one) { put(one.el, false, one.mark); });
    // 3. Area names.
    Array.prototype.forEach.call(this.marks.querySelectorAll(".mapsector"), function (el) { put(el, false, null); });
    // 4. Anything else that has a text name.
    others.sort(function (a, b) { return a.far - b.far; });
    others.forEach(function (one) { put(one.el, false, one.mark); });
    var took = (window.performance ? window.performance.now() : Date.now()) - started;
    this.namesMs.push(took);
    if (this.namesMs.length > 200) this.namesMs.shift();
  };

  /* His mark (block 12, section 2): turned the way he faces, like the marker on
     the game's own minimap, and his name under it, upright.  He asked for it on
     20 September: "lets do add to the compass map the way my character is facing
     at all times".  Made once and moved: a whole draw puts it where the view
     says, and the light read moves and turns it in between with a short glide.
     Grey when the position has gone stale, keeping the last direction it had.

     One shape (block 15, section 5a; list item 101).  His words: "The player's
     icon with the little pointy thing, it looks like it's two separate things.
     It looks horrible.  It should be one, more like the official icon."  It was
     a dot with a triangle inside it.  Now it is one drawn shape, an inline SVG in
     the mark's own node: a body the size of the dot it always was (radius 5)
     whose outline runs on into a point 10 px from the centre, the way the game's
     own marker does.  The same path twice: under it a wide stroke in the edge
     colour, over it a narrower one in the rim colour, and the fill on top, so 2
     px of rim show outside the path and 1 px of edge outside that.  No facing on
     record draws the same path without its point: the plain disc. */
  var GLIDE_UP_TO_PX = 300;          // a longer jump is a jump, never a glide
  var LIVE_FOR_MS = 1500;            // a light read this fresh outranks the whole payload's
  var TEAR = "M0,-10 L4.33,-2.5 A5,5 0 1,1 -4.33,-2.5 Z";
  var DISC = "M0,-5 A5,5 0 1,1 0,5 A5,5 0 1,1 0,-5 Z";

  Engine.prototype.tear = function () {
    var made = svg("svg", "tear");
    made.setAttribute("viewBox", "-24 -24 48 48");
    made.setAttribute("width", "48");
    made.setAttribute("height", "48");
    made.setAttribute("aria-hidden", "true");
    ["edge", "body"].forEach(function (cls) {
      var path = svg("path", cls);
      path.setAttribute("d", TEAR);
      made.appendChild(path);
    });
    return made;
  };

  Engine.prototype.drawYou = function (you) {
    // The whole payload is read once a second and its position can be older
    // than the light read that came in after it was asked for: the mark must not
    // step back to it.  A fresh light read of this map is the one drawn.
    var live = this.youLive;
    if (you && live && Date.now() - live.at < LIVE_FOR_MS && live.map === this.mapId()) you = live.you;
    if (!you || you.x === null || you.x === undefined) {
      if (this.youNode && this.youNode.parentNode) this.youNode.parentNode.removeChild(this.youNode);
      if (this.youName && this.youName.parentNode) this.youName.parentNode.removeChild(this.youName);
      if (this.youFan && this.youFan.parentNode) this.youFan.parentNode.removeChild(this.youFan);
      this.youNode = this.youName = this.youTear = this.youFan = null;
      this.youAt = null;
      return;
    }
    if (!this.youNode || this.youNode.parentNode !== this.marks) {
      // The fan first, so it lies under the mark and under the name (block 26, 6).
      this.youFan = this.fan();
      this.marks.appendChild(this.youFan);
      this.youNode = node("div", "mapyou");
      this.youTear = this.tear();
      this.youNode.appendChild(this.youTear);
      this.youName = node("div", "mapyouname");
      this.marks.appendChild(this.youNode);
      this.marks.appendChild(this.youName);
      this.youAt = null;
      this.youAngle = null;
    }
    this.placeYou(you, false);
  };

  /* The field-of-view fan (block 26, section 6; the approved picture's page 1): a
     soft wash from the mark's centre along the way the CHARACTER faces (his words, 23
     September: "it just makes it easier for me to see which way the character is
     facing"), as wide as the game shows him - its own field of view, widened by the
     shape of his screen - reaching FAN_REACH of the map's width, its wash in the mark's
     own colour from FAN_WASH at the mark to FAN_WASH_EDGE at its end, with a thin line
     of the same colour round it (fan E, his pick of 28 September: "i want fan E";
     block 31, section 3).  Drawn with the mark, turned and moved with it. */
  Engine.prototype.fan = function () {
    var made = svg("svg", "mapfan");
    made.setAttribute("width", "1");
    made.setAttribute("height", "1");
    made.setAttribute("aria-hidden", "true");
    var id = "mapfanwash" + (++fans);
    var defs = svg("defs");
    var wash = svg("radialGradient");
    wash.setAttribute("id", id);
    wash.setAttribute("gradientUnits", "userSpaceOnUse");
    wash.setAttribute("cx", "0");
    wash.setAttribute("cy", "0");
    [["0", FAN_WASH], ["1", FAN_WASH_EDGE]].forEach(function (stop) {
      var s = svg("stop");
      s.setAttribute("offset", stop[0]);
      s.setAttribute("style", "stop-color: var(--map-you); stop-opacity: " + stop[1]);
      wash.appendChild(s);
    });
    defs.appendChild(wash);
    made.appendChild(defs);
    var path = svg("path");
    path.setAttribute("fill", "url(#" + id + ")");
    if (FAN_EDGE_PX > 0) {
      path.setAttribute("style", "stroke: var(--map-you); stroke-width: " + FAN_EDGE_PX + "px; " +
                                 "stroke-linejoin: round");
    }
    made.appendChild(path);
    made.style.display = "none";
    return made;
  };

  /* The wedge: from the mark's centre, ``degrees`` wide about straight up, ``reach``
     pixels long. */
  function wedge(degrees, reach) {
    var half = (degrees / 2) * Math.PI / 180;
    var x = reach * Math.sin(half), y = -reach * Math.cos(half);
    return "M0,0 L" + (-x).toFixed(1) + "," + y.toFixed(1) + " A" + reach.toFixed(1) + "," + reach.toFixed(1) +
           " 0 0,1 " + x.toFixed(1) + "," + y.toFixed(1) + " Z";
  }

  Engine.prototype.placeFan = function (you, at, turn, smooth) {
    var fan = this.youFan;
    if (!fan) return;
    // No fan without a facing or without the game's field of view: the plain disc
    // stays plain.
    if (you.angle === null || you.angle === undefined || !you.fan) {
      fan.style.display = "none";
      fan.dataset.fan = "";
      return;
    }
    var reach = Math.max(12, (this.host.getBoundingClientRect().width || 0) * FAN_REACH);
    var path = fan.querySelector("path");
    var d = wedge(you.fan, reach);
    if (path.getAttribute("d") !== d) path.setAttribute("d", d);
    var wash = fan.querySelector("radialGradient");
    if (wash.getAttribute("r") !== reach.toFixed(1)) wash.setAttribute("r", reach.toFixed(1));
    fan.style.display = "";
    fan.dataset.fan = String(you.fan);
    fan.classList.toggle("stale", !!you.stale);
    fan.style.transform = at + " rotate(" + turn.toFixed(1) + "deg)";
    if (you.fan_note) fan.setAttribute("data-note", you.fan_note);
    else fan.removeAttribute("data-note");
  };

  Engine.prototype.mapId = function () {
    return this.data && this.data.map ? this.data.map.id : null;
  };

  /* The light read's answer: his mark alone moves and turns, nothing else is
     touched.  Only for the map on the screen. */
  Engine.prototype.moveYou = function (you) {
    if (!you || you.x === null || you.x === undefined || you.map_id !== this.mapId()) return;
    // Nothing is drawn over a wiki picture that is not to the grid, him included.
    if (this.data && !this.data.tiles && this.data.picture && this.data.picture.places === false) return;
    this.youLive = { you: you, at: Date.now(), map: this.mapId() };
    if (!this.youNode || this.youNode.parentNode !== this.marks) {
      this.drawYou(you);
      return;
    }
    this.placeYou(you, true);
  };

  Engine.prototype.placeYou = function (you, glide) {
    var x = (you.x - this.at.x) * this.scale, y = (you.y - this.at.y) * this.scale;
    var far = this.youAt ? Math.sqrt(Math.pow(x - this.youAt.x, 2) + Math.pow(y - this.youAt.y, 2)) : Infinity;
    var smooth = !!glide && far <= GLIDE_UP_TO_PX;
    var parts = [this.youNode, this.youName, this.youTear].concat(this.youFan ? [this.youFan] : []);
    parts.forEach(function (el) { el.style.transition = smooth ? "" : "none"; });
    var at = "translate(" + x.toFixed(1) + "px," + y.toFixed(1) + "px)";
    this.youNode.style.transform = at + " translate(-50%,-50%)";
    this.youName.style.transform = at + " translate(-50%,14px)";
    this.youNode.classList.toggle("stale", !!you.stale);
    this.youNode.title = you.name || "";
    this.youName.textContent = you.name || "";
    this.youName.hidden = !you.name;
    var plain = you.angle === null || you.angle === undefined;
    this.youNode.classList.toggle("plain", plain);   // no facing on record: the plain disc
    var shape = plain ? DISC : TEAR;
    Array.prototype.forEach.call(this.youTear.querySelectorAll("path"), function (path) {
      if (path.getAttribute("d") !== shape) path.setAttribute("d", shape);
    });
    if (!plain) {
      // Turned the short way round: 350 to 10 is twenty degrees, not three hundred and forty.
      var was = this.youAngle === null || this.youAngle === undefined ? you.angle : this.youAngle;
      var turn = ((you.angle - was) % 360 + 540) % 360 - 180;
      this.youAngle = was + turn;
      this.youTear.style.setProperty("--turn", this.youAngle.toFixed(1) + "deg");
    }
    this.placeFan(you, at, this.youAngle || 0, smooth);
    if (!smooth) {
      void this.youNode.offsetWidth;                 // settled where it is, then glides again
      parts.forEach(function (el) { el.style.transition = ""; });
    }
    this.youAt = { x: x, y: y };
    // His name moved: the names around it are placed again, his own first.
    if (glide) this.placeNames();
  };

  Engine.prototype.edge = function (value) {
    // One rounding, to a whole device pixel. Two tiles that touch are given the
    // same number for the edge they share, so nothing of the ground behind them
    // can show through between (block 4, section 3.2). Rounding to a whole CSS
    // pixel is not enough on a screen scaled to 125%: the browser would still
    // put an edge half a device pixel out and draw the hairline anyway.
    var dpr = window.devicePixelRatio || 1;
    return Math.round(value * dpr) / dpr;
  };

  Engine.prototype.place = function (el, left, top, wide, tall) {
    var x0 = this.edge((left - this.at.x) * this.scale);
    var y0 = this.edge((top - this.at.y) * this.scale);
    var x1 = this.edge((left + wide - this.at.x) * this.scale);
    var y1 = this.edge((top + tall - this.at.y) * this.scale);
    el.style.left = x0 + "px";
    el.style.top = y0 + "px";
    el.style.width = (x1 - x0) + "px";
    el.style.height = (y1 - y0) + "px";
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
    if (place.icon) {
      // The game's own icon, at its own size (block 4, section 3.1). A machine
      // that has not loaded the icons answers 404 and the old shape stays: the
      // map is never a row of broken pictures.
      var icon = document.createElement("img");
      icon.className = "mapicon";
      icon.alt = "";
      icon.decoding = "async";
      icon.addEventListener("error", function () {
        mark.classList.remove("hasicon");
        icon.remove();
      });
      mark.classList.add("hasicon");
      mark.appendChild(icon);
      icon.src = "/map-icon/" + encodeURIComponent(place.icon);
    }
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
    // One place decides what copying does and how long "copied" shows for
    // (chip.js, block 4, section 3.6).  A mark on the map is a picture with no
    // words of its own, so it wears the class and says it in its tooltip.
    var chip = window.compassChip;
    if (near && near.dataset && near.dataset.code) {
      chip.copy(near, text);
      return;
    }
    if (near && near.classList) {
      var was = near.title;
      near.classList.add("copied");
      near.title = chip.SAID;
      setTimeout(function () {
        near.classList.remove("copied");
        near.title = was;
      }, chip.FOR_MS);
    }
    chip.write(text);
  };

  /* --------------------------------------------------- zoom and drag ----- */

  Engine.prototype.listen = function () {
    var self = this, dragging = null;
    this.host.addEventListener("wheel", function (event) {
      if (!self.data || (!self.data.tiles && !self.wikiGround())) return;
      event.preventDefault();
      var box = self.host.getBoundingClientRect();
      var atX = self.at.x + (event.clientX - box.left) / self.scale;
      var atY = self.at.y + (event.clientY - box.top) / self.scale;
      var step = event.deltaY < 0 ? 1.2 : 1 / 1.2;
      // Never past the tiles' own size: beyond that the picture is guesswork
      // and the game's own map does not do it either.  A picture as the ground:
      // never past the picture's own size (block 34, section 6).
      var most = self.mostScale(), least = self.leastScale();
      self.scale = Math.max(least, Math.min(most, self.scale * step));
      self.at = { x: atX - (event.clientX - box.left) / self.scale,
                  y: atY - (event.clientY - box.top) / self.scale };
      // He has put the map where he wants it: a window that changes size after
      // this widens the box and keeps his view (block 8, section 7).
      self.hisView = true;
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
      // A drag that moved is his view; a click that did not move is not.
      if (event.clientX !== dragging.x || event.clientY !== dragging.y) self.hisView = true;
      self.draw();
    });
    window.addEventListener("mouseup", function (event) {
      // A click that did not move the map, while he is drawing, is a point.
      // A drag is not a click: the map still drags and wheel-zooms while a
      // trail is being drawn (block 8, section 2).
      if (dragging && self.onPoint && !self.movedSince(dragging, event)) {
        var box = self.host.getBoundingClientRect();
        if (event.clientX >= box.left && event.clientX <= box.right &&
            event.clientY >= box.top && event.clientY <= box.bottom) {
          self.onPoint(self.at.x + (event.clientX - box.left) / self.scale,
                       self.at.y + (event.clientY - box.top) / self.scale);
        }
      }
      dragging = null;
      self.host.classList.remove("dragging");
    });
    this.host.addEventListener("dblclick", function (event) {
      if (!self.onPoint) return;
      event.preventDefault();
      if (self.onFinished) self.onFinished();
    });
  };

  Engine.prototype.movedSince = function (from, event) {
    // Three pixels of slop: a click with a mouse is never perfectly still.
    return Math.abs(event.clientX - from.x) > 3 || Math.abs(event.clientY - from.y) > 3;
  };

  /* While he is drawing: the cursor is a crosshair, clicks become points, and
     the line he has so far is drawn with everything else. */
  Engine.prototype.drawingWith = function (handlers) {
    this.onPoint = handlers && handlers.point;
    this.onFinished = handlers && handlers.finished;
    this.host.classList.toggle("drawing", !!this.onPoint);
  };

  /* The trail being drawn right now, drawn under his hand rather than saved. */
  Engine.prototype.showTheOneBeingDrawn = function (trail) {
    this.beingDrawn = trail ? Object.assign({ drawing: true }, trail) : null;
    this.draw();
  };

  Engine.prototype.leastScale = function () {
    if (this.wikiGround()) {
      // The whole picture in the box, or the whole map's rectangle, whichever needs less.
      var b = this.host.getBoundingClientRect(), p = this.data.picture, fit = p.fit;
      var pw = (p.size.width || 1) / fit.scale_x, ph = (p.size.height || 1) / fit.scale_y;
      var rw = p.rect.right - p.rect.left, rh = p.rect.bottom - p.rect.top;
      return Math.min(b.width / pw, b.height / ph, b.width / rw, b.height / rh);
    }
    if (!this.data || !this.data.tiles) return 0.1;
    var box = this.host.getBoundingClientRect();
    var covered = this.data.tiles.covered;
    var wide = covered.right - covered.left, tall = covered.bottom - covered.top;
    if (!wide || !tall) return 0.1;
    return Math.min(box.width / wide, box.height / tall);
  };

  /* --------------------------------------------------------- the panel --- */

  var state = { open: false, data: null, engine: null, timer: null, reading: false, stamp: "", following: null };

  function read(then) {
    // One whole read at a time (block 26, section 1): the panel asked once a second
    // whether or not the last answer had come, and on a busy window the asks piled
    // up until they held every one of the six connections a page may have to its
    // server - the Drops tab's rows, a button's click and even F5 then waited behind
    // them.  An ask while one is on its way is not made; the next tick asks.
    if (state.reading) return;
    state.reading = true;
    fetch("/api/map").then(function (r) { return r.json(); }).then(function (d) {
      state.reading = false;
      if (d && !d.error) { state.data = d; state.stamp = d.stamp || ""; then(d); }
    }).catch(function () { state.reading = false; /* the window says nothing rather than an error */ });
  }

  function panel() {
    var host = document.getElementById("cc-map-picture");
    if (!host) return;
    // The panel is 320 pixels across: its trails carry no numbers and no names,
    // and its chevrons sit wider apart, or a short trail is a dotted line.
    // It takes the wheel and the drag exactly as the map window does - the one
    // engine, the same zoom steps - so a name the crowd hid comes back as he
    // zooms in here too (block 15, section 5b; list item 88; his "Yes" of 23
    // September).  The button that opens the map in its own window stays.
    if (!state.engine) {
      // fill: the map's picture fills the 320 x 320 frame, the map's own ground colour behind it
      // (block 34, section 7).
      state.engine = new Engine(host, { interactive: true, stopNumbers: false,
                                        chevronEvery: CHEVRON_EVERY_SMALL, fill: true });
    }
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

  /* The page's own frames (block 31, section 2; block 33, section 1).  A stuck web
     engine goes on asking where he is four times a second and draws nothing (the
     helper's s3: 98 questions in 29 s, not one frame), so only the time of the page's
     last drawn frame shows a frozen map.  While a map is followed the page keeps a
     frame loop of its own (followHim's drew, asked for again from every frame), and
     each question carries how long ago the engine really drew - not how long ago the
     last question was asked, which is what one frame asked per read used to give:
     one 9.5 s answer at the packet pace put the next question 10.5 s after its frame,
     and the log wrote a stop and an again for a map that drew all along (the check of
     28 September).  A slow answer changes nothing now, the frames go on.  A frozen
     engine stops the loop and the count climbs from the last real frame (block 31's
     probe: 0 frames in 1.5 s while frozen, 33 a second before and after); the frames
     asked for during the freeze are drawn at the let-go, so the loop goes on by
     itself (block 31's run and the check: the again line within half a second of the
     let-go, after 112 and 113 questions asked while frozen, a frame asked with each).
     The loop and its last frame are the following's and end with it: a 20 s visit to
     the Drops tab used to leave the last frame's time behind, and the first question
     after the return said the whole absence - a false pair (the check of 28
     September) - so the first question after a return counts from the return.  The
     question also says whether the page was shown for all of that time: a hidden or
     minimised page draws nothing by design, and a page shown again after being
     hidden, or a following that has not drawn yet, speaks only once it has had the
     time to draw.  The window's log says when the map stopped and when it drew
     again; nothing on the screen. */
  var PAGE_ID = Math.random().toString(36).slice(2, 10);
  var shownSince = performance.now();
  var SHOWN_FOR_MS = 10000;
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") shownSince = performance.now();
  });
  function drawing(began, lastDrawn) {
    // lastDrawn is the following's clock: when its engine last drew a frame while it
    // ran, null until the first.  A following that has drawn nothing yet says shown=0
    // until 10 s have passed, so a return to the Command Center while the engine is
    // frozen writes no "drawing again" for a map that is not, and no second stop line
    // while one is open - the true again line comes with the first frame.
    var now = performance.now();
    var since = Math.round(now - (lastDrawn === null ? began : lastDrawn));
    var shownFor = now - shownSince;
    var shown = document.visibilityState === "visible" && shownFor >= Math.min(since, SHOWN_FOR_MS)
                && (lastDrawn !== null || since >= SHOWN_FOR_MS);
    return "drew=" + since + "&shown=" + (shown ? 1 : 0) + "&page=" + PAGE_ID;
  }

  /* The light read (block 12, section 2).  His words, 20 September 20:22: "is
     there a way for the map to update my position and way im looking faster
     than it does now?"  /api/map/you says only where he is and which way he
     faces, and at what pace to ask: four times a second where the game runs on
     this PC (his word, 21 September: "lets make it 4 times a second"), once a
     second for a packet.  Each answer moves and turns his mark
     alone.  When it says he has gone to another map, or that the map's stamp has
     moved since the whole payload was drawn (a pin, a trail, the map itself, a
     follow, the minute - block 26, section 3), the whole payload is asked for at
     once: the whole read is never on a timer of its own any more.  It stops the
     moment keepGoing() says no map is being shown.  One loop, used by the Command
     Center's panel and by the map window alike.  While it runs it keeps the frame
     loop that clocks the engine's frames (block 33, section 1); the timer, the frame
     loop and the clock are its own and end together, whichever way it ends. */
  function followHim(engine, keepGoing, wholeRead, drawnStamp) {
    var timer = null, lastMap = null, stopped = false;
    var lastFrame = null, frame = null;
    var began = performance.now();
    function drew() {
      // A frame the engine drew: note the time and ask for the next.  A frame already
      // on its way when end() ran is let go, so an ended following never moves a clock.
      if (stopped) return;
      lastFrame = performance.now();
      frame = requestAnimationFrame(drew);
    }
    function end() {
      // The one ending for every way the following ends: it clears only its own things,
      // so an old following's late answer can touch nothing the next one reads.
      stopped = true;
      if (timer) clearTimeout(timer);
      timer = null;
      if (frame !== null) cancelAnimationFrame(frame);
      frame = null;
    }
    function next(ms) {
      if (stopped) return;
      timer = setTimeout(tick, Math.max(50, ms || 1000));
    }
    function tick() {
      timer = null;
      if (stopped || !keepGoing()) { end(); return; }
      fetch("/api/map/you?" + drawing(began, lastFrame)).then(function (r) { return r.json(); }).then(function (you) {
        if (stopped || !keepGoing()) { end(); return; }
        var eng = typeof engine === "function" ? engine() : engine;
        var moved = !!(wholeRead && drawnStamp && you && you.stamp && you.stamp !== drawnStamp());
        if (you && you.map_id !== null && you.map_id !== undefined) {
          if (lastMap !== null && you.map_id !== lastMap && wholeRead) { wholeRead(); moved = false; }
          lastMap = you.map_id;
          if (eng) eng.moveYou(you);
        }
        if (you && "way" in you) wayLine(you.way);
        if (moved) wholeRead();
        next(you && you.pace_ms);
      }).catch(function () { next(1000); });
    }
    frame = requestAnimationFrame(drew);
    tick();
    return { stop: end };
  }

  // Every line the panel shows says where its fact came from, the way every
  // card in the window does.  The panel is 320 pixels wide, so it says it where
  // a line's worth of words will not fit: on the line itself, to rest on.
  function source(el, said) {
    if (said) el.title = said;
    return el;
  }

  // The way line (block 44, section 4): under the map's name, the in-game overlay's way as its feed keeps it, in
  // the add-on's own words.  The light read carries it - four times a second where the game runs on this PC - so it
  // moves with him without the whole map being read again; a whole read draws it too.  None on a PC where the game
  // does not run.
  function wayLine(way) {
    var where = document.getElementById("cc-map-lines");
    if (!where) return;
    var line = where.querySelector(".mapline.way");
    // Only under the name of the map he stands on, where the way begins (block 45, section 1(d)): with another map
    // shown - a pin's, one he asked for - the line would sit under the wrong map's name.
    var elsewhere = way && way.map_id !== null && way.map_id !== undefined && where.dataset.shown
                    && String(way.map_id) !== where.dataset.shown;
    if (!way || !way.words || elsewhere) {
      if (line) line.remove();
      return;
    }
    if (!line) {
      line = node("p", "mapline way");
      var name = where.querySelector(".mapline.name");
      where.insertBefore(line, name ? name.nextSibling : where.firstChild);
    }
    if (line.textContent !== way.words) line.textContent = way.words;
    line.title = way.title || "";
  }

  // When each map's "every waypoint here is yours" box was last pressed (block 55, section 3).
  var waypointsPressed = {};

  function lines(d) {
    var where = document.getElementById("cc-map-lines");
    if (!where) return;
    where.textContent = "";
    // The map shown, for the way line: it sits only under the name of the map he stands on.
    where.dataset.shown = d.map && d.map.id !== null && d.map.id !== undefined ? String(d.map.id) : "";
    where.appendChild(source(node("p", "mapline name", d.this_map.line),
                             d.this_map.source));
    wayLine(d.way);
    // "every waypoint here is yours" (block 44, section 3): one click marks the map shown - the way to anything on
    // it may then begin with a teleport to any of its waypoints.  Under the map's name and the way; the box's room
    // holds every line (block 45, section 1(b)): nothing scrolls, nothing is cut.
    if (d.unlocked) {
      var mark = node("label", "mapline unlocked clickable");
      var box = document.createElement("input");
      box.type = "checkbox";
      box.checked = !!d.unlocked.on;
      box.addEventListener("change", function () {
        // The box shows the press at once, as a box does; it takes no second press until the post has answered,
        // nor one within a second of the last press of this map's box (the redrawn box too), the answer's own "on"
        // sets it, and an answer with an "error" puts it back with the error beside it in muted words (block 55,
        // section 3: every button like "park here").
        var on = box.checked;
        if (Date.now() - (waypointsPressed[d.unlocked.map_id] || 0) < 1000) { box.checked = !on; return; }
        waypointsPressed[d.unlocked.map_id] = Date.now();
        var said = mark.querySelector(".pressfault");
        if (said) said.remove();
        box.disabled = true;
        fetch("/api/command/waypoints", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ map_id: d.unlocked.map_id, on: box.checked }),
        }).then(function (r) { return r.json(); }).then(function (answer) {
          if (!answer || answer.error) {
            box.disabled = false;
            box.checked = !on;
            if (answer && answer.error) mark.appendChild(node("span", "muted pressfault", " " + answer.error));
            return;
          }
          box.checked = !!answer.on;
          box.disabled = false;
          panel();
        }).catch(function () { box.disabled = false; box.checked = !on; panel(); });
      });
      mark.appendChild(box);
      mark.appendChild(document.createTextNode(" " + d.unlocked.words));
      mark.title = d.unlocked.why || "";
      where.appendChild(mark);
    }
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
      var said = source(node("p", "mapline timed", row.line), d.timed.source);
      // ...and how long until it starts, counting down by itself (block 4, 3.5).
      if (row.at && window.compassCountdown) {
        said.appendChild(window.compassCountdown.span(row.at, row.until));
      }
      where.appendChild(said);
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
    // The trails of this map that are shown, by name only: the panel is 320
    // pixels across and everything else about them is in the map's own window
    // (block 8, section 5).
    var shown = ((d.trails && d.trails.rows) || []).filter(function (row) {
      return row.shown !== false;
    });
    if (shown.length) {
      var line = node("p", "mapline trails");
      line.appendChild(node("strong", null, d.trails.title + ": "));
      line.appendChild(document.createTextNode(shown.map(function (row) {
        return row.name;
      }).join(" · ")));
      where.appendChild(source(line, d.trails.source));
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
    // The Command Center's answer is drawn whether or not it is the screen showing:
    // the panel starts only while it is (block 26, section 3).
    var screens = window.compassScreens;
    if (screens && screens.showing && screens.showing() && screens.showing() !== "command") return;
    state.open = true;
    panel();
    // His mark at the pace the light read names (block 12, section 2), and the
    // whole payload only when the light read says the map's stamp moved (block 26,
    // section 3): it was the whole payload once a second, 204 ms of the window's
    // processor each, and it never stopped - nothing told this panel another screen
    // was showing, so it read on the Drops tab too, a fifth of a core all day.
    // Now it stops the moment another screen is shown, and starts again with the
    // Command Center.
    if (!state.following) {
      state.following = followHim(function () { return state.engine; },
                                  function () {
                                    if (state.open) return true;
                                    state.following = null;
                                    return false;
                                  },
                                  panel, function () { return state.stamp; });
    }
  }

  // Told by the one function that decides which screen is shown (app.js).  Stopping
  // the following stops its clock with it - its frame loop and its last frame go
  // together - so the following that starts with the return counts from the return,
  // never from before the visit (block 33, section 1).
  function shown(name) {
    var was = state.open;
    state.open = name === "command";
    if (!state.open && state.following) {
      state.following.stop();
      state.following = null;
    }
    if (state.open && !was && state.engine) open();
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
    followHim: followHim,
  };
})();
