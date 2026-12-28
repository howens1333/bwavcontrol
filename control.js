/* Control page buttons. Plain ES5 for the older Crestron browsers.

   These are plain button presses. Nothing here knows whether equipment is on
   or off, so nothing here says so. The only status shown is whether the press
   request went out. Requests go through this server, so the PIN applies and
   the reply can be read. */
(function () {
  "use strict";
  function byId(id) { return document.getElementById(id); }
  var toast = window.AV.toast;

  // Companion button locations: page/row/column.
  var BUTTONS = {
    "startup": "1/0/7",
    "shutdown": "1/0/8",
    "lighting:on": "1/0/1",
    "lighting:off": "1/0/2",
    "av": "1/0/3",
    "screens:on": "1/0/4",
    "screens:off": "1/0/5"
  };

  // Every button here is power, so each needs the PIN every time if one is set
  // (the server insists). With no PIN, whole-system power asks this question.
  var SYSTEM = {
    startup: { pin: "PIN to turn everything on", title: "Turn everything on?", body: "This powers up the whole system.", yes: "Turn on" },
    shutdown: { pin: "PIN to turn everything off", title: "Turn everything off?", body: "This shuts down the whole system.", yes: "Turn off" }
  };
  var sending = {}, confirming = "", confirmTimer, pinRequired = false;

  function pinText(name) { return SYSTEM[name] ? SYSTEM[name].pin : "PIN for power buttons"; }

  function press(name, pass) {
    if (sending[name]) return;
    sending[name] = true;
    toast("Sending command...");
    var xhr = new XMLHttpRequest(), done = false;
    function finish(status) {
      if (done) return;
      done = true;
      delete sending[name];
      if (status === 200) toast("Command sent", "ok");
      else if (status === 401) window.AVPin.ask(function (next) { press(name, next); }, pinText(name), true);
      else if (status === 204) toast("That button isn't set up in Companion", "err");
      else toast("Couldn't reach Companion", "err");
    }
    xhr.open("POST", "/companion/api/location/" + BUTTONS[name] + "/press", true);
    xhr.timeout = 8000;
    xhr.setRequestHeader("X-AVControl-Unlock", window.AVPin.unlock());
    if (pass) xhr.setRequestHeader("X-AVControl-Pass", pass);
    xhr.onload = function () { finish(xhr.status); };
    xhr.onerror = xhr.ontimeout = xhr.onabort = function () { finish(0); };
    xhr.send(null);
  }

  function closeConfirm() {
    clearTimeout(confirmTimer);
    byId("confirm").hidden = true;
  }
  function askSystem(name) {
    confirming = name;
    byId("dlgTitle").textContent = SYSTEM[name].title;
    byId("dlgBody").textContent = SYSTEM[name].body;
    byId("dlgOk").textContent = SYSTEM[name].yes;
    byId("dlgOk").className = "dlg-btn " + (name === "shutdown" ? "danger" : "go");
    byId("confirm").hidden = false;
    byId("dlgCancel").focus();
    // Walk away from the panel and it backs out on its own.
    clearTimeout(confirmTimer);
    confirmTimer = setTimeout(closeConfirm, 15000);
  }
  byId("dlgCancel").addEventListener("click", closeConfirm, false);
  byId("dlgOk").addEventListener("click", function () { closeConfirm(); press(confirming); }, false);
  byId("confirm").addEventListener("click", function (event) { if (event.target === byId("confirm")) closeConfirm(); }, false);

  function wire(button) {
    var position = button.getAttribute("data-position");
    var name = button.getAttribute("data-action") + (position ? ":" + position : "");
    button.addEventListener("click", function () {
      if (pinRequired) window.AVPin.ask(function (pass) { press(name, pass); }, pinText(name));
      else if (SYSTEM[name]) askSystem(name);
      else press(name);
    }, false);
  }
  var buttons = document.querySelectorAll("[data-action]"), i;
  for (i = 0; i < buttons.length; i += 1) wire(buttons[i]);

  var check = new XMLHttpRequest();
  check.open("GET", "/api/pin", true);
  check.onload = function () {
    try { pinRequired = !!JSON.parse(check.responseText).required; } catch (e) { /* the server still insists on the PIN */ }
  };
  check.send(null);

  window.AV.initHeader();
}());
