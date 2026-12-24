/* Home: tap a card to make it fill the page, tap again or press x to put it back.
   The card itself grows (everything else is hidden), so what it shows stays live.
   Mark a card with data-expand="its name"; data-tap-closes="1" if tapping it
   anywhere should also close it. Anything with the class h-more only shows in an
   expanded card. Plain ES5 for the older Crestron browser. */
(function () {
  "use strict";
  var GROW = "M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7", SHUT = "M6 6l12 12M18 6 6 18";
  var NS = "http://www.w3.org/2000/svg", main = document.querySelector(".h-main"), current = null;

  function has(node, name) { return (" " + node.className + " ").indexOf(" " + name + " ") >= 0; }
  function set(node, name, on) {
    if (has(node, name) === on) return;
    node.className = on ? node.className + " " + name : (" " + node.className + " ").replace(" " + name + " ", " ").replace(/^\s+|\s+$/g, "");
  }
  function label(card, open) {
    card.expandIcon.setAttribute("d", open ? SHUT : GROW);
    card.expandButton.setAttribute("aria-label", (open ? "Close " : "Expand ") + card.getAttribute("data-expand"));
    card.expandButton.setAttribute("aria-expanded", String(open));
  }
  function toggle(card) {
    var open = current !== card, node = card, others, i;
    if (open && current) toggle(current);
    current = open ? card : null;
    set(card, "h-open", open);
    set(document.body, "h-big", open);
    // Hide everything beside the card, all the way up to the page.
    while (node !== main) {
      others = node.parentNode.children;
      for (i = 0; i < others.length; i += 1) if (others[i] !== node) set(others[i], "h-fold", open);
      node = node.parentNode;
    }
    label(card, open);
    window.scrollTo(0, 0);
  }
  function setUp(card) {
    var button = document.createElement("button"), svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
    button.type = "button";
    button.className = "hl-btn h-grow";
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.appendChild(path);
    button.appendChild(svg);
    (card.querySelector(".h-head") || card).appendChild(button);
    card.expandButton = button;
    card.expandIcon = path;
    label(card, false);
    button.addEventListener("click", function (event) { event.stopPropagation(); toggle(card); }, false);
    card.addEventListener("click", function (event) {
      var node = event.target;
      if (current === card && !card.getAttribute("data-tap-closes")) return;
      for (; node && node !== card; node = node.parentNode) if (/^(a|button)$/i.test(node.nodeName)) return;
      toggle(card);
    }, false);
  }
  var cards = document.querySelectorAll("[data-expand]"), i;
  for (i = 0; i < cards.length; i += 1) setUp(cards[i]);
  document.addEventListener("keydown", function (event) {
    if (event.keyCode === 27 && current && !document.querySelector(".announcement-modal.open")) toggle(current);
  }, false);
}());
