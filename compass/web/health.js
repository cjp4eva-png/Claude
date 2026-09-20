/* The health window.

   One page, one column, refreshed every minute.  Every line is an outcome the
   server worked out from the health files, the process list, the manifest, the
   NAS folder and Task Scheduler; this only puts the words on the screen.

   Nothing here decides anything.  If a line is red it is because the server
   said so, and the words are the server's. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var seen = {};              // the problems already flashed for
  var first = true;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function row(r) {
    var box = el("div", "hrow" + (r.problem ? " bad" : ""));
    var top = el("div", "hrowtop");
    top.appendChild(el("div", "hname", r.name));
    top.appendChild(el("div", "hchip hchip-" + r.tone, r.chip));
    box.appendChild(top);
    if (r.saying) box.appendChild(el("div", "hsaying" + (r.problem ? " bad" : ""), r.saying));
    (r.notes || []).forEach(function (note) {
      box.appendChild(el("div", "hnote", note));
    });
    return box;
  }

  function cell(c) {
    var box = el("div", "hcell" + (c.wide ? " wide" : "") + (c.problem ? " bad" : ""));
    box.appendChild(el("div", "hcelllabel", c.label));
    box.appendChild(el("div", "hcellvalue" + (c.problem ? " bad" : ""), c.value));
    if (c.detail) box.appendChild(el("div", "hcelldetail", c.detail));
    return box;
  }

  function fill(id, rows, make) {
    var into = $(id);
    into.innerHTML = "";
    rows.forEach(function (r) { into.appendChild(make(r)); });
  }

  function show(d) {
    document.title = "Compass on " + d.machine;
    $("h-title").textContent = "Compass on " + d.machine;
    $("h-state").textContent = d.header;
    $("h-state").className = "hstate " + (d.problems.length ? "bad" : "ok");
    $("h-clock").textContent = d.clock;
    $("h-band").textContent = d.band || "";
    $("h-band").hidden = !d.band;
    fill("h-programs", d.programs, row);
    fill("h-data", d.data, cell);
    fill("h-drops", d.drops, row);
    $("h-footer").textContent = d.footer;

    // The taskbar flashes once for each NEW problem, and never again for one
    // that is already on the screen: a window that flashes every minute is a
    // window nobody looks at.
    var fresh = d.problems.filter(function (key) { return !seen[key]; });
    seen = {};
    d.problems.forEach(function (key) { seen[key] = true; });
    if (fresh.length && !first) {
      fetch("/api/health/flash", { method: "POST" }).catch(function () {});
    }
    first = false;
  }

  function load() {
    fetch("/api/health", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(show)
      .catch(function () {
        $("h-state").textContent = "the window cannot reach its own server";
        $("h-state").className = "hstate bad";
      });
  }

  load();
  setInterval(load, 60000);
})();
