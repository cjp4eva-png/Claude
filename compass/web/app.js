/* The Item screen.  Talks to the local server; every colour comes from tokens.css. */

/* The clock mark: a small drawn clock in amber, in front of a line whose clock
   is already running.  Drawn rather than written so it reads at a glance and
   carries no words of its own.  It goes on both screens - the Command Center's
   Do next and the plan's own tab - so there is one drawing and not two that can
   drift apart. */
/* On a PC that only views, every answer the window gets can carry the band's
   sentence: "the NAS is not answering since 10:12; showing the copy from 10:02",
   or "1 change waiting for DEDICATED-PC since 14:31".  It goes on the band at the
   top of every screen, and the status answer every half minute clears it. */
(function () {
  "use strict";
  var said = { mirror: "" };
  function show() {
    var band = document.getElementById("viewer-band");
    if (!band) return;
    var words = said.mirror;
    band.textContent = words;
    band.hidden = !words;
  }
  window.compassViewerWords = function (d) {
    if (!d || typeof d !== "object" || Array.isArray(d)) return;
    if ("mirror" in d) said.mirror = d.mirror || "";
    show();
  };
  var realFetch = window.fetch.bind(window);
  window.fetch = function () {
    return realFetch.apply(null, arguments).then(function (response) {
      try {
        var type = response.headers.get("Content-Type") || "";
        if (type.indexOf("application/json") >= 0) {
          response.clone().json().then(window.compassViewerWords).catch(function () {});
        }
      } catch (e) { /* a band is never why a screen fails */ }
      return response;
    });
  };
})();

window.compassMarks = (function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  function clock() {
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "clockmark");
    svg.setAttribute("width", "14"); svg.setAttribute("height", "14");
    svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor"); svg.setAttribute("stroke-width", "1.6");
    svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round");
    var circle = document.createElementNS(NS, "circle");
    circle.setAttribute("cx", "8"); circle.setAttribute("cy", "8"); circle.setAttribute("r", "6.2");
    var hands = document.createElementNS(NS, "path");
    hands.setAttribute("d", "M8 4.6V8l2.4 1.6");
    svg.appendChild(circle); svg.appendChild(hands);
    svg.setAttribute("aria-label", "a time gate: its clock runs whether you look or not");
    return svg;
  }
  /* The START NOW chip, on a line of its own under the name, with the amber
     clock inside it, clock first (block 12, section 5c).  The clock used to
     stand in front of the icon and pushed that row's name 20 px right of every
     other name in the column; the chip sat beside a short name and dropped
     under a long one.  Plan rows and Do next draw it with this one function.
     A row with the clock and no words shows the clock where the chip would be. */
  function startNow(line) {
    var holder = document.createElement("div");
    holder.className = "startnowline";
    var words = line.start_now_at ? "START NOW · " + line.start_now_at
      : line.start_now ? "START NOW · " + line.start_now + " DAY" + (line.start_now === 1 ? "" : "S")
      : "";
    var chip = document.createElement("span");
    chip.className = words ? "chip startnow" : "startnowclock";
    chip.appendChild(clock());
    if (words) chip.appendChild(document.createTextNode(words));
    if (line.start_now_because) chip.title = line.start_now_because;
    holder.appendChild(chip);
    return holder;
  }
  return { clock: clock, startNow: startNow };
})();

(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { id: null, data: null, tab: "item-prices", qty: null, historySpan: "30d", historyFrom: "", historyTo: "",
                tradesSpan: "all", tradesFrom: "", tradesTo: "", filter: "all", loadedAt: null, getQty: null };

  // ---------------------------------------------------------------- money --
  // Every amount is the one shared display, compass/web/money.js (block 14,
  // section 3): coins in a cell, and the sentences drawn here are put through
  // its one pass (coinsIn) once they are on the page.  Letters only where a coin
  // cannot be drawn: the chart's own axis, and the words a chosen way is saved
  // with.
  function n(x) { return x === null || x === undefined ? '<span class="muted">none</span>' : Number(x).toLocaleString(); }
  function pct(x) { return x === null || x === undefined ? "" : (x * 100).toFixed(1) + "%"; }
  function when(iso) {
    if (!iso) return '<span class="muted">date unknown</span>';
    var d = new Date(iso); if (isNaN(d)) return iso;
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0") + " " +
      String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }
  function token(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) { return r.json().then(function (j) { j.__status = r.status; return j; }); });
  }

  // -------------------------------------------------- the shared range bar --
  // Built here, once; used on the Item Prices tab and the My trades tab.  Same
  // buttons, same order, same spacing, same from/to boxes.
  var SPANS = ["1h", "6h", "12h", "1d", "7d", "30d", "1y", "all"];
  function rangeBar(mount, initial, onChange) {
    var wrap = document.createElement("div"); wrap.className = "range";
    SPANS.forEach(function (s) {
      var b = document.createElement("button"); b.type = "button"; b.textContent = s; b.dataset.span = s;
      if (s === initial) b.classList.add("on");
      b.addEventListener("click", function () {
        wrap.querySelectorAll("button").forEach(function (x) { x.classList.remove("on"); });
        b.classList.add("on"); from.value = ""; to.value = ""; onChange({ span: s, from: "", to: "" });
      });
      wrap.appendChild(b);
    });
    var div = document.createElement("span"); div.className = "divider"; wrap.appendChild(div);
    var lf = document.createElement("label"); lf.textContent = "from "; var from = document.createElement("input"); from.type = "date"; lf.appendChild(from);
    var lt = document.createElement("label"); lt.textContent = "to "; var to = document.createElement("input"); to.type = "date"; lt.appendChild(to);
    wrap.appendChild(lf); wrap.appendChild(lt);
    function custom() {
      if (!from.value && !to.value) return;
      wrap.querySelectorAll("button").forEach(function (x) { x.classList.remove("on"); });
      onChange({ span: "", from: from.value, to: to.value });
    }
    from.addEventListener("change", custom); to.addEventListener("change", custom);
    mount.innerHTML = ""; mount.appendChild(wrap);
  }
  function spanQuery(r) { return r.span ? "span=" + r.span : "from=" + encodeURIComponent(r.from) + "&to=" + encodeURIComponent(r.to); }

  // --------------------------------------------- the shared copy control --
  // Used by the chat code and by every waypoint code.  The clipboard can refuse
  // (an unfocused window does), so there is a fallback and the button always says
  // what happened rather than going quiet.
  function copyText(button, text) {
    var was = button.dataset.was || button.textContent;
    button.dataset.was = was;
    function done(ok) {
      button.textContent = ok ? "copied" : "press Ctrl+C";
      setTimeout(function () { button.textContent = was; }, ok ? 1200 : 2500);
    }
    function fallback() {
      var box = document.createElement("textarea");
      box.value = text; box.setAttribute("readonly", "");
      box.style.position = "fixed"; box.style.top = "-1000px";
      document.body.appendChild(box); box.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
      document.body.removeChild(box);
      done(ok);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
    } else { fallback(); }
  }

  // --------------------------------------------------- the shared fold --
  // No list scrolls inside a panel: rows past the cap collapse into one line
  // with a "show" control that expands them in place.  Built once, used for the
  // buy orders, the sell listings, the trades and the characters.
  // ``total``, when given, is what "showing all" counts: a book recorded to its
  // top levels ends on a sentence row, and holds more levels than it lists.
  function fold(tbody, rows, cap, summary, columns, total) {
    if (rows.length <= cap) { tbody.innerHTML = rows.join(""); window.compassMoney.coinsIn(tbody); return; }
    var shown = rows.slice(0, cap), rest = rows.slice(cap);
    var line = '<tr class="fold"><td colspan="' + columns + '">' + summary(rest.length) + ' <button type="button">show</button></td></tr>';
    tbody.innerHTML = shown.join("") + line;
    window.compassMoney.coinsIn(tbody);
    tbody.querySelector("tr.fold button").addEventListener("click", function () {
      tbody.innerHTML = shown.join("") + rest.join("") + '<tr class="fold"><td colspan="' + columns + '">showing all ' + (total || rows.length).toLocaleString() + ' <button type="button">fold</button></td></tr>';
      window.compassMoney.coinsIn(tbody);
      tbody.querySelector("tr.fold button").addEventListener("click", function () { fold(tbody, rows, cap, summary, columns, total); });
    });
  }

  // ------------------------------------------------------------- search --
  // The top bar's item search, built once and used again wherever an item is
  // searched for to be picked (block 34, section 4: the Settings tab's "add
  // another watch"): the same list, the same keys, the same words; ``picked``
  // decides what a pick does - here, opening the item.
  function itemSearch(searchBox, results, picked) {
    var searchTimer = null, lastMatches = [];
    searchBox.addEventListener("input", function () {
      clearTimeout(searchTimer);
      var q = searchBox.value.trim();
      if (q.length < 2) { results.hidden = true; return; }
      searchTimer = setTimeout(function () {
        api("/api/search?q=" + encodeURIComponent(q)).then(function (j) {
          if (j.error) { results.innerHTML = '<li class="pick">' + j.error + "</li>"; results.hidden = false; return; }
          lastMatches = j.matches || [];
          var exact = lastMatches.filter(function (m) { return m.exact; });
          results.innerHTML = "";
          if (exact.length > 1) {
            var p = document.createElement("li"); p.className = "pick";
            p.textContent = exact.length + " items are called exactly that. Pick one:"; results.appendChild(p);
          }
          if (!lastMatches.length) { results.innerHTML = '<li class="pick">no item name contains that</li>'; }
          lastMatches.forEach(function (m) {
            var li = document.createElement("li"); li.dataset.id = m.id;
            li.dataset.item = String(m.id);
            li.innerHTML = window.compassIcon.html(m) +
              '<div><div class="rarity-' + m.rarity.toLowerCase() + '">' + m.name + '</div><div class="sub">' + m.rarity + " · " + m.type + " · id " + m.id +
              (m.held ? " · you hold " + m.held.toLocaleString() : "") + "</div></div>";
            li.addEventListener("mousedown", function (e) { e.preventDefault(); results.hidden = true; picked(m.id); });
            results.appendChild(li);
          });
          results.hidden = false;
        });
      }, 160);
    });
    searchBox.addEventListener("keydown", function (e) {
      var items = results.querySelectorAll("li[data-id]"), sel = results.querySelector("li.sel"), idx = Array.prototype.indexOf.call(items, sel);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); if (!items.length) return;
        idx = e.key === "ArrowDown" ? Math.min(items.length - 1, idx + 1) : Math.max(0, idx - 1);
        items.forEach(function (x) { x.classList.remove("sel"); }); items[idx].classList.add("sel"); items[idx].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter") {
        // Enter opens only an unambiguous choice: the highlighted row, or the single exact match.
        if (sel) { results.hidden = true; picked(parseInt(sel.dataset.id, 10)); return; }
        var exact = lastMatches.filter(function (m) { return m.exact; });
        if (exact.length === 1) { results.hidden = true; picked(exact[0].id); }
      } else if (e.key === "Escape") { results.hidden = true; }
    });
    searchBox.addEventListener("blur", function () { setTimeout(function () { results.hidden = true; }, 150); });
  }
  var results = $("results"), searchBox = $("search");
  itemSearch(searchBox, results, function (id) { open(id); });
  window.compassItemSearch = { attach: itemSearch };

  // --------------------------------------------------------- one screen --
  // Exactly one screen is shown, and one function decides which.  Every module
  // used to keep its own list of what to hide, and every list was missing
  // something: the Item screen showed on top of the Command Center, and then
  // the Projects screen came back on top of the Market screen when its plans
  // arrived a minute after he had left it.  Two screens at once, twice, in two
  // different places.  So: one list, in one place, and every screen's own
  // open, working and render path goes through it.
  //
  // A late answer renders into its own screen whether or not that screen is
  // shown.  It never shows it: he left.
  var SCREENS = ["command", "item", "market", "gemstore", "projects", "drops", "returns", "runs", "settings",
                 "welcome", "loading"];
  var NAV_OF = { command: "nav-command", item: "nav-item", market: "nav-market", gemstore: "nav-gemstore",
                 projects: "nav-projects", drops: "nav-drops", returns: "nav-returns", runs: "nav-returns",
                 settings: "nav-settings",
                 welcome: "nav-item" };
  var TITLE_OF = { command: "Command Center - GW2 Compass", market: "Market - GW2 Compass",
                   gemstore: "Gem store - GW2 Compass",
                   projects: "Projects - GW2 Compass", drops: "Drops - GW2 Compass",
                   returns: "Diminishing returns - GW2 Compass", runs: "Diminishing returns - GW2 Compass",
                   settings: "Settings - GW2 Compass" };
  // Every tab has an address of its own and the address follows the screen, so
  // a reload lands on the tab he was on (block 13, section 1d).  Before, the
  // Market, Drops and Settings tabs had none: a reload there opened the Command
  // Center.  An item keeps its own "/item/<id>", which loadItem writes.
  // One character's runs sits under the tab's own address, so it is looked for first.
  var ADDRESS_OF = { command: "/command", market: "/market", gemstore: "/gem-store", projects: "/projects",
                     drops: "/drops", runs: "/diminishing-returns/character", returns: "/diminishing-returns",
                     settings: "/settings", welcome: "/item" };
  var OPENER_OF = { market: "compassMarket", gemstore: "compassGemStore", drops: "compassDrops",
                    returns: "compassReturns", runs: "compassRuns", settings: "compassAlerts" };
  var showing = "";

  function screenOfAddress(path) {
    if (path === "/" || path === "") return "command";
    if (/^\/item\/\d+/.test(path)) return "item";
    var found = "";
    Object.keys(ADDRESS_OF).forEach(function (name) {
      var at = ADDRESS_OF[name];
      if (!found && (path === at || path.indexOf(at + "/") === 0)) found = name;
    });
    return found;
  }

  // The screen an address names, opened by its own module - what a reload, the
  // back button and a typed address all come through.  False when the address
  // is not one of these (the Command Center, Projects and an item open
  // themselves).
  function openByAddress(path) {
    var name = screenOfAddress(path);
    var module = OPENER_OF[name] && window[OPENER_OF[name]];
    if (module && module.open) { module.open(); return true; }
    if (name === "welcome") { showScreen("welcome"); return true; }
    return false;
  }

  window.addEventListener("popstate", function () { openByAddress(location.pathname); });

  //: Where he was on each tab, kept when he leaves it and put back when he comes
  //: back (block 15, section 4a).
  var scrollOf = {};

  function showScreen(name) {
    if (showing && showing !== name) scrollOf[showing] = window.scrollY;
    var back = showing !== name ? (scrollOf[name] || 0) : null;
    showing = name;
    var address = ADDRESS_OF[name];
    if (address && screenOfAddress(location.pathname) !== name) {
      try { history.pushState({ screen: name }, "", address); } catch (e) { /* no history here */ }
    }
    SCREENS.forEach(function (id) {
      var box = $(id);
      if (box) box.hidden = id !== name;
    });
    Object.keys(NAV_OF).forEach(function (screen) {
      var button = $(NAV_OF[screen]);
      if (button) button.classList.remove("on");
    });
    var mark = NAV_OF[name] && $(NAV_OF[name]);
    if (mark) mark.classList.add("on");
    // The screens that keep their own state are told, rather than only hidden,
    // so what each one thinks it is doing matches what is on the page.
    // The map panel is told too (block 26, section 3): it read the whole map once a
    // second on every tab, because it was the one module this list left out.
    SHOWN_TO.forEach(function (mod) {
      var module = window[mod];
      if (module && module.shown) module.shown(name);
    });
    if (TITLE_OF[name]) document.title = TITLE_OF[name];
    else document.title = "GW2 Compass";
    if (back !== null) window.scrollTo(0, back);
    return name;
  }

  //: Every module that keeps a state of its own and is told which screen is showing:
  //: one list, one call.
  var SHOWN_TO = ["compassCommand", "compassMarket", "compassGemStore", "compassDrops", "compassReturns",
                  "compassRuns", "compassAlerts", "compassMap"];

  function whichScreen() { return showing; }

  window.compassScreens = { show: showScreen, showing: whichScreen, screenOfAddress: screenOfAddress };

  // ------------------------------------------------- a tab shows at once ----
  // Block 15, section 4a; his words: "why does every tab in compass refresh on
  // me switching to them?  its freaking annoying".  A tab he goes back to shows
  // at once exactly as he left it; one light read, /api/stamps, says whether
  // that tab's data changed since it was drawn, and only then is it drawn
  // again - keeping his place.  A change he makes himself moves the stamps,
  // so the other tabs redraw on their next click.
  function whenMoved(name, drawn, redraw, unchanged) {
    return api("/api/stamps?showing=" + encodeURIComponent(name)).then(function (said) {
      var stamp = ((said || {}).stamps || {})[name] || "";
      if (!drawn || stamp !== drawn) {
        var keep = window.scrollY;
        var done = redraw(stamp, said);
        if (done && typeof done.then === "function") done.then(function () { window.scrollTo(0, keep); });
      } else if (unchanged) {
        unchanged(said);
      }
      return said;
    }).catch(function () { redraw("", null); });
  }

  window.compassStamps = { whenMoved: whenMoved };

  // ------------------------------------------------- came from a plan ----
  // The plan hands the Item screen a reason for being there, and that reason
  // belongs to ONE item: the one he opened from the plan.  It used to live in
  // sessionStorage for the whole visit, so the purple band and the "use for"
  // buttons followed him onto every item he opened afterwards - an Ancient Bone
  // opened from the Market screen still said "you came here from the plan" for
  // a project that had been removed (block 10, section 4).
  var PLAN_CONTEXT = "compass.fromPlan";

  function planContext(itemId) {
    var saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(PLAN_CONTEXT) || "null"); } catch (e) { saved = null; }
    if (saved && saved.project) {
      if (!saved.item_id || String(saved.item_id) === String(itemId)) return saved;
      return null;
    }
    // No stored context: a hand-typed address with ?for= is still a plan
    // context, and the item it is about is the one in the address.
    var params = new URLSearchParams(location.search);
    if (!params.get("for")) return null;
    var found = /^\/item\/(\d+)/.exec(location.pathname);
    if (found && String(found[1]) !== String(itemId)) return null;
    return { project: params.get("for"), step: params.get("step") || "",
             need: params.get("need") || "", item_id: String(itemId) };
  }

  function forgetPlanContext() {
    try { sessionStorage.removeItem(PLAN_CONTEXT); } catch (e) { /* a private window keeps nothing */ }
  }

  window.compassPlanContext = planContext;
  // The one door onto an item, for the screens that send him to one and for a
  // test that drives the window: the search box, the Market screen and the
  // Drops tab all mean the same thing by "open this item".
  window.compassItem = { open: open };

  // --------------------------------------------------------------- open --
  function open(id, push) {
    results.hidden = true; searchBox.value = "";
    showScreen("item");
    var keeps = !!planContext(id);
    if (!keeps) forgetPlanContext();
    state.id = id; state.qty = null; state.getQty = null;
    state.chosenKey = null;
    // The watch form belongs to the item it was opened for: opening another one
    // closes it and gives the button back (block 10, section 5).  It stayed on
    // the page filled in for a Glob of Ectoplasm while an Ancient Bone was on
    // screen, and "Watch this item" did nothing because it was still disabled.
    closeTheWatchForm();
    clearChart();
    working("Working out the routes. This walks every way the game offers, so it can take a few seconds.");
    // Keep the plan context in the address only while it is this item's.
    var keep = keeps && /[?&]for=/.test(location.search) ? location.search : "";
    if (push !== false) history.pushState({ id: id }, "", "/item/" + id + keep);
    if (window.compassProjects) window.compassProjects.banner(id, null);
    loadItem();
  }

  function closeTheWatchForm() {
    if (window.compassMarket && window.compassMarket.closeForm) window.compassMarket.closeForm();
    var host = $("watch-form");
    if (host) { host.innerHTML = ""; host.hidden = true; }
    var button = $("watch-this");
    if (button) button.disabled = false;
  }
  window.addEventListener("popstate", function (e) { if (e.state && e.state.id) { state.id = e.state.id; state.qty = null; clearChart(); loadItem(); } });

  // Only the newest answer is drawn (block 56, section 2: the Command Center's Finding 9, the same here): the Item
  // screen asks again after "hold back", after a trade recorded, on a quantity typed, on another item opened - every
  // ask carries a number, and an answer to an older one is dropped, so a late answer never draws the item or the
  // count he has left.
  var itemAsked = 0;
  function loadItem() {
    if (!state.id) return;
    var mine = ++itemAsked;
    var q = "/api/item/" + state.id + (state.qty !== null ? "?qty=" + state.qty : "");
    api(q).then(function (j) {
      if (mine !== itemAsked) return;              // a newer ask was made since: its answer is the one drawn
      if (j.error === "loading") { showLoading(j.stage); setTimeout(loadItem, 1500); return; }
      if (j.error) { showLoading("could not open item " + state.id + ": " + j.error); return; }
      state.data = j; render(j);
      loadHistory(); loadTrades();
      if (state.tab === "getmore") loadGetMore();
    });
  }
  function showLoading(text) { showScreen("loading"); $("stage").textContent = text || ""; }

  // ------------------------------------------------------------- render --
  function render(d) {
    // A late answer renders into the Item screen whether or not it is the one
    // being shown; it never takes the screen he moved to.
    if (whichScreen() === "item" || whichScreen() === "loading") showScreen("item");
    var it = d.item, t = d.tiles;
    // The same rule: an item that loads after he has left renders, and does
    // not rename the window.
    if (whichScreen() === "item") document.title = it.name + " — GW2 Compass";
    if (window.compassProjects) window.compassProjects.banner(state.id, d.projects || null);
    // The title's picture is the one shared control, bordered in the rarity's
    // colour like every other name on every screen (block 11, section 11).  An
    // item the game gives no picture for shows none, never an empty square.
    var head = $("icon");
    head.className = "gicon big" + (it.rarity ? " " + window.compassIcon.rarityClass(it.rarity) : "");
    head.style.backgroundImage = it.icon ? "url(" + it.icon + ")" : "";
    head.hidden = !it.icon;
    if (it.icon) head.dataset.iconFor = String(it.id); else delete head.dataset.iconFor;
    $("name").dataset.item = String(it.id);
    $("name").textContent = it.name; $("name").className = "rarity-" + it.rarity.toLowerCase();
    $("rarity").textContent = it.rarity; $("type").textContent = it.type; $("chat").textContent = it.chat_link || "no chat code";
    $("prices-age").textContent = "prices " + d.freshness.prices_text;

    if (!it.tradable) {
      $("t-price").innerHTML = '<span class="muted small">not tradable</span>'; $("t-price-sub").textContent = it.tradable_reason;
    } else if (t.price) {
      $("t-price").innerHTML = window.compassMoney.html(t.price.buy) + ' <span class="muted">/</span> ' + window.compassMoney.html(t.price.sell);
      $("t-price-sub").textContent = n(t.price.wanted).replace(/<[^>]+>/g, "") + " wanted, " + n(t.price.listed).replace(/<[^>]+>/g, "") + " listed";
    } else { $("t-price").innerHTML = '<span class="muted">not recorded</span>'; $("t-price-sub").textContent = "no price snapshot holds this item"; }
    var held = t.hold;
    if (held === null || held === undefined) { $("t-hold").innerHTML = '<span class="muted">not recorded</span>'; $("t-hold-sub").textContent = t.hold_note; }
    else if (held === 0) { $("t-hold").innerHTML = '<span class="muted">none</span>'; $("t-hold-sub").textContent = "account-wide"; }
    else { $("t-hold").innerHTML = '<span class="num">' + held.toLocaleString() + "</span>"; $("t-hold-sub").textContent = t.hold_note; }
    var none = !held;
    $("t-avg").innerHTML = none ? '<span class="muted">none</span>' : window.compassMoney.html(t.average_cost, { none: "none recorded" });
    $("t-avg-sub").textContent = none ? "" : t.average_note;
    $("t-worth").innerHTML = none ? '<span class="muted">none</span>' : window.compassMoney.html(t.worth, { none: "no buy orders recorded" });
    $("t-worth-sub").textContent = none ? "" : t.worth_note;
    if (none || t.up_or_down === null || t.up_or_down === undefined) {
      $("t-updown").innerHTML = '<span class="muted">none</span>'; $("t-updown-sub").textContent = none ? "" : t.up_or_down_note;
    } else {
      var cls = t.up_or_down > 0 ? "up" : (t.up_or_down < 0 ? "down" : "");
      $("t-updown").innerHTML = '<span class="' + cls + '">' + window.compassMoney.html(t.up_or_down, { plus: true }) + (t.up_or_down_pct !== null ? ' <span class="num">(' + (t.up_or_down_pct > 0 ? "+" : "") + pct(t.up_or_down_pct) + ")</span>" : "") + "</span>";
      $("t-updown-sub").textContent = t.up_or_down_note;
    }

    // buy orders and sell listings
    var qty = $("qty");
    // The box starts from what the walk was worked out for: the safe-to-sell
    // count where there is one, and what he holds less his holdback where the
    // plans have never been worked out (block 7, section 4).
    if (state.qty === null) { qty.value = (d.walk && d.walk.quantity) || 0; }
    // ...and the words beside it say what that number is, from the same place that fills it (block 42, section 1(f)):
    // "pre-filled with what you can sell: 90 of your 99 (your plans need 9)".
    $("qty-words").textContent = d.quantity_words || "";
    renderWalk(d.walk);
    var b = d.book;
    $("buy-head").textContent = "Buy orders" + (b.buy_levels ? " · " + b.buy_levels.toLocaleString() + " prices" : "");
    $("sell-head").textContent = "Sell listings" + (b.sell_levels ? " · " + b.sell_levels.toLocaleString() + " prices" : "");
    bookRows($("buys"), b.buys, b.buys_beyond); bookRows($("sells"), b.sells, b.sells_beyond);
    $("book-note").textContent = d.book_note || (b.observed_at ? "depth as recorded " + when(b.observed_at) + ", " + b.lane
      // A walk that reached the recorded top of the book says so here, after
      // where the depth came from (block 18, section 2).
      + (d.walk && d.walk.deeper ? " · " + d.walk.deeper : "") : "");
    // trades (the all-time view; the range bar re-fetches)
    renderTrades(d.trades.summary, d.trades.rows, d.trades.count);
    $("trades-head").textContent = "Every trade · " + d.trades.count.toLocaleString() + (d.trades.count === 1 ? " on record" : " on record");
    renderPosition(d.position_tab);
    renderWhereYouGotIt(d.where_you_got_it);
    window.compassMoney.coinsIn($("item"));
  }

  // Where he got it: the only record of a thing arriving.  The API says what
  // the account holds now and has never been able to say where any of it came
  // from; this is Black Box's feed, and moves are already out of it.
  var GOT_CAP = 10;
  var gotTimer = 0;
  function renderWhereYouGotIt(w) {
    if (!w) return;
    if (gotTimer) { window.clearTimeout(gotTimer); gotTimer = 0; }
    $("p-got-head").textContent = w.title || "Where you got it";
    $("p-got-sub").textContent = w.subline || "";
    var body = $("p-got");
    // The days its rows fall on are being judged behind the screen (block 23,
    // section 4): the words say so, and the list is asked for again in a moment -
    // for this item only, while it is still the one on screen.
    if (w.working && w.item_id) {
      gotTimer = window.setTimeout(function () {
        gotTimer = 0;
        var d = state.data;
        if (!d || !d.item || String(d.item.id) !== String(w.item_id)) return;
        api("/api/where-you-got-it?item=" + encodeURIComponent(w.item_id)).then(renderWhereYouGotIt);
      }, 1500);
    }
    if (!w.rows || !w.rows.length) {
      body.innerHTML = '<tr><td class="empty">' + (w.none || "") + "</td></tr>";
      return;
    }
    var html = w.rows.map(function (r) {
      return "<tr><td" + (r.time_full ? ' title="' + String(r.time_full).replace(/"/g, "&quot;") + '"' : "") + ">" +
        r.when + "</td><td>" + (r.quantity > 0 ? "+" : "") + r.quantity.toLocaleString() +
        "</td><td>" + r.character + "</td><td>" +
        // A drop heard while the window where he plays was closed: its map in
        // the NOT KNOWN box (block 17, section 7).
        (r.map_not_known ? '<span class="notknown" title="' + String(r.map_not_known).replace(/"/g, "&quot;") +
                           '">' + r.map + "</span>" : r.map) +
        '</td><td class="muted">' + r["from"] +
        // The Drops tab's waiting words while the drop is not confirmed, in its own
        // class (block 24, section 8): the same words, from the same row.
        (r.waiting ? '<span class="unconf"> · ' + r.waiting + "</span>" : "") + "</td></tr>";
    });
    fold(body, html, GOT_CAP, function (n) { return n.toLocaleString() + " more"; }, 5);
  }
  var BOOK_CAP = 10, TRADES_CAP = 10, CHARACTERS_CAP = 5;
  function bookRows(tbody, rows, beyond) {
    if (!rows.length) { tbody.innerHTML = '<tr><td colspan="3" class="empty">none recorded</td></tr>'; return; }
    // What lies past the recorded top of this side (block 18, section 2): the
    // fold counts it with the rows it hides, and the table ends on the sentence.
    var past = beyond || { levels: 0, quantity: 0, words: "" };
    var total = rows[rows.length - 1].running || 1,
        walk = state.qty !== null ? state.qty : ((state.data.walk && state.data.walk.quantity) || 0);
    var html = rows.map(function (r) {
      var w = Math.min(100, Math.round(r.running / total * 100)), reached = walk && r.running - r.units < walk;
      return '<tr class="depth' + (reached ? "" : " muted") + '" style="--w:' + w + '%"><td>' + window.compassMoney.html(r.price) + '</td><td class="n">' + r.units.toLocaleString() +
        '</td><td class="n">' + r.running.toLocaleString() + "</td></tr>";
    });
    var last = rows[rows.length - 1], shownUnits = rows.length > BOOK_CAP ? rows[BOOK_CAP - 1].running : last.running;
    if (past.levels) html.push('<tr><td colspan="3" class="muted">' + past.words + "</td></tr>");
    fold(tbody, html, BOOK_CAP, function (n) {
      var more = n - (past.levels ? 1 : 0) + past.levels;
      return more.toLocaleString() + " more prices: " + (last.running - shownUnits + past.quantity).toLocaleString() + " units";
    }, 3, rows.length + past.levels);
  }

  // ----------------------------------------------------------- position --
  function renderPosition(p) {
    if (!p) return;
    var c = p.cost, held = c.held;
    if (held === null || held === undefined) {
      $("p-tracked").innerHTML = '<span class="muted">not recorded</span>'; $("p-tracked-sub").textContent = "holdings never recorded";
    } else {
      $("p-tracked").innerHTML = '<span class="num">' + c.tracked.toLocaleString() + " of " + held.toLocaleString() + "</span>";
      $("p-tracked-sub").textContent = held === 0 ? "none held" : (c.unpriced ? c.unpriced.toLocaleString() + " have no recorded cost" : "every unit held has a recorded cost");
    }
    $("p-avg").innerHTML = window.compassMoney.html(c.average, { none: "none recorded" });
    $("p-paid").innerHTML = window.compassMoney.html(c.total_paid, { none: "none recorded" });
    $("p-even").innerHTML = window.compassMoney.html(c.break_even, { none: "none recorded" });
    $("p-cost-note").textContent = (c.recorded_since ? "Recorded since " + c.recorded_since + ". " : "Trading post history not recorded yet. ") +
      "Units that left the account for the forge, vendors or player trades are counted as used, never as sold, and never as a loss.";
    $("p-where-sub").textContent = "as of the last account snapshot, " + p.holdings_age;
    // characters are shown five at a time, largest first; the rest fold into one line
    var characters = [], out = [], done = false;
    function placeRow(pl) {
      var count = pl.count === null || pl.count === undefined ? '<span class="muted">' + pl.note + "</span>" : pl.count.toLocaleString();
      return "<tr" + (pl.count === null ? ' class="missing"' : "") + "><td>" + pl.place + '</td><td class="n num">' + count + '</td><td class="note">' + (pl.count === null ? "" : pl.note) + "</td></tr>";
    }
    p.places.forEach(function (pl) {
      if (pl.kind === "character") { characters.push({ html: placeRow(pl), count: pl.count }); if (!done) { done = true; out.push("__CHARS__"); } return; }
      out.push(placeRow(pl));
    });
    var charHtml = characters.map(function (ch) { return ch.html; });
    var body = $("p-places");
    var total = '<tr class="total"><td>Total</td><td class="n num">' + p.total.toLocaleString() + '</td><td class="note"></td></tr>';
    if (charHtml.length <= CHARACTERS_CAP) {
      body.innerHTML = out.join("").replace("__CHARS__", charHtml.join("")) + total;
    } else {
      var rest = characters.slice(CHARACTERS_CAP), restUnits = rest.reduce(function (a, ch) { return a + (ch.count || 0); }, 0);
      var summary = rest.length + " other characters: " + restUnits.toLocaleString();
      var foldLine = '<tr class="fold"><td colspan="3">' + summary + ' <button type="button">show</button></td></tr>';
      body.innerHTML = out.join("").replace("__CHARS__", charHtml.slice(0, CHARACTERS_CAP).join("") + foldLine) + total;
      body.querySelector("tr.fold button").addEventListener("click", function () {
        body.innerHTML = out.join("").replace("__CHARS__", charHtml.join("") + '<tr class="fold"><td colspan="3">showing all ' + characters.length + ' characters <button type="button">fold</button></td></tr>') + total;
        body.querySelector("tr.fold button").addEventListener("click", function () { renderPosition(p); });
      });
    }
    var cm = p.committed;
    // The sentence, always.  reserved_names is a list of objects, and joining
    // it printed "[object Object], [object Object]" where his projects belong;
    // reserved_note is the same claims already written out as
    // "132 to Conflux; 583 to Coalescence", with each claim's own mark on it.
    $("p-committed").innerHTML =
      "<tr><td>Reserved by projects</td><td class=\"n num\">" + cm.reserved.toLocaleString() + '</td><td class="note">' + cm.reserved_note + "</td></tr>" +
      "<tr><td>Held back by you</td><td class=\"n num\">" + cm.held_back.toLocaleString() + '</td><td class="note"><span class="holdback"><input id="holdback-units" type="number" min="0" step="1" value="' + cm.held_back + '"> <input id="holdback-note" type="text" placeholder="why (optional)" value="' + (cm.held_back_note || "").replace(/"/g, "&quot;") + '" style="width:200px"> <button type="button" id="holdback-save">hold back</button></span></td></tr>' +
      // No count at all until his projects have been planned once: a count that
      // nothing has claimed against is everything he holds, and that is not what
      // "safe to sell" means (block 7, section 4).  The note beside it is the
      // server's when it has something to say.
      '<tr class="total"><td>Safe to sell</td><td class="n num">'
      + (cm.safe_to_sell === null || cm.safe_to_sell === undefined ? "—" : cm.safe_to_sell.toLocaleString())
      + '</td><td class="note">'
      + (cm.safe_note || ("held " + (held === null ? "not recorded" : held.toLocaleString()) + " − reserved − held back"))
      + "</td></tr>";
    $("holdback-save").addEventListener("click", function () {
      var units = parseInt($("holdback-units").value || "0", 10), note = $("holdback-note").value || "";
      fetch("/api/holdback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ item_id: state.id, units: units, note: note }) })
        .then(function (r) { return r.json(); }).then(function (j) { if (!j.error) { state.qty = null; loadItem(); } });
    });
  }
  function renderWalk(w) {
    if (!w || !w.sell_now) {
      $("a-sell").innerHTML = '<span class="muted">' + (w && w.quantity === 0 ? "enter a quantity" : "no buy orders recorded") + "</span>"; $("a-sell-sub").textContent = "";
      $("a-list").innerHTML = '<span class="muted">' + (w && w.quantity === 0 ? "enter a quantity" : "no listings recorded") + "</span>"; $("a-list-sub").textContent = "";
      return;
    }
    var s = w.sell_now;
    $("a-sell").innerHTML = window.compassMoney.html(s.net);
    // Units the recorded top of the book could not place do not "find no buy
    // order at all": the book goes on past it, and the note above says so.
    $("a-sell-sub").textContent = "runs through " + s.tiers + (s.tiers === 1 ? " tier, " : " tiers, ") + window.compassMoney.words(s.each_net) + " each after fees" +
      (s.unfilled && !w.deeper ? "; " + s.unfilled.toLocaleString() + " find no buy order at all" : "");
    if (w.list_at) {
      $("a-list-head").textContent = "List at " + window.compassMoney.words(w.list_at.price) + ", if it all sells";
      $("a-list").innerHTML = window.compassMoney.html(w.list_at.net);
      $("a-list-sub").textContent = "not guaranteed, " + w.list_at.ahead.toLocaleString() + " ahead of you at that price · " + w.list_at.note;
    } else { $("a-list").innerHTML = '<span class="muted">nothing listed to price against</span>'; $("a-list-sub").textContent = ""; }
    window.compassMoney.coinsIn($("item"));
  }
  $("qty").addEventListener("change", function () {
    state.qty = Math.max(0, parseInt($("qty").value || "0", 10));
    api("/api/item/" + state.id + "/walk?qty=" + state.qty).then(function (w) {
      renderWalk(w);
      var b = state.data.book;
      bookRows($("buys"), b.buys, b.buys_beyond); bookRows($("sells"), b.sells, b.sells_beyond);
      $("book-note").textContent = state.data.book_note || (b.observed_at ? "depth as recorded " + when(b.observed_at) + ", " + b.lane
        + (w && w.deeper ? " · " + w.deeper : "") : "");
    });
  });
  $("copy").addEventListener("click", function () {
    var code = $("chat").textContent;
    if (code && code !== "no chat code") copyText($("copy"), code);
  });

  // ------------------------------------------------------------ history --
  function loadHistory() {
    var asked = state.id;
    api("/api/item/" + asked + "/history?" + spanQuery({ span: state.historySpan, from: state.historyFrom, to: state.historyTo })).then(function (h) {
      // An answer for an item no longer open is dropped: never another item's chart (block 43, section 1(i)).
      if (h.error || asked !== state.id) return;
      drawChart($("chart"), h); legend(h);
      $("chart").dataset.drawnFor = String(asked);
    });
  }
  // An item change empties the chart, its legend, its "no prices" sentence and the unread words at once; the next
  // item's history draws when it lands - never the last item's chart, or "Compass has no prices of it yet", under
  // another item's buy orders and sell listings (block 43, section 1(i); his 251: a still caught Mystic Clover's
  // empty chart under Glob of Ectoplasm's book for a few seconds).
  function clearChart() {
    var canvas = $("chart");
    if (!canvas) return;
    var ctx = canvas.getContext("2d");
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, canvas.width, canvas.height);
    canvas.dataset.drawnFor = "";
    chartDrawn = null;
    hideReading();
    $("legend").innerHTML = "";
    var box = document.getElementById("history-nothing");
    if (box) { box.textContent = ""; box.hidden = true; }
    var source = document.getElementById("history-source");
    if (source && source.dataset.sources !== undefined) source.textContent = source.dataset.sources;
  }
  rangeBar($("range-history"), "30d", function (r) { state.historySpan = r.span; state.historyFrom = r.from; state.historyTo = r.to; loadHistory(); });
  function legend(h) {
    $("legend").innerHTML =
      '<span><i style="border-color:' + token("--sell") + '"></i>lowest sell listing</span>' +
      '<span><i style="border-color:' + token("--buy") + '"></i>highest buy order</span>' +
      '<span><b style="background:' + token("--sell") + '"></b>quantity listed</span>' +
      '<span><b style="background:' + token("--buy") + '"></b>quantity wanted</span>' +
      (h.store.length ? '<span><i class="dash" style="border-color:' + token("--muted") + '"></i>dashed: the history store, before your recorder began</span>' : "") +
      // Which source answers which part of the range, and the period each really covers (block 41, section 4).
      (h.covers ? '<span class="muted">' + esc(h.covers) + "</span>" : "");
    // An empty chart with a count beside it never said whether nothing happened
    // or nothing was recorded.  The sentence says which, and since when.
    var box = document.getElementById("history-nothing");
    if (box) {
      box.textContent = h.nothing || "";
      box.hidden = !h.nothing;
    }
    // The older history on the NAS that could not be read now (a PC that only views) is said where the panel names
    // its sources too, after the sources themselves (block 42, section 1(a)).
    var source = document.getElementById("history-source");
    if (source) {
      if (source.dataset.sources === undefined) source.dataset.sources = source.textContent;
      source.textContent = source.dataset.sources + (h.unread ? " · " + h.unread : "");
    }
  }
  //: What the last drawing of the chart used, so the reading finds the point
  //  under the pointer with the very same scales (block 12, section 4).
  var chartDrawn = null;

  function drawChart(canvas, h) {
    var dpr = window.devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight;
    canvas.width = W * dpr; canvas.height = H * dpr;
    var ctx = canvas.getContext("2d"); ctx.scale(dpr, dpr); ctx.clearRect(0, 0, W, H);
    var series = [{ pts: h.recorder, dash: [] }, { pts: h.store, dash: [4, 4] }];
    var all = h.recorder.concat(h.store);
    chartDrawn = null;
    hideReading();
    ctx.font = "11px Segoe UI, system-ui, sans-serif"; ctx.fillStyle = token("--muted");
    if (!all.length) { ctx.fillText("no price history recorded for this range yet", 12, 24); return; }
    var L = 70, R = 12, T = 12, B = 24, bandH = 60;
    var t0 = h.from ? Date.parse(h.from) : Math.min.apply(null, all.map(function (p) { return Date.parse(p.t); }));
    var t1 = h.to ? Date.parse(h.to) : Date.now();
    var prices = []; all.forEach(function (p) { if (p.buy) prices.push(p.buy); if (p.sell) prices.push(p.sell); });
    var lo = Math.min.apply(null, prices), hi = Math.max.apply(null, prices); if (hi === lo) { hi = lo + 1; }
    var pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    var qmax = Math.max(1, Math.max.apply(null, all.map(function (p) { return Math.max(p.wanted || 0, p.listed || 0); })));
    var x = function (t) { return L + (t - t0) / Math.max(1, t1 - t0) * (W - L - R); };
    var y = function (v) { return T + (hi - v) / (hi - lo) * (H - T - B - bandH); };
    var yq = function (q) { return H - B - (q / qmax) * bandH; };
    // Every recorded moment of both series, in time order, with where it came
    // from: the reading snaps to the nearest one.
    var points = h.recorder.map(function (p) { return { t: Date.parse(p.t), p: p, from: READING.recorder }; })
      .concat(h.store.map(function (p) { return { t: Date.parse(p.t), p: p, from: p.from || READING.store }; }))
      .sort(function (a, b) { return a.t - b.t; });
    chartDrawn = { L: L, R: R, T: T, B: B, W: W, H: H, t0: t0, t1: t1, x: x, y: y, points: points };
    // grid and price labels
    ctx.strokeStyle = token("--line"); ctx.lineWidth = 1;
    for (var i = 0; i <= 4; i++) {
      var v = lo + (hi - lo) * i / 4, yy = y(v);
      ctx.beginPath(); ctx.moveTo(L, yy); ctx.lineTo(W - R, yy); ctx.stroke();
      ctx.fillStyle = token("--muted"); ctx.textAlign = "right"; ctx.fillText(window.compassMoney.words(Math.round(v)), L - 6, yy + 4);
    }
    // time labels
    ctx.textAlign = "center";
    for (var k = 0; k <= 4; k++) {
      var tt = t0 + (t1 - t0) * k / 4, d = new Date(tt), spanMs = t1 - t0;
      var label = spanMs <= 2 * 86400000 ? String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0")
        : (d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"));
      ctx.fillText(label, Math.max(L + 20, Math.min(W - R - 24, x(tt))), H - 6);
    }
    // quantity bands (faint), then the two lines, per series - never merged
    series.forEach(function (s) {
      if (!s.pts.length) return;
      [["listed", "--sell"], ["wanted", "--buy"]].forEach(function (b) {
        ctx.beginPath(); ctx.globalAlpha = s.dash.length ? 0.12 : 0.22; ctx.fillStyle = token(b[1]);
        ctx.moveTo(x(Date.parse(s.pts[0].t)), yq(0));
        s.pts.forEach(function (p) { ctx.lineTo(x(Date.parse(p.t)), yq(p[b[0]] || 0)); });
        ctx.lineTo(x(Date.parse(s.pts[s.pts.length - 1].t)), yq(0)); ctx.closePath(); ctx.fill(); ctx.globalAlpha = 1;
      });
      [["sell", "--sell"], ["buy", "--buy"]].forEach(function (l) {
        ctx.beginPath(); ctx.strokeStyle = token(l[1]); ctx.lineWidth = 1.6; ctx.setLineDash(s.dash);
        var started = false;
        s.pts.forEach(function (p) { if (!p[l[0]]) return; var px = x(Date.parse(p.t)), py = y(p[l[0]]); if (!started) { ctx.moveTo(px, py); started = true; } else { ctx.lineTo(px, py); } });
        ctx.stroke(); ctx.setLineDash([]);
      });
    });
  }
  window.addEventListener("resize", function () { if (state.data) loadHistory(); });

  /* The reading that follows the pointer (block 12, section 4; the picture's
     page 6, approved).  Anywhere inside the plot a thin line snaps to the nearest
     recorded moment, a dot sits on each price line there, and beside the line the
     date and time, both prices, both quantities and where that point came from.
     It flips to the other side near the right edge and never leaves the chart;
     outside the plot, or off the chart, all of it hides.  A finger works the
     same way as a mouse. */
  var READING = { recorder: "from your recorder", store: "from the history store",
                  sell: "lowest sell listing", buy: "highest buy order", listed: "quantity listed",
                  wanted: "wanted", none: "none", unknown: "not recorded" };

  function bit(tag, cls, text) {
    var made = document.createElement(tag);
    if (cls) made.className = cls;
    if (text !== undefined && text !== null) made.textContent = text;
    return made;
  }

  function hideReading() {
    ["chart-hair", "chart-dot-sell", "chart-dot-buy", "chart-reading"].forEach(function (id) {
      var part = $(id);
      if (part) part.hidden = true;
    });
  }

  function nearestMoment(t) {
    var points = chartDrawn.points, lo = 0, hi = points.length - 1;
    while (hi - lo > 1) {
      var mid = (lo + hi) >> 1;
      if (points[mid].t < t) lo = mid; else hi = mid;
    }
    return Math.abs(points[lo].t - t) <= Math.abs(points[hi].t - t) ? points[lo] : points[hi];
  }

  function readingAt(clientX, clientY) {
    var canvas = $("chart"), wrap = $("chart-wrap");
    if (!chartDrawn || !canvas || !wrap || !chartDrawn.points.length) { hideReading(); return null; }
    var c = chartDrawn, box = canvas.getBoundingClientRect(), outer = wrap.getBoundingClientRect();
    var px = clientX - box.left, py = clientY - box.top;
    if (px < c.L || px > c.W - c.R || py < c.T || py > c.H - c.B) { hideReading(); return null; }
    var t = c.t0 + (px - c.L) / Math.max(1, c.W - c.L - c.R) * (c.t1 - c.t0);
    var hit = nearestMoment(t), p = hit.p;
    var left = box.left - outer.left, top = box.top - outer.top, hx = c.x(hit.t);
    var hair = $("chart-hair"), sell = $("chart-dot-sell"), buy = $("chart-dot-buy"), said = $("chart-reading");
    hair.hidden = false;
    hair.style.left = (left + hx) + "px";
    hair.style.top = (top + c.T) + "px";
    hair.style.height = (c.H - c.T - c.B) + "px";
    [[sell, p.sell], [buy, p.buy]].forEach(function (pair) {
      pair[0].hidden = !pair[1];
      if (pair[1]) { pair[0].style.left = (left + hx) + "px"; pair[0].style.top = (top + c.y(pair[1])) + "px"; }
    });
    var d = new Date(hit.t), two = function (n) { return String(n).padStart(2, "0"); };
    var when = d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate()) + " " +
               two(d.getHours()) + ":" + two(d.getMinutes());
    var quantity = function (n) { return n === null || n === undefined ? READING.unknown : Number(n).toLocaleString(); };
    said.textContent = "";
    said.appendChild(bit("div", "when", when));
    [["sell", p.sell], ["buy", p.buy]].forEach(function (pair) {
      var line = bit("div", "line");
      line.appendChild(bit("span", "sw " + pair[0]));
      line.appendChild(bit("span", "k", READING[pair[0]] + " "));
      var value = bit("span", "v");
      value.appendChild(pair[1] ? window.compassMoney.coins(pair[1]) : document.createTextNode(READING.none));
      line.appendChild(value);
      said.appendChild(line);
    });
    var counts = bit("div", "line");
    counts.appendChild(bit("span", "k", READING.listed + " "));
    counts.appendChild(bit("span", "v", quantity(p.listed)));
    counts.appendChild(bit("span", "k", " · " + READING.wanted + " "));
    counts.appendChild(bit("span", "v", quantity(p.wanted)));
    said.appendChild(counts);
    said.appendChild(bit("div", "from", hit.from));
    said.hidden = false;
    // Beside the line, and to its other side near the right edge: never off the chart.
    var width = said.offsetWidth, x0 = left + hx + 14;
    if (x0 + width > left + c.W - 4) x0 = left + hx - 14 - width;
    said.style.left = Math.max(left + 4, x0) + "px";
    said.style.top = (top + c.T + 6) + "px";
    return { t: hit.t, sell: p.sell, buy: p.buy, listed: p.listed, wanted: p.wanted, from: hit.from };
  }

  (function () {
    var wrap = $("chart-wrap");
    if (!wrap) return;
    var follow = function (event) { readingAt(event.clientX, event.clientY); };
    wrap.addEventListener("pointermove", follow);
    wrap.addEventListener("pointerdown", follow);
    wrap.addEventListener("pointerleave", hideReading);
    window.compassChart = { readingAt: readingAt, hide: hideReading,
                            drawn: function () { return chartDrawn; } };
  })();

  // ------------------------------------------------------------- trades --
  rangeBar($("range-trades"), "all", function (r) { state.tradesSpan = r.span; state.tradesFrom = r.from; state.tradesTo = r.to; loadTrades(); });
  function loadTrades() {
    api("/api/item/" + state.id + "/trades?" + spanQuery({ span: state.tradesSpan, from: state.tradesFrom, to: state.tradesTo })).then(function (t) {
      if (t.error) return; renderTrades(t.summary, t.rows, t.count);
    });
  }
  var lastRows = [];
  function renderTrades(s, rows, count) {
    lastRows = rows || [];
    $("b-bought").innerHTML = s.bought.units ? '<span class="num">' + s.bought.units.toLocaleString() + "</span> for " + window.compassMoney.html(s.bought.gold) : '<span class="muted">none</span>';
    $("b-bought-sub").textContent = s.bought.units ? s.bought.count + (s.bought.count === 1 ? " purchase, " : " purchases, ") + window.compassMoney.words(s.bought.average) + " each" : "no purchase in this range";
    $("b-sold").innerHTML = s.sold.units ? '<span class="num">' + s.sold.units.toLocaleString() + "</span> for " + window.compassMoney.html(s.sold.gold) : '<span class="muted">none</span>';
    $("b-sold-sub").textContent = s.sold.units ? s.sold.count + (s.sold.count === 1 ? " sale, " : " sales, ") + window.compassMoney.words(s.sold.average) + " each after fees" : "no sale in this range";
    var made = s.made.gold;
    $("b-made").innerHTML = made === null ? '<span class="muted">none</span>' : '<span class="' + (made > 0 ? "up" : made < 0 ? "down" : "") + '">' + window.compassMoney.html(made, { plus: true }) + "</span>";
    $("b-made-sub").textContent = s.made.note;
    $("b-fees").innerHTML = s.fees.gold ? window.compassMoney.html(s.fees.gold) : '<span class="muted">none</span>';
    $("b-fees-sub").textContent = s.fees.on_waiting ? "includes " + window.compassMoney.words(s.fees.on_waiting) + " on listings still waiting" : (s.fees.gold ? "the 15% on completed sales" : "");
    var hd = s.holding;
    if (!hd.units) { $("b-hold").innerHTML = '<span class="muted">none</span>'; $("b-hold-sub").textContent = ""; }
    else {
      $("b-hold").innerHTML = '<span class="num">' + hd.units.toLocaleString() + "</span>" + (hd.worth !== null ? " worth " + window.compassMoney.html(hd.worth) : "");
      var ud = hd.up_or_down;
      $("b-hold-sub").innerHTML = (hd.cost !== null ? "cost " + window.compassMoney.html(hd.cost) + (hd.priced_units < hd.units ? " for " + hd.priced_units.toLocaleString() + " of them" : "") : "no recorded cost") +
        (ud !== null ? ' · <span class="' + (ud > 0 ? "up" : ud < 0 ? "down" : "") + '">' + window.compassMoney.html(ud, { plus: true }) + "</span>" : "");
    }
    renderRows();
    window.compassMoney.coinsIn($("item"));
  }
  function renderRows() {
    var f = state.filter, rows = lastRows.filter(function (r) {
      if (f === "all") return true;
      if (f === "buys") return r.what === "Bought" || r.what === "Buy order";
      if (f === "sells") return r.what === "Sold" || r.what === "Sell listing";
      if (f === "waiting") return r.kind === "waiting";
      if (f === "manual") return r.kind === "manual";
      return true;
    });
    if (!rows.length) { $("trades").innerHTML = '<tr><td colspan="6" class="empty">nothing on record for this filter</td></tr>'; return; }
    fold($("trades"), rows.map(function (r) {
      return "<tr><td>" + when(r.when) + "</td><td>" + r.what + '</td><td class="n">' + r.units.toLocaleString() + '</td><td class="n">' + window.compassMoney.html(r.each, { none: "—" }) +
        '</td><td class="n">' + window.compassMoney.html(r.total, { none: "—" }) + '</td><td class="muted">' + r.status + "</td></tr>";
    }), TRADES_CAP, function (n) { return n.toLocaleString() + " more trades"; }, 6);
  }
  $("filters").addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b) return;
    $("filters").querySelectorAll("button").forEach(function (x) { x.classList.remove("on"); }); b.classList.add("on");
    state.filter = b.dataset.f; renderRows();
  });

  // One press at a time (block 56, section 5; the block-55 check's Finding 10): a post that ADDS a row - a trade, a
  // recipe - pressed twice made two.  As every Command Center button since block 55: the button takes no press while
  // its post is out, none within a second of its last press, and an answer with an error (or none) lets it be pressed
  // again at once.  ``post`` returns a promise of whether the answer was a yes.
  var ONE_PRESS_MS = 1000;
  function onePress(button, post) {
    if (!button || button.disabled || Date.now() - (button.lastPressed || 0) < ONE_PRESS_MS) return;
    button.lastPressed = Date.now();
    button.disabled = true;
    post().then(function (yes) {
      button.disabled = false;
      if (!yes) button.lastPressed = 0;
    }, function () { button.disabled = false; button.lastPressed = 0; });
  }

  // record a trade the API cannot see
  var dialog = $("record"), form = $("record-form");
  // The price each, in the three boxes every screen types money in (block 12,
  // section 3b).  All three empty is "no price": used, or arrived.
  var priceEach = window.compassMoney.make({ label: "price each" });
  $("record-price").appendChild(priceEach);
  $("record-btn").addEventListener("click", function () {
    $("record-err").textContent = ""; form.reset(); window.compassMoney.show(priceEach, null); dialog.showModal();
  });
  $("record-cancel").addEventListener("click", function () { dialog.close(); });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var fd = new FormData(form), body;
    try { body = { item_id: state.id, kind: fd.get("kind"), quantity: parseInt(fd.get("quantity"), 10), unit_price: window.compassMoney.read(priceEach), when: fd.get("when") || "", note: fd.get("note") || "" }; }
    catch (err) { $("record-err").textContent = err.message; return; }
    onePress(form.querySelector('button[type="submit"]'), function () {
      return fetch("/api/ledger", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j.error) { $("record-err").textContent = j.error; return false; }
          dialog.close(); loadItem(); return true;
        });
    });
  });

  // The first door onto the watch list: beside the price tiles, where he is
  // already looking at what the thing is worth.  The form opens in place under
  // the tiles, pre-filled with the depth condition for what he holds.
  var watchButton = $("watch-this");
  if (watchButton) {
    watchButton.addEventListener("click", function () {
      if (!state.data || !window.compassMarket) return;
      var host = $("watch-form");
      if (!host) return;
      host.hidden = false;
      host.innerHTML = "";
      watchButton.disabled = true;
      window.compassMarket.openFormForItem(state.data, host, function () {
        watchButton.disabled = false;
        host.hidden = true;
      });
    });
  }

  // Two requests to the game for this one item, now.  The tiles and the book
  // come back with the second they were read; a read that did not happen keeps
  // the figures it had and says why, in place.
  var checkButton = $("check-now");
  if (checkButton) {
    checkButton.addEventListener("click", function () {
      if (!state.id) return;
      var was = checkButton.textContent;
      checkButton.textContent = "reading…";
      checkButton.disabled = true;
      fetch("/api/check-now", { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ item_id: state.id }) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          checkButton.disabled = false;
          checkButton.textContent = was;
          if (j && j.ok) { loadItem(); return; }
          $("check-note").textContent = (j && (j.problem || j.error)) || "the API did not answer";
        })
        .catch(function () {
          checkButton.disabled = false;
          checkButton.textContent = was;
          $("check-note").textContent = "the local server did not answer";
        });
    });
  }

  // The Item tab in the app bar: the search, and whatever item is open.
  $("nav-item").addEventListener("click", function () {
    showScreen(state.id ? "item" : "welcome");
    if (!state.id) searchBox.focus();
  });

  // ------------------------------------------------------------ get more --
  // The cost engine walks every road the game offers, so the server works it out
  // on its own thread; this asks again until it lands.
  var ROUTES_CAP = 5;
  function stepTree(nodes) {
    return "<ul>" + nodes.map(function (nd) {
      var amount = nd.total === null || nd.total === undefined ? '<span class="muted">cost not known</span>' : window.compassMoney.html(nd.total);
      var have = nd.have ? ' <span class="muted">(have ' + nd.have.toLocaleString() + ")</span>" : "";
      var detail = [];
      if (nd.note) detail.push(nd.note);
      if (nd.crafter) detail.push("who can do it: " + nd.crafter);
      if (nd.where) detail.push("where: " + nd.where);
      if (nd.opportunity) detail.push("uses up things of yours worth about " + window.compassMoney.words(nd.opportunity));
      if (nd.recovered) detail.push("gets back about " + window.compassMoney.words(nd.recovered));
      var wp = nd.waypoint ? " " + window.compassChip.html(nd.waypoint) : "";
      var legs = nd.children && nd.children.length ? stepTree(nd.children) : "";
      // Every leg names a thing, so every leg carries its picture (block 11,
      // section 11).  It is a cell of its own row, not a name inside a sentence.
      var mark = (nd.item_id === null || nd.item_id === undefined) ? "" : " data-item='" + nd.item_id + "'";
      return "<li><div class='leg'><span class='kind'>" + nd.label + "</span><span" + mark + ">"
        + window.compassIcon.html(nd) + nd.quantity.toLocaleString() + " \u00d7 " + nd.name + have +
        "</span><span class='amount'>" + amount + "</span></div>" +
        (detail.length ? "<div class='detail'>" + detail.join(" \u00b7 ") + wp + "</div>" : (wp ? "<div class='detail'>" + wp + "</div>" : "")) +
        (nd.blocked ? "<div class='detail blocked'>blocked: " + nd.blocked + "</div>" : "") + legs + "</li>";
    }).join("") + "</ul>";
  }
  // One listener for every waypoint code on the page, now and after any re-draw:
  // folds and step trees replace their own rows, which would lose per-button ones.
  // The chip itself is the one in chip.js, used on every screen (block 4, 3.6).
  document.addEventListener("click", function (e) {
    // Only the chips this listener is for: a screen that builds its own chip
    // hangs its own click on it and answers there (the Command Center places the
    // pin as well), and two answers to one click leave it saying "copied".
    var b = e.target.closest && e.target.closest("button.wp[data-chip]");
    if (b) window.compassChip.copy(b, b.dataset.code);
  });
  function toggleSteps(button, holder, nodes) {
    button.hidden = !nodes || !nodes.length;
    holder.hidden = true; button.textContent = "show the steps";
    button.onclick = function () {
      if (holder.hidden) {
        holder.innerHTML = stepTree(nodes); window.compassMoney.coinsIn(holder);
        holder.hidden = false; button.textContent = "hide the steps";
      }
      else { holder.hidden = true; button.textContent = "show the steps"; }
    };
  }
  function working(text) {
    $("g-working").hidden = false; $("g-answers").hidden = true; $("g-working").textContent = text;
  }
  // The same for Get more (block 56, section 2): asked again after the recipe form's save and on a quantity typed.
  var getMoreAsked = 0;
  function loadGetMore() {
    if (!state.id) return;
    var mine = ++getMoreAsked;
    api("/api/item/" + state.id + "/getmore" + (state.getQty === null ? "" : "?qty=" + state.getQty)).then(function (g) {
      if (mine !== getMoreAsked) return;           // a newer ask was made since: its answer is the one drawn
      if (g.error === "loading") { setTimeout(loadGetMore, 1200); return; }
      if (g.error) { working(g.error); return; }
      if (g.working) {
        if ($("g-answers").hidden) working($("g-working").textContent ||
          "Working out the routes. This walks every way the game offers, so it can take a few seconds.");
        setTimeout(loadGetMore, 1200); return;
      }
      // An answer worked out from older prices is shown with its age while the
      // newer one is worked out behind it: a figure that says how old it is beats
      // an empty panel.
      if (g.working_on_newer) { setTimeout(loadGetMore, 4000); }
      renderGetMore(g);
    });
  }
  // The engine's own phrasings, in his words (block 11, sections 7 and 8).
  function plainly(said) {
    return String(said || "")
      .replace(/\((\d[\d,]*) recorded (openings|salvages|forges|attempts)\)/i,
               "drop rates from the wiki's drop research: $1 $2 recorded by players, not by you")
      .replace(/\bthe wiki says:\s*/ig, "")
      .replace(/\(the wiki's recipe box\)/ig, "")
      .replace(/\bdaily limits make it at least ([\d,]+) day\(s\)/i,
               "one a day, so at least $1 days")
      .replace(/\bdaily-limited: ([\d,]+) craft\(s\), one per day/i,
               "one craft a day, so at least $1 days")
      .replace(/\s{2,}/g, " ").trim();
  }

  function renderGetMore(g) {
    $("g-working").hidden = true; $("g-answers").hidden = false;
    state.getQty = g.quantity;
    if (document.activeElement !== $("g-qty")) $("g-qty").value = g.quantity;
    var c = g.cheapest;
    // Only the one lookup may say Compass does not know (block 11, section 1):
    // where it has ways on record, the box says them instead of "no known way".
    var nothingPriced = (c.true_cost === null || c.true_cost === undefined);
    $("g-cheap").innerHTML = nothingPriced
      ? '<span class="muted">' + ((c.known_ways && c.known_ways.length) ? "no price on record" : "no way on record") + "</span>"
      : (c.pays_for_itself ? '<span class="up">' + window.compassMoney.html(c.true_cost) + "</span>" : window.compassMoney.html(c.true_cost));
    var said = c.recipe || plainly(c.describe);
    var sub = c.label + (said ? " \u2014 " + said : "");
    // What he asked for: the box is the cheapest he can finish TODAY, and it
    // says so when a cheaper road exists that the game rations (his decision,
    // 20 September).
    if (c.instead_of) {
      sub += " \u00b7 the cheapest you can finish today; " + (c.instead_of.label || "another way")
           + " comes to " + window.compassMoney.words(c.instead_of.cost) + " but the game rations it into "
           + c.instead_of.days.toLocaleString() + " days - it is in the table below";
    }
    if (nothingPriced && c.known_ways && c.known_ways.length) {
      sub = "ways on record: " + c.known_ways.join("; ");
    }
    if (c.gold !== null && c.gold !== undefined && c.gold !== c.true_cost) sub += " \u00b7 " + window.compassMoney.words(c.gold) + " in gold";
    if (c.opportunity) sub += ", " + window.compassMoney.words(c.opportunity) + " of yours used up";
    if (c.recovered) sub += ", " + window.compassMoney.words(c.recovered) + " back";
    if (c.craft_minutes) sub += " \u00b7 about " + c.craft_minutes + " minutes of crafting";
    if (c.gated_days) sub += " \u00b7 daily limits make it at least " + window.compassMoney.counted(c.gated_days, "day") + ", set by " + c.gated_by;
    sub += " \u00b7 " + c.source;
    if (c.blocked) sub += " \u00b7 blocked: " + c.blocked;
    if (g.worked_out_at) sub += " \u00b7 worked out " + when(g.worked_out_at) + (g.working_on_newer ? ", newer prices being worked through" : "");
    $("g-cheap-sub").textContent = sub;
    toggleSteps($("g-cheap-steps"), $("g-cheap-tree"), c.steps);
    var f = g.fastest;
    if (f.same) {
      $("g-fast").innerHTML = '<span class="muted">same route</span>';
      $("g-fast-sub").textContent = "nothing known beats the cheapest on time";
      $("g-fast-steps").hidden = true; $("g-fast-tree").hidden = true;
    } else {
      var extra = !f.extra ? "no extra cost" : (f.extra > 0 ? window.compassMoney.words(f.extra) + " more" : window.compassMoney.words(-f.extra) + " less");
      $("g-fast").innerHTML = f.label + ' <span class="muted">\u00b7</span> ' + f.time;
      $("g-fast-sub").textContent = extra + (f.describe ? " \u2014 " + f.describe : "");
      toggleSteps($("g-fast-steps"), $("g-fast-tree"), f.steps);
    }
    $("g-others-head").textContent = "Other ways, for " + g.quantity.toLocaleString();
    // What the box is and what its colours mean, on the screen rather than in
    // somebody's head (block 11, section 8, his items 10d and 10f).
    var sub = $("g-others-sub");
    if (sub) {
      sub.textContent = "cheapest first \u00b7 the cost counts the gold you pay and the worth of "
                      + "what you would use up \u00b7 red = you cannot do it now, or it would lose "
                      + "money; the row says which";
    }
    // When the owner came here from a plan, every way carries a button that
    // sends that way back to the plan as his choice.
    var plan = fromPlan();
    var rows = g.others.map(function (r, i) {
      var cost = (r.true_cost === null || r.true_cost === undefined) ? '<span class="muted">cost not known</span>' : window.compassMoney.html(r.true_cost);
      var wp = r.waypoint ? " " + window.compassChip.html(r.waypoint) : "";
      var use = plan ? "<td class='n'><button type='button' class='btnish use-for' data-way='" + i + "'>" +
        (plan.chosenKey === routeKey(r) ? "✓ used for " + esc(plan.project) : "use for " + esc(plan.project)) + "</button></td>" : "";
      // Plain words, and the days where the game rations it: "one a day, so at
      // least 354 days" rather than "daily limits make it at least 354 day(s)".
      var said = r.recipe || plainly(r.describe || r.name);
      var note = plainly(r.note || "");
      if (r.days > 1 && note.indexOf("day") < 0) {
        note = note ? note + " \u00b7 one a day, so at least " + r.days.toLocaleString() + " days"
                    : "one a day, so at least " + r.days.toLocaleString() + " days";
      }
      if (r.true_cost !== null && r.true_cost !== undefined && r.true_cost < 0) {
        note = "pays for itself: what comes back is worth more than it costs, about "
             + window.compassMoney.words(-r.true_cost) + " ahead" + (note ? " \u00b7 " + note : "");
      }
      // The picture of what this way names, by the one shared icon; none keeps
      // the place, so the lines stay in a column (block 12, section 5a).
      var pic = window.compassIcon.html(r.thing || {}) || "<span class='nopic' aria-hidden='true'></span>";
      return "<tr" + (r.blocked || r.losing ? " class='stopped'" : "") + "><td class='what'>" + r.label + "</td><td><div class='describe'>" +
        pic + said + wp + "</div><div class='rnote'>" + note + "</div></td><td class='n'>" + cost + "</td>" + use + "</tr>";
    });
    state.ways = g.others;
    renderWays(g);
    window.compassMoney.coinsIn($("item"));
    if (!rows.length) { $("g-others").innerHTML = "<tr><td class='empty'>no other way is known</td></tr>"; return; }
    fold($("g-others"), rows, ROUTES_CAP, function (n) { return n.toLocaleString() + " more ways"; }, 3);
  }

  // ------------------------------------ a recipe the data does not have ----
  // The third way of knowing how something is made: the owner says so.  The
  // form opens in place under the line that counts the ways - never a pop-up,
  // which would cover the very thing he is reading the recipe from - and
  // nothing in it is typed free: every item and the place come off a list.
  function node(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function picker(mount, opts) {
    mount.innerHTML = "";
    var box = node("input", "field" + (opts.wide ? " wide" : ""));
    box.type = "search";
    box.placeholder = opts.placeholder;
    box.setAttribute("aria-label", opts.placeholder);
    var list = node("div", "picklist");
    list.hidden = true;
    mount.appendChild(box);
    mount.appendChild(list);
    var chosen = null, timer = null;
    function shut() { list.hidden = true; list.innerHTML = ""; }
    function look() {
      var typed = box.value.trim();
      if (typed.length < 2) { shut(); return; }
      opts.search(typed).then(function (options) {
        list.innerHTML = "";
        if (!options.length) list.appendChild(node("div", "pickrow muted", "nothing on the list matches that"));
        options.slice(0, 12).forEach(function (o) {
          var row = node("button", "pickrow");
          row.type = "button";
          row.appendChild(node("span", "label", o.label));
          if (o.note) row.appendChild(node("span", "note", o.note));
          function pick(e) {
            // On mousedown, not click: the input loses focus first, and the
            // blur that closes the list would otherwise take the row out from
            // under the pointer before the click landed.  The click handler
            // stays for the keyboard, where there is no mousedown at all.
            if (e && e.preventDefault) e.preventDefault();
            chosen = o.value;
            box.value = o.label;
            shut();
          }
          row.addEventListener("mousedown", pick);
          row.addEventListener("click", pick);
          list.appendChild(row);
        });
        list.hidden = false;
      });
    }
    // Typing over a pick throws it away: what is saved is only ever what was
    // picked, so an item that is not on the list cannot reach the file.
    box.addEventListener("input", function () { chosen = null; clearTimeout(timer); timer = setTimeout(look, 200); });
    box.addEventListener("keydown", function (e) {
      if (e.key === "Escape") shut();
      if (e.key === "Enter") { e.preventDefault(); clearTimeout(timer); look(); }
    });
    box.addEventListener("blur", function () { setTimeout(shut, 160); });
    return {
      value: function () { return chosen; },
      set: function (value, label) { chosen = value; box.value = label; },
      focus: function () { box.focus(); }
    };
  }

  function itemOptions(typed) {
    return api("/api/search?q=" + encodeURIComponent(typed)).then(function (r) {
      return (r.matches || []).map(function (m) {
        return { label: m.name, note: [m.rarity, m.type].filter(Boolean).join(" "),
                 value: { id: m.id, name: m.name } };
      });
    });
  }

  // What can go INTO a recipe: the items, and the wallet's currencies beside
  // them, because 35,000 Karma is an ingredient like any other (block 11,
  // section 10).  The currencies come first: there are only ever one or two,
  // and the list is cut at twelve.
  function ingredientOptions(typed) {
    return api("/api/search?q=" + encodeURIComponent(typed)).then(function (r) {
      var out = (r.currencies || []).map(function (c) {
        var note = "wallet currency";
        if (c.held) note += " \u00b7 you have " + c.held.toLocaleString();
        return { label: c.name, note: note, value: { currency_id: c.id, name: c.name } };
      });
      (r.matches || []).forEach(function (m) {
        out.push({ label: m.name, note: [m.rarity, m.type].filter(Boolean).join(" "),
                   value: { id: m.id, name: m.name } });
      });
      return out;
    });
  }

  // One input row's answer, in the shape /api/recipes takes: an item or a
  // currency, never both.
  function anIngredient(picked, howMany) {
    var many = Math.max(1, parseInt(howMany || "1", 10));
    return picked.currency_id ? { currency_id: picked.currency_id, quantity: many }
                              : { item_id: picked.id, quantity: many };
  }

  function whereOptions(typed) {
    return api("/api/recipes/where?q=" + encodeURIComponent(typed)).then(function (r) {
      var out = (r.places || []).map(function (p) {
        return { label: p, note: p === "Mystic Forge" ? "" : "crafting discipline", value: p };
      });
      (r.vendors || []).forEach(function (v) { out.push({ label: v, note: "vendor", value: v }); });
      return out;
    });
  }

  var recipeForm = { out: null, where: null, inputs: [] };

  function addInputRow() {
    var row = node("div", "frow");
    row.appendChild(node("label", null, recipeForm.inputs.length ? "" : "From"));
    var mount = node("span", "pickwrap");
    row.appendChild(mount);
    var qty = node("input", "qty");
    qty.type = "number"; qty.min = "1"; qty.step = "1"; qty.value = "1";
    qty.setAttribute("aria-label", "how many");
    row.appendChild(qty);
    $("rf-inputs").appendChild(row);
    recipeForm.inputs.push({ pick: picker(mount, { placeholder: "search an item or a currency",
                                                  search: ingredientOptions }),
                             qty: qty });
  }

  function openRecipeForm() {
    recipeForm = { out: null, where: null, inputs: [] };
    $("rf-inputs").innerHTML = "";
    $("rf-err").textContent = "";
    $("rf-out-qty").value = "1";
    recipeForm.out = picker($("rf-out"), { placeholder: "search", search: itemOptions });
    // This tab is already about one item, so that is what the recipe makes
    // until he says otherwise - picked, not typed.
    if (state.data && state.data.item) recipeForm.out.set({ id: state.data.item.id, name: state.data.item.name },
                                                          state.data.item.name);
    recipeForm.where = picker($("rf-where"), { placeholder: "Mystic Forge, a crafting discipline, or a vendor's name",
                                              search: whereOptions, wide: true });
    addInputRow();
    $("g-recipe").hidden = false;
    recipeForm.inputs[0].pick.focus();
  }

  function renderWays(g) {
    var mount = $("g-more-ways");
    mount.innerHTML = "";
    var count = g.ways_on_record || 0;
    mount.appendChild(node("span", null, count.toLocaleString() + (count === 1 ? " way" : " ways") + " on record."));
    var link = node("button", "linkish", "record a way the data does not have");
    link.type = "button";
    link.title = "tell Compass how this is made, when the wiki and the addon database do not know";
    link.addEventListener("click", function () {
      if ($("g-recipe").hidden) openRecipeForm(); else $("g-recipe").hidden = true;
    });
    mount.appendChild(link);
  }

  $("rf-add").addEventListener("click", addInputRow);
  $("rf-cancel").addEventListener("click", function () { $("g-recipe").hidden = true; });
  $("rf-save").addEventListener("click", function () {
    var made = recipeForm.out && recipeForm.out.value();
    var where = recipeForm.where && recipeForm.where.value();
    var inputs = [];
    recipeForm.inputs.forEach(function (row) {
      var picked = row.pick.value();
      if (picked) inputs.push(anIngredient(picked, row.qty.value));
    });
    if (!made) { $("rf-err").textContent = "pick what it makes from the list"; return; }
    if (!inputs.length) { $("rf-err").textContent = "pick at least one input from the list"; return; }
    if (!where) { $("rf-err").textContent = "pick where it is made from the list"; return; }
    $("rf-err").textContent = "";
    onePress($("rf-save"), function () {
      return fetch("/api/recipes", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ output_item_id: made.id,
                               output_count: Math.max(1, parseInt($("rf-out-qty").value || "1", 10)),
                               inputs: inputs, where: where }) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j.error) { $("rf-err").textContent = j.error; return false; }
          $("g-recipe").hidden = true;
          working("Working out the routes again with your recipe.");
          loadGetMore();
          return true;
        });
    });
  });
  $("g-qty").addEventListener("change", function () {
    state.getQty = Math.max(1, parseInt($("g-qty").value || "1", 10));
    working("Working out the routes for " + state.getQty.toLocaleString() + ". This walks every way the game offers, so it can take a few seconds.");
    loadGetMore();
  });

  // ------------------------------------------- came here from a plan ------
  function esc(t) { return String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;"); }
  function routeKey(r) { return (r.label || "") + "|" + (r.describe || r.name || ""); }
  function fromPlan() {
    // Only the item it is about: the same rule the band follows.
    var mine = planContext(state.id);
    if (!mine) return null;
    if (state.data && state.data.projects && state.data.projects.indexOf(mine.project) < 0) return null;
    return { project: mine.project, step: mine.step || "", need: mine.need || "",
             chosenKey: state.chosenKey };
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("button.use-for") : null;
    if (!b) return;
    var plan = fromPlan();
    var way = (state.ways || [])[parseInt(b.dataset.way, 10)];
    if (!plan || !way) return;
    fetch("/api/projects/chose", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: plan.project, step: plan.step || (state.data && state.data.item.name),
        route: { key: routeKey(way), kind: (way.label || "").toLowerCase(), text: way.describe || way.name,
                 cost: way.true_cost === null || way.true_cost === undefined ? "not priced" : window.compassMoney.words(way.true_cost),
                 copper: way.true_cost, time: way.time || "", note: way.note || "" } })
    }).then(function () {
      state.chosenKey = routeKey(way);
      // The other buttons go back to their unchosen wording: one way is used.
      document.querySelectorAll("button.use-for").forEach(function (other) {
        other.textContent = "use for " + plan.project;
      });
      b.textContent = "✓ used for " + plan.project;
    });
  });

  // --------------------------------------------------------------- tabs --
  $("tabbar").addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b) return;
    $("tabbar").querySelectorAll("button").forEach(function (x) { x.classList.remove("on"); }); b.classList.add("on");
    state.tab = b.dataset.tab;
    document.querySelectorAll(".tab").forEach(function (s) { s.hidden = s.dataset.tab !== state.tab; });
    if (state.tab === "item-prices" && state.data) loadHistory();
    if (state.tab === "getmore" && state.data) loadGetMore();
  });

  // ------------------------------------------------- the game has updated --
  // "The game updated on Tuesday. Loading what's new: items done, maps done,
  // achievements 3 of 5."  On the page, never a pop-up: a pop-up has to be
  // dismissed before he can read the screen it is covering, and this is not a
  // question - it is the app saying what it is doing.
  function showGameUpdate(said, failed) {
    var band = $("game-update");
    if (!band) return;
    // A check that could not run is not the same thing as "nothing has
    // changed", and it says so rather than leaving the band empty.
    var words = said || failed || "";
    band.textContent = words;
    band.classList.toggle("warn", !said && !!failed);
    band.hidden = !words;
  }

  // ------------------------------------ a forge Compass saw on the account --
  // "Conflux appeared, and a Gift of the World ... left. Did you forge Conflux
  // from these?"  The same band, with two answers: ten minutes can hold two
  // actions, so Compass asks rather than writing the recipe down itself.  One
  // band at a time; it stays until he answers it.
  function showForgeQuestion(q) {
    var band = $("forge-ask");
    if (!band) return;
    band.innerHTML = "";
    band.hidden = !q;
    if (!q) return;
    band.appendChild(node("span", "lead", q.lead));
    var text = node("div", "text", q.words);
    text.appendChild(node("div", "sub", q.sub));
    band.appendChild(text);
    function say(yes, recipe, answer) {
      fetch("/api/forge-seen", { method: "POST", headers: { "Content-Type": "application/json" },
                                 body: JSON.stringify({ id: q.id, yes: yes, answer: answer || (yes ? "yes" : "no"),
                                                        recipe: recipe || null }) })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j.error) { text.appendChild(node("div", "sub", j.error)); return; }
          showForgeQuestion(j.question);
          // A yes is a new recipe: every plan and every route answer changes.
          if (yes) {
            if (state.id) loadItem();
            if (window.compassProjects) window.compassProjects.reload();
            if (window.compassCommand) window.compassCommand.reload();
          }
        });
    }
    var yes = node("button", "btn", q.yes);
    yes.type = "button";
    // Yes does not record anything: it opens the recipe with what was seen
    // filled in, for him to confirm or correct.  Nothing is written until he
    // saves it, and Cancel leaves the question where it was.
    yes.addEventListener("click", function () { openSeenForm(band, q, say); });
    var no = node("button", "btn quiet", q.no);
    no.type = "button";
    // A No is about the ITEM: Compass never asks about this one again (block
    // 11, section 10).
    no.addEventListener("click", function () { say(false, null, "another-way"); });
    var later = node("button", "btn quiet", q.later || "Later");
    later.type = "button";
    // And Later is not an answer: it hides the band while he plays, and the
    // question comes back the next time Compass opens.
    later.addEventListener("click", function () { say(false, null, "later"); });
    band.appendChild(yes);
    band.appendChild(no);
    band.appendChild(later);
    // What the three buttons do, under the question in its own column: beside
    // the buttons it pushed them off the band's one strip (block 19, section 6).
    if (q.what_they_do) text.appendChild(node("div", "sub", q.what_they_do));
  }

  // The recipe form, under the band, filled in with the forge Compass saw.
  function openSeenForm(band, q, say) {
    var already = band.nextSibling;
    if (already && already.classList && already.classList.contains("recipeform")) {
      already.parentNode.removeChild(already);
    }
    var form = node("div", "recipeform seen");
    form.appendChild(node("h3", null, "Record a recipe the data does not have"));

    function row(label) {
      var line = node("div", "frow");
      line.appendChild(node("label", null, label || ""));
      return line;
    }
    var made = row("Makes");
    var madeMount = node("span", "pickwrap");
    made.appendChild(madeMount);
    var madeQty = node("input", "qty");
    madeQty.type = "number"; madeQty.min = "1"; madeQty.step = "1"; madeQty.value = "1";
    madeQty.setAttribute("aria-label", "how many it makes");
    made.appendChild(madeQty);
    form.appendChild(made);
    var output = picker(madeMount, { placeholder: "search", search: itemOptions });
    output.set({ id: q.item_id, name: q.item }, q.item);

    var inputs = [];
    var rows = node("div", null);
    form.appendChild(rows);
    function addInput(prefill) {
      var line = row(inputs.length ? "" : "From");
      var mount = node("span", "pickwrap");
      line.appendChild(mount);
      var qty = node("input", "qty");
      qty.type = "number"; qty.min = "1"; qty.step = "1";
      qty.value = String((prefill && prefill.quantity) || 1);
      qty.setAttribute("aria-label", "how many");
      line.appendChild(qty);
      var pick = picker(mount, { placeholder: "search an item or a currency",
                                 search: ingredientOptions });
      if (prefill) pick.set({ id: prefill.item_id, name: prefill.name }, prefill.name);
      var entry = { pick: pick, qty: qty, line: line };
      line.appendChild(clickable("linkish", "remove", function () {
        inputs = inputs.filter(function (other) { return other !== entry; });
        if (line.parentNode) line.parentNode.removeChild(line);
      }, "take this one out of the recipe"));
      inputs.push(entry);
      rows.appendChild(line);
    }
    (q.left || []).forEach(addInput);
    if (!inputs.length) addInput(null);

    var more = row("");
    more.appendChild(clickable("addrow", "+ another input", function () { addInput(null); }));
    form.appendChild(more);

    var whereRow = row("Where");
    var whereMount = node("span", "pickwrap wide");
    whereRow.appendChild(whereMount);
    form.appendChild(whereRow);
    var where = picker(whereMount, { placeholder: "Mystic Forge, a crafting discipline, or a vendor's name",
                                     search: whereOptions, wide: true });
    where.set("Mystic Forge", "Mystic Forge");

    var err = node("div", "err");
    form.appendChild(err);
    var buttons = node("div", "btns");
    buttons.appendChild(clickable("btn", "Save: you told me", function () {
      var out = output.value();
      var place = where.value();
      var said = [];
      inputs.forEach(function (entry) {
        var picked = entry.pick.value();
        if (picked) said.push(anIngredient(picked, entry.qty.value));
      });
      if (!out) { err.textContent = "pick what it makes from the list"; return; }
      if (!said.length) { err.textContent = "pick at least one input from the list"; return; }
      if (!place) { err.textContent = "pick where it is made from the list"; return; }
      if (form.parentNode) form.parentNode.removeChild(form);
      say(true, { output_item_id: out.id, output_count: Math.max(1, parseInt(madeQty.value || "1", 10)),
                  inputs: said, where: place });
    }));
    buttons.appendChild(clickable("btn quiet", "Cancel", function () {
      if (form.parentNode) form.parentNode.removeChild(form);
    }, "leave the question where it is"));
    form.appendChild(buttons);
    band.parentNode.insertBefore(form, band.nextSibling);
  }

  function clickable(cls, text, onClick, title) {
    var b = node("button", cls, text);
    b.type = "button";
    if (title) b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }

  // --------------------------------------------- start, and keep updating --
  //: What the screens are drawn with: a screen is never opened without them - a
  //: missing money.js drew the Drops tab's filter row and nothing under it (the
  //: check of block 25), and a missing app.js left "starting" for good.
  var NEEDED = { compassChip: "chip.js", compassIcon: "icon.js", compassFold: "fold.js", compassHover: "hover.js",
                 compassSearch: "search.js", compassMoney: "money.js", compassCountdown: "countdown.js",
                 compassMarket: "market.js", compassGemStore: "gemstore.js", compassDrops: "drops.js",
                 compassAlerts: "alerts.js", compassProjects: "projects.js", compassMap: "map.js",
                 compassCommand: "command.js", compassToken: "token.js" };

  function missingModules() {
    return Object.keys(NEEDED).filter(function (name) { return !window[name]; })
      .map(function (name) { return NEEDED[name]; });
  }

  function boot() {
    var m = location.pathname.match(/^\/item\/(\d+)/);
    var missing = missingModules();
    if (missing.length) {
      // Never the half tab: "Loading your data", and what it is waiting for.
      stillLoading("waiting for " + missing.join(", "));
      setTimeout(boot, 1000);
      return;
    }
    api("/api/status").then(function (s) {
      state.loadedAt = s.loaded_at;
      showGameUpdate(s.game_update, s.build_check_failed);
      showForgeQuestion(s.forge_question);
      if (!s.loaded) { stillLoading(s.error || s.stage); setTimeout(boot, 1000); return; }
      state.up = true;
      // Opened by its address - what "compass window <item>" and a reload do.  The
      // page starts on "Loading your data" with no screen marked as shown, and a
      // late render only takes over the item or loading screen, so it stayed on
      // "starting" for good.  Say which item is opening, and the render takes it.
      // The address keeps its plan context when the context is this item's: the
      // plan sends him to /item/<id>?for=<project>, and dropping the query on
      // the way in threw that away (block 10, section 4).
      if (m) { state.id = parseInt(m[1], 10);
               history.replaceState({ id: state.id }, "",
                                    location.pathname + (planContext(state.id) ? location.search : ""));
               showLoading("opening item " + state.id); loadItem(); }
      else if (location.pathname.indexOf("/projects") === 0) { /* Projects opens itself */ }
      // The Market, Gem store, Drops and Settings tabs, and the Item tab with
      // nothing open: a reload lands where he was (block 13, sections 1d and 6a).
      else if (openByAddress(location.pathname)) { /* opened by its own module */ }
      // The app opens on the Command Center: it is the screen that answers the
      // question he has when he sits down.
      else if (window.compassCommand) { window.compassCommand.open(); }
      else { showScreen("welcome"); searchBox.focus(); }
    }).catch(function () { stillLoading("waiting for the local server"); setTimeout(boot, 1000); });
  }

  // A tab pressed while "Loading your data" is up stays pressed (block 26, section 7):
  // the page asked the window every second whether it had loaded and put "Loading
  // your data" back each time, so a pressed tab was taken back until the load - 6 to
  // 16 s on the check's windows.  Now the press is remembered, the loading words only
  // change their stage under it, and the load opens the tab his press showed (its
  // address is the one boot opens).
  function stillLoading(text) {
    if (state.pressed && whichScreen() !== "loading") { $("stage").textContent = text || ""; return; }
    showLoading(text);
  }
  document.querySelector("nav.top .nav").addEventListener("click", function (e) {
    var button = e.target && e.target.closest ? e.target.closest("button") : null;
    if (button && !state.up) state.pressed = button.id;
  }, true);
  // Only once every script on the page has run: the status can come back
  // before command.js has, and the page then took the Command Center for
  // missing and opened on the welcome screen (seen during block 12).  The page's
  // files are put on the page one after another and asked for again when one
  // does not arrive (block 26, section 1): compassPage says when they are all in.
  if (window.compassPage && window.compassPage.whenUp) window.compassPage.whenUp(boot);
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
  // His first click or key in the window (block 16, section 7): a window the
  // logon task opened counts nothing as looked at before it.  Said once; a
  // window he opened himself was never waiting, and the server says so.
  function hereAtLast() {
    document.removeEventListener("pointerdown", hereAtLast, true);
    document.removeEventListener("keydown", hereAtLast, true);
    fetch("/api/here", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .catch(function () {});
  }
  document.addEventListener("pointerdown", hereAtLast, true);
  document.addEventListener("keydown", hereAtLast, true);
  setInterval(function () {
    api("/api/status").then(function (s) {
      showGameUpdate(s.game_update, s.build_check_failed);
      showForgeQuestion(s.forge_question);
      if (s.loaded && s.loaded_at !== state.loadedAt) { state.loadedAt = s.loaded_at; if (state.id) loadItem(); }
    }).catch(function () {});
  }, 30000);
})();
