/* PC layout. On a computer with a mouse the bottom bar becomes a sidebar that
   also lists the PC-only pages. Touchscreens, tablets and phones never get it.
   Loaded in <head> on every page, so it stays plain ES5 for the old Crestron.

   To add a PC-only page: add a line to TOOLS and load this file on that page.
   If a device is judged wrong, open any page once with ?layout=touch, ?layout=pc
   or ?layout=auto; that browser remembers it. */
(function () {
  "use strict";
  var TOOLS = [
    { href: "guides.html", nav: "guides", label: "Guides" },
    { href: "sound.html", nav: "sound", label: "Sound Level" },
    { href: "sermon.html", nav: "sermon", label: "Sermon Export" },
    { href: "slides.html", nav: "slides", label: "Sermon Slides" },
    { href: "devices.html", nav: "devices", label: "Devices" }
  ];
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
  function build() {
    var nav = document.querySelector(".bottom-nav"), page = document.body.getAttribute("data-page"), brand, logo, name, link, i;
    if (!nav) return;
    for (i = 0; i < TOOLS.length; i += 1) {
      if (i === 0) nav.appendChild(heading("Tools"));
      link = document.createElement("a");
      link.className = "desk-only";
      link.href = TOOLS[i].href;
      link.textContent = TOOLS[i].label;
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
}());
