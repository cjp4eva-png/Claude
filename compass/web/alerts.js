/* The drop alerts: the Settings section, and the band on every screen.

   Five rules, each on or off on its own, each with its own threshold and its
   own sound.  They are not tiers - the number beside one is a label.  Every
   word comes down in the payload. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, band: null, played: "", timer: null };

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
  function money(copper) {
    if (copper === null || copper === undefined) return "not priced";
    var n = Math.abs(copper), g = Math.floor(n / 10000), s = Math.floor((n % 10000) / 100), c = n % 100;
    return g ? g.toLocaleString() + "g " + String(s).padStart(2, "0") + "s " + String(c).padStart(2, "0") + "c"
      : s ? s + "s " + String(c).padStart(2, "0") + "c" : c + "c";
  }
  // Three boxes, the way he types a price everywhere else in the game.
  function coins(copper) {
    var n = Math.max(0, copper || 0);
    return { g: Math.floor(n / 10000), s: Math.floor((n % 10000) / 100), c: n % 100 };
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
    var icon = el("span", "d-icon r-" + (b.rarity || "Basic").toLowerCase());
    if (b.icon) icon.style.backgroundImage = "url(" + b.icon + ")";
    box.appendChild(icon);
    box.appendChild(el("span", "r-" + (b.rarity || "Basic").toLowerCase() + "-text", b.name));
    if (b.quantity > 1) box.appendChild(el("span", "muted", "x" + b.quantity.toLocaleString()));
    box.appendChild(el("span", "coin", money(b.worth)));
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
      try {
        var audio = new Audio("/api/alert-sound/" + encodeURIComponent(b.sound));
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
      line.appendChild(el("span", "r-" + (o.rarity || "Basic").toLowerCase() + "-text", o.name));
      line.appendChild(el("span", "coin", money(o.worth)));
      line.appendChild(el("span", "muted", o.who));
      more.appendChild(line);
    });
    box.appendChild(more);
  }

  function checkBand() {
    return api("/api/band").then(function (r) { renderBand(r.band); }, function () { /* later */ });
  }

  // ----------------------------------------------------------- the settings --
  function renderSettings(d) {
    state.data = d;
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
      var c = coins(rule.threshold);
      var boxes = {};
      ["g", "s", "c"].forEach(function (unit) {
        var box = el("input", "coinbox");
        box.type = "number";
        box.min = "0";
        box.value = c[unit];
        box.setAttribute("aria-label", rule.label + " " + unit);
        boxes[unit] = box;
        row.appendChild(box);
        row.appendChild(el("span", "muted", unit));
      });
      row.appendChild(clicky("btnish", "save", function () {
        var total = (parseInt(boxes.g.value, 10) || 0) * 10000 +
                    (parseInt(boxes.s.value, 10) || 0) * 100 + (parseInt(boxes.c.value, 10) || 0);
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
      line.appendChild(el("span", "detail", money(r.worth) + " · " + r.said));
      log.appendChild(line);
    });
  }

  function load() {
    return api("/api/settings").then(renderSettings);
  }

  function open() {
    ["item", "projects", "command", "welcome", "drops", "market"].forEach(function (id) {
      var box = $(id);
      if (box) box.hidden = true;
    });
    if (window.compassCommand) window.compassCommand.show(false);
    var me = $("settings");
    if (me) me.hidden = false;
    ["nav-command", "nav-item", "nav-projects", "nav-drops", "nav-market"].forEach(function (id) {
      var b = $(id);
      if (b) b.classList.remove("on");
    });
    $("nav-settings").classList.add("on");
    document.title = "Settings - GW2 Compass";
    load();
  }

  function show(on) {
    var me = $("settings");
    if (me) me.hidden = !on;
  }

  $("nav-settings").addEventListener("click", open);
  // The band is asked for on every screen, every minute: the reader itself only
  // goes back to the archive on its own clock, so this is cheap.
  checkBand();
  state.timer = setInterval(checkBand, 60000);
  window.compassAlerts = { open: open, show: show, band: checkBand };
})();
