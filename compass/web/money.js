/* Money, typed in three boxes: gold, silver and copper, the way the game takes a
   price.  ONE control, used wherever he types money - the Drops tab's "worth at
   least", the flips table's "made each", the Item screen's trade form, the watch
   form and the alert thresholds - so a price is never typed two ways on two
   screens (block 12, section 3b).

   His words, 20 September, on a draft that gave the flips table one typed box:
   "why not be consistent and do what we currently do now where we have 3 boxes?
   1 for gold 1 for silver, 1 for copper".

   What he types is summed as typed - 150 in the silver box is 1g 50s - and once
   the screen has taken it the boxes show it carried over.  All three empty is no
   figure at all: no limit on a filter, "type a price" on a form. */
(function () {
  "use strict";

  var UNITS = [["g", 10000], ["s", 100], ["c", 1]];

  function node(tag, cls, text) {
    var made = document.createElement(tag);
    if (cls) made.className = cls;
    if (text !== undefined && text !== null) made.textContent = text;
    return made;
  }

  /* The three boxes.  options: copper (what they show; null or 0 shows them
     empty), label (what a screen reader says), onChange(copper-or-null). */
  function make(options) {
    options = options || {};
    var holder = node("span", "moneyboxes");
    UNITS.forEach(function (unit) {
      var box = node("input", "coinbox");
      box.type = "number";
      box.min = "0";
      box.step = "1";
      box.inputMode = "numeric";
      box.dataset.unit = unit[0];
      box.setAttribute("aria-label", (options.label ? options.label + " " : "") +
                       { g: "gold", s: "silver", c: "copper" }[unit[0]]);
      box.addEventListener("change", function () {
        var copper = read(holder);
        show(holder, copper);
        if (options.onChange) options.onChange(copper);
      });
      holder.appendChild(box);
      holder.appendChild(node("span", "unit", unit[0]));
    });
    show(holder, options.copper);
    return holder;
  }

  /* What the boxes say, in copper, or null when all three are empty. */
  function read(holder) {
    var total = 0, any = false;
    UNITS.forEach(function (unit) {
      var box = holder.querySelector('input[data-unit="' + unit[0] + '"]');
      var said = box ? String(box.value || "").trim() : "";
      if (!said) return;
      var whole = parseInt(said, 10);
      if (isNaN(whole) || whole < 0) return;
      any = true;
      total += whole * unit[1];
    });
    return any ? total : null;
  }

  /* Fill the boxes, carried over: 15000 shows 1, 50, 0.  Nothing, or nought, is
     three empty boxes. */
  function show(holder, copper) {
    var left = copper ? Math.max(0, Math.round(copper)) : 0;
    UNITS.forEach(function (unit) {
      var box = holder.querySelector('input[data-unit="' + unit[0] + '"]');
      if (!box) return;
      if (!left && !copper) { box.value = ""; return; }
      box.value = String(Math.floor(left / unit[1]));
      left = left % unit[1];
    });
  }

  /* "1g 02s 03c", as the rest of the page writes money in words. */
  function words(copper) {
    var left = Math.abs(Math.round(copper || 0));
    var gold = Math.floor(left / 10000), silver = Math.floor((left % 10000) / 100), c = left % 100;
    var out = [];
    if (gold) out.push(gold.toLocaleString() + "g");
    if (gold || silver) out.push((gold && silver < 10 ? "0" : "") + silver + "s");
    out.push(((gold || silver) && c < 10 ? "0" : "") + c + "c");
    return out.join(" ");
  }

  window.compassMoney = { make: make, read: read, show: show, words: words };
})();
