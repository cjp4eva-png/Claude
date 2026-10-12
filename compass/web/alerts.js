/* The drop alerts: the Settings section, and the band on every screen.

   Five rules, each on or off on its own, each with its own threshold and its
   own sound.  They are not tiers - the number beside one is a label.  Every
   word comes down in the payload.

   His watches live here too since block 34 (section 4): the Settings tab's
   Watches section under the five rules, and a met watch's sound, played once
   by the same player as the alerts' when the band's answer names one. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, band: null, played: "", timer: null, open: false, seq: -1, audio: null,
                refused: "", watchPlayed: "", watchRefused: "",
                // The newest judging of today the held question has heard of (block 28, 6).
                judged: -1 };

  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) { return r.json(); });
  }
  function post(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify(body || {}) }).then(function (r) { return r.json(); });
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
  // Every amount is the one shared display, compass/web/money.js: coins, or
  // "not priced" where nothing priced the thing (block 14, section 3).
  function worth(copper, cls) {
    var held = el("span", cls);
    held.appendChild(window.compassMoney.coins(copper, { none: "not priced" }));
    return held;
  }
  // --------------------------------------------------------------- the band --
  function renderBand(b) {
    var box = $("alert-band");
    if (!box) return;
    state.band = b;
    box.innerHTML = "";
    if (!b) { box.hidden = true; return; }
    box.hidden = false;
    box.appendChild(el("span", "lbl", b.label));
    // The name and "who · when" are what give way when the band is wider than its row
    // (block 27, section 3): never the label, the worth or the two buttons.
    var name = el("span", "bandname r-" + (b.rarity || "Basic").toLowerCase() + "-text", b.name);
    box.appendChild(name);
    // The one shared control, in front of the name (block 11, section 11).
    window.compassIcon.beside(name, b);
    if (b.quantity > 1) box.appendChild(el("span", "muted", "x" + b.quantity.toLocaleString()));
    box.appendChild(worth(b.worth, "coin"));
    box.appendChild(el("span", "bandwho muted", b.who + " · " + b.when));
    if (b.more) {
      var fold = clicky("linkish", b.more + " ▾", function () { showMore(box, b, fold); },
                        "the day's other alerts");
      box.appendChild(fold);
    }
    box.appendChild(el("span", "spacer"));
    box.appendChild(clicky("btnish", b.dismiss, function () {
      post("/api/alerts/dismiss", { key: b.key }).then(function () { renderBand(null); });
    }, "take this band down"));
    // The sound, once per alert: the band staying up is what keeps it in front
    // of him, not the noise repeating.
    if (b.sound && state.played !== b.key) {
      state.played = b.key;
      play(b.sound);
    }
  }

  // The alerts' one player.  A louder one interrupts (block 17, section 6): the
  // sound still playing stops, and the new one plays.  A met watch plays here too
  // (block 34, section 4).
  function play(sound) {
    if (state.audio) { try { state.audio.pause(); } catch (e) { /* already done */ } }
    try {
      var audio = new Audio("/api/alert-sound/" + encodeURIComponent(sound));
      state.audio = audio;
      audio.play().catch(function () { /* a window with no sound is not a fault */ });
    } catch (e) { /* likewise */ }
  }

  // A watch that has just turned met, named by the band's answer once: its sound,
  // once (block 34, section 4).
  function watchSound(w) {
    if (!w || !w.sound || state.watchPlayed === w.key) return;
    state.watchPlayed = w.key;
    play(w.sound);
  }

  function showMore(box, b, fold) {
    if (box.querySelector(".bandmore")) { box.removeChild(box.querySelector(".bandmore")); return; }
    var more = el("div", "bandmore");
    (b.others || []).forEach(function (o) {
      var line = el("div", "bandrow");
      line.appendChild(el("span", "lbl", "Alert " + o.rule));
      var named = el("span", "r-" + (o.rarity || "Basic").toLowerCase() + "-text", o.name);
      line.appendChild(named);
      window.compassIcon.beside(named, o);
      line.appendChild(worth(o.worth, "coin"));
      line.appendChild(el("span", "muted", o.who));
      more.appendChild(line);
    });
    box.appendChild(more);
    window.compassMoney.coinsIn(more);
  }

  function checkBand() {
    return api("/api/band").then(function (r) { renderBand(r.band); watchSound(r.watch_sound); },
                                 function () { /* later */ });
  }

  // Heard at once (block 17, section 6): the window holds this question open
  // until a drop lands on this PC, and then the band and the Drops tab's live
  // feed are told at once - no NAS between.  A quiet 25 seconds only asks again.
  // Today judged again behind the screen wakes it too (block 28, section 6): the
  // Drops tab is told, and the band stays as it is.
  var LANDING_PACE_MS = 1000;

  function waitForHeard() {
    var asked = Date.now();
    fetch("/api/heard?after=" + state.seq + "&judged=" + state.judged, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (r) {
        // An answer without the counter is no answer: ask again in a while,
        // never at once, so the page can never spin on it.
        if (!r || typeof r.seq !== "number") { window.setTimeout(waitForHeard, 30000); return; }
        var first = state.seq < 0;
        state.seq = r.seq;
        var judged = typeof r.today_judged === "number" ? r.today_judged : state.judged;
        var rejudged = judged > state.judged;
        state.judged = judged;
        if (r.landed && !first) {
          renderBand(r.band);
          // The append answer carries today's judging as well.
          if (window.compassDrops && window.compassDrops.landedNow) window.compassDrops.landedNow();
        } else if (rejudged && !first) {
          if (window.compassDrops && window.compassDrops.judgedNow) window.compassDrops.judgedNow(judged);
        }
        // The window holds a quiet question open for its 25 seconds; one that
        // came back at once with nothing at all is asked again after a pause - never
        // one that carried a landing or a new judging of today (block 29, section 4:
        // a re-judge in the middle of a burst kept the page deaf for 5 s).
        var quick = !r.landed && !rejudged && (Date.now() - asked) < 1000;
        // Drops landing take a beat between two questions (block 29, section 4): under his
        // festival hour the page asked again at once after every answer, hundreds a second,
        // each one bringing an append question - now the band and the tab are told at most
        // about once a second, and the next question takes everything since.
        var paced = r.landed && !first && (Date.now() - asked) < LANDING_PACE_MS;
        window.setTimeout(waitForHeard, quick && !first ? 5000 : paced ? LANDING_PACE_MS : 0);
      }, function () { window.setTimeout(waitForHeard, 5000); });
  }

  // ----------------------------------------------------------- the settings --
  // Start Compass when Windows starts (block 16, section 7): one switch for
  // this PC, and the command Windows holds for it while it is on.
  function renderLogon(d) {
    var box = $("set-logon");
    if (!box || !d.logon) return;
    box.innerHTML = "";
    var row = el("label", "alertrow logonrow");
    var onoff = el("input");
    onoff.type = "checkbox";
    onoff.checked = !!d.logon.on;
    onoff.addEventListener("change", function () {
      onoff.disabled = true;
      post("/api/logon", { on: onoff.checked }).then(function (r) {
        if (r && r.problem) { d.logon.problem = r.problem; }
        return load();
      }, function () { onoff.disabled = false; });
    });
    row.appendChild(onoff);
    row.appendChild(el("span", "lbl", d.logon.switch));
    box.appendChild(row);
    if (d.logon.command) box.appendChild(el("div", "logoncmd", d.logon.command));
    if (d.logon.problem) box.appendChild(el("div", "unconf", d.logon.problem));
  }

  // Your API key and your DRF token (block 18, section 5): two rows in the
  // panel's own shape.  The box empties on save; the value is never shown again -
  // the state line names the key's last four characters and nothing of the token.
  var keyProblems = {};
  function renderKeys(d) {
    var box = $("set-keys");
    if (!box || !d.keys) return;
    $("set-keys-title").textContent = d.keys.title;
    $("set-keys-sub").textContent = d.keys.subline;
    box.innerHTML = "";
    d.keys.rows.forEach(function (row) {
      var line = el("div", "alertrow keyrow");
      line.appendChild(el("span", "lbl", row.label));
      var input = el("input", "keybox");
      input.type = "password";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.placeholder = row.placeholder;
      input.setAttribute("aria-label", row.label);
      line.appendChild(input);
      var save = clicky("btnish", d.keys.save, function () {
        var value = input.value;
        input.value = "";
        save.disabled = true;
        post("/api/" + row.which, { value: value }).then(function (r) {
          keyProblems[row.which] = (r && !r.ok && r.problem) ? r.problem : "";
          return load();
        }, function () { save.disabled = false; });
      }, "keep it in this PC's config.local.json");
      line.appendChild(save);
      box.appendChild(line);
      box.appendChild(el("div", "logoncmd keystate", row.state));
      if (keyProblems[row.which]) box.appendChild(el("div", "unconf keystate", keyProblems[row.which]));
    });
  }

  function renderSettings(d) {
    state.data = d;
    renderLogon(d);
    renderKeys(d);
    $("set-alerts-title").textContent = d.alerts.title;
    $("set-alerts-sub").textContent = d.alerts.subline;
    var body = $("set-alerts");
    body.innerHTML = "";
    d.alerts.rules.forEach(function (rule) {
      var row = el("div", "alertrow");
      row.appendChild(el("span", "lbl", rule.label));
      var onoff = el("input");
      onoff.type = "checkbox";
      onoff.checked = rule.on;
      onoff.setAttribute("aria-label", rule.label + " on");
      onoff.addEventListener("change", function () {
        saved(post("/api/alerts", { number: rule.number, on: onoff.checked }), d);
      });
      row.appendChild(onoff);
      row.appendChild(el("span", "muted", d.alerts.threshold_label));
      // The one money control every screen uses (block 12, section 3b).
      var boxes = window.compassMoney.make({ copper: rule.threshold, label: rule.label });
      row.appendChild(boxes);
      // Quiet until something changes (block 19, section 6: "the button does
      // nothing. I dont know if it saved or not").
      var save = clicky("btnish", "save", function () {
        var total = window.compassMoney.read(boxes) || 0;
        save.disabled = true;
        saved(post("/api/alerts", { number: rule.number, threshold: total }), d);
      }, "keep this threshold");
      save.disabled = true;
      Array.prototype.forEach.call(boxes.querySelectorAll("input"), function (box) {
        box.addEventListener("input", function () { save.disabled = false; });
      });
      row.appendChild(save);
      row.appendChild(el("span", "spacer"));
      row.appendChild(el("span", rule.sound_missing ? "unconf" : "muted",
                         rule.sound_missing ? rule.sound_text + " · the file is missing"
                                            : rule.sound_text));
      var pick = el("input");
      pick.type = "file";
      pick.accept = ".wav,audio/wav";
      pick.setAttribute("aria-label", rule.label + " sound");
      pick.addEventListener("change", function () {
        var file = pick.files && pick.files[0];
        if (!file) return;
        // The file goes as it is, so the page's token rides in the query (block 26, 8).
        window.compassToken.get().then(function (token) {
          return fetch("/api/alert-sound?number=" + rule.number + "&name=" + encodeURIComponent(file.name) +
                       "&token=" + encodeURIComponent(token), { method: "POST", body: file });
        }).then(function (r) { return r.json(); })
          .then(function (j) { if (!j.error) load(); });
      });
      row.appendChild(pick);
      body.appendChild(row);
    });
    // What is saved, in the key rows' style: from the page's load, and after
    // every save; a refused save says why in the same line.
    var line = el("div", "logoncmd keystate alertstate", state.refused || d.alerts.state);
    line.id = "set-alerts-state";
    body.appendChild(line);

    renderWatches(d);

    $("set-silence-title").textContent = d.silence.title;
    $("set-silence-sub").textContent = d.silence.subline;
    var log = $("set-silence");
    log.innerHTML = "";
    // Only the alerts that sounded, newest first, at most ten, under the Drops
    // tab's day headings and in its columns (block 24, section 6; the picture's
    // page 2).  The silent ones are in the log file, never in this box.
    if (d.silence.none) log.appendChild(el("div", "empty", d.silence.none));
    else {
      var head = el("div", "drow head");
      d.silence.columns.forEach(function (c) {
        head.appendChild(el("span", c.key === "icon" ? "nopic" : "d-" + c.key, c.label));
      });
      log.appendChild(head);
      var day = null;
      d.silence.rows.forEach(function (r) {
        if (r.day !== day) { day = r.day; log.appendChild(el("div", "dayhead", r.day_words)); }
        log.appendChild(sounded(r));
      });
    }
    window.compassMoney.coinsIn($("settings"));
  }

  // One alert that sounded, as a row of the Drops tab: the time, the Drops tab's
  // own item chip (the same function), how many came, what the row is worth, and
  // what the alert did in the up colour.
  function sounded(r) {
    var row = el("div", "drow");
    row.appendChild(el("span", "d-time", r.at));
    var chip = window.compassDrops && window.compassDrops.itemChip
      ? window.compassDrops.itemChip(r) : { icon: el("span", "nopic"), what: el("span", "d-what", r.name) };
    row.appendChild(chip.icon);
    row.appendChild(chip.what);
    var many = r.quantity === null || r.quantity === undefined ? ""
      : (r.quantity > 0 ? "+" : "") + Number(r.quantity).toLocaleString("en-US");
    row.appendChild(el("span", "d-qty", many));
    // A wallet currency has no worth to price: the Drops tab's words stand
    // where the coins would (block 15, section 1b).
    var cell = r.worth_words ? el("span", "d-worth") : worth(r.worth, "d-worth");
    if (r.worth_words) cell.appendChild(el("span", "muted", r.worth_words));
    row.appendChild(cell);
    var did = el("span", "d-said");
    did.appendChild(el("span", "ok", r.said));
    row.appendChild(did);
    return row;
  }

  // ------------------------------------------------------------ the watches --
  // Right under the five drop alerts (block 34, section 4; the watches picture,
  // sheet C): one row per watch, built like the alert rows - the item, on/off,
  // the condition in plain words with its coins, remove, then its sound and the
  // alert rows' own file input.  As many as he likes: the page grows, no box
  // scrolls.
  function renderWatches(d) {
    var w = d.watches;
    var rows = $("set-watch-rows");
    if (!w || !rows) return;
    $("set-watches-title").textContent = w.title;
    $("set-watches-sub").textContent = w.subline;
    rows.innerHTML = "";
    w.rows.forEach(function (one) { rows.appendChild(watchRow(one, w)); });
    if (w.empty) rows.appendChild(el("div", "empty", w.empty));
    if (state.watchRefused) rows.appendChild(el("div", "unconf keystate", state.watchRefused));
    var add = $("set-watch-add");
    add.innerHTML = "";
    add.appendChild(clicky("btnish", w.add, function () { addWatch(w); }));
  }

  function watchRow(one, w) {
    var row = el("div", "alertrow watchset");
    row.dataset.watch = one.id;
    var item = el("span", "w-item");
    // The one shared control: the item's icon with its rarity border (block 11, 11).
    window.compassIcon.before(item, one);
    item.appendChild(el("span", one.rarity ? "rarity-" + one.rarity : null, one.name));
    row.appendChild(item);
    var onoff = el("input");
    onoff.type = "checkbox";
    onoff.checked = one.on;
    onoff.setAttribute("aria-label", one.name + " watch on");
    onoff.addEventListener("change", function () {
      onoff.disabled = true;
      watchSaved(post("/api/watch/on", { id: one.id, on: onoff.checked }));
    });
    row.appendChild(onoff);
    row.appendChild(el("span", "w-cond", one.words));
    var end = el("span", "w-remove");
    end.appendChild(clicky("linkish", w.remove, function () { askToRemove(end, one, w); }));
    row.appendChild(end);
    row.appendChild(el("span", "spacer"));
    row.appendChild(el("span", one.sound_missing ? "unconf" : "muted", one.sound_text));
    var pick = el("input");
    pick.type = "file";
    pick.accept = ".wav,audio/wav";
    pick.setAttribute("aria-label", one.name + " watch sound");
    pick.addEventListener("change", function () {
      var file = pick.files && pick.files[0];
      if (!file) return;
      // The alert rows' own import: the file as it is, the page's token in the query.
      window.compassToken.get().then(function (token) {
        return fetch("/api/alert-sound?watch=" + encodeURIComponent(one.id) + "&name=" + encodeURIComponent(file.name) +
                     "&token=" + encodeURIComponent(token), { method: "POST", body: file });
      }).then(function (r) { return r.json(); })
        .then(function (j) { state.watchRefused = j.error || ""; load(); });
    });
    row.appendChild(pick);
    return row;
  }

  // In place, never a pop-up: a dialog over the list hides the row he is deciding about.
  function askToRemove(holder, one, w) {
    holder.innerHTML = "";
    holder.appendChild(el("span", "asks", w.remove_asks));
    holder.appendChild(clicky("linkish", "Yes", function () {
      watchSaved(post("/api/watch/remove", { id: one.id }));
    }));
    holder.appendChild(clicky("linkish", "No", function () { load(); }));
  }

  function watchSaved(asked) {
    return asked.then(function (r) { state.watchRefused = (r && r.error) || ""; return load(); },
                      function (e) { state.watchRefused = String(e && e.message || e); return load(); });
  }

  // "add another watch": the item first, searched with the top bar's own control,
  // then the watch form with its "when" menu, in place under the rows.
  function addWatch(w) {
    var host = $("set-watch-form");
    host.hidden = false;
    host.innerHTML = "";
    var form = el("div", "watchform addform");
    var search = el("div", "search");
    var box = el("input");
    box.type = "search";
    box.placeholder = w.search;
    box.autocomplete = "off";
    box.spellcheck = false;
    box.setAttribute("aria-label", w.search);
    var results = el("ul", "results");
    results.hidden = true;
    search.appendChild(box);
    search.appendChild(results);
    form.appendChild(search);
    var err = el("div", "err");
    form.appendChild(err);
    var buttons = el("div", "btns");
    buttons.appendChild(clicky("btn quiet", "Cancel", function () { shut(); }));
    form.appendChild(buttons);
    host.appendChild(form);
    function shut() { host.innerHTML = ""; host.hidden = true; }
    window.compassItemSearch.attach(box, results, function (id) {
      err.textContent = "";
      api("/api/item/" + id).then(function (payload) {
        if (payload.error) { err.textContent = payload.error === "loading" ? (payload.stage || "") : payload.error; return; }
        host.innerHTML = "";
        window.compassMarket.openFormForItem(payload, host, function (made) {
          host.innerHTML = "";
          host.hidden = true;
          if (made) load();
        });
      }, function () { err.textContent = "the local server did not answer"; });
    });
    box.focus();
  }

  function saved(asked, d) {
    return asked.then(function (r) {
      state.refused = (r && r.error) ? d.alerts.not_saved.replace("{why}", r.error) : "";
      return load();
    }, function (e) {
      state.refused = d.alerts.not_saved.replace("{why}", String(e && e.message || e));
      return load();
    });
  }

  // Only the newest answer is drawn (block 56, section 2: the Command Center's Finding 9, the same here): Settings asks
  // again after every switch, threshold, sound and watch saved - every ask carries a number, and an answer to an older
  // one is dropped, so a late answer never puts a switch back.
  var settingsAsked = 0;
  function load() {
    var mine = ++settingsAsked;
    return api("/api/settings").then(function (d) {
      if (mine !== settingsAsked) return;                  // a newer ask was made since: its answer is the one drawn
      state.stamp = (d && d.stamp) || ""; state.data = d; renderSettings(d);
    });
  }

  function open() {
    window.compassScreens.show("settings");
    window.compassStamps.whenMoved("settings", state.data ? state.stamp : "", function () { return load(); });
  }

  // Told by the one function that decides which screen is shown.
  function shown(name) { state.open = name === "settings"; }

  $("nav-settings").addEventListener("click", open);
  // The band is asked for on every screen, every minute: the reader itself only
  // goes back to the archive on its own clock, so this is cheap.
  checkBand();
  state.timer = setInterval(checkBand, 60000);
  waitForHeard();
  window.compassAlerts = { open: open, shown: shown, band: checkBand };
})();
