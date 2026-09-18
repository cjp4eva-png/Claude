/* How long until a timed thing starts, counting down without a reload.

   Block 4, section 3.5.  Wherever the map says "Hammerhart Rumble · next at
   16:40" it now also says "· in 1 h 12 min", and while the thing is running it
   says "· now".  One ticker for the whole page, once a minute plus a little, so
   the words change on the minute they mean.

   Nothing here fetches anything: every line already carries when it starts and
   when it ends, so the clock on this PC is all it needs. */
(function () {
  "use strict";

  var EVERY_MS = 15000;      /* not 60000: a minute's granularity needs a faster
                                tick than a minute, or a line can sit a whole
                                minute out of date. */
  var NOW = "now";
  var SOON = "in less than a minute";
  var watching = [];
  var timer = null;

  function words(at, until, now) {
    var start = Date.parse(at || "");
    if (isNaN(start)) return "";
    var ends = Date.parse(until || "");
    var here = (now || new Date()).getTime();
    if (!isNaN(ends) && here >= start && here < ends) return NOW;
    var left = Math.round((start - here) / 60000);
    if (left < 0) return "";
    if (left < 1) return SOON;
    if (left < 60) return "in " + left + " min";
    var hours = Math.floor(left / 60);
    var minutes = left % 60;
    return "in " + hours + " h" + (minutes ? " " + minutes + " min" : "");
  }

  function tick() {
    var now = new Date();
    var alive = [];
    watching.forEach(function (one) {
      if (!one.el) return;
      /* A line is made before it is put on the page, so "not on the page yet" is
         not "gone": only one that was on the page and has been redrawn is dropped. */
      if (one.el.isConnected) {
        one.seen = true;
      } else if (one.seen) {
        return;
      }
      var said = words(one.at, one.until, now);
      one.el.textContent = said ? " · " + said : "";
      alive.push(one);
    });
    watching = alive;
    if (!watching.length && timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  /* Give an element its own countdown.  It says it at once and then keeps
     saying it: a line that appeared between two ticks is never blank. */
  function attach(el, at, until) {
    if (!el || !at) return el;
    el.classList.add("countdown");
    watching.push({el: el, at: at, until: until || "", seen: !!el.isConnected});
    el.textContent = "";
    tick();
    if (!timer) timer = setInterval(tick, EVERY_MS);
    return el;
  }

  /* ...and the same as a new span, for a caller building a line. */
  function span(at, until) {
    var el = document.createElement("span");
    return attach(el, at, until);
  }

  window.compassCountdown = {
    attach: attach,
    span: span,
    words: words,
    NOW: NOW,
    SOON: SOON,
    EVERY_MS: EVERY_MS
  };
})();
