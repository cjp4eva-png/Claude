/* The Diminishing returns tab (block DR1, sections 4 and 5).

   The approved pages of 28 September (prompts/mockups/diminishing-returns-picture, the fifth
   pass), drawn from the payload: every word comes down in it (compass/screens/returns.py) and this
   arranges them - the top panel in its three states, the characters table, "By map" and "By
   creature" under it, and one character's runs when his name is clicked - and never writes a word
   of its own.  Karmic Retribution is drawn as the product draws an item, its icon with its rarity
   border, and Karma as the Drops tab draws a currency (compass/web/icon.js); the two words and the
   icon never split across lines.  The bars are on ONE scale on every row and panel (100% = 50 px).

   While he is in the game and this is the tab showing, the top panel is asked for once a second
   and drawn again when it moved: the last 25 kills, the bars and the totals follow the karma
   record as it grows. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, stamp: "", open: false, ticking: 0, topDrawn: "", asked: 0, foldOpen: false };
  var icons = { kr: {}, karma: {} };
  //: How often the top panel is asked for while he plays (block DR1, section 4: at most once a second).
  var EVERY_MS = 1000;

  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) { return r.json(); });
  }
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html !== undefined) e.innerHTML = html;
    return e;
  }
  function esc(text) {
    return String(text == null ? "" : text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  // "Karmic Retribution" in full with its icon every time; tight = no room after the icon, for a
  // full stop or a comma after it.
  function krIcon() { return window.compassIcon.html(icons.kr); }
  function karmaIcon() { return window.compassIcon.html(icons.karma); }
  // The names are the game's own, from the payload (item 86374's and the Karma currency's).
  function KR(tight) {
    return '<span class="nowrap' + (tight ? ' tight' : '') + '">' + esc(icons.kr.name) + " " + krIcon() + "</span>";
  }
  function karmaWord(tight, capital) {
    var name = String(icons.karma.name || "");
    return '<span class="nowrap' + (tight ? ' tight' : '') + '">' + esc(capital ? name : name.toLowerCase()) + " " +
      karmaIcon() + "</span>";
  }

  // The payload's words: {KR}, {karma} and {Karma} drawn with their icons.
  function words(text) {
    text = String(text == null ? "" : text);
    var out = "", last = 0, found, marker = /\{(KR|karma|Karma)\}/g;
    while ((found = marker.exec(text))) {
      out += esc(text.slice(last, found.index));
      var next = text.charAt(found.index + found[0].length);
      var tight = next === "." || next === ",";
      out += found[1] === "KR" ? KR(tight) : karmaWord(tight, found[1] === "Karma");
      last = found.index + found[0].length;
    }
    return out + esc(text.slice(last));
  }
  // A cell of several parts: plain words, or {t: words, c: the span's own class}.
  function parts(said) {
    if (!Array.isArray(said)) return words(said);
    return said.map(function (p) {
      return typeof p === "string" ? words(p) : '<span class="' + esc(p.c) + '">' + words(p.t) + "</span>";
    }).join("");
  }

  // ONE scale: a bar is its percent times px_per_pct tall on every page and every row; the bar area
  // is as tall as the tallest bar the page draws.  The labels sit under the bars; labelEvery() hides
  // every label but every Nth when two would touch.
  function bars(blocks, pxPerPct, areaPct, opts) {
    opts = opts || {};
    var wrap = el("div", "drbarsbox" + (opts.small ? " small" : ""));
    var row = el("div", "drbars");
    row.style.height = (areaPct * pxPerPct) + "px";
    var labels = el("div", "drlabels");
    blocks.forEach(function (b) {
      var bar = el("div", "drbar" + (b.filling ? " filling" : "") + (b.zero ? " zero" : ""));
      bar.style.height = (b.zero ? 1 : Math.max(b.filling ? 2 : 0, b.drawn * pxPerPct)) + "px";
      bar.dataset.pct = b.pct;
      bar.dataset.drawnPct = b.drawn;
      bar.title = b.title;
      row.appendChild(bar);
      var text = b.filling && opts.fillingLabel === false ? "" : b.label;
      labels.appendChild(el("div", "drlab", "<span>" + esc(text) + "</span>"));
    });
    wrap.appendChild(row);
    wrap.appendChild(labels);
    return wrap;
  }
  function labelEvery(root) {
    (root || document).querySelectorAll(".drlabels").forEach(function (row) {
      var cells = Array.prototype.slice.call(row.children);
      if (!cells.length) return;
      var gap = parseFloat(getComputedStyle(row).columnGap) || 0;
      var pitch = cells[0].getBoundingClientRect().width + gap;
      var widest = 0;
      cells.forEach(function (c) {
        var t = c.firstChild.textContent;
        if (t && t.indexOf("so far") < 0) widest = Math.max(widest, c.firstChild.getBoundingClientRect().width);
      });
      if (!pitch) return;                  // not laid out yet (the tab is hidden): done when it shows
      var step = Math.max(1, Math.ceil((widest + 6) / pitch));
      cells.forEach(function (c, i) {
        c.classList.remove("off", "last");
        if (!c.firstChild.textContent) c.classList.add("off");
        else if (c.firstChild.textContent.indexOf("so far") >= 0) c.classList.add("last");
        else if (i % step !== 0) c.classList.add("off");
      });
      row.dataset.step = step;
    });
  }

  // The two tiers of "Since then" (and P3's "Before it"): the plain line, the detail under it, muted.
  function twoTier(plain, detail) {
    return '<div class="tier-plain">' + esc(plain) + "</div>" + (detail ? '<div class="tier-detail">' + esc(detail) + "</div>" : "");
  }

  // ------------------------------------------------------------ the top panel --
  function drawTop(top) {
    var body = $("dr-body");
    body.innerHTML = "";
    $("dr-head").hidden = top.head === false;
    if (top.state === "farming") {
      body.appendChild(el("div", "dr-line", words(top.line)));
      body.appendChild(el("div", "dr-headline", words(top.headline)));
      body.appendChild(el("div", "dr-fresh", words(top.fresh)));
      body.appendChild(el("div", "dr-caption", words(top.caption)));
      body.appendChild(bars(top.bars, top.px_per_pct, top.area_pct));
      body.appendChild(el("div", "dr-totals", words(top.totals)));
      if (top.before) body.appendChild(el("div", "dr-before", words(top.before)));
    } else if (top.state === "between") {
      if (top.line) body.appendChild(el("div", "dr-line", words(top.line)));
      if (top.here) body.appendChild(el("div", "dr-line muted", words(top.here)));
      if (top.last_run) body.appendChild(el("div", "dr-line muted", words(top.last_run)));
    } else if (top.state === "out") {
      body.appendChild(el("div", "dr-line muted", words(top.line)));
    }
    state.topDrawn = JSON.stringify(top);
    labelEvery(body);
  }

  // ------------------------------------------------------------ the characters table --
  function tableRow(r) {
    var row = el("div", "drow dr-t");
    row.appendChild(el("span", "c-char", esc(r.character)));
    if (!r.run) {
      row.appendChild(el("span", "c-notknown", parts(r.cell)));
      return row;
    }
    row.appendChild(el("span", "c-last", esc(r.last)));
    row.appendChild(el("span", "c-ended", parts(r.ended)));
    row.appendChild(el("span", "c-run", parts(r.whole)));
    row.appendChild(el("span", "c-since", twoTier(r.since[0], r.since[1])));
    return row;
  }
  function drawTable(t) {
    $("dr-table-sub").innerHTML = words(t.subline);
    var mount = $("dr-rows");
    mount.innerHTML = "";
    var head = el("div", "drow head dr-t");
    ["c-char", "c-last", "c-ended", "c-run", "c-since"].forEach(function (cls, i) {
      head.appendChild(el("span", cls, esc(t.headers[i])));
    });
    mount.appendChild(head);
    t.rows.slice(0, t.shown).forEach(function (r) { mount.appendChild(tableRow(r)); });
    var rest = t.rows.slice(t.shown);
    var holder = $("dr-table-fold");
    holder.innerHTML = "";
    if (!rest.length) return;
    function drawFold(open) {
      holder.innerHTML = window.compassFold.html({ key: "dr-characters", title: t.fold, count: "", open: open,
                                                   body: function () { return ""; } });
      if (open) {
        var box = holder.querySelector(".foldbox");
        rest.forEach(function (r) { box.appendChild(tableRow(r)); });
      }
    }
    drawFold(state.foldOpen);
    if (!holder.dataset.watched) {
      holder.dataset.watched = "1";
      window.compassFold.watch(holder, function (key, isOpen) {
        if (key !== "dr-characters") return;
        state.foldOpen = isOpen;
        var drawnOpen = !!holder.querySelector(".foldbox .drow");
        if (isOpen !== drawnOpen && state.data) drawTable(state.data.table);
      });
    }
  }

  function render(d) {
    icons.kr = d.icons.kr || {};
    icons.karma = d.icons.karma || {};
    $("dr-title").textContent = d.title;
    $("dr-sub").innerHTML = words(d.subline);
    drawTop(d.top);
    drawTable(d.table);
    labelEvery($("returns"));
  }

  // ------------------------------------------------------------ asking --
  function load() {
    var mine = ++state.asked;
    return api("/api/returns").then(function (d) {
      if (mine !== state.asked || d.error) return d;
      state.data = d;
      state.stamp = d.stamp || "";
      render(d);
      follow();
      return d;
    });
  }

  // While he is in the game and the tab is showing: the top panel once a second.
  function follow() {
    if (state.ticking) { window.clearTimeout(state.ticking); state.ticking = 0; }
    var d = state.data;
    if (!state.open || !d || !d.top || !d.top.live) return;
    state.ticking = window.setTimeout(function () {
      state.ticking = 0;
      if (!state.open) return;
      api("/api/returns/top").then(function (said) {
        if (!said || !said.top || !state.data) return;
        var drawn = JSON.stringify(said.top);
        if (drawn !== state.topDrawn) {
          state.data.top = said.top;
          drawTop(said.top);
        }
        if (said.top.live) follow();
        else load();                         // he left the game: the whole tab, as of now
      }).catch(function () { follow(); });
    }, EVERY_MS);
  }

  function open() {
    window.compassScreens.show("returns");
    var drawn = state.data ? state.stamp : "";
    window.compassStamps.whenMoved("returns", drawn, function () { return load(); }, function () { follow(); });
  }

  // Told by the one function that decides which screen is shown.
  function shown(name) {
    state.open = name === "returns";
    if (state.open) {
      follow();
      labelEvery($("returns"));
    } else if (state.ticking) {
      window.clearTimeout(state.ticking);
      state.ticking = 0;
    }
  }

  $("nav-returns").addEventListener("click", open);
  window.compassReturns = { open: open, shown: shown, reload: load, words: words, parts: parts, bars: bars,
                            labelEvery: labelEvery, twoTier: twoTier, esc: esc, el: el, KR: KR,
                            karmaWord: karmaWord, state: state, follow: follow, drawTop: drawTop };
})();
