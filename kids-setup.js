/* Kids Room settings, opened from Control Server's menu on the Mac. */
(function () {
  "use strict";
  var toast = window.AV.toast, token = "", settings = null, help = null, found = "", dirty = false;
  var BUTTONS = [["tvOn", "TV on"], ["tvOff", "TV off"], ["wake", "Wake the Apple TV"], ["playlister", "Open Playlister"], ["up", "Up"], ["down", "Down"],
    ["left", "Left"], ["right", "Right"], ["ok", "OK"], ["back", "Go back"], ["play", "Play or pause"]];
  var TEXTS = ["mixer", "appleTV", "contact", "soundAt", "tvOffAt", "logoAfter"];
  function byId(id) { return document.getElementById(id); }
  function make(tag, className, content) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (content) node.textContent = content;
    if (tag === "button") node.type = "button";
    return node;
  }
  function send(method, path, body, done, pass) {
    var xhr = new XMLHttpRequest();
    xhr.open(method, path, true);
    xhr.timeout = 12000;
    if (method !== "GET") { xhr.setRequestHeader("Content-Type", "application/json"); xhr.setRequestHeader("X-AVControl", "1"); }
    if (token) xhr.setRequestHeader("X-AVControl-Admin", token);
    if (pass) xhr.setRequestHeader("X-AVControl-Pass", pass);
    xhr.onloadend = function () {
      var reply = {};
      try { reply = JSON.parse(xhr.responseText) || {}; } catch (e) {}
      if (xhr.status === 401 && path !== "/api/room/unlock" && method !== "GET") { unlock(function () { send(method, path, body, done); }); return; }
      done(xhr.status, reply);
    };
    xhr.send(body ? JSON.stringify(body) : null);
  }
  function said(status, reply) { toast(reply.message || (status === 200 ? "Done." : "Can’t reach Control Server."), status === 200 ? "ok" : "err"); }
  function unlock(next) {
    window.AVPin.ask(function (pass) {
      send("POST", "/api/room/unlock", {}, function (status, reply) {
        if (status !== 200) { said(status, reply); return; }
        token = reply.token;
        next();
      }, pass);
    }, "Settings PIN");
  }

  function word(node, state, good) {
    node.textContent = state === "ok" ? good || "Working" : state === "down" ? "Not answering" : "Not checked yet";
    node.className = "n " + (state === "ok" ? "ok" : state === "down" ? "bad" : "");
  }
  function status(s) {
    word(byId("mixerState"), s.mixer, s.demo ? "Demo" : "Working: " + s.model);
    word(byId("appleState"), s.appleTV);
    word(byId("lightsState"), s.lights, s.demo ? "Demo" : "Working");
    byId("callsState").textContent = { off: "Off. Set it up downstairs, on Control’s Devices page", lost: "Downstairs isn’t answering, or none of its screens are open", ready: "Ready" }[s.calls];
    byId("callsState").className = "n " + ({ lost: "bad", ready: "ok" }[s.calls] || "");
    word(byId("companionState"), s.companion);
    byId("companionState").textContent = s.companionAddress + ". " + (s.companion === "unset" ? "Checked once a button is set" : byId("companionState").textContent);
  }
  function demoChanged() { byId("mixer").disabled = byId("find").disabled = byId("demo").checked; }
  function fill(reply) {
    settings = reply.settings;
    help = reply.help;
    drawTopics();
    byId("lightsAddress").value = settings.lights.address;
    drawPresets(reply.lights);
    TEXTS.forEach(function (id) { byId(id).value = settings[id]; });
    byId("demo").checked = settings.mixer === "demo";
    if (byId("demo").checked) byId("mixer").value = "";
    demoChanged();
    BUTTONS.forEach(function (b) { byId("b-" + b[0]).value = settings.buttons[b[0]]; });
    drawInputs();
    status(reply.status);
    dirty = false;
  }
  function drawTopics() {
    var box = byId("topics"), list = settings.help;
    function button(words, label, off, run) {
      var b = make("button", "b", words);
      b.setAttribute("aria-label", label); b.title = label; b.disabled = off;
      b.onclick = function () { run(); dirty = true; drawTopics(); };
      return b;
    }
    box.innerHTML = "";
    list.forEach(function (topic, n) {
      var card = make("div", "box topic"), top = make("div", "top"), title = make("input"), steps = make("textarea"), name = topic.title || "this problem";
      title.type = "text"; title.maxLength = help.title; title.value = topic.title; title.placeholder = "What’s wrong";
      title.setAttribute("aria-label", "Problem " + (n + 1));
      title.oninput = function () { topic.title = title.value; };
      steps.value = topic.steps.join("\n"); steps.placeholder = "One step per line";
      steps.setAttribute("aria-label", "Steps for " + name + ", one per line");
      steps.oninput = function () { topic.steps = steps.value.split("\n"); };
      top.appendChild(title);
      top.appendChild(button("↑", "Move " + name + " up", n === 0, function () { list.splice(n - 1, 0, list.splice(n, 1)[0]); }));
      top.appendChild(button("Remove", "Remove " + name, list.length === 1, function () { list.splice(n, 1); }));
      card.appendChild(top); card.appendChild(steps); box.appendChild(card);
    });
    byId("addTopic").disabled = list.length >= help.topics;
    byId("helpNote").textContent = "One step per line. Up to " + help.topics + " problems with " + help.steps + " steps each, so it fits the touchscreen. The touchscreen changes when you press Save.";
  }
  // Lists what is saved plus anything new on the controller.
  function drawPresets(lights) {
    var body = byId("presets"), list = settings.lights.presets, names = {}, shown = 0;
    found = JSON.stringify(lights.found);
    list.forEach(function (p) { if (p.show) shown += 1; });
    lights.found.forEach(function (p) {
      names[p.id] = p.name;
      if (list.some(function (q) { return q.id === p.id; })) return;
      list.push({ id: p.id, name: p.name.slice(0, 16), show: shown < lights.most, ask: false });
      shown += 1;
    });
    body.innerHTML = "";
    list.forEach(function (p) {
      var row = make("tr"), title = names[p.id] || "Preset id " + p.id, head = make("th", "", title);
      head.scope = "row"; row.appendChild(head);
      [field("text", p.name, "Name for " + title, function (v) { p.name = v; }),
        field("checkbox", p.show, "Show " + title + " on the touchscreen", function (v) { p.show = v; }),
        field("checkbox", p.ask, "Ask before " + title, function (v) { p.ask = v; })].forEach(function (node) {
        var td = make("td"); if (node.type === "text") node.maxLength = 16; td.appendChild(node); row.appendChild(td);
      });
      body.appendChild(row);
    });
    byId("presetsNote").textContent = list.length ? "Up to " + lights.most + " fit on the touchscreen. The wall panels keep working as they do now."
      : "Enter the address and press Save. The presets appear here once the controller answers.";
  }
  function field(type, value, label, set) {
    var node = make("input");
    node.type = type;
    node.setAttribute("aria-label", label);
    if (type === "checkbox") node.checked = value;
    else { node.value = value === null ? "" : value; if (type === "number") { node.min = -60; node.max = 10; node.step = "any"; } else node.maxLength = 14; }
    node.addEventListener("input", function () { dirty = true; set(type === "checkbox" ? node.checked : type === "number" ? (node.value === "" ? null : Number(node.value)) : node.value); });
    return node;
  }
  function drawInputs() {
    var body = byId("inputs");
    body.innerHTML = "";
    ["1", "2", "3", "4", "5-6", "7-8", "9-10", "11-12"].forEach(function (id) {
      var item = settings.inputs[id], row = make("tr"), title = id.replace("-", "–"), pick = make("select"), head = make("th", "", title);
      function cell(node) { var td = make("td"); td.appendChild(node); row.appendChild(td); }
      head.scope = "row"; row.appendChild(head);
      cell(field("text", item.name, "Name of input " + title, function (v) { item.name = v; }));
      cell(field("checkbox", item.show, "Show input " + title + " on the touchscreen", function (v) { item.show = v; }));
      cell(field("number", item.lo, "Quietest, input " + title, function (v) { item.lo = v; }));
      cell(field("number", item.normal, "Normal, input " + title, function (v) { item.normal = v; }));
      cell(field("number", item.hi, "Loudest, input " + title, function (v) { item.hi = v; }));
      pick.setAttribute("aria-label", "Back to normal sets input " + title);
      pick.appendChild(new Option("On", "")); pick.appendChild(new Option("Muted", "1"));
      pick.value = item.muted ? "1" : "";
      pick.addEventListener("change", function () { dirty = true; item.muted = pick.value === "1"; });
      cell(pick);
      body.appendChild(row);
    });
  }
  function save(done) {
    TEXTS.forEach(function (id) { settings[id] = byId(id).value.trim(); });
    settings.logoAfter = Number(settings.logoAfter);
    if (byId("demo").checked) settings.mixer = "demo";
    settings.lights.address = byId("lightsAddress").value.trim();
    BUTTONS.forEach(function (b) { settings.buttons[b[0]] = byId("b-" + b[0]).value.trim(); });
    send("PUT", "/api/room/setup", settings, function (code, reply) {
      if (code === 200) fill(reply);
      if (code !== 200 || !done) said(code, reply);
      if (code === 200 && done) done();
    });
  }

  BUTTONS.forEach(function (b) {
    var row = make("div", "r"), label = make("label", "", b[1]), input = make("input", "place"), test = make("button", "b", "Test");
    input.type = "text"; input.id = "b-" + b[0]; label.htmlFor = input.id; input.placeholder = "1/0/3"; input.autocomplete = "off";
    test.setAttribute("aria-label", "Test " + b[1]);
    test.onclick = function () { send("POST", "/api/room/admin/test", { button: b[0] }, function (code, reply) { said(code, code === 200 ? { message: b[1] + ": sent to Companion." } : reply); }); };
    row.appendChild(label); row.appendChild(input); row.appendChild(test);
    byId("buttons").appendChild(row);
  });
  document.addEventListener("input", function () { dirty = true; });
  byId("demo").addEventListener("change", demoChanged);
  byId("save").onclick = function () { save(); };
  byId("find").onclick = function () {
    byId("find").disabled = true;
    send("POST", "/api/room/admin/find", {}, function (code, reply) {
      var box = byId("found");
      demoChanged();
      if (code !== 200) { said(code, reply); return; }
      box.hidden = false; box.innerHTML = "";
      if (!reply.mixers.length) box.appendChild(make("span", "bad", "No mixer found. It has to be on, and on the same network as this Mac."));
      reply.mixers.forEach(function (m) {
        var use = make("button", "b", "Use " + m.model + " “" + m.name + "” at " + m.address);
        use.onclick = function () { byId("mixer").value = m.address; box.hidden = true; dirty = true; };
        box.appendChild(use);
      });
    });
  };
  byId("addTopic").onclick = function () {
    settings.help.push({ title: "", steps: [] });
    dirty = true;
    drawTopics();
    byId("topics").lastChild.querySelector("input").focus();
  };
  byId("originalHelp").onclick = function () {
    if (!window.confirm("Replace everything here with the original wording? Nothing changes on the touchscreen until you press Save.")) return;
    settings.help = JSON.parse(JSON.stringify(help.original));
    dirty = true;
    drawTopics();
  };
  byId("capture").onclick = function () {
    function go() {
      send("POST", "/api/room/admin/save", {}, function (code, reply) {
        said(code, reply);
        if (code === 200) send("GET", "/api/room/setup", null, function (c, r) { if (c === 200) fill(r); });
      });
    }
    if (dirty) save(go); else go();
  };
  Array.prototype.forEach.call(document.querySelectorAll("[data-tab]"), function (tab) {
    tab.onclick = function () {
      Array.prototype.forEach.call(document.querySelectorAll("[data-tab]"), function (other) {
        other.className = other === tab ? "on" : "";
        byId(other.getAttribute("data-tab")).hidden = other !== tab;
      });
    };
  });
  function open() {
    send("GET", "/api/room/setup", null, function (code, reply) {
      if (code !== 200) { said(code, reply); return; }
      fill(reply);
      byId("locked").hidden = true;
      byId("tabs").hidden = byId("save").hidden = byId("roomTab").hidden = false;
      setInterval(function () {
        send("GET", "/api/room/setup", null, function (c, r) {
          if (c !== 200) return;
          status(r.status);
          if (JSON.stringify(r.lights.found) !== found) drawPresets(r.lights);
        });
      }, 5000);
    });
  }
  byId("unlock").onclick = function () { unlock(open); };
  window.onbeforeunload = function () { if (dirty) return "Your changes aren’t saved."; };
  send("GET", "/api/pin", null, function (code, reply) {
    if (code === 200 && !reply.required) {
      byId("lockedText").textContent = "Set a PIN first: Control Server’s menu › Configuration… › Touchscreen PIN, then Save & Restart Server.";
      byId("unlock").hidden = true;
    }
  });
}());
