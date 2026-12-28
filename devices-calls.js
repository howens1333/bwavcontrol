/* Devices page: which screens get calls for help from the Kids Room (kids_calls.py). */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const LINK = { unset: ["Not set up", ""], trying: ["Connecting…", ""], ok: ["Connected", "good"], down: ["Can’t reach the Kids Room", "bad"], wrong: ["Something answers there, but it isn’t the Kids Room’s Control Server", "bad"] };
  let data = null, shown = "", saving = false;

  const note = text => { $("callsNote").textContent = text || ""; };
  async function send(path, body) {
    saving = true;
    try {
      for (;;) {
        const answer = await fetch(path, { method: "POST", body: JSON.stringify(body), headers: { "X-AVControl": "1", "X-AVControl-Unlock": AVPin.unlock() } }).catch(() => null);
        const reply = answer && await answer.json().catch(() => null);
        if (answer && answer.status === 401) {
          if (!await new Promise(done => { if (!AVPin.ask(() => done(true), "Enter the PIN to change this.", true)) done(false); })) { note(AVPin.refused); return; }
          continue;
        }
        if (answer && answer.ok) { note(""); show(reply, true); return; }
        note(reply && reply.message || "Can’t reach Control Server.");
        shown = "";
        return;
      }
    } finally { saving = false; }
  }
  function save(change) {
    const next = { address: data.address, screens: {} };
    for (const s of data.screens) if (s.on || s.name) next.screens[s.id] = { name: s.name, on: s.on };
    change(next);
    return send("/api/calls/screens", next);
  }
  function row(s) {
    const name = make("input", { type: "text", maxLength: 30, value: s.name, placeholder: s.label });
    name.setAttribute("aria-label", "Name for " + s.label);
    name.onchange = () => save(n => { n.screens[s.id] = { name: name.value, on: s.on }; });
    const on = make("input", { type: "checkbox", checked: s.on });
    on.onchange = () => save(n => { n.screens[s.id] = { name: name.value, on: on.checked }; });
    const about = [s.kind, s.address, s.awake ? "Open now" : "Not open"].filter(Boolean).join(" · ");
    const line = make("div", { className: "screen" }, make("div", {}, name, make("small", { textContent: about, className: s.on && !s.awake ? "bad" : "" })),
      make("label", {}, on, "Gets calls"));
    line.append(s.awake ? make("span", {}) : make("button", { type: "button", className: "hl-btn small", textContent: "Remove", onclick: () => save(n => { delete n.screens[s.id]; }) }));
    return line;
  }
  function show(reply, always) {
    const text = JSON.stringify(reply);
    data = reply;
    if (text === shown && !always) return;
    // Don't redraw a box while somebody is typing in it.
    if (!always && $("calls").contains(document.activeElement) && document.activeElement.type === "text") return;
    shown = text;
    $("callsAddress").value = reply.address;
    const [words, kind] = LINK[reply.link] || LINK.unset;
    $("callsLink").textContent = words;
    $("callsLink").className = kind;
    $("screens").replaceChildren(...reply.screens.map(row));
    $("callsTest").disabled = !reply.screens.some(s => s.on);
  }
  $("callsAddress").onchange = () => save(n => { n.address = $("callsAddress").value; });
  $("callsAddress").onkeydown = e => { if (e.key === "Enter") e.target.blur(); };
  $("callsTest").onclick = () => send("/api/calls/test", {});
  async function poll() {
    if (!document.hidden && !saving) {
      try { const reply = await (await fetch("/api/calls/screens")).json(); if (!saving) show(reply); } catch (e) {}
    }
    setTimeout(poll, 2500);
  }
  poll();
}());
