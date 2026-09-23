/* The Gem store tab: the whole store as he approved it (block 13, section 6).

   The picture he approved is page 8, version 24 of the block-11 picture; its
   behaviour is build\store_v23.js there.  Top to bottom: the Watched box and
   "What Appointments will say" side by side, then the panel "Gem store": the
   bar (the search, the kind menu, five filters that combine, the count), the
   hint while "not unlocked yet" is on, the four folds - "Coming back" week by
   week - and the foot line.

   Every word comes down in the payload (/api/gemstore); this file arranges
   them and fills in the counts its own filters make.  The fold, the hover and
   the search box are the shared ones (fold.js, hover.js, search.js), the star
   is star.js, the chip chip.js, the icon icon.js: this screen is their first
   user, and the older screens move onto them later.

   The search, the kind menu and the filters are remembered on this PC, the way
   the flips table's boxes are; a private window keeps them for the visit.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  var KEPT = "compass.gemstore";
  var DAY = 86400000;
  var FOLD_KEYS = ["now", "coming", "always", "out"];
  var state = {
    data: null, open: false, asked: 0, starred: {}, sorted: null, built: false,
    q: "", kind: "", on: {},
    folds: { now: false, coming: true, always: false, out: false },
    weeks: {}, shown: { always: 0, out: 0 }, drawn: {}
  };

  function $(id) { return document.getElementById(id); }

  function esc(text) {
    return String(text == null ? "" : text).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function fill(template, values) {
    return String(template || "").replace(/\{(\w+)\}/g, function (all, key) {
      return values[key] === undefined ? all : values[key];
    });
  }

  function num(n) { return Number(n || 0).toLocaleString("en-US"); }

  // Every amount is the one shared display, compass/web/money.js - the coins
  // this tab drew first, now every screen's (block 14, section 3).

  function rarityText(rarity) { return rarity ? "r-" + rarity + "-text" : ""; }

  function icon(thing) {
    return window.compassIcon.html({ item_id: thing.item_id, icon: thing.icon, rarity: thing.rarity }) ||
      '<span class="nopic" aria-hidden="true"></span>';
  }

  // ------------------------------------------------------ what he chose, kept --
  function asKept() {
    try {
      var raw = window.localStorage.getItem(KEPT);
      if (!raw) return;
      var said = JSON.parse(raw) || {};
      state.q = typeof said.q === "string" ? said.q : "";
      state.kind = typeof said.kind === "string" ? said.kind : "";
      state.on = {};
      (Array.isArray(said.on) ? said.on : []).forEach(function (key) { state.on[key] = true; });
    } catch (e) { /* a private window: kept for this visit only */ }
  }

  function keep() {
    try {
      window.localStorage.setItem(KEPT, JSON.stringify({
        q: state.q, kind: state.kind,
        on: Object.keys(state.on).filter(function (key) { return state.on[key]; })
      }));
    } catch (e) { /* kept for this visit only */ }
  }

  asKept();

  // ------------------------------------------------------------ the filters --
  function filtering() {
    return !!(String(state.q || "").trim() || state.kind ||
              Object.keys(state.on).some(function (key) { return state.on[key]; }));
  }

  function passes(r, now, bar) {
    if (state.q && !window.compassSearch.holds(r.name, state.q)) return false;
    if (state.kind && r.kind !== state.kind) return false;
    if (state.on.sale && !r.on_sale) return false;
    if (state.on.ending && !(r.ends && Date.parse(r.ends) - now < bar.ending_days * DAY)) return false;
    // "coming within 4 weeks" counts a thing always in the store whose rotation
    // begins within them too (block 14, section 5b); "leaving" never counts a
    // rotation's end - the thing does not leave.
    if (state.on.soon && !((r.fold === "coming" && r.back && Date.parse(r.back) - now < bar.soon_days * DAY) ||
                           (r.rotation && Date.parse(r.rotation) - now < bar.soon_days * DAY))) return false;
    if (state.on.notyours && !(r.yours && !r.owned && r.yours_state !== "used_up")) return false;
    if (state.on.watched && !state.starred[r.key]) return false;
    return true;
  }

  // Each fold in its own order, once per payload: by the day they leave; by the
  // day they come; A to Z; last seen first.
  function sortedFolds(rows) {
    var by = { now: [], coming: [], always: [], out: [] };
    rows.forEach(function (r) { (by[r.fold] || by.out).push(r); });
    function name(a, b) { return a.name.localeCompare(b.name); }
    by.now.sort(function (a, b) { return String(a.leaves || "9").localeCompare(String(b.leaves || "9")) || name(a, b); });
    by.coming.sort(function (a, b) { return String(a.back).localeCompare(String(b.back)) || name(a, b); });
    by.always.sort(name);
    by.out.sort(function (a, b) { return String(b.last || "").localeCompare(String(a.last || "")) || name(a, b); });
    return by;
  }

  // ------------------------------------------------------------------ a row --
  function head(d) {
    return '<div class="gsrow gshead">' + d.columns.map(function (c) {
      return '<div class="gscell gs-' + esc(c.key) + (c.key === "gems" || c.key === "gold" ? " gsn" : "") + '">' +
        esc(c.label) + "</div>";
    }).join("") + "</div>";
  }

  function rowHtml(r, words) {
    var name = window.compassHover.html(r.name, r.key, rarityText(r.rarity));
    var chip = r.code ? window.compassChip.html(r.code) : "";
    var said = r.muted ? '<span class="muted">' + esc(r.state) + "</span>"
      : esc(r.state) + (r.state_sub ? ' <span class="gssub">' + esc(r.state_sub) + "</span>" : "");
    if (r.sale) said += ' <span class="gssale">' + esc(r.sale) + "</span>";
    var gems;
    if (r.gems === null || r.gems === undefined) {
      gems = '<span class="muted" title="' + esc(r.no_price || words.no_price) + '">' + esc(words.no_price_cell) + "</span>";
    } else {
      gems = r.many ? esc(fill(words.for_many, { gems: num(r.gems), many: num(r.many) })) : num(r.gems);
      if (r.was) gems += '<div class="gswas">' + esc(fill(words.was, { gems: num(r.was) })) + "</div>";
    }
    // Four states (block 16, section 1): the NOT KNOWN box for an unlock nobody
    // can answer, the muted words for a thing used up, and the answers; the
    // hover says which source answered.
    var yours = "";
    if (r.yours_state === "not_known") yours = '<span class="gsnotknown">' + esc(r.yours) + "</span>";
    else if (r.yours_state === "used_up") yours = '<span class="muted">' + esc(r.yours) + "</span>";
    else if (r.yours) yours = r.owned ? '<span class="gsown">' + esc(r.yours) + "</span>" : esc(r.yours);
    return '<div class="gsrow" data-key="' + esc(r.key) + '">' +
      '<div class="gscell gs-star">' + window.compassStar.html({ key: r.key, name: r.name, starred: !!state.starred[r.key] }) + "</div>" +
      '<div class="gscell gs-item">' + icon(r) + name + chip +
        (r.apart ? '<div class="gsapart muted">' + esc(r.apart) + "</div>" : "") + "</div>" +
      '<div class="gscell gs-state">' + said + "</div>" +
      '<div class="gscell gs-kind muted">' + esc(r.kind) + "</div>" +
      '<div class="gscell gs-gems gsn">' + gems + "</div>" +
      '<div class="gscell gs-gold gsn">' + (r.gold === null || r.gold === undefined ? "" : window.compassMoney.html(r.gold)) + "</div>" +
      '<div class="gscell gs-yours"' + (r.yours_from ? ' title="' + esc(r.yours_from) + '"' : "") + ">" +
      yours + "</div></div>";
  }

  function table(d, list) {
    return '<div class="gsscroll"><div class="gstable">' + head(d) +
      list.map(function (r) { return rowHtml(r, d.words); }).join("") + "</div></div>";
  }

  function empty(d) { return '<div class="gsempty">' + esc(d.words.empty) + "</div>"; }

  // -------------------------------------------------------------- the folds --
  function draw() {
    var d = state.data;
    if (!d || !d.rows) return;
    var now = Date.parse(d.now), f = filtering(), words = d.words, total = 0;
    var by = {};
    FOLD_KEYS.forEach(function (key) {
      by[key] = state.sorted[key].filter(function (r) { return passes(r, now, d.bar); });
      total += by[key].length;
    });
    state.drawn = {};
    var html = d.folds.map(function (fold) {
      var list = by[fold.key];
      var open = f ? ((list.length > 0 && list.length <= d.opens_itself) || state.folds[fold.key]) : state.folds[fold.key];
      state.drawn[fold.key] = open;
      var sub = fold.key === "now" ? (list.length ? fill(fold.sub, { day: list[0].leaves_day || "" }) : "") : fold.sub;
      return window.compassFold.html({
        key: fold.key, title: fold.title, count: num(list.length) + (sub ? " · " + sub : ""), open: open,
        body: function () { return foldBody(d, fold.key, list, f); }
      });
    }).join("");
    $("gs-folds").innerHTML = html;
    var rows = d.rows.length;
    $("gs-count").textContent = f ? fill(words.match, { shown: num(total), total: num(rows) })
                                  : fill(words.all, { total: num(rows) });
    $("gs-hint").hidden = !state.on.notyours;
    window.compassMoney.coinsIn($("gemstore"));
  }

  function foldBody(d, key, list, f) {
    if (!list.length) return empty(d);
    if (key === "coming") return weeks(d, list, f);
    if (key === "always" || key === "out") {
      var step = d.step || 60;
      var part = list.slice(0, state.shown[key] || step);
      var more = list.length - part.length;
      return table(d, part) + (more > 0 ? '<div class="gsmore"><button type="button" class="linkish" data-more="' + key +
        '">' + esc(fill(d.words.more, { step: step, left: num(more) })) + "</button></div>" : "");
    }
    return table(d, list);
  }

  function weeks(d, list, f) {
    var byDay = {}, order = [];
    list.forEach(function (r) {
      var day = String(r.back || "").slice(0, 10);
      if (!byDay[day]) { byDay[day] = []; order.push(day); }
      byDay[day].push(r);
    });
    return order.map(function (day, i) {
      var rows = byDay[day], key = "week:" + day;
      var open = (day in state.weeks) ? state.weeks[day] : (f ? true : i < (d.weeks_open || 4));
      state.drawn[key] = open;
      return window.compassFold.html({
        key: key, nested: true, title: rows[0].back_day, open: open,
        count: fill(d.words.week, { count: num(rows.length), things: rows.length === 1 ? d.words.thing : d.words.things,
                                    days: rows[0].back_in }),
        body: function () { return table(d, rows); }
      });
    }).join("");
  }

  // ------------------------------------------------------------ the boxes --
  function drawBoxes() {
    var d = state.data;
    if (!d || !d.watched || !d.says) return;
    var w = d.watched, s = d.says;
    $("gs-watched-title").textContent = w.title;
    $("gs-watched-sub").textContent = w.subline;
    $("gs-watched").innerHTML = (w.rows || []).length ? w.rows.map(function (r) {
      return '<div class="gsline">' + window.compassStar.html({ key: r.key, name: r.name, starred: true }) + icon(r) +
        '<span class="' + rarityText(r.rarity) + '">' + esc(r.name) + '</span><span class="rest">' + esc(r.words) +
        "</span></div>";
    }).join("") : '<div class="gsempty">' + esc(w.empty) + "</div>";
    $("gs-says-title").textContent = s.title;
    $("gs-says-sub").textContent = s.subline;
    $("gs-says").innerHTML = (s.lines || []).length ? s.lines.map(function (line) {
      return '<div class="gsline"><span class="when">' + esc(line.when) + "</span>" + icon(line) +
        '<span class="' + rarityText(line.rarity) + '">' + esc(line.name) + '</span><span class="rest">' +
        esc(line.rest) + "</span></div>";
    }).join("") : '<div class="gsempty">' + esc(s.empty) + "</div>";
  }

  // ---------------------------------------------------------------- the bar --
  function buildBar(d) {
    var bar = $("gs-bar");
    bar.innerHTML = "";
    bar.appendChild(window.compassSearch.make({
      placeholder: d.bar.search, value: state.q,
      onInput: function (text) { state.q = text; keep(); draw(); }
    }));
    var kind = document.createElement("select");
    kind.id = "gs-kind";
    kind.className = "gskind";
    kind.addEventListener("change", function () { state.kind = kind.value; keep(); draw(); });
    bar.appendChild(kind);
    var chips = document.createElement("div");
    chips.className = "gschips";
    chips.id = "gs-chips";
    chips.addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest("button[data-f]") : null;
      if (!button) return;
      var key = button.dataset.f;
      state.on[key] = !state.on[key];
      button.classList.toggle("on", !!state.on[key]);
      button.setAttribute("aria-pressed", state.on[key] ? "true" : "false");
      keep();
      draw();
    });
    bar.appendChild(chips);
    var count = document.createElement("div");
    count.className = "gscount muted";
    count.id = "gs-count";
    bar.appendChild(count);
    state.built = true;
  }

  function drawBar(d) {
    if (!state.built) buildBar(d);
    var kind = $("gs-kind");
    var options = '<option value="">' + esc(d.bar.every_kind) + "</option>" + d.bar.kinds.map(function (k) {
      return '<option value="' + esc(k) + '">' + esc(k) + "</option>";
    }).join("");
    if (kind.dataset.options !== options) { kind.innerHTML = options; kind.dataset.options = options; }
    if (state.kind && d.bar.kinds.indexOf(state.kind) < 0) state.kind = "";
    kind.value = state.kind;
    $("gs-chips").innerHTML = d.bar.filters.map(function (one) {
      var on = !!state.on[one.key];
      return '<button type="button" data-f="' + esc(one.key) + '" class="' + (on ? "on" : "") + '" aria-pressed="' +
        (on ? "true" : "false") + '">' + esc(one.label) + "</button>";
    }).join("");
    var search = $("gs-bar").querySelector(".searchbox");
    if (search && search.value !== state.q) search.value = state.q;
    $("gs-hint").textContent = d.bar.hint;
  }

  // -------------------------------------------------------------- the hover --
  function hoverHtml(h) {
    if (h.error) return '<div class="muted">' + esc(h.error) + "</div>";
    var out = "";
    if (h.picture) out += '<img alt="" src="' + esc(h.picture) + '">';
    out += '<h4 class="' + rarityText(h.rarity) + '">' + esc(h.name) + "</h4>";
    if (h.description) out += '<div class="d' + (h.no_description ? " muted" : "") + '">' + esc(h.description) + "</div>";
    if ((h.contents || []).length) {
      out += '<div class="k">' + esc(h.contents_title) + "</div>" + h.contents.map(function (part) {
        return '<div class="gspart">' + icon(part) + (part.times ? esc(part.times) : "") + '<span class="' +
          rarityText(part.rarity) + '">' + esc(part.name) + "</span>" +
          (part.code ? window.compassChip.html(part.code) : "") + "</div>";
      }).join("");
    }
    out += '<div class="k">' + esc(h.store_title) + "</div><div>" + esc(h.store) + "</div>";
    if ((h.earlier || []).length) {
      out += '<div class="k">' + esc(h.earlier_title) + "</div><table>" + h.earlier.map(function (p) {
        return "<tr><td>" + esc(p.dates) + '</td><td class="n">' + esc(p.gems) + "</td><td>" + esc(p.off) +
          '</td><td class="muted">' + esc(p.note) + "</td></tr>";
      }).join("") + "</table>";
      if (h.earlier_more) out += '<div class="muted gssmall">' + esc(h.earlier_more) + "</div>";
      if (h.earlier_note) out += '<div class="muted gssmall">' + esc(h.earlier_note) + "</div>";
    }
    if (h.habit) out += '<div class="k">' + esc(h.habit_title) + "</div><div>" + esc(h.habit) + "</div>";
    if (h.never) out += '<div class="k">' + esc(h.earlier_title) + "</div><div>" + esc(h.never) + "</div>";
    if ((h.ways || []).length) {
      out += '<div class="k">' + esc(h.ways_title) + "</div>" + h.ways.map(function (way) {
        return "<div>" + esc(way) + "</div>";
      }).join("");
    }
    return out;
  }

  function fillHover(key, box) {
    return fetch("/api/gemstore/thing?key=" + encodeURIComponent(key))
      .then(function (r) { return r.json(); })
      .then(function (h) { box.innerHTML = hoverHtml(h); window.compassMoney.coinsIn(box); })
      .catch(function () { box.dataset.filled = ""; });
  }

  // ------------------------------------------------------------ the screen --
  function render(d) {
    state.data = d;
    state.stamp = (d && d.stamp) || state.stamp || "";
    if (!d || !d.rows) {
      $("gs-sub").textContent = (d && d.error) || "";
      return;
    }
    state.starred = {};
    (d.starred || []).forEach(function (key) { state.starred[key] = true; });
    state.sorted = sortedFolds(d.rows);
    $("gs-title").textContent = d.title;
    $("gs-sub").textContent = d.subline;
    var missing = $("gs-missing");
    missing.hidden = !(d.missing || []).length;
    missing.textContent = (d.missing || []).join(" · ");
    $("gs-foot").textContent = d.foot;
    drawBar(d);
    drawBoxes();
    draw();
  }

  function load() {
    var asked = ++state.asked;
    return fetch("/api/gemstore").then(function (r) { return r.json(); }).then(function (d) {
      if (asked !== state.asked) return;
      render(d);
    }).catch(function () {});
  }

  // ``options.filter``: the Command Center's strip opens this tab with one
  // filter on ("watched") - the search, the menu and the other filters cleared,
  // so what he is sent to see is what he sees.
  function open(options) {
    var o = options || {};
    if (o.filter) {
      state.q = "";
      state.kind = "";
      state.on = {};
      state.on[o.filter] = true;
      keep();
      if (state.data) drawBar(state.data);
    }
    window.compassScreens.show("gemstore");
    // The 2,037 rows are drawn again only when the store's states, his stars or
    // the rate moved (block 15, section 4a); a filter the strip asked for is a
    // redraw from what the page holds, not a read.
    return window.compassStamps.whenMoved("gemstore", state.data && state.data.rows ? state.stamp : "",
                                          function () { return load(); },
                                          function () { if (o.filter && state.data) { drawBar(state.data); draw(); } });
  }

  // Told by the one function that decides which screen is shown.
  function shown(name) { state.open = name === "gemstore"; }

  var folds = $("gs-folds");
  window.compassFold.watch(folds, function (key, isOpen) {
    // A fold drawn open by the page itself says so too; only his own click moves it.
    if (state.drawn[key] === isOpen) return;
    state.drawn[key] = isOpen;
    if (key.indexOf("week:") === 0) state.weeks[key.slice(5)] = isOpen;
    else state.folds[key] = isOpen;
    draw();
  });
  window.compassHover.watch(folds, fillHover);
  folds.addEventListener("click", function (event) {
    var more = event.target.closest ? event.target.closest("button[data-more]") : null;
    if (!more || !state.data) return;
    var key = more.dataset.more;
    state.shown[key] = (state.shown[key] || state.data.step || 60) + (state.data.step || 60);
    draw();
  });
  // A star pressed anywhere on this tab: the boxes and the rows are redrawn from
  // what the window kept, never from what the page guessed.
  window.compassStar.heard(function (key, on, body) {
    if (!state.data || !state.data.rows) return;
    if (body && Array.isArray(body.starred)) {
      state.starred = {};
      body.starred.forEach(function (one) { state.starred[one] = true; });
    } else if (on) {
      state.starred[key] = true;
    } else {
      delete state.starred[key];
    }
    if (body && body.watched) state.data.watched = body.watched;
    if (body && body.says) state.data.says = body.says;
    state.data.starred = Object.keys(state.starred);
    drawBoxes();
    draw();
  });

  $("nav-gemstore").addEventListener("click", function () { open(); });
  window.compassGemStore = { open: open, shown: shown, reload: load };
})();
