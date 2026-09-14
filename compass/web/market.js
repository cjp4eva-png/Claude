/* The Market tab.

   Not built yet, and it says so, the way the Live map does.  A dead button with
   nothing to say was the one unbuilt thing on this window that explained
   nothing: every other one tells him what is coming. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  var BOX = "Not built yet. This is the Market: where the opportunities are; " +
            "the scanner and the price alerts come here.";

  function open() {
    ["item", "projects", "command", "welcome", "settings", "drops"].forEach(function (id) {
      var box = $(id);
      if (box) box.hidden = true;
    });
    if (window.compassAlerts) window.compassAlerts.show(false);
    if (window.compassCommand) window.compassCommand.show(false);
    if (window.compassDrops) window.compassDrops.show(false);
    var me = $("market");
    if (me) me.hidden = false;
    $("market-box").textContent = BOX;
    ["nav-command", "nav-item", "nav-projects", "nav-settings", "nav-drops"].forEach(function (id) {
      var b = $(id);
      if (b) b.classList.remove("on");
    });
    $("nav-market").classList.add("on");
    document.title = "Market - GW2 Compass";
  }

  function show(on) {
    var me = $("market");
    if (me) me.hidden = !on;
  }

  $("nav-market").addEventListener("click", open);
  window.compassMarket = { open: open, show: show, words: BOX };
})();
