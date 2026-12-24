/* Live program picture, on Cameras and on Home. Plain ES5 for the older browser on the Crestron panel.
   Asks for one frame at a time and swaps two stacked images, so the picture
   can't flicker or fall behind. If frames stop, the last one is hidden: an old
   picture must never look live. */
(function () {
  "use strict";
  var FRAME_TIMEOUT = 5000, RETRY = 1000;
  function byId(id) { return document.getElementById(id); }
  var screenEl = byId("liveScreen"), reason = byId("liveReason");
  var front = byId("liveA"), back = byId("liveB");
  // Home asks less often, except while its picture is expanded.
  function pause() { return / h-open\b/.test(screenEl.className) ? 0 : Number(screenEl.getAttribute("data-every")) || 0; }
  var watching = document.body.className.indexOf("live-page") >= 0;
  // Lets the server send the newest picture this screen has not had yet.
  var viewer = String(Math.random()).slice(2);
  var request = 0, timer = null, live = false;

  function hidden() { return document.hidden === true; }

  function setLive(on) {
    if (on === live) return;
    live = on;
    screenEl.className = screenEl.className.replace(/\s*is-live/, "") + (on ? " is-live" : "");
    if (!on) { front.className = ""; back.className = ""; }
  }

  function explain() {
    var xhr = new XMLHttpRequest();
    xhr.open("GET", "/api/live/status", true);
    xhr.timeout = 4000;
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var text = "Can’t reach Control Server. Reconnecting…";
      if (xhr.status === 200) {
        try { text = JSON.parse(xhr.responseText).message || "Reconnecting…"; } catch (e) {}
      }
      reason.textContent = text;
    };
    xhr.send(null);
  }

  function next() {
    var mine = ++request, target = back;
    clearTimeout(timer);
    if (hidden()) { setLive(false); return; }

    function failed() {
      if (mine !== request) return;
      request++;
      clearTimeout(timer);
      setLive(false);
      explain();
      timer = setTimeout(next, RETRY);
    }
    target.onload = function () {
      if (mine !== request) return;
      target.className = "shown";
      front.className = "";
      back = front;
      front = target;
      setLive(true);
      clearTimeout(timer);
      var wait = pause();
      if (wait) timer = setTimeout(next, wait); else next();
    };
    target.onerror = failed;
    timer = setTimeout(failed, FRAME_TIMEOUT);
    target.src = "/api/live/frame?v=" + viewer + "&t=" + new Date().getTime() + "-" + mine;
  }

  function clock() {
    var now = new Date(), zone = "America/Chicago";
    byId("clockTime").textContent = now.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: zone });
    byId("clockDate").textContent = now.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric", timeZone: zone });
  }

  function swap(name, on) {
    document.body.className = document.body.className.replace(new RegExp("\\s*" + name), "") + (on ? " " + name : "");
  }
  // Cameras: tap the picture to fill the screen, and hide or show the buttons
  // under it. This browser remembers which. On Home it expands (home-expand.js).
  function controls() {
    var button = byId("camToggle"), away = false;
    function show() {
      swap("cam-hidden", away);
      button.textContent = away ? "Show controls" : "Hide controls";
      button.setAttribute("aria-expanded", String(!away));
    }
    try { away = window.localStorage.getItem("avCamHidden") === "1"; } catch (e) {}
    button.addEventListener("click", function (event) {
      event.stopPropagation();
      away = !away;
      try { window.localStorage.setItem("avCamHidden", away ? "1" : "0"); } catch (e) {}
      show();
    }, false);
    screenEl.addEventListener("click", function () { swap("live-full", document.body.className.indexOf("live-full") < 0); }, false);
    show();
  }
  if (watching) controls();

  clock();
  setInterval(clock, 1000);

  // Start after the page has loaded: a steady run of image requests before then
  // would keep the browser's loading spinner going forever.
  window.addEventListener("load", function () {
    document.addEventListener("visibilitychange", next, false);
    next();
  }, false);
}());
