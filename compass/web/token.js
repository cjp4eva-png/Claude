/* This page's token (block 26, section 8).  Every POST route of the window answers only
   its own page: the page's own origin, and the token the window made when it started,
   which only its own page can read (from /api/status - the browser refuses a page of
   any other origin that answer).  One wrapper, before every other script: every request
   that is not a GET carries the token in the X-Compass-Token header, asked for once and
   kept - so no button of any screen can forget it. */
(function () {
  "use strict";
  var realFetch = window.fetch.bind(window);
  var token = null;
  var asking = null;

  function theToken() {
    if (token !== null) return Promise.resolve(token);
    if (!asking) {
      asking = realFetch("/api/status", { cache: "no-store" }).then(function (r) { return r.json(); })
        .then(function (s) { token = String((s && s.page_token) || ""); asking = null; return token; },
              function () { asking = null; return ""; });
    }
    return asking;
  }

  window.fetch = function (url, options) {
    var method = String((options && options.method) || "GET").toUpperCase();
    if (method === "GET" || method === "HEAD") return realFetch(url, options);
    return theToken().then(function (said) {
      var sent = {};
      Object.keys(options || {}).forEach(function (key) { sent[key] = options[key]; });
      var headers = {};
      var given = (options && options.headers) || {};
      Object.keys(given).forEach(function (key) { headers[key] = given[key]; });
      headers["X-Compass-Token"] = said;
      sent.headers = headers;
      return realFetch(url, sent);
    });
  };
  window.compassToken = { get: theToken };
})();
