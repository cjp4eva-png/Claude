/* The star on a gem store thing: his watch list (block 13, section 5).

   His pick, 20 September: "i definitely want the star to add them to a 'watch
   list' and compass will remind me in the appointment section".

   One control, built once, used by every row of the store and by its Watched
   box.  A press flips ☆ and ★, aria-pressed and the title AT ONCE, then tells
   the window - one POST for one press - and the window keeps it in his records,
   so it survives a reload and a restart of the window.  If the window refuses,
   the star flips back and its title says why: a star that looks on and is not
   kept would be a lie.

   Every star on the page answers through ONE listener on the page, whether it
   was made as an element (make) or as markup (html): a list that is redrawn
   keeps its stars working, and no star answers a click twice.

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

  /* One press on one star. */
  function press(button) {
    // One press, one post: a second click while the first is on its way does
    // nothing, so the window never hears on-off-on for one press.
    if (button.dataset.sending === "1") return;
    button.dataset.sending = "1";
    var key = button.dataset.star, name = button.dataset.name || "";
    var on = button.getAttribute("aria-pressed") !== "true";
    paint(button, on);
    send(key, name, on).then(function (body) {
      button.dataset.sending = "";
      heard.forEach(function (fn) {
        try { fn(key, on, body); } catch (err) { /* one listener never stops the next */ }
      });
    }, function (err) {
      button.dataset.sending = "";
      paint(button, !on);
      button.title = "not kept: " + (err && err.message ? err.message : "the window did not answer") +
        " · " + (!on ? STOP : WATCH);
    });
  }

  function esc(text) {
    return String(text == null ? "" : text).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  /* One star for one thing: { key, name, starred }. */
  function make(thing) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "star";
    button.dataset.star = String(thing.key || "");
    button.dataset.name = String(thing.name || "");
    paint(button, !!thing.starred);
    return button;
  }

  /* ...and the same star as markup, for the lists built as HTML strings. */
  function html(thing) {
    var on = !!thing.starred;
    return '<button type="button" class="star' + (on ? " on" : "") + '" data-star="' + esc(thing.key) +
      '" data-name="' + esc(thing.name) + '" title="' + (on ? STOP : WATCH) + '" aria-pressed="' +
      (on ? "true" : "false") + '">' + (on ? "★" : "☆") + "</button>";
  }

  document.addEventListener("click", function (event) {
    var button = event.target && event.target.closest ? event.target.closest("button.star[data-star]") : null;
    if (button) press(button);
  });

  window.compassStar = {
    make: make, html: html, paint: paint, WATCH: WATCH, STOP: STOP, ADDRESS: ADDRESS,
    /* Told after every press the window kept: (key, on, what the window said). */
    heard: function (fn) { heard.push(fn); }
  };
})();
