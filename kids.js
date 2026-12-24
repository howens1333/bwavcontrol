/* Kids Room touchscreen. Plain ES5 for the older Crestron browsers.
   Everything shown comes from the server (room.py), about once a second. */
(function () {
  "use strict";
  var toast = window.AV.toast, view = "room", state = null, misses = 0;
  var rows = {}, rowIds = "", token = "", strips = {}, stripIds = "", picked = "1", admin = null;

  function byId(id) { return document.getElementById(id); }
  function text(node, value) { if (node.textContent !== value) node.textContent = value; }
  function show(node, on) { if (node.hidden === on) node.hidden = !on; }
  function setClass(node, name) { if (node.className !== name) node.className = name; }
  function make(tag, className, content) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (content) node.textContent = content;
    if (tag === "button") node.type = "button";
    return node;
  }
  function tap(node, run) { node.addEventListener("click", run, false); }

  /* done(status, reply); status 0 = the server didn't answer. */
  function send(method, path, body, done, pass) {
    var xhr = new XMLHttpRequest(), over = false;
    function finish(status) {
      var reply = {};
      if (over) return;
      over = true;
      try { reply = JSON.parse(xhr.responseText) || {}; } catch (e) {}
      if (done) done(status, reply);
    }
    xhr.open(method, path, true);
    xhr.timeout = 12000;
    if (method !== "GET") {
      xhr.setRequestHeader("Content-Type", "application/json");
      xhr.setRequestHeader("X-AVControl", "1");
    }
    if (token) xhr.setRequestHeader("X-AVControl-Admin", token);
    if (pass) xhr.setRequestHeader("X-AVControl-Pass", pass);
    xhr.onload = function () { finish(xhr.status); };
    xhr.onerror = xhr.ontimeout = xhr.onabort = function () { finish(0); };
    xhr.send(body ? JSON.stringify(body) : null);
  }
  function said(status, reply) {
    if (status === 200) { if (reply.message) toast(reply.message, "ok"); }
    else toast(reply.message || "Can’t reach Control Server.", "err");
  }

  /* One slider for every screen. value() is 0 to 100. moved(value) is called
     while it moves, at most every 80 ms, and once more when it is let go. */
  function slider(node, upright, label, moved) {
    var knob = make("div", "knob"), rail = make("div", "rail"), fill = make("div", "fill");
    var at = null, holding = false, held = 0, timer = null, last = null, size = upright ? 28 : 34;
    rail.appendChild(fill); node.appendChild(rail); node.appendChild(knob);
    node.tabIndex = 0;
    node.setAttribute("role", "slider");
    node.setAttribute("aria-label", label);
    node.setAttribute("aria-valuemin", "0"); node.setAttribute("aria-valuemax", "100");
    if (upright) node.setAttribute("aria-orientation", "vertical");

    function place(value) { return "calc(" + size / 2 + "px + (100% - " + size + "px) * " + value / 100 + ")"; }
    function draw() {
      node.setAttribute("aria-valuenow", String(Math.round(at)));
      if (upright) knob.style.bottom = place(at);
      else { knob.style.left = place(at); fill.style.width = place(at); }
    }
    function tell() {
      if (timer) return;
      timer = setTimeout(function () { timer = null; if (last !== at) { last = at; moved(at); } }, 80);
    }
    function move(value) {
      at = Math.max(0, Math.min(100, value));
      held = new Date().getTime();
      draw(); tell();
    }
    function point(x, y) {
      var box = node.getBoundingClientRect();
      move(upright ? (box.bottom - size / 2 - y) / (box.height - size) * 100 : (x - box.left - size / 2) / (box.width - size) * 100);
    }
    function let_go() { holding = false; held = new Date().getTime(); }
    node.addEventListener("touchstart", function (e) { if (node.off) return; e.preventDefault(); holding = true; point(e.touches[0].clientX, e.touches[0].clientY); }, false);
    node.addEventListener("touchmove", function (e) { if (!holding) return; e.preventDefault(); point(e.touches[0].clientX, e.touches[0].clientY); }, false);
    node.addEventListener("touchend", let_go, false);
    node.addEventListener("touchcancel", let_go, false);
    node.addEventListener("mousedown", function (e) {
      if (node.off || e.button) return;
      e.preventDefault(); node.focus(); holding = true; point(e.clientX, e.clientY);
      function drag(m) { point(m.clientX, m.clientY); }
      function up() { let_go(); document.removeEventListener("mousemove", drag, false); document.removeEventListener("mouseup", up, false); }
      document.addEventListener("mousemove", drag, false);
      document.addEventListener("mouseup", up, false);
    }, false);
    node.addEventListener("keydown", function (e) {
      var step = { 37: -2, 40: -2, 39: 2, 38: 2 }[e.keyCode];
      if (!step || node.off || at === null) return;
      e.preventDefault(); move(at + step);
    }, false);
    return {
      place: place,
      show: function (value) {
        node.off = value === null;
        knob.style.display = value === null ? "none" : "";
        // Leave it alone while someone is using it and the mixer is catching up.
        if (value === null || holding || new Date().getTime() - held < 1500) return;
        if (at !== value) { at = last = value; draw(); }
      }
    };
  }

  /* ---- Room ---- */
  function buildRows(inputs) {
    byId("rows").innerHTML = "";
    rows = {};
    inputs.forEach(function (input) {
      var row = make("div", "row"), who = make("div", "who"), name = make("b", "", input.name), note = make("span");
      var track = make("div", "track across"), mark = make("div", "mark", "Normal"), mute = make("button", "b");
      who.appendChild(name); who.appendChild(note);
      row.appendChild(who); row.appendChild(track); row.appendChild(mute);
      byId("rows").appendChild(row);
      var item = rows[input.id] = { row: row, note: note, mark: mark, mute: mute, muted: null };
      item.slider = slider(track, false, input.name + " volume", function (value) {
        send("POST", "/api/room/level", { id: input.id, level: value }, function (status, reply) { if (status !== 200) said(status, reply); });
      });
      track.appendChild(mark);
      tap(mute, function () {
        if (item.muted === null) return;
        mute.disabled = true;
        send("POST", "/api/room/mute", { id: input.id, muted: !item.muted }, function (status, reply) {
          mute.disabled = false;
          if (status !== 200) said(status, reply);
          poll();
        });
      });
    });
  }
  function drawRoom() {
    var ids = state.inputs.map(function (i) { return i.id + i.name; }).join("|"), ok = state.mixer === "ok";
    if (ids !== rowIds) { rowIds = ids; buildRows(state.inputs); }
    show(byId("sound"), ok);
    show(byId("mixerDown"), !ok);
    show(byId("normal"), ok && state.normal);
    text(byId("mixerTitle"), state.mixer === "unset" ? "The mixer isn’t set up yet" : "The mixer isn’t answering");
    text(byId("mixerText"), state.mixer === "unset" ? "Open Room Settings on the Mac to choose it."
      : "Check that the equipment rack has power. This screen reconnects by itself, usually within a minute.");
    state.inputs.forEach(function (input) {
      var item = rows[input.id];
      item.muted = input.muted;
      setClass(item.row, input.muted ? "row muted" : "row");
      text(item.note, input.muted === null ? "Reading" : input.muted ? "Muted" : "On");
      text(item.mute, input.muted ? "Unmute" : "Mute");
      setClass(item.mute, input.muted ? "b stop" : "b");
      item.mute.setAttribute("aria-label", (input.muted ? "Unmute " : "Mute ") + input.name);
      item.slider.show(input.level);
      item.mark.style.display = input.normal === null ? "none" : "";
      if (input.normal !== null) item.mark.style.left = item.slider.place(input.normal);
    });

    var keys = document.querySelectorAll("[data-key]"), any = state.tv || state.playlister, i;
    for (i = 0; i < keys.length; i += 1) {
      keys[i].disabled = !state.remote[keys[i].getAttribute("data-key")];
      any = any || !keys[i].disabled;
    }
    byId("reopen").disabled = !state.playlister;
    byId("tvPower").disabled = !state.tv;
    var down = state.companion === "down" ? "companion" : state.apple === "down" ? "apple" : "";
    show(byId("remote"), any && !down);
    show(byId("tvDown"), !any || !!down);
    show(byId("retry"), any); show(byId("tvStuck"), any);
    text(byId("tvTitle"), !any ? "TV controls aren’t set up yet" : down === "apple" ? "The Apple TV isn’t answering" : "TV controls aren’t answering");
    text(byId("tvText"), !any ? "For now, use the TV and Apple TV remotes."
      : ok ? "Your microphone still works. You can carry on while you fix this." : "Check that the equipment rack has power.");
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-key]"), function (button) {
    tap(button, function () {
      send("POST", "/api/room/key", { key: button.getAttribute("data-key") }, function (status, reply) { if (status !== 200) said(status, reply); });
    });
  });
  tap(byId("normal"), function () { send("POST", "/api/room/normal", {}, function (s, r) { said(s, r); poll(); }); });
  tap(byId("reopen"), function () { send("POST", "/api/room/playlister", {}, said); });
  tap(byId("retry"), function () {
    byId("retry").disabled = true;
    send("POST", "/api/room/retry", {}, function (status, reply) {
      byId("retry").disabled = false;
      if (status !== 200) { said(status, reply); return; }
      state = reply; draw();
      if (state.apple === "down" || state.companion === "down") toast("Still not answering.", "err");
      else toast("Connected again.", "ok");
    });
  });

  /* ---- Questions ---- */
  function ask(title, body, one, two) {
    text(byId("dlgTitle"), title); text(byId("dlgText"), body);
    [[byId("dlgOne"), one], [byId("dlgTwo"), two]].forEach(function (pair) {
      show(pair[0], !!pair[1]);
      if (!pair[1]) return;
      text(pair[0], pair[1].label);
      pair[0].className = "b " + pair[1].kind;
      pair[0].onclick = function () { show(byId("dialog"), false); pair[1].run(); };
    });
    show(byId("dialog"), true);
  }
  tap(byId("dlgCancel"), function () { show(byId("dialog"), false); });
  tap(byId("dialog"), function (e) { if (e.target === byId("dialog")) show(byId("dialog"), false); });
  function power(on) { return function () { send("POST", "/api/room/tv", { on: on }, said); }; }
  tap(byId("tvPower"), function () {
    // Nothing here can see whether the TV is on, so it asks instead of guessing.
    ask("Turn the TV on or off?", "Turning it on opens Playlister too. The microphone isn’t affected.",
      { label: "Turn off", kind: "stop", run: power(false) }, { label: "Turn on", kind: "go", run: power(true) });
  });

  /* ---- Help ---- */
  var WALL = "Check that the speaker switch on the wall is on.";
  var TOPICS = [
    ["No sound from the mic", ["Check that the switch on the mic is on.", "On the Room page, make sure it says On, not Muted.", "Put fresh batteries in the mic.", WALL]],
    ["Nothing on the TV", ["On the Room page, press TV on or off, then Turn on. Give it 30 seconds.", "Press Reopen Playlister.", "Press the power button on the TV’s own remote."]],
    ["Video has no sound", ["On the Room page, make sure Playlister says On.", "Slide Playlister up a little.", WALL]],
    ["Loud squeal", ["Mute the mic right away.", "Move the mic away from the speakers.", "Turn the mic down a little, then unmute it."]],
    ["Something else", ["On the Room page, press Back to normal.", "Turn the TV off, then turn it on again.", "Press Reopen Playlister and give it a minute."]]
  ];
  function topic(n) {
    var list = byId("steps"), buttons = byId("topics").children, i;
    for (i = 0; i < buttons.length; i += 1) buttons[i].className = i === n ? "b on" : "b";
    text(byId("topic"), TOPICS[n][0]);
    list.innerHTML = "";
    TOPICS[n][1].forEach(function (step, k) {
      var li = make("li");
      li.appendChild(make("b", "", String(k + 1))); li.appendChild(make("span", "", step));
      list.appendChild(li);
    });
  }
  TOPICS.forEach(function (t, n) { var b = make("button", "b", t[0]); tap(b, function () { topic(n); }); byId("topics").appendChild(b); });
  topic(0);

  /* ---- Admin ---- */
  function toPercent(db) { return Math.max(0, Math.min(100, (db + 60) / 70 * 100)); }
  function signed(n) { n = Math.round(n * 10) / 10; return (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n) + " dB"; }
  function level(db) { return db === null ? "–" : db <= -60 ? "Off" : signed(Math.round(db)); }

  function change(action, body, quiet) {
    body = body || {};
    send("POST", "/api/room/admin/" + action, body, function (status, reply) {
      if (status === 401) { lock("Admin locked. Enter the PIN to go on."); return; }
      if (status !== 200 || !quiet) said(status, reply);
      pollAdmin();
    });
  }
  function lock(message) {
    token = ""; admin = null;
    if (view === "admin") go("room");
    if (message) toast(message);
  }
  function unlock() {
    window.AVPin.ask(function (pass) {
      send("POST", "/api/room/unlock", {}, function (status, reply) {
        if (status !== 200) { said(status, reply); return; }
        token = reply.token;
        go("admin");
        pollAdmin();
      }, pass);
    }, "Admin PIN");
  }
  function buildStrips(list) {
    byId("strips").innerHTML = "";
    strips = {};
    list.forEach(function (c) {
      var strip = make("div", "strip"), pick = make("button", "b pick"), track = make("div", "track up"), zone = make("div", "zone");
      var db = make("div", "db"), mute = make("button", "b mute"), label = c.name || "Not used";
      pick.appendChild(make("span", "", c.id === "main" ? "Main" : c.id.replace("-", "–")));
      pick.appendChild(document.createTextNode(label));
      strip.appendChild(pick); strip.appendChild(track); strip.appendChild(db); strip.appendChild(mute);
      byId("strips").appendChild(strip);
      var item = strips[c.id] = { strip: strip, pick: pick, zone: zone, db: db, mute: mute, muted: null, used: !!c.name };
      item.slider = slider(track, true, label + " fader", function (value) {
        change("fader", { id: c.id, db: value <= 0 ? -90 : value / 100 * 70 - 60 }, true);
      });
      track.appendChild(zone);
      tap(pick, function () { picked = c.id; drawAdmin(); });
      tap(mute, function () { if (item.muted !== null) change("mute", { id: c.id, muted: !item.muted }, true); });
    });
  }
  function stepper(value, less, more) {
    var box = make("div");
    [["−", less, "Less"], ["+", more, "More"]].forEach(function (s) {
      var b = make("button", "b", s[0]); b.setAttribute("aria-label", s[2] + " " + value); tap(b, s[1]); box.appendChild(b);
    });
    return box;
  }
  function drawAdmin() {
    if (!admin) return;
    var ids = admin.strips.map(function (c) { return c.id + c.name; }).join("|"), current = null;
    if (ids !== stripIds) { stripIds = ids; buildStrips(admin.strips); }
    admin.strips.forEach(function (c) {
      var item = strips[c.id];
      if (c.id === picked) current = c;
      item.muted = c.muted;
      setClass(item.strip, item.used ? "strip" : "strip spare");
      setClass(item.pick, c.id === picked ? "b pick on" : "b pick");
      item.slider.show(c.db === null ? null : toPercent(c.db));
      text(item.db, level(c.db));
      text(item.mute, c.muted ? "Muted" : "Mute");
      setClass(item.mute, c.muted ? "b mute stop" : "b mute");
      item.zone.style.display = c.show ? "" : "none";
      item.zone.style.bottom = item.slider.place(toPercent(c.lo));
      item.zone.style.height = "calc((100% - 28px) * " + (toPercent(c.hi) - toPercent(c.lo)) / 100 + ")";
    });
    text(byId("toneTitle"), "Tone: " + (current.name || "input " + current.id));
    var bands = byId("bands"), key = JSON.stringify([current.id, current.eq, current.lowCut, current.lo, current.hi, current.show]);
    if (bands.drawn === key) return;
    bands.drawn = key;
    bands.innerHTML = "";
    if (!current.eq) bands.appendChild(make("div", "band", current.id === "main" ? "Set the speakers’ own EQ in the X Air app." : "Reading the mixer."));
    else {
      var cut = make("div", "band", "Low cut"), flip = make("button", "b wide", current.lowCut ? "Turn off" : "Turn on"), hold = make("div");
      cut.appendChild(make("strong", "", current.lowCut ? "On" : "Off"));
      tap(flip, function () { change("lowcut", { id: current.id, on: !current.lowCut }, true); });
      hold.appendChild(flip); cut.appendChild(hold); bands.appendChild(cut);
      ["Low", "Low mid", "High mid", "High"].forEach(function (name, n) {
        var band = make("div", "band", name);
        function by(step) { return function () { change("eq", { id: current.id, band: n, db: Math.max(-15, Math.min(15, Math.round(current.eq[n]) + step)) }, true); }; }
        band.appendChild(make("strong", "", signed(current.eq[n])));
        band.appendChild(stepper(name, by(-1), by(1)));
        bands.appendChild(band);
      });
    }
    var limits = byId("limitRows");
    limits.innerHTML = "";
    show(byId("limitsNone"), !current.show);
    if (!current.show) return;
    [["Quietest", "lo"], ["Loudest", "hi"]].forEach(function (l) {
      var row = make("div", "limit"), less, more;
      function by(step) {
        return function () {
          var next = { id: current.id, lo: current.lo, hi: current.hi };
          next[l[1]] = Math.max(-60, Math.min(10, Math.round(next[l[1]]) + step));
          change("limits", next, true);
        };
      }
      less = make("button", "b", "−"); less.setAttribute("aria-label", "Lower " + l[0]); tap(less, by(-1));
      more = make("button", "b", "+"); more.setAttribute("aria-label", "Raise " + l[0]); tap(more, by(1));
      row.appendChild(make("span", "", l[0])); row.appendChild(less); row.appendChild(make("strong", "", signed(current[l[1]]))); row.appendChild(more);
      limits.appendChild(row);
    });
  }
  function pollAdmin() {
    if (!token) return;
    var asked = token;
    send("GET", "/api/room/admin", null, function (status, reply) {
      if (asked !== token) return;
      if (status === 401) { lock("Admin locked itself."); return; }
      if (status !== 200) return;
      admin = reply; draw(); drawAdmin();
    });
  }
  tap(byId("save"), function () {
    ask("Save this as normal?", "Everything on the mixer as it is now, including what’s muted.", null,
      { label: "Save", kind: "go", run: function () { change("save"); } });
  });
  tap(byId("restart"), function () {
    ask("Restart Control Server?", "This screen stops for a few seconds. The sound keeps going.", null,
      { label: "Restart", kind: "stop", run: function () { change("restart"); } });
  });
  tap(byId("done"), function () { lock(); });

  /* ---- Pages ---- */
  function go(name) {
    var buttons = document.querySelectorAll("[data-go]"), i;
    if (name === "admin" && !token) { unlock(); return; }
    view = name;
    ["room", "help", "admin"].forEach(function (id) { show(byId(id), id === name); });
    show(byId("nav"), name !== "admin");
    show(byId("done"), name === "admin");
    for (i = 0; i < buttons.length; i += 1) buttons[i].className = buttons[i].getAttribute("data-go") === name ? "b on" : "b";
    draw();
  }
  function draw() {
    var words = "Everything is working", kind = "ok";
    if (misses > 2) { words = "Can’t reach Control Server"; kind = "bad"; }
    else if (!state) { words = "Connecting"; kind = ""; }
    else if (view === "admin") { words = "Volunteer limits don’t apply here." + (admin ? " Locks in " + Math.floor(admin.left / 60) + ":" + ("0" + admin.left % 60).slice(-2) : ""); kind = "bad"; }
    else if (state.demo) { words = "Demo: no real equipment"; kind = "bad"; }
    else if (state.mixer === "unset") { words = "Not set up yet"; kind = "bad"; }
    else if (state.mixer !== "ok") { words = "Mixer needs attention"; kind = "bad"; }
    else if (state.companion === "down") { words = "TV controls need attention"; kind = "bad"; }
    else if (state.apple === "down") { words = "Apple TV needs attention"; kind = "bad"; }
    text(byId("status"), words);
    byId("status").parentNode.className = "status " + kind;
    text(byId("title"), view === "admin" ? "Admin mixer" : state ? state.title : "Kids Room");
    if (!state) return;
    show(byId("contact"), !!state.contact);
    byId("contact").innerHTML = "Still not working? Call ";
    byId("contact").appendChild(make("b", "", state.contact));
    drawRoom();
  }
  function poll() {
    send("GET", "/api/room", null, function (status, reply) {
      if (status === 200) { misses = 0; state = reply; } else misses += 1;
      draw();
    });
  }
  Array.prototype.forEach.call(document.querySelectorAll("[data-go]"), function (b) { tap(b, function () { go(b.getAttribute("data-go")); }); });
  window.AV.initHeader();
  go("room");
  poll();
  setInterval(function () { poll(); pollAdmin(); }, 1000);
}());
