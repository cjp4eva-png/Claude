/* The drop alerts: the Settings section, and the band on every screen.

   Five rules, each on or off on its own, each with its own threshold and its
   own sound.  They are not tiers - the number beside one is a label.  Every
   word comes down in the payload. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, band: null, played: "", timer: null, open: false, seq: -1, audio: null };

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
    var name = el("span", "r-" + (b.rarity || "Basic").toLowerCase() + "-text", b.name);
    box.appendChild(name);
    // The one shared control, in front of the name (block 11, section 11).
    window.compassIcon.beside(name, b);
    if (b.quantity > 1) box.appendChild(el("span", "muted", "x" + b.quantity.toLocaleString()));
    box.appendChild(worth(b.worth, "coin"));
    box.appendChild(el("span", "muted", b.who + " · " + b.when));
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
      // A louder one interrupts (block 17, section 6): the sound still playing
      // for this burst stops, and the new one plays.
      if (state.audio) { try { state.audio.pause(); } catch (e) { /* already done */ } }
      try {
        var audio = new Audio("/api/alert-sound/" + encodeURIComponent(b.sound));
        state.audio = audio;
        audio.play().catch(function () { /* a window with no sound is not a fault */ });
      } catch (e) { /* likewise */ }
    }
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
    return api("/api/band").then(function (r) { renderBand(r.band); }, function () { /* later */ });
  }

  // Heard at once (block 17, section 6): the window holds this question open
  // until a drop lands on this PC, and then the band and the Drops tab's live
  // feed are told at once - no NAS between.  A quiet 25 seconds only asks again.
  function waitForHeard() {
    var asked = Date.now();
    fetch("/api/heard?after=" + state.seq, { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (r) {
        // An answer without the counter is no answer: ask again in a while,
        // never at once, so the page can never spin on it.
        if (!r || typeof r.seq !== "number") { window.setTimeout(waitForHeard, 30000); return; }
        var first = state.seq < 0;
        state.seq = r.seq;
        if (r.landed && !first) {
          renderBand(r.band);
          if (window.compassDrops && window.compassDrops.landedNow) window.compassDrops.landedNow();
        }
        // The window holds a quiet question open for its 25 seconds; one that
        // came back at once with nothing is asked again after a pause.
        var quick = !r.landed && (Date.now() - asked) < 1000;
        window.setTimeout(waitForHeard, quick && !first ? 5000 : 0);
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
        post("/api/alerts", { number: rule.number, on: onoff.checked }).then(load);
      });
      row.appendChild(onoff);
      row.appendChild(el("span", "muted", d.alerts.threshold_label));
      // The one money control every screen uses (block 12, section 3b).
      var boxes = window.compassMoney.make({ copper: rule.threshold, label: rule.label });
      row.appendChild(boxes);
      row.appendChild(clicky("btnish", "save", function () {
        var total = window.compassMoney.read(boxes) || 0;
        post("/api/alerts", { number: rule.number, threshold: total }).then(load);
      }, "keep this threshold"));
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
        fetch("/api/alert-sound?number=" + rule.number + "&name=" + encodeURIComponent(file.name),
              { method: "POST", body: file }).then(function (r) { return r.json(); })
          .then(function (j) { if (!j.error) load(); });
      });
      row.appendChild(pick);
      body.appendChild(row);
    });

    $("set-silence-title").textContent = d.silence.title;
    $("set-silence-sub").textContent = d.silence.subline;
    var log = $("set-silence");
    log.innerHTML = "";
    if (!d.silence.rows.length) {
      log.appendChild(el("div", "empty", "nothing judged yet"));
      return;
    }
    d.silence.rows.forEach(function (r) {
      var line = el("div", "check");
      line.appendChild(el("span", "name", r.name));
      line.appendChild(el("span", "state " + (r.sounded ? "ok" : "notyet"), r.at));
      // A wallet currency has no worth to price: the Drops tab's words stand
      // where the coins would (block 15, section 1b).
      var detail = r.worth_words ? el("span", "detail") : worth(r.worth, "detail");
      if (r.worth_words) detail.appendChild(el("span", "muted", r.worth_words));
      detail.appendChild(window.compassMoney.sentence(" · " + r.said));
      line.appendChild(detail);
      log.appendChild(line);
    });
    window.compassMoney.coinsIn($("settings"));
  }

  function load() {
    return api("/api/settings").then(function (d) { state.stamp = (d && d.stamp) || ""; state.data = d; renderSettings(d); });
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
