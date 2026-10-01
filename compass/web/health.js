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
    top.appendChild(el("div", "hchip hchip-" + (r.muted ? "muted" : r.tone), r.chip));
    box.appendChild(top);
    if (r.saying) box.appendChild(el("div", "hsaying" + (r.problem ? " bad" : "") + (r.muted ? " muted" : ""),
                                     r.saying));
    if (r.also) box.appendChild(el("div", "hsaying" + (r.muted ? " muted" : ""), r.also));
    (r.notes || []).forEach(function (note) {
      box.appendChild(el("div", "hnote", note));
    });
    return box;
  }

  function cell(c) {
    var box = el("div", "hcell" + (c.wide ? " wide" : "") + (c.problem ? " bad" : ""));
    box.appendChild(el("div", "hcelllabel", c.label));
    box.appendChild(el("div", "hcellvalue" + (c.problem ? " bad" : "") + (c.muted ? " muted" : ""), c.value));
    if (c.detail) box.appendChild(el("div", "hcelldetail", c.detail));
    return box;
  }

  function fill(id, rows, make) {
    var into = $(id);
    into.innerHTML = "";
    rows.forEach(function (r) { into.appendChild(make(r)); });
  }

  // The Compass Recorder's menu: the "···" button at the top right of the header
  // line, and under the header line its one item - Stop recording, or Start
  // recording while he has stopped it.  A click asks the program, and the page is
  // read again with its answer (block 23, section 3d; block 24, section 5).
  var menuOpen = false;
  function menuFor(m) {
    var host = $("h-menu");
    host.hidden = !m;
    host.innerHTML = "";
    if (!m) return;
    var button = el("button", "hmenubtn", m.button);
    button.type = "button";
    button.title = m.title || "";
    button.setAttribute("aria-label", m.label || "");
    button.setAttribute("aria-expanded", menuOpen ? "true" : "false");
    button.addEventListener("click", function () { menuOpen = !menuOpen; menuFor(m); });
    host.appendChild(button);
    if (!menuOpen) return;
    var list = el("div", "hmenulist");
    (m.items || []).forEach(function (item) {
      var b = el("button", "hmenuitem", item.label);
      b.type = "button";
      b.disabled = !item.enabled;
      b.dataset.key = item.key;
      b.addEventListener("click", function () {
        menuOpen = false;
        fetch("/api/recorder/" + item.key, { method: "POST", body: "{}" })
          .then(function () { load(); }).catch(function () { load(); });
      });
      list.appendChild(b);
    });
    host.appendChild(list);
  }

  function show(d) {
    document.title = d.title;
    // The Compass Recorder's three sections side by side; a viewer's health
    // window stays one column (block 24, section 5).
    $("health").className = d.layout === "side" ? "side" : "";
    $("h-title").textContent = d.title;
    $("h-state").textContent = d.header;
    $("h-state").className = "hstate " + (d.header_tone || (d.problems.length ? "bad" : "ok"));
    $("h-clock").textContent = d.clock;
    $("h-band").textContent = d.band || "";
    $("h-band").hidden = !d.band;
    fill("h-programs", d.programs, row);
    fill("h-data", d.data, cell);
    fill("h-drops", d.drops, row);
    $("h-footer").textContent = d.footer;
    menuFor(d.menu || null);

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
