/* PC layout. On a computer with a mouse the bottom bar becomes a sidebar that
   also lists the PC-only pages. Touchscreens, tablets and phones never get it.
   It also puts the icons in the navigation on every device.
   Loaded in <head> on every page, so it stays plain ES5 for the old Crestron.

   To add a PC-only page: add a line to TOOLS and load this file on that page.
   If a device is judged wrong, open any page once with ?layout=touch, ?layout=pc
   or ?layout=auto; that browser remembers it. */
(function () {
  "use strict";
  var TOOLS = [
    { href: "guides.html", nav: "guides", label: "Guides" },
    { href: "playbook.html", nav: "playbook", label: "Playbook" },
    { href: "sound.html", nav: "sound", label: "Sound Level" },
    { href: "sermon.html", nav: "sermon", label: "Sermon Export" },
    { href: "slides.html", nav: "slides", label: "Sermon Slides" },
    { href: "devices.html", nav: "devices", label: "Devices" }
  ];
  var ICONS = {
    home: "M3 11 12 4l9 7M6 9.5V20h12V9.5", control: "M12 3v8M6.3 6.8a8 8 0 1 0 11.4 0", plan: "M5 4h14v16H5zM9 9h6M9 13h6",
    live: "M3 7h12v10H3zM15 11l6-3v8l-6-3", companion: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
    guides: "M4 5h7l1 1 1-1h7v14h-7l-1 1-1-1H4zM12 6v13", playbook: "M5 20l1-4L16 6l3 3L9 19zM14 8l3 3", sound: "M4 10v4M8 7v10M12 4v16M16 8v8M20 10v4", sermon: "M12 15V4M8 8l4-4 4 4M5 13v7h14v-7",
    slides: "M3 5h18v11H3zM12 16v4M8 20h8", devices: "M4 5h16v10H4zM2 19h20"
  };
  var html = document.documentElement, choice = "", picked = /[?&]layout=(pc|touch|auto)\b/.exec(window.location.search);
  try {
    if (picked) window.localStorage.setItem("avLayout", picked[1]);
    choice = window.localStorage.getItem("avLayout") || "";
  } catch (e) {}
  if (picked) choice = picked[1];

  function isPC() {
    if (choice === "pc") return true;
    if (choice === "touch" || !window.matchMedia) return false;
    if (/Android|Crestron|TSW|iPhone|iPad/i.test(navigator.userAgent)) return false;
    // An iPad says it is a Mac, and with a trackpad it has a fine pointer too. No Mac has a touchscreen.
    if (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1) return false;
    return window.matchMedia("(min-width:1000px) and (hover:hover) and (pointer:fine)").matches;
  }
  function apply() {
    html.className = html.className.replace(/(^|\s)desk(?=\s|$)/g, "") + (isPC() ? " desk" : "");
  }
  function heading(text) {
    var node = document.createElement("div");
    node.className = "desk-only desk-heading";
    node.textContent = text;
    return node;
  }
  function icon(link, name) {
    if (!ICONS[name]) return;
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    path.setAttribute("d", ICONS[name]);
    svg.appendChild(path);
    link.insertBefore(svg, link.firstChild);
  }
  function build() {
    var nav = document.querySelector(".bottom-nav"), page = document.body.getAttribute("data-page"), brand, logo, name, link, i;
    if (!nav) return;
    var links = nav.getElementsByTagName("a");
    for (i = 0; i < links.length; i += 1) icon(links[i], links[i].getAttribute("data-nav"));
    for (i = 0; i < TOOLS.length; i += 1) {
      if (i === 0) nav.appendChild(heading("Tools"));
      link = document.createElement("a");
      link.className = "desk-only";
      link.href = TOOLS[i].href;
      link.textContent = TOOLS[i].label;
      icon(link, TOOLS[i].nav);
      if (TOOLS[i].nav === page) link.setAttribute("aria-current", "page");
      nav.appendChild(link);
    }
    nav.insertBefore(heading("Service"), nav.firstChild);
    brand = document.createElement("div");
    brand.className = "desk-only desk-brand";
    logo = document.createElement("img");
    logo.src = "/assets/crosspoint-white-mark-only.png";
    logo.alt = "";
    name = document.createElement("span");
    name.textContent = "Control";
    brand.appendChild(logo);
    brand.appendChild(name);
    nav.insertBefore(brand, nav.firstChild);
  }

  apply();
  window.addEventListener("resize", apply, false);
  document.addEventListener("DOMContentLoaded", build, false);

  // Calls for help from the Kids Room can appear on any page.
  function calls() {
    var script = document.createElement("script");
    script.src = "/calls.js?v=2";
    document.body.appendChild(script);
  }
  if (document.body) calls(); else document.addEventListener("DOMContentLoaded", calls, false);
}());
