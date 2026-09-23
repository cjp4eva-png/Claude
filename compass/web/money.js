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

  function pad(value) { return value < 10 ? "0" + value : String(value); }

  function parts(copper) {
    var left = Math.abs(Math.round(copper || 0));
    return { gold: Math.floor(left / 10000), silver: Math.floor((left % 10000) / 100), copper: left % 100 };
  }

  /* "1g 02s 03c", letters, exactly as Compass's Python writes an amount
     (compass/graph/model.py format_gold): for where a coin cannot be drawn - a
     title, an aria-label, an <option>, an input's value, a chart's axis, what is
     copied.  Nothing at all is "none". */
  function words(copper) {
    if (copper === null || copper === undefined || isNaN(copper)) return "none";
    var p = parts(copper), out = [];
    if (p.gold) out.push(p.gold.toLocaleString("en-US") + "g");
    if (p.gold || p.silver) out.push((p.gold ? pad(p.silver) : String(p.silver)) + "s");
    out.push(((p.gold || p.silver) ? pad(p.copper) : String(p.copper)) + "c");
    return (Math.round(copper) < 0 ? "-" : "") + out.join(" ");
  }

  /* ---------------------------------------------------------------- coins --
     ONE display of an amount, on every screen (block 14, section 3; list item
     84 - his words on 21 September, on seeing the Gem store's coins beside the
     Market's letters: "I actually like the coins, we'll do that for every
     screen").  The number, then its coloured disc - gold, silver, copper - drawn
     by app.css (.money .g::after and its two brothers, colours from tokens.css);
     a minus before a negative amount, and a plus before a positive one when the
     caller asks.  What to say when there is no amount stays the caller's own
     words (options.none, "none" when it gives none).  A screen reader hears the
     letters. */
  function coins(copper, options) {
    options = options || {};
    if (copper === null || copper === undefined || isNaN(copper)) {
      return node("span", "muted", options.none === undefined ? "none" : options.none);
    }
    var value = Math.round(copper), p = parts(value);
    var held = node("span", "money");
    held.setAttribute("aria-label", (options.plus && value > 0 ? "+" : "") + words(value));
    if (value < 0) held.appendChild(document.createTextNode("\u2212"));
    else if (options.plus && value > 0) held.appendChild(document.createTextNode("+"));
    if (p.gold) held.appendChild(node("span", "g", p.gold.toLocaleString("en-US")));
    if (p.gold || p.silver) held.appendChild(node("span", "s", p.gold ? pad(p.silver) : String(p.silver)));
    held.appendChild(node("span", "c", (p.gold || p.silver) ? pad(p.copper) : String(p.copper)));
    return held;
  }

  /* The same, as markup, for the screens that build theirs as a string. */
  function html(copper, options) { return coins(copper, options).outerHTML; }

  /* ------------------------------------------------ amounts in sentences --
     The payload's sentences keep their words exactly as they are - the typed
     commands, check, the door, the hook's lines and the suite read them - and
     the PAGE draws each written amount in them as coins, by this one pass.  It
     knows exactly the forms the two Python writers produce and nothing looser:
       format_gold (compass/graph/model.py): "8,771g 34s 95c", "45s 07c", "7c",
         "0c", a leading "-";
       _coin (compass/projects/plan.py): the same with the noughts at the end cut
         - "96g", "1g 05s", "45s".
     Gold carries its thousands commas and a padded silver and copper; silver
     alone is not padded, copper alone is not.  An amount is a whole token:
     nothing of a word, a number or a chat code before it ("[&BMULAAA=]",
     "12345g"), no letter, digit or hyphen after it.  A time ("131 s", "4 d", "24 h")
     has a space before its unit and is never one.  It builds nodes; it never
     pastes text into HTML. */
  var AMOUNT = /(?<![\w.,&=\/\u2212-])(-?)(?:(\d{1,3}(?:,\d{3})*)g(?: (\d{2})s(?: (\d{2})c)?)?|(\d{1,2})s(?: (\d{2})c)?|(\d{1,2})c)(?![\w-])/g;

  /* The same form, asked only whether a text holds one. */
  var ANY_AMOUNT = new RegExp(AMOUNT.source);

  /* Every amount in a text: [{ at, length, copper, said }]. */
  function amounts(text) {
    var found = [], said = String(text || ""), match;
    AMOUNT.lastIndex = 0;
    while ((match = AMOUNT.exec(said)) !== null) {
      var copper;
      if (match[2] !== undefined) {
        copper = parseInt(match[2].replace(/,/g, ""), 10) * 10000 + parseInt(match[3] || "0", 10) * 100 +
                 parseInt(match[4] || "0", 10);
      } else if (match[5] !== undefined) {
        copper = parseInt(match[5], 10) * 100 + parseInt(match[6] || "0", 10);
      } else {
        copper = parseInt(match[7], 10);
      }
      if (match[1]) copper = -copper;
      found.push({ at: match.index, length: match[0].length, copper: copper, said: match[0] });
    }
    return found;
  }

  /* A sentence as nodes: its words as text, each amount as coins. */
  function sentence(text) {
    var made = document.createDocumentFragment(), said = String(text === undefined || text === null ? "" : text);
    var from = 0;
    amounts(said).forEach(function (a) {
      if (a.at > from) made.appendChild(document.createTextNode(said.slice(from, a.at)));
      made.appendChild(coins(a.copper));
      from = a.at + a.length;
    });
    if (from < said.length) made.appendChild(document.createTextNode(said.slice(from)));
    return made;
  }

  /* Put a sentence into an element, amounts drawn as coins. */
  function fill(element, text) {
    if (!element) return element;
    element.textContent = "";
    element.appendChild(sentence(text));
    return element;
  }

  /* Where a coin cannot be drawn, or is not wanted, the letters stay. */
  var LETTERS_STAY = { INPUT: 1, TEXTAREA: 1, SELECT: 1, OPTION: 1, SCRIPT: 1, STYLE: 1, CANVAS: 1, svg: 1, SVG: 1 };

  /* Every sentence already drawn under ``root``: each text node read once, its
     amounts drawn as coins.  What is inside an input, an option, a chip, coins
     already drawn, or anything marked data-letters is left alone. */
  function coinsIn(root) {
    if (!root) return root;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: function (text) {
        for (var up = text.parentNode; up && up !== root.parentNode; up = up.parentNode) {
          if (up.nodeType !== 1) continue;
          if (LETTERS_STAY[up.tagName] || up.hasAttribute("data-letters")) return NodeFilter.FILTER_REJECT;
          var cls = up.classList;
          if (cls && (cls.contains("money") || cls.contains("chip") || cls.contains("wp"))) return NodeFilter.FILTER_REJECT;
        }
        return ANY_AMOUNT.test(text.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    var found = [];
    while (walker.nextNode()) found.push(walker.currentNode);
    found.forEach(function (text) {
      if (text.parentNode) text.parentNode.replaceChild(sentence(text.nodeValue), text);
    });
    return root;
  }

  /* The one plural, beside the money words: "1 day" / "29 days", never "day(s)"
     (block 15, section 1c; list item 92).  `many` when the plural is not the
     word plus an s. */
  function counted(count, one, many) {
    var number = Number(count) || 0;
    var said = Number.isInteger(number) ? number.toLocaleString("en-US") : String(number);
    return said + " " + (number === 1 ? one : (many || one + "s"));
  }

  window.compassMoney = { make: make, read: read, show: show, words: words,
                          coins: coins, html: html, amounts: amounts, sentence: sentence, fill: fill,
                          coinsIn: coinsIn, counted: counted };
})();
