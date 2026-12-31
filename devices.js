/* Devices page: which Macs are connected, and what each one holds (devices.py). */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  // [words, kind]. "none": nothing there. "bad": there, but something needs doing.
  const METER = { live: ["Sending readings"], connecting: ["Connecting…"], disconnected: ["Not plugged in", "none"], notResponding: ["Plugged in, but not answering. Switch it on, and plug it straight into the Mac, not a hub or KVM", "bad"],
    accessDenied: ["Blocked. Allow it in System Settings, Privacy & Security, Input Monitoring", "bad"], busy: ["An old CM170 app is still open. Quit it", "bad"], error: ["Can’t be opened. Unplug it and plug it back in", "bad"] };
  const PROGRAM = { live: ["Sending the picture"], starting: ["Starting…"], "no-device": ["Not plugged in", "none"], "no-video": ["Plugged in, but no picture", "bad"],
    "no-permission": ["Blocked. Allow it in System Settings, Privacy & Security, Camera", "bad"] };
  const REAPER = { open: ["Open"], closed: ["Installed, not open"], none: ["Not installed", "none"] };

  function lines(mac) {
    const list = make("dl", {});
    for (const [name, table, word, holds] of [["Sound meter", METER, mac.meter, "meter"], ["ATEM video", PROGRAM, mac.program, "program"], ["REAPER", REAPER, mac.reaper]]) {
      let [words, kind] = table[word] || ["Unknown", "none"];
      if (word === "live" && holds && !mac.sending[holds]) words = "Ready, but another Mac is being used";
      list.append(make("dt", { textContent: name }), make("dd", { textContent: words, className: kind || "" }));
    }
    return list;
  }
  function row(mac) {
    const about = mac.server ? "Runs the server" : mac.online ? mac.app || "Connected" : "Not connected";
    const line = make("div", { className: "mac" + (mac.online ? "" : " offline") }, make("h3", {}, mac.name, make("small", { textContent: about })),
      mac.online ? lines(mac) : make("dl", {}, make("dt", { textContent: "Devices" }), make("dd", { className: "none", textContent: mac.server ? "The Control Server app isn’t sending its devices" : "Open Control on that Mac to use them" })));
    if (!mac.server) line.append(make("button", { type: "button", className: "hl-btn small", textContent: "Remove", onclick: () => forget(mac) }));
    return line;
  }
  let shown = "";
  function show(reply) {
    const text = JSON.stringify(reply);
    if (text === shown) return;
    shown = text;
    $("rows").replaceChildren(...reply.devices.map(row));
    const on = reply.devices.filter(d => d.online).length;
    $("heading").textContent = on === 1 ? "1 Mac sharing" : on + " Macs sharing";
  }
  async function forget(mac) {
    if (!confirm("Remove " + mac.name + "? Its devices stop working here until it’s let in again.")) return;
    for (;;) {
      const answer = await fetch("/api/devices/forget", { method: "POST", body: JSON.stringify({ id: mac.id }), headers: { "X-AVControl": "1", "X-AVControl-Unlock": AVPin.unlock() } }).catch(() => null);
      if (answer && answer.status === 401) {
        if (!await new Promise(done => { if (!AVPin.ask(() => done(true), "Enter the PIN to remove a Mac.", true)) done(false); })) { $("note").textContent = AVPin.refused; return; }
        continue;
      }
      if (answer && answer.ok) { $("note").textContent = ""; show(await answer.json()); }
      else $("note").textContent = "That Mac couldn’t be removed.";
      return;
    }
  }
  async function poll() {
    if (!document.hidden) {
      try { show(await (await fetch("/api/devices?live")).json()); if (/reach/.test($("note").textContent)) $("note").textContent = ""; }
      catch (e) { $("note").textContent = "Can’t reach Control Server."; }
    }
    setTimeout(poll, 2000);
  }
  poll();
}());
