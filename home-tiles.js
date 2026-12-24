/* The sound level tile on Home. Plain ES5 for the older Crestron browser.
   A level that isn't fresh is never shown: the server only calls one
   "available" for a couple of seconds after the meter sent it. */
(function () {
  "use strict";
  var EVERY = 1000, KEEP = 60;
  var level = document.getElementById("soundLevel"), unit = document.getElementById("soundUnit");
  var note = document.getElementById("soundNote"), chart = document.getElementById("soundLine");
  var range = document.getElementById("soundRange");
  var line = chart.getElementsByTagName("polyline")[0], past = [];

  function draw() {
    var low = Infinity, high = -Infinity, points = [], i;
    for (i = 0; i < past.length; i += 1) { low = Math.min(low, past[i]); high = Math.max(high, past[i]); }
    // At least 12 dB tall, so a quiet room doesn't look busy.
    var middle = (low + high) / 2, span = Math.max(12, high - low);
    for (i = 0; i < past.length; i += 1) points.push((i * 180 / (KEEP - 1)).toFixed(1) + "," + (30 - (past[i] - middle) / span * 52).toFixed(1));
    line.setAttribute("points", points.join(" "));
    range.textContent = "Last minute: " + low.toFixed(1) + " to " + high.toFixed(1) + " " + (unit.textContent || "dB");
  }
  function show(data) {
    var on = !!(data && data.available);
    level.textContent = on ? data.decibels.toFixed(1) : "--.-";
    unit.textContent = on ? data.unit || "dB" : "";
    note.hidden = on;
    chart.style.display = on ? "" : "none";
    if (on) { past.push(data.decibels); if (past.length > KEEP) past.shift(); draw(); return; }
    past = [];
    range.textContent = "";
    note.textContent = !data ? "Can’t reach Control Server" : data.status === "disconnected" ? "No meter plugged in" : "Waiting for the meter";
  }
  function poll() {
    if (document.hidden === true) { setTimeout(poll, EVERY); return; }
    var xhr = new XMLHttpRequest(), done = false;
    function finish(data) { if (done) return; done = true; show(data); setTimeout(poll, EVERY); }
    xhr.open("GET", "/api/spl?_=" + new Date().getTime(), true);
    xhr.timeout = 4000;
    xhr.onload = function () { var data = null; try { data = JSON.parse(xhr.responseText); } catch (e) {} finish(xhr.status === 200 ? data : null); };
    xhr.onerror = xhr.ontimeout = xhr.onabort = function () { finish(null); };
    xhr.send(null);
  }
  window.addEventListener("load", poll, false);
}());
