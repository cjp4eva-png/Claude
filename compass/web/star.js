/* The star on a gem store thing: his watch list (block 13, section 5).

   His pick, 20 September: "i definitely want the star to add them to a 'watch
   list' and compass will remind me in the appointment section".

   One control, built once, used by every row of the store and by its Watched
   box.  A press flips ☆ and ★, aria-pressed and the title AT ONCE, then tells
   the window - one POST for one press - and the window keeps it in his records,
   so it survives a reload and a restart of the window.  If the window refuses,
   the star flips back and its title says why: a star that looks on and is not
   kept would be a lie.

   Every colour is a token in tokens.css; nothing here knows a hex code. */
(function () {
  "use strict";

  /* The words of the picture he approved (page 8, version 24). */
  var WATCH = "watch this: Compass reminds you in Appointments";
  var STOP = "stop watching";
  var ADDRESS = "/api/gemstore/star";
  var heard = [];

  function paint(button, on) {
    button.textContent = on ? "★" : "☆";
    button.classList.toggle("on", !!on);
    button.setAttribute("aria-pressed", on ? "true" : "false");
    button.title = on ? STOP : WATCH;
  }

  function send(key, name, on) {
    return fetch(ADDRESS, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: key, name: name, on: !!on })
    }).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok || (body && body.error)) throw new Error((body && body.error) || ("the window answered " + r.status));
        return body;
      });
    });
  }

  /* One star for one thing: { key, name, starred }. */
  function make(thing) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "star";
    button.dataset.star = String(thing.key || "");
    var on = !!thing.starred;
    var sending = false;
    paint(button, on);
    button.addEventListener("click", function (event) {
      event.stopPropagation();
      // One press, one post: a second click while the first is on its way does
      // nothing, so the window never hears on-off-on for one press.
      if (sending) return;
      sending = true;
      on = !on;
      paint(button, on);
      send(thing.key, thing.name, on).then(function (body) {
        sending = false;
        thing.starred = on;
        heard.forEach(function (fn) {
          try { fn(thing.key, on, body); } catch (err) { /* one listener never stops the next */ }
        });
      }, function (err) {
        sending = false;
        on = !on;
        paint(button, on);
        button.title = "not kept: " + (err && err.message ? err.message : "the window did not answer") +
          " · " + (on ? STOP : WATCH);
      });
    });
    return button;
  }

  window.compassStar = {
    make: make, paint: paint, WATCH: WATCH, STOP: STOP, ADDRESS: ADDRESS,
    /* Told after every press the window kept: (key, on, what the window said). */
    heard: function (fn) { heard.push(fn); }
  };
})();
