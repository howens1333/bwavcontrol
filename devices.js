/* Devices page. Three lists: this server and its updates (machine.py), the touchscreens and alerts
   (kids_calls.py), and what each Mac holds (devices.py). PC only, so newer JavaScript is fine. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const RELEASES = "https://github.com/howens1333/bwavcontrol/releases/latest";
  const ICON = {
    hall: "M4 20V9l8-5 8 5v11M9 20v-6h6v6", kids: "M4 5h16v11H4zM9 20h6M12 16v4", buttons: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
    touch: "M5 3h14v18H5zM10.5 18h3", mac: "M4 5h16v11H4zM2 19.5h20", restart: "M20 12a8 8 0 1 1-2.5-5.8M20 3v5h-5", open: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
    play: "M7 4v16l13-8z", check: "M5 12.5 10 17.5 19.5 7", plus: "M12 5v14M5 12h14", settings: "M4 7h9M17 7h3M15 4.5v5M4 17h3M11 17h9M9 14.5v5",
    bell: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4", bellOff: "M6 16v-5a6 6 0 0 1 9.5-4.9M18 11v5l2 2H8M10 21h4M4 4l16 16"
  };
  /* Every error code: what is wrong, what to do, how bad. Listed in the README too. */
  const CODES = {
    A1: ["The server isn’t answering", "Check that the server computer is on and its network cable is in.", "red"],
    A2: ["Buttons aren’t turned on yet", "On the server, type once: sudo avcontrol update", "yellow"],
    A3: ["That restart didn’t work", "", "red"],
    C1: ["Companion isn’t running", "Buttons and power won’t work until it’s started.", "red"],
    K1: ["Can’t reach the Kids Room", "Check that its computer is on, and the address in Settings, Kids Room address.", "red"],
    K2: ["That isn’t the Kids Room", "Something else answers at that address. Check it in Settings, Kids Room address.", "yellow"],
    T1: ["Not showing Control", "It’s on the network, but its page isn’t open. Reload it on the screen itself.", "yellow"],
    T2: ["Not on the network", "Check that it has power, its network cable, and that this is still its address.", "red"],
    T3: ["It didn’t come back", "The refresh was sent, but the page didn’t open again. Reload it on the screen itself.", "yellow"],
    M1: ["Sound meter isn’t answering", "Switch it on. If it is on, unplug it, take the batteries out for 30 seconds, then plug it straight into the Mac.", "yellow"],
    M2: ["Sound meter is blocked", "On that Mac: System Settings, Privacy & Security, Input Monitoring. Allow Control.", "yellow"],
    M3: ["Another app has the sound meter", "Quit the old CM170 app on that Mac.", "yellow"],
    M4: ["Sound meter can’t be opened", "Unplug it and plug it back in.", "yellow"],
    M5: ["ATEM has no picture", "It’s plugged in, but nothing is coming from it. Check that the ATEM is on.", "yellow"],
    M6: ["ATEM video is blocked", "On that Mac: System Settings, Privacy & Security, Camera. Allow Control.", "yellow"],
    M7: ["Alerts are blocked on this Mac", "On that Mac: System Settings, Notifications. Allow Control.", "yellow"]
  };
  const METER = { notResponding: "M1", accessDenied: "M2", busy: "M3", error: "M4" }, PROGRAM = { "no-video": "M5", "no-permission": "M6" };
  const WORDS = { green: "Working", yellow: "Needs a look", red: "Not working", gray: "Off" };

  let machine = null, calls = null, macs = null, lost = 0;    // the last answer of each; how many times in a row none came
  let tip = "", pinned = "", editing = "", adding = "", asking = false, manual = false, updated = "";
  let mine = null, shownDone = {}, flash = null;               // what was asked for from this page
  const drawn = {};

  try { updated = sessionStorage.getItem("devicesUpdated") || ""; sessionStorage.removeItem("devicesUpdated"); } catch (e) {}

  function make(tag, props, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter(c => c !== null && c !== undefined && c !== ""));
    return node;
  }
  function icon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); path.setAttribute("d", ICON[name]); svg.append(path);
    return svg;
  }
  function note(text) { $("note").textContent = text || ""; $("note").hidden = !text; }
  function iconButton(name, label, key, go, more) {
    const node = make("button", { type: "button", className: "icon-btn " + (more || ""), title: label, onclick: go }, icon(name));
    node.setAttribute("aria-label", label + (key ? " " + key : ""));
    node.dataset.key = label.split(" ")[0] + key;
    return node;
  }

  // ---- asking the server
  async function post(path, body, headers) {
    const answer = await fetch(path, { method: "POST", body: JSON.stringify(body), headers: { "X-AVControl": "1", "X-AVControl-Unlock": AVPin.unlock(), ...headers } }).catch(() => null);
    return { status: answer ? answer.status : 0, reply: answer ? await answer.json().catch(() => null) : null };
  }
  /* For settings: the PIN is needed once per computer. Resolves with the reply, or null. */
  function change(path, body, why) {
    return new Promise(done => {
      const attempt = async () => {
        const { status, reply } = await post(path, body);
        if (status === 401) { if (!AVPin.ask(attempt, why || "Enter the PIN to change this.", true)) { note(AVPin.refused); done(null); } return; }
        if (status === 200) { note(""); done(reply); return; }
        note(reply && reply.message || "Can’t reach the server.");
        done(null);
      };
      attempt();
    });
  }
  /* For restarts and updates: a fresh PIN every time, which also stops a slip of the mouse. */
  function command(what, why) {
    const send = async pass => {
      const { status, reply } = await post("/api/server/do", { do: what }, pass ? { "X-AVControl-Pass": pass } : {});
      asking = false;
      if (status === 200 && reply.job) { note(""); mine = { id: reply.job.id, do: what }; machine.job = reply.job; }
      else note(reply && reply.message || "Can’t reach the server.");
      draw();
    };
    if (machine.pin) AVPin.ask(send, "Enter the PIN to " + why + ".");
    else if (what === "update" || confirm(why[0].toUpperCase() + why.slice(1) + " now?")) send("");
  }
  async function saveScreens(edit, address) {
    const next = { address: address === undefined ? calls.address : address, screens: {} };
    for (const s of calls.screens) if (s.saved) next.screens[s.id] = { name: s.name, on: s.on };
    edit(next.screens);
    const reply = await change("/api/calls/screens", next);
    if (reply) { calls = reply; draw(true); }
    return !!reply;
  }

  // ---- one row
  function row(o) {
    const codes = (o.codes || []).map(c => typeof c === "string" ? [c, ...CODES[c]] : c);
    const color = codes.some(c => c[3] === "red") ? "red" : codes.length || o.busy ? "yellow" : o.color || "green";
    const health = codes.length ? codes[0][1] : o.busy ? "Reconnecting" : o.health || WORDS[color];
    const mark = make("div", { className: "mark " + color, title: health }, icon(o.icon), make("i", {}));
    mark.setAttribute("role", "img"); mark.setAttribute("aria-label", health);
    const name = make("h3", {});
    if (o.edit) {
      const button = make("button", { type: "button", textContent: o.name, title: "Rename or remove", onclick: () => { editing = editing === o.id ? "" : o.id; draw(true); const box = document.querySelector(".form.edit input"); if (box) box.focus(); } });
      button.dataset.key = "name" + o.id;
      name.append(button);
    } else name.textContent = o.name;
    const line = make("div", { className: "row" }, mark, make("div", { className: "what" }, name, make("div", { textContent: o.about || "" })));
    codes.forEach(([code, what, fix, bad]) => {
      const id = o.id + code, open = tip === id, spot = make("div", { className: "code " + bad });
      const button = make("button", { type: "button", textContent: code, onclick: e => { e.stopPropagation(); pinned = pinned === id ? "" : id; tip = pinned; draw(); } });
      button.dataset.key = id;
      button.setAttribute("aria-label", "Error " + code + ": " + what); button.setAttribute("aria-expanded", open);
      spot.onmouseenter = () => { if (tip !== id) { tip = id; draw(); } };
      spot.onmouseleave = () => { if (tip === id && pinned !== id) { tip = ""; draw(); } };
      spot.append(button);
      if (open) { const words = make("div", { className: "tip" }, make("strong", { textContent: what }), fix); words.setAttribute("role", "status"); spot.append(words); }
      line.append(spot);
    });
    line.append(...(o.tools || []).filter(Boolean));
    if (o.bell) {
      const on = o.bell.on, node = iconButton(on ? "bell" : "bellOff", on ? "Alerts on" : "Alerts off", "", o.bell.flip);
      node.setAttribute("aria-pressed", on); node.setAttribute("aria-label", "Alerts on " + o.name); node.dataset.key = "bell" + o.id;
      line.append(node);
    }
    return line;
  }
  /* The turning arrow: turns until the thing is really back, then a green check for a moment. */
  function turning(label, name, state, go, play) {
    const busy = label === "Refresh" ? "Refreshing" : play ? "Starting" : "Restarting";
    const node = iconButton(state === "done" ? "check" : play && state !== "going" ? "play" : "restart", state === "going" ? busy : state === "done" ? "Done" : label, name,
      state ? null : go, (play ? "play " : "") + (state || ""));
    if (state) node.setAttribute("aria-busy", state === "going");
    node.dataset.key = "turn" + name;
    return node;
  }
  function form(className, submit, ...children) {
    return make("form", { className: "form " + className, onsubmit: e => { e.preventDefault(); submit(); } }, ...children);
  }
  function field(label, value, placeholder, limit) {
    const input = make("input", { type: "text", value: value || "", placeholder: placeholder || "", autocomplete: "off", spellcheck: false, maxLength: limit || 30 });
    return [make("label", {}, label, input), input];
  }
  const button = (text, go, main) => make("button", { type: go ? "button" : "submit", className: "btn" + (main ? " main" : ""), textContent: text, onclick: go || null });

  // ---- the server
  function jobState(what) {
    const job = machine.job;
    if (job && job.state === "working" && (job.do === what || (job.do === "update" && what !== "restart companion"))) return "going";
    return flash === what ? "done" : "";
  }
  function failedCode(what) {
    const job = machine.job;
    return mine && job && job.id === mine.id && job.do === what && job.state === "failed" ? [["A3", CODES.A3[0], job.message, "red"]] : [];
  }
  function serverRows() {
    const working = machine.job && machine.job.state === "working", down = lost > 2, kidsHere = calls && /^(127\.|localhost)/.test(calls.address);
    const restart = (what, name, words, play) => { const s = jobState(what), node = turning(play ? "Start" : "Restart", name, s, () => command(what, words), play); if (!s && working) node.disabled = true; return node; };
    const hall = jobState("restart auditorium"), c = machine.companion, link = calls ? calls.link : "unset";
    const rows = [row({ id: "hall", name: "Auditorium", icon: "hall", about: "Control " + machine.version, busy: hall === "going" || (lost > 0 && !down),
      codes: down && !working ? ["A1"] : [...failedCode("restart auditorium"), ...(machine.linux && !machine.helper ? ["A2"] : [])],
      tools: [machine.helper && !down && restart("restart auditorium", "the Auditorium", "restart the Auditorium")] })];
    const kidsBusy = jobState("restart kids") === "going";
    rows.push(row({ id: "kids", name: "Kids Room", icon: "kids", busy: kidsBusy || link === "trying", color: link === "ok" ? "green" : "gray",
      health: link === "ok" ? "Working" : "Not set up",
      about: link === "unset" ? "Not set up" : kidsHere ? "On this server" : calls.address,
      codes: kidsBusy ? [] : [...failedCode("restart kids"), ...(link === "down" ? ["K1"] : link === "wrong" ? ["K2"] : [])],
      tools: [machine.helper && kidsHere && !down && restart("restart kids", "the Kids Room", "restart the Kids Room")] }));
    if (editing === "kids") {
      const [label, box] = field("Kids Room address", calls.address, "192.168.0.50", 100);
      rows.push(form("edit", async () => { if (await saveScreens(() => {}, box.value)) { editing = ""; draw(true); } }, label, button("Save", null, true), button("Cancel", () => { editing = ""; draw(true); })));
    }
    const companion = jobState("restart companion"), stopped = c.up === false && companion !== "going";
    const open = make("a", { className: "icon-btn", href: "http://" + (c.host || location.hostname) + ":" + c.port, target: "_blank", rel: "noopener", title: "Open" }, icon("open"));
    open.setAttribute("aria-label", "Open Companion");
    rows.push(row({ id: "companion", name: "Companion", icon: "buttons", about: c.version ? "Version " + c.version : c.host ? "On " + c.host : "Buttons and power",
      busy: companion === "going", color: c.up === null ? "gray" : "green", health: c.up === null ? "Looking" : "Working",
      codes: stopped ? [["C1", CODES.C1[0], CODES.C1[1] + (c.restart ? " Press play to start it." : c.host ? " Open it on the computer at " + c.host + "." : ""), "red"]] : failedCode("restart companion"),
      tools: [c.up && companion !== "going" && open, c.restart && restart("restart companion", "Companion", (stopped ? "start" : "restart") + " Companion", stopped)] }));
    return rows;
  }
  function about() {
    const u = machine.uptime, on = u === null ? "" : u < 5400 ? "on for " + Math.max(1, Math.round(u / 60)) + " minutes" : u < 172800 ? "on for " + Math.round(u / 3600) + " hours" : "on for " + Math.round(u / 86400) + " days";
    return [machine.address, on.replace(/^on for 1 minutes/, "on for 1 minute"), machine.heat === null ? "" : machine.heat + "°F"].filter(Boolean).join(", ");
  }

  // ---- updates
  function updateCard() {
    const u = machine.update, job = machine.job && machine.job.do === "update" ? machine.job : null, words = (title, text, bad) => make("div", {}, make("h2", { textContent: title }), make("p", { className: bad ? "bad" : "" }, ...[].concat(text)));
    if (job && job.state === "working") {
      const steps = [["Download", "From GitHub"], ["Check", "Signed by this project"], ["Restart", "Screens drop for a moment"], ["Make sure it works", "Or go back to " + (job.before || machine.version)]];
      const box = words("Updating Control", "You can leave this page. If the new version doesn’t start, " + (job.before || machine.version) + " comes back by itself.");
      box.append(make("ol", {}, ...steps.map(([a, b], i) => make("li", { className: i < job.step ? "past" : i === job.step ? "now" : "" }, a, make("small", { textContent: b })))));
      return [box];
    }
    if (updated) return [words("Control is up to date", "This server has " + machine.version + ". Touchscreens refresh by themselves."), make("div", { className: "buttons" }, button("OK", () => { updated = ""; draw(); }))];
    if (u.state === "ready") {
      if (asking) return [words("Update to " + u.version + " now?", "Every screen loses Control for about a minute. Don’t do this during a service." + (machine.pin ? " It asks for your PIN next." : "")),
        make("div", { className: "buttons" }, button("Not now", () => { asking = false; draw(); }), button("Update now", () => command("update", "update Control"), true))];
      if (!machine.helper) return [words("Version " + u.version + " is ready", ["This server has " + machine.version + ". On the server, type ", make("code", { textContent: "sudo avcontrol update" })])];
      const failed = job && job.state === "failed";
      return [words("Version " + u.version + " is ready", failed ? "The last try didn’t work. " + job.message : "This server has " + machine.version + ". Updating takes about a minute, and the touchscreens reconnect by themselves.", failed),
        make("div", { className: "buttons" }, button(failed ? "Try again" : "Update", () => { asking = true; draw(); }, true))];
    }
    if (!manual) return null;
    const close = make("div", { className: "buttons" }, button("OK", () => { manual = false; draw(); }));
    if (u.state === "checking" || u.state === "unknown") return [words("Looking for updates…", "This takes a few seconds.")];
    if (u.state === "failed") return [words("No update yet", u.message, true), close];
    return [words("Control is up to date", "This server has " + machine.version + ", the newest version."), close];
  }

  // ---- touchscreens and other browsers
  const isTouch = s => s.kind === "Touchscreen" || s.kind === "iPad";
  function editForm(s, name, extra) {
    const [label, box] = field("Name", name, s.label);
    return form("edit", async () => { if (await saveScreens(n => { n[s.id] = { name: box.value, on: s.on, kind: s.kind }; })) { editing = ""; draw(true); } },
      label, button("Save", null, true), extra, button("Cancel", () => { editing = ""; draw(true); }));
  }
  function bell(s) { return { on: s.on, flip: () => saveScreens(n => { n[s.id] = { name: s.name, on: !s.on, kind: s.kind }; }) }; }
  function screenRow(s) {
    const touch = s.kind === "Touchscreen", going = s.refresh === "going", codes = [];
    if (s.refresh === "failed") codes.push("T3");
    else if (!s.awake && !going && touch && s.network === true) codes.push("T1");
    else if (!s.awake && !going && touch && s.network === false) codes.push("T2");
    const rows = [row({ id: s.id, name: s.name || (touch ? "Touchscreen" : s.label), icon: isTouch(s) ? "touch" : "mac", about: s.address + (s.kind === "Touchscreen" ? "" : ", " + s.kind), edit: true, busy: going, codes,
      color: s.awake ? "green" : "gray", health: s.awake ? "Working" : touch ? "Looking for it" : "Not open",
      tools: [isTouch(s) && s.awake && turning("Refresh", s.name || s.address, s.refresh === "failed" ? "" : s.refresh, async () => { const r = await change("/api/calls/refresh", { id: s.id }, "Enter the PIN to refresh a screen."); if (r) { calls = r; draw(); } })],
      bell: bell(s) })];
    if (editing === s.id) rows.push(editForm(s, s.name, s.awake ? null : button("Remove", async () => { if (await saveScreens(n => { delete n[s.id]; })) { editing = ""; draw(true); } })));
    return rows;
  }
  function addScreenForm() {
    const [where, address] = field("Address", "", "192.168.0.50", 45), [what, name] = field("Name", "", "Lobby");
    return form("", async () => {
      const ip = address.value.trim().replace(/^https?:\/\//, "").replace(/[:/].*$/, "");
      if (!/^(\d{1,3}\.){3}\d{1,3}$/.test(ip) || ip.split(".").some(n => n > 255)) { note("The address looks like 192.168.0.50."); address.focus(); return; }
      const old = calls.screens.find(s => s.id === "at-" + ip);
      if (await saveScreens(n => { n["at-" + ip] = { name: name.value || (old ? old.name : ""), on: !!(old && old.on), kind: "Touchscreen" }; })) { adding = ""; draw(true); }
    }, where, what, button("Save", null, true), make("p", { textContent: "Then open " + pageAddress() + " on that screen." }));
  }
  const pageAddress = () => "http://" + (machine ? machine.address : location.hostname) + (location.port ? ":" + location.port : "");

  // ---- Macs: one that shares devices and one that gets alerts are the same Mac
  function macRows() {
    const apps = new Map(calls.screens.filter(s => s.kind === "Control app").map(s => [s.id, s]));
    const list = macs.devices.map(d => { const s = apps.get("app-" + d.id); apps.delete("app-" + d.id); return { d, s, name: s && s.name || d.name }; });
    for (const s of apps.values()) list.push({ d: null, s, name: s.name || s.label });
    list.sort((a, b) => a.name.localeCompare(b.name));
    return list.flatMap(({ d, s, name }) => {
      const online = !!(d && d.online || s && s.awake), id = d ? "app-" + d.id : s.id, screen = s || (d && !d.server ? { id, name: d.name, label: d.name, on: false, kind: "Control app" } : null);
      const has = [], codes = [];
      if (d && d.online) {
        if (d.reaper === "open") has.push("REAPER"); else if (d.reaper === "closed") has.push("REAPER (closed)");
        if (d.meter && d.meter !== "disconnected") has.push("Sound meter" + (d.meter === "live" && !d.sending.meter ? " (spare)" : ""));
        if (d.program && !["no-device", "offline"].includes(d.program)) has.push("ATEM" + (d.program === "live" && !d.sending.program ? " (spare)" : ""));
        if (METER[d.meter]) codes.push(METER[d.meter]);
        if (PROGRAM[d.program]) codes.push(PROGRAM[d.program]);
      }
      if (s && s.on && s.awake && s.notify === "blocked") codes.push("M7");
      const rows = [row({ id, name, icon: "mac", codes, edit: !!screen, color: online ? "green" : "gray", health: online ? "Working" : "Control isn’t open",
        about: (d && d.server ? "Runs the server" + (has.length ? ", " : "") : "") + has.join(", ") || (online ? "Control is open" : "Control isn’t open"), bell: screen ? bell(screen) : null })];
      if (screen && editing === id) {
        const remove = async () => {
          if (d && !confirm("Remove " + name + "? Its devices stop working here until it’s let in again.")) return;
          if (d) { const r = await change("/api/devices/forget", { id: d.id }, "Enter the PIN to remove a Mac."); if (!r) return; macs = r; }
          if (s && s.saved) await saveScreens(n => { delete n[id]; });
          editing = ""; draw(true);
        };
        rows.push(editForm(screen, name, d || !s.awake ? button("Remove", remove) : null));
      }
      return rows;
    });
  }
  function addMacForm() {
    return make("div", { className: "form" }, make("p", { textContent: "On that Mac, install Control and connect it to " + (machine ? machine.address : location.hostname) + ". It shows up here by itself. For a sound meter, ATEM or REAPER, choose Devices on This Mac… in its Control menu." }),
      make("a", { className: "btn main", href: RELEASES, target: "_blank", rel: "noopener", textContent: "Get Control for Mac" }));
  }

  // ---- drawing. A list is only rebuilt when it would look different, and never under someone's typing.
  function put(id, state, build, force) {
    const spot = $(id), key = JSON.stringify([state, tip, editing]), at = document.activeElement;
    if (!force && (drawn[id] === key || (spot.contains(at) && at.tagName === "INPUT"))) return;
    const focused = spot.contains(at) ? at.dataset.key : "";
    drawn[id] = key;
    spot.replaceChildren(...build());
    if (focused) { const again = [...spot.querySelectorAll("[data-key]")].find(n => n.dataset.key === focused); if (again) again.focus({ preventScroll: true }); }
  }
  function draw(force) {
    if (machine) {
      const { uptime, heat, boot, ...steady } = machine;
      put("serverRows", [steady, calls && [calls.address, calls.link], lost > 0, lost > 2, flash, mine], serverRows, force);
      if ($("about").textContent !== about()) $("about").textContent = about();
      const card = updateCard(), key = JSON.stringify([machine.update, machine.job, asking, manual, updated, machine.version, machine.helper]);
      $("update").hidden = !card;
      if (card && drawn.update !== key) { $("update").replaceChildren(...card); }
      drawn.update = key;
      $("menuCheck").hidden = !machine.linux;
    }
    if (calls) {
      const touch = calls.screens.filter(isTouch), rest = calls.screens.filter(s => !isTouch(s) && s.kind !== "Control app");
      put("screenRows", touch, () => touch.length ? touch.flatMap(screenRow) : [make("p", { className: "empty", textContent: "None yet. Open " + pageAddress() + " on a touchscreen, or press plus to add one by its address." })], force);
      $("others").hidden = !rest.length;
      $("others").firstChild.textContent = "Other browsers (" + rest.length + ")";
      put("otherRows", rest, () => rest.flatMap(screenRow), force);
      $("menuTest").disabled = !calls.screens.some(s => s.on);
      $("menuTest").title = $("menuTest").disabled ? "Turn on alerts for a screen or Mac first" : "";
    }
    if (calls && macs) put("macRows", [macs, calls.screens.filter(s => s.kind === "Control app")], () => { const rows = macRows(); return rows.length ? rows : [make("p", { className: "empty", textContent: "None yet. Press plus to add one." })]; }, force);
    for (const [id, what, build] of [["screenForm", "screen", addScreenForm], ["macForm", "mac", addMacForm]]) {
      if ((drawn[id] || "") === adding) continue;
      drawn[id] = adding;
      $(id).replaceChildren(...(adding === what ? [build()] : []));
      $(what === "mac" ? "addMac" : "addScreen").setAttribute("aria-expanded", adding === what);
    }
  }

  // ---- keeping up
  function settle() {
    const job = machine.job;
    if (!mine || !job || job.id !== mine.id || job.state === "working" || shownDone[job.id]) return;
    shownDone[job.id] = true;
    if (job.state !== "done") return;
    if (job.do === "update") {
      try { sessionStorage.setItem("devicesUpdated", machine.version); } catch (e) {}
      location.reload();                              // this page itself may have changed
      return;
    }
    flash = job.do;
    setTimeout(() => { flash = null; draw(); }, 1800);
  }
  const get = async path => { const answer = await fetch(path, { signal: AbortSignal.timeout(6000) }); if (!answer.ok) throw new Error(answer.status); return answer.json(); };
  let round = 0;
  async function poll() {
    const started = ++round;
    if (!document.hidden) {
      const before = JSON.stringify(calls);
      try {
        const [a, b, c] = await Promise.all([get("/api/server?live"), get("/api/calls/screens"), get("/api/devices?live")]);
        machine = a; macs = c; lost = 0;
        if (JSON.stringify(calls) === before) calls = b;    // otherwise something was saved meanwhile
        settle();
      } catch (e) {
        lost += 1;
        if (!machine && lost > 1) note("Can’t reach the server.");
      }
      if (machine && $("note").textContent === "Can’t reach the server.") note("");
      draw();
    }
    const busy = machine && machine.job && machine.job.state === "working" || calls && calls.screens.some(s => s.refresh === "going") || machine && machine.update.state === "checking";
    setTimeout(() => { if (started === round) poll(); }, busy ? 1000 : 2500);
  }

  // ---- the buttons that are always there
  $("menuButton").append(icon("settings")); $("addScreen").append(icon("plus")); $("addMac").append(icon("plus"));
  const menu = open => { $("menu").hidden = !open; $("menuButton").setAttribute("aria-expanded", open); };
  $("menuButton").onclick = e => { e.stopPropagation(); menu($("menu").hidden); };
  $("menu").onclick = e => e.stopPropagation();
  document.addEventListener("click", () => { menu(false); if (pinned) { tip = pinned = ""; draw(); } });
  document.addEventListener("keydown", e => { if (e.key === "Escape") { menu(false); tip = pinned = ""; draw(); } });
  $("menuTest").onclick = async () => {
    const reply = await change("/api/calls/test", {}, "Enter the PIN to send a test alert.");
    if (!reply) { menu(false); return; }
    $("menuTest").textContent = "Test alert sent"; $("menuTest").className = "done";
    setTimeout(() => { $("menuTest").textContent = "Send a test alert"; $("menuTest").className = ""; menu(false); }, 1800);
  };
  $("menuKids").onclick = () => { menu(false); if (!machine || !calls) return; editing = "kids"; draw(true); const box = $("serverRows").querySelector("input"); if (box) box.focus(); };
  $("menuCheck").onclick = async () => {
    menu(false); manual = true; updated = "";
    const { status, reply } = await post("/api/server/check", {});
    if (status === 200) { machine = reply; draw(); poll(); } else note("Can’t reach the server.");
  };
  const toggle = what => () => { adding = adding === what ? "" : what; draw(); const box = $("screenForm").querySelector("input"); if (box && adding === "screen") box.focus(); };
  $("addScreen").onclick = toggle("screen"); $("addMac").onclick = toggle("mac");
  poll();
}());
