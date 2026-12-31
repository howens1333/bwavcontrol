/* Sound Level page: the live reading, recording controls and past recordings.
   Everything happens on the server (spl.py); closing this page stops nothing. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const DAYS = ["", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const level = value => value == null ? "–" : value.toFixed(1);
  const date = (ts, options) => new Date(ts * 1000).toLocaleString("en-US", options);
  const clock = minutes => new Date(2000, 0, 1, 0, minutes).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  const field = minutes => String(minutes / 60 | 0).padStart(2, "0") + ":" + String(minutes % 60).padStart(2, "0");
  const minutes = text => text.split(":").reduce((h, m) => h * 60 + Number(m), 0);
  function length(seconds) {
    const m = Math.round(seconds / 60), h = m / 60 | 0;
    return seconds < 60 ? Math.round(seconds) + " sec" : h ? h + " hr" + (m % 60 ? " " + m % 60 + " min" : "") : m + " min";
  }
  const WHY = {
    disconnected: () => "No sound meter is plugged into a Mac with Control.", connecting: () => "Connecting to the meter…",
    notResponding: where => "The meter" + where + " isn’t answering. Switch it on, and plug it straight into the Mac, not a hub or KVM.",
    accessDenied: where => "macOS is blocking the meter" + where + ". There, allow this app in System Settings, Privacy & Security, Input Monitoring, then plug the meter in again.",
    busy: where => "An old CM170 app is still open" + where + ". Quit it, so Control can read the meter.",
    stale: where => "No recent reading from the meter" + where + ".", error: where => "The meter" + where + " can’t be opened. Unplug it and plug it back in."
  };
  let state = null, open = null;
  function say(message, fine) { $("note").textContent = message || ""; $("note").classList.toggle("fine", !!fine); }

  async function send(path, method, body) {
    for (;;) {
      let answer;
      try { answer = await fetch(path, { method, body, headers: { "X-AVControl": "1", "X-AVControl-Unlock": AVPin.unlock() } }); }
      catch (e) { throw new Error("Can’t reach Control Server."); }
      if (answer.status === 401) {
        await new Promise((done, stop) => { if (!AVPin.ask(done, "Enter the PIN to change this.", true)) stop(new Error(AVPin.refused)); });
        continue;
      }
      const reply = await answer.json().catch(() => ({}));
      if (!answer.ok) throw new Error(reply.message || "That didn’t work.");
      return reply;
    }
  }
  async function change(path, body) {
    say("");
    try { show(await send(path, "POST", body && JSON.stringify(body))); await history(); return true; }
    catch (error) { say(error.message); return false; }
  }

  // ---------- right now ----------

  function show(next) {
    const before = state && state.recorder && state.recorder.active;
    state = next;
    const card = document.querySelector(".now"), warn = next.overRange || next.underRange, r = next.recorder;
    card.classList.toggle("off", !next.available); card.classList.toggle("warn", warn);
    $("level").textContent = next.available ? level(next.decibels) : "--.-";
    $("nowLabel").textContent = next.simulated ? "Pretend meter, for testing" : "Right now";
    $("under").textContent = !next.available ? (WHY[next.status] || WHY.stale)(next.source ? " on " + next.source : "")
      : (warn ? (next.overRange ? "Too loud" : "Too quiet") + " for the meter’s range" : next.unit + ", " + (next.timeWeighting || "").toLowerCase()) + " · " + next.source;
    $("record").disabled = $("editPlan").disabled = !r;
    if (!r) { $("recNote").textContent = "Recordings are unavailable on the server."; return; }
    const on = r.active;
    $("recTitle").textContent = on ? "Recording" : "Not recording"; $("recTitle").classList.toggle("on", !!on);
    $("record").textContent = on ? "Stop" : "Record";
    $("recNote").textContent = r.error || (on ? length(on.seconds) + ", " + on.count.toLocaleString() + (on.count === 1 ? " reading" : " readings") + (next.available ? "" : ". Waiting for the meter.") : "One reading every 5 seconds");
    const s = r.schedule;
    $("planNote").textContent = !s.enabled ? "Off" : DAYS[s.weekday] + ", " + clock(s.startMinutes) + " to " + clock(s.endMinutes);
    if (!!before !== !!on) history();
  }
  async function poll() {
    if (!document.hidden) {
      try { const answer = await fetch("/api/spl?live", { signal: AbortSignal.timeout ? AbortSignal.timeout(4000) : undefined }); show(await answer.json()); }
      catch (e) { document.querySelector(".now").classList.add("off"); $("level").textContent = "--.-"; $("under").textContent = "Can’t reach Control Server."; }
    }
    setTimeout(poll, 400);
  }

  // ---------- past recordings ----------

  function row(r) {
    const start = date(r.start, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
    const cell = (value, name) => make("span", {}, level(value), make("small", { textContent: name }));
    return make("button", { type: "button", className: "row", onclick: () => one(r.id), ariaPressed: String(!!open && open.id === r.id) },
      make("div", {}, make("b", { textContent: start }), make("small", { textContent: date(r.start, { hour: "numeric", minute: "2-digit" }) + ", " + (r.end ? length(r.seconds) : "recording now") + (r.kind === "manual" ? ", started by hand" : "") })),
      cell(r.leq, "average"), cell(r.max, "loudest"));
  }
  async function history() {
    try {
      const { recordings } = await (await fetch("/api/spl/history")).json();
      $("rows").replaceChildren(...(recordings.length ? recordings.map(row) : [make("p", { className: "empty", textContent: "No recordings yet." })]));
      for (const [i, line] of [...$("rows").querySelectorAll(".row")].entries()) line.dataset.id = recordings[i].id;
      // Always something in the chart: the newest one, until another is picked.
      if (recordings.length && !(open && recordings.some(r => r.id === open.id && !!r.end === !!open.end))) await one((open && recordings.find(r => r.id === open.id) || recordings[0]).id);
    } catch (e) { if (!$("rows").children.length) $("rows").replaceChildren(make("p", { className: "empty", textContent: "Can’t load the recordings." })); }
  }
  async function one(id) {
    let r;
    try { const answer = await fetch("/api/spl/recording?id=" + id); if (!answer.ok) throw 0; r = await answer.json(); }
    catch (e) { say("That recording couldn’t be opened."); return; }
    open = r;
    const unit = r.weighting && r.weighting !== "mixed" ? "dB" + r.weighting : "dB", time = ts => date(ts, { hour: "numeric", minute: "2-digit" });
    $("oneTitle").textContent = date(r.start, { weekday: "long", month: "long", day: "numeric" });
    $("oneKind").textContent = time(r.start) + (r.end ? " to " + time(r.end) : ", recording now");
    $("stats").replaceChildren(...[["Average, " + unit, r.leq], ["Loudest", r.max], ["Quietest", r.min], ["Median", r.median]].map(([name, value]) => make("div", {}, make("small", { textContent: name }), level(value))));
    $("csv").href = "/api/spl/csv?id=" + id;
    $("report").href = "playbook.html?recording=" + id;
    $("report").hidden = !r.end || !r.points.length;     // only a finished recording
    $("chartNote").textContent = r.points.length ? "Blue is the average and grey is the loudest reading at each moment. The average is Leq, which counts loud moments for more." : "The meter gave no readings during this recording.";
    $("oneCard").hidden = false;
    for (const line of $("rows").querySelectorAll(".row")) line.setAttribute("aria-pressed", String(line.dataset.id === String(id)));
    draw();
  }
  function draw() {
    const box = $("chart"), r = open, W = box.clientWidth, H = box.clientHeight;
    if (!r || !r.points.length || !W) { box.replaceChildren(); return; }
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), left = 34, bottom = 24;
    const low = Math.floor((Math.min(...r.points.map(p => p[1])) - 2) / 10) * 10, high = Math.max(low + 20, Math.ceil(Math.max(...r.points.map(p => p[2])) / 10) * 10);
    const last = Math.max(r.points[r.points.length - 1][0], 1), step = (r.points[1] || [5])[0] || 5;
    const x = t => left + t / last * (W - left), y = v => (H - bottom) - (v - low) / (high - low) * (H - bottom - 8);
    const add = (tag, props, words) => { const n = document.createElementNS(NS, tag); for (const k in props) n.setAttribute(k, props[k]); if (words) n.textContent = words; svg.append(n); };
    svg.setAttribute("role", "img"); svg.setAttribute("aria-label", "Sound level over time, from " + level(r.min) + " to " + level(r.max) + " decibels");
    for (let v = low; v <= high; v += 10) { add("line", { class: "grid", x1: left, x2: W, y1: y(v), y2: y(v) }); add("text", { x: 0, y: y(v) + 4 }, String(v)); }
    // Round clock times: the smallest step that leaves room for the labels.
    const every = [60, 300, 600, 900, 1800, 3600, 7200, 14400, 86400].find(e => last / e <= (W - left) / 90) || 604800, zone = new Date(r.start * 1000).getTimezoneOffset() * 60;
    for (let t = Math.ceil((r.start - zone) / every) * every + zone; t <= r.start + last; t += every) add("text", { x: Math.min(Math.max(x(t - r.start), left + 26), W - 26), y: H - 2, "text-anchor": "middle" }, date(t, { hour: "numeric", minute: "2-digit" }));
    // A break in the line where the meter gave nothing.
    const line = at => r.points.map((p, i) => (i && p[0] - r.points[i - 1][0] <= step * 3 ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[at]).toFixed(1)).join("");
    add("path", { class: "most", d: line(2) }); add("path", { class: "mean", d: line(1) });
    box.replaceChildren(svg);
  }

  // ---------- wiring ----------

  // Stopping takes a second tap within 4 seconds, in place of the PIN.
  let stopping = 0;
  $("record").onclick = () => {
    const active = state && state.recorder && state.recorder.active;
    if (active && Date.now() - stopping > 4000) { stopping = Date.now(); say("Tap Stop again to end this recording.", true); setTimeout(() => { if ($("note").textContent.startsWith("Tap Stop again")) say(""); }, 4000); return; }
    stopping = 0;
    change("/api/spl/" + (active ? "stop" : "start"));
  };
  $("editPlan").onclick = () => {
    const s = state.recorder.schedule;
    $("planOn").checked = s.enabled; $("planDay").value = s.weekday; $("planFrom").value = field(s.startMinutes); $("planTo").value = field(s.endMinutes);
    $("plan").hidden = !$("plan").hidden;
  };
  $("planCancel").onclick = () => { $("plan").hidden = true; };
  $("plan").onsubmit = async event => {
    event.preventDefault();
    if (await change("/api/spl/schedule", { enabled: $("planOn").checked, weekday: Number($("planDay").value), startMinutes: minutes($("planFrom").value), endMinutes: minutes($("planTo").value) })) $("plan").hidden = true;
  };
  // A recording still being made keeps growing.
  setInterval(() => { if (!document.hidden && open && !open.end) one(open.id); }, 60000);
  $("bringIn").onclick = () => $("oldFile").click();
  $("oldFile").onclick = () => { $("oldFile").value = ""; };
  $("oldFile").onchange = async () => {
    const file = $("oldFile").files[0];
    if (!file) return;
    say("Bringing in " + file.name + "…", true);
    try { const { added } = await send("/api/spl/import", "PUT", file); say(added ? "Brought in " + added + (added === 1 ? " recording." : " recordings.") : "Those recordings are already here.", true); await history(); }
    catch (error) { say(error.message); }
  };
  $("displayAddress").textContent = location.origin.replace("//localhost", "//127.0.0.1") + "/display";
  addEventListener("resize", draw);
  history(); poll();
}());
