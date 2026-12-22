/* Sermon Export page: pick the message out of a recording and save it as an MP3.
   Everything happens in this browser; nothing is sent to the server. */
(function () {
  "use strict";
  const A = window.SermonAudio, $ = id => document.getElementById(id);
  const PADDING = 3;                            // seconds kept before the first word and after the last
  const CLOSE_UP = 20;                          // seconds shown around each cut
  const SOURCES = { mix: "Mono (both sides mixed)", stereo: "Stereo", one: "Mono, channel " };

  let wav = null, scan = null, name = "", length = 0;
  let start = 0, end = 0, cursor = 0, sources = [], lastUrl = "", exporting = false, channelsShown = "", exported = "";

  // ---------- helpers ----------

  const clamp = (v, low, high) => Math.max(low, Math.min(high, v));
  function clock(seconds, tenths) {
    const t = Math.max(0, tenths ? Math.round(seconds * 10) / 10 : Math.round(seconds));
    const h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, s = tenths ? (t % 60).toFixed(1) : String(Math.floor(t % 60));
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + s.padStart(tenths ? 4 : 2, "0");
  }
  function parseClock(value) {
    const parts = value.trim().split(":");
    if (parts.length > 3 || !parts.every(p => /^\d+(\.\d*)?$/.test(p))) return NaN;
    return parts.reduce((total, part) => total * 60 + Number(part), 0);
  }
  function bar(id, share) {
    $(id).hidden = share === null;
    $(id).firstElementChild.style.width = (share || 0) * 100 + "%";
  }

  let worker = null, waiting = null, jobs = 0;
  function ask(message, progress) {
    if (!worker) {
      worker = new Worker(window.SERMON_WORKER || "sermon-worker.js?v=20261222-1");
      worker.onerror = e => { if (waiting) waiting.fail(new Error(e.message || "The converter stopped.")); worker = null; };
      worker.onmessage = ({ data }) => {
        if (!waiting || data.id !== waiting.id) return;
        if (data.read) {
          A.piece(waiting.blob, data.from, data.to).then(
            bytes => worker.postMessage({ read: data.read, bytes }, [bytes]),
            error => worker.postMessage({ read: data.read, error: error.message }));
        } else if (data.progress !== undefined) waiting.progress(data.progress);
        else if (data.error) waiting.fail(new Error(data.error));
        else waiting.done(data.result);
      };
    }
    return new Promise((done, fail) => {
      waiting = { id: ++jobs, blob: message.wav.blob, done, fail, progress };
      worker.postMessage({ ...message, id: jobs, wav: { ...message.wav, blob: null } });
    });
  }

  // ---------- opening a file ----------

  /** MP3, M4A and so on: let the browser decode it, then treat it as a WAV. */
  async function decode(file) {
    if (file.size > 600e6) throw new Error("That file is too big to open in this format. Use a WAV file instead.");
    const whole = await A.piece(file, 0, file.size);
    let sound;
    try {
      sound = await new OfflineAudioContext(2, 1, 48000).decodeAudioData(whole);
    } catch (e) {
      throw new Error("This file couldn't be opened as audio. Try a WAV file from REAPER.");
    }
    const channels = Math.min(2, sound.numberOfChannels), parts = [], step = 1 << 20;
    const data = Array.from({ length: channels }, (_, c) => sound.getChannelData(c));
    for (let at = 0; at < sound.length; at += step) {
      const count = Math.min(step, sound.length - at), out = new Float32Array(count * channels);
      for (let c = 0; c < channels; c++) for (let i = 0; i < count; i++) out[i * channels + c] = data[c][at + i];
      parts.push(new Blob([out]));
    }
    return { blob: new Blob(parts), start: 0, rate: sound.sampleRate, channels, frame: channels * 4, bits: 32, float: true, frames: sound.length };
  }

  function sourceList(count) {
    const list = [];
    if (count === 1) return [{ label: "Mono", channels: [0], mono: true }];
    for (let c = 0; c + 1 < count; c += 2) {
      const which = count > 2 ? ", channels " + (c + 1) + "–" + (c + 2) : "";
      list.push({ label: SOURCES.mix + which, channels: [c, c + 1], mono: true });
      list.push({ label: SOURCES.stereo + which, channels: [c, c + 1], mono: false });
    }
    for (let c = 0; c < count; c++) list.push({ label: SOURCES.one + (c + 1) + " only" + (count === 2 ? (c ? " (right)" : " (left)") : ""), channels: [c], mono: true });
    return list;
  }

  async function open(file) {
    if (exporting) return;
    stop();
    $("editor").hidden = true; $("drop").hidden = false;
    $("openProblem").textContent = ""; $("scanNote").textContent = "Reading " + file.name;
    $("choose").disabled = true; bar("scanMeter", 0);
    try {
      const opened = await A.openWav(file) || await decode(file);
      if (opened.frames < opened.rate) throw new Error("This recording is less than a second long.");
      const list = sourceList(opened.channels);
      const result = await ask({ type: "scan", wav: opened, channels: list[0].channels }, p => bar("scanMeter", p));
      wav = opened; scan = result; name = file.name; sources = list; length = wav.frames / wav.rate;
    } catch (error) {
      $("openProblem").textContent = error.message;
      return;
    } finally {
      $("choose").disabled = false; bar("scanMeter", null);
      $("scanNote").textContent = "The file stays on this computer. It isn't uploaded.";
    }
    start = cursor = 0; end = length; exported = ""; channelsShown = sources[0].channels.join();
    $("source").replaceChildren(...sources.map((s, i) => new Option(s.label, i)));
    $("fileName").textContent = name;
    $("fileInfo").textContent = clock(length) + " long, " + wav.rate / 1000 + " kHz, " + (wav.channels === 1 ? "1 channel" : wav.channels + " channels");
    // REAPER puts the date in most file names; otherwise use when it was saved.
    const found = /(20\d\d)[-_. ]?(0[1-9]|1[0-2])[-_. ]?(0[1-9]|[12]\d|3[01])/.exec(name), saved = new Date(file.lastModified);
    $("date").value = found ? found.slice(1).join("-") : [saved.getFullYear(), String(saved.getMonth() + 1).padStart(2, "0"), String(saved.getDate()).padStart(2, "0")].join("-");
    $("title").value = ""; say("");
    $("drop").hidden = true; $("editor").hidden = false; $("export").textContent = "Export MP3";
    const ready = findMessage();
    update();
    if (ready && $("auto").checked) save();
  }

  /** Sets Start and End around the talking, and lists anything said separately. */
  function findMessage() {
    const talk = A.findTalk(scan.mono), box = $("found");
    if (!talk) {
      box.textContent = "No clear talking was found, so nothing was trimmed or exported. Set the start and end yourself.";
      return false;
    }
    start = Math.max(0, talk.main.start - PADDING); end = Math.min(length, talk.main.end + PADDING); cursor = start;
    box.textContent = "Found the message: first word at " + clock(talk.main.start) + ", last word at " + clock(talk.main.end) + ". Kept " + PADDING + " seconds on each side.";
    const row = (message, ...buttons) => {
      const line = document.createElement("div"), text = document.createElement("span");
      text.textContent = message; line.append(text);
      for (const [label, act] of buttons) {
        const b = document.createElement("button");
        b.type = "button"; b.className = "hl-btn small"; b.textContent = label; b.onclick = act; line.append(b);
      }
      box.append(line);
    };
    if (talk.main.restart) row("It opens with " + clock(talk.main.quiet - talk.main.start) + " of talking, then a " + Math.round(talk.main.restart - talk.main.quiet) + "-second pause.",
      ["Hear it", () => play(start, talk.main.quiet + 1)],
      ["Start after the pause", () => { setStart(talk.main.restart - PADDING); cursor = start; draw(); }]);
    for (const other of talk.others) {
      const early = other.end < talk.main.start;
      row("Left out: talking at " + clock(other.start) + " for " + clock(other.end - other.start) + (early ? ", before the message." : ", after the message."),
        ["Hear it", () => play(Math.max(0, other.start - 1), Math.min(length, other.end + 1))],
        ["Include it", () => {
          if (early) setStart(Math.min(start, Math.max(0, other.start - PADDING))); else setEnd(Math.max(end, other.end + PADDING));
          cursor = early ? start : end; draw();
        }]);
    }
    return true;
  }

  // ---------- drawing ----------

  function drawWave(canvas, from, to) {
    const ratio = window.devicePixelRatio || 1, w = Math.round(canvas.clientWidth * ratio), h = Math.round(canvas.clientHeight * ratio);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const g = canvas.getContext("2d"), per = scan.peaks.length / length, x = t => (t - from) / (to - from) * w;
    g.clearRect(0, 0, w, h);
    g.fillStyle = "#202a3a";
    g.fillRect(x(start), 0, x(end) - x(start), h);
    for (let px = 0; px < w; px++) {
      const t = from + px / w * (to - from), a = Math.floor(t * per), b = Math.max(a + 1, Math.floor((t + (to - from) / w) * per));
      let peak = 0;
      for (let i = Math.max(0, a); i < b && i < scan.peaks.length; i++) if (scan.peaks[i] > peak) peak = scan.peaks[i];
      if (t < 0 || t > length) continue;
      const tall = Math.max(ratio, Math.min(1, peak / scan.top) * h * 0.86);
      g.fillStyle = t >= start && t < end ? "#9bbfff" : "#59616b";
      g.fillRect(px, (h - tall) / 2, 1, tall);
    }
    g.font = "600 " + 12 * ratio + "px -apple-system, 'Segoe UI', sans-serif"; g.textBaseline = "top";
    for (const [t, label, side] of [[start, "Start", 1], [end, "End", -1]]) {
      if (t < from || t > to) continue;
      const wide = g.measureText(label).width + 12 * ratio, at = clamp(x(t), ratio, w - ratio);
      g.fillStyle = "#7be3b4";
      g.fillRect(at - ratio, 0, 2 * ratio, h);
      g.fillRect(side > 0 ? at : at - wide, 0, wide, 20 * ratio);
      g.fillStyle = "#14161a";
      g.fillText(label, (side > 0 ? at : at - wide) + 6 * ratio, 4 * ratio);
    }
    if (cursor >= from && cursor <= to) { g.fillStyle = "#fff"; g.fillRect(x(cursor) - ratio / 2, 0, ratio, h); }
  }
  const views = {
    waveAll: () => [0, length],
    waveStart: () => [start - CLOSE_UP / 2, start + CLOSE_UP / 2],
    waveEnd: () => [end - CLOSE_UP / 2, end + CLOSE_UP / 2]
  };
  let held = null;                              // a close-up stays still while dragging in it
  function draw() {
    if (!scan || $("editor").hidden) return;
    if (!scan.top) scan.top = Math.max(0.02, scan.peaks.reduce((a, b) => Math.max(a, b), 0));
    for (const id in views) drawWave($(id), ...(held && held.id === id ? held.range : views[id]()));
    $("now").textContent = clock(cursor, true);
  }

  // ---------- choices and numbers ----------

  const source = () => sources[$("source").value] || sources[0];
  function measured() {
    const s = source(), hops = s.mono ? scan.mono : scan.stereo;
    return A.loudness(hops, Math.round(start * 10), Math.round(end * 10));
  }
  function update() {
    if (!wav) return;
    for (const [id, value] of [["startTime", start], ["endTime", end]]) if (document.activeElement !== $(id)) $(id).value = clock(value, true);
    const loud = measured();
    $("length").textContent = clock(end - start);
    $("loudNow").textContent = Number.isFinite(loud) ? loud.toFixed(1).replace("-", "−") + " LUFS" : "Silent";
    $("size").textContent = "About " + Math.max(1, Math.round((end - start) * $("kbps").value / 8000)) + " MB";
    if (exported && !exporting && exported !== choices()) { exported = ""; say("You changed something since the last export. Export again to save it."); }
    $("export").disabled = exporting || !Number.isFinite(loud);
    draw();
  }
  const choices = () => [start, end, ...["title", "speaker", "date", "target", "source", "kbps"].map(id => $(id).value)].join("|");
  function setStart(t) { if (Number.isFinite(t)) start = clamp(t, 0, end - 1); update(); }
  function setEnd(t) { if (Number.isFinite(t)) end = clamp(t, start + 1, length); update(); }

  // ---------- playing ----------

  let context = null, playing = null;
  /** Plays straight from the file, at about the volume the MP3 will have. */
  async function play(from, until) {
    stop();
    context = context || new AudioContext();
    context.resume();
    const me = playing = { nodes: new Set() }, s = source(), loud = measured();
    const volume = context.createGain(); volume.connect(context.destination);
    let peak = 0.02;
    for (let i = Math.floor(start * 100), last = Math.min(scan.peaks.length, end * 100); i < last; i++) if (scan.peaks[i] > peak) peak = scan.peaks[i];
    volume.gain.value = Number.isFinite(loud) ? Math.min(0.98 / peak, Math.pow(10, ($("target").value - loud) / 20)) : 1;
    me.volume = volume;
    let at = Math.floor(from * wav.rate), when = 0;
    const last = Math.min(wav.frames, Math.floor(until * wav.rate));
    const tick = () => {
      if (playing !== me) return;
      if (when) cursor = clamp(until - (when - context.currentTime) - (last - at) / wav.rate, from, until);
      draw();
      if (when && at >= last && context.currentTime >= when) { stop(); return; }
      requestAnimationFrame(tick);
    };
    $("play").textContent = "Pause";
    tick();
    while (playing === me && at < last) {
      const data = A.mix(await A.read(wav, at, Math.min(wav.rate, last - at), s.channels), s.mono);
      if (playing !== me || !data[0].length) break;
      const buffer = context.createBuffer(data.length, data[0].length, wav.rate), node = context.createBufferSource();
      data.forEach((x, c) => buffer.copyToChannel(x, c));
      node.buffer = buffer; node.connect(volume);
      when = Math.max(when, context.currentTime + 0.05);
      node.start(when); when += buffer.duration; at += data[0].length;
      me.nodes.add(node); node.onended = () => me.nodes.delete(node);
      while (playing === me && when - context.currentTime > 2) await new Promise(r => setTimeout(r, 200));
    }
  }
  function stop() {
    if (!playing) return;
    playing.nodes.forEach(n => n.stop()); if (playing.volume) playing.volume.disconnect();
    playing = null; $("play").textContent = "Play"; draw();
  }
  const toggle = () => playing ? stop() : play(cursor >= length - 0.1 ? 0 : cursor, length);
  function seek(t) {
    const was = playing; cursor = clamp(t, 0, length);
    if (was) play(cursor, length); else draw();
  }

  // ---------- mouse ----------

  Object.keys(views).forEach(id => {
    const canvas = $(id), time = e => {
      const box = canvas.getBoundingClientRect(), [from, to] = held ? held.range : views[id]();
      return from + (e.clientX - box.left) / box.width * (to - from);
    };
    // The handle is the line plus its label.
    const near = e => {
      const box = canvas.getBoundingClientRect(), [from, to] = views[id](), y = e.clientY - box.top;
      const off = t => e.clientX - box.left - (t - from) / (to - from) * box.width;
      const hit = (d, side) => Math.abs(d) < 8 || (y < 22 && d * side > 0 && d * side < 44);
      return hit(off(start), 1) ? "start" : hit(off(end), -1) ? "end" : "";
    };
    canvas.addEventListener("pointerdown", e => {
      if (e.button) return;
      const grab = near(e);
      if (!grab) { seek(time(e)); return; }
      held = { id, range: views[id](), grab };
      held.off = time(e) - (grab === "start" ? start : end);
      canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointermove", e => {
      if (!held) canvas.style.cursor = near(e) ? "ew-resize" : "pointer";
      else if (held.id === id) (held.grab === "start" ? setStart : setEnd)(time(e) - held.off);
    });
    const drop = () => { held = null; draw(); };
    canvas.addEventListener("pointerup", drop);
    canvas.addEventListener("pointercancel", drop);
  });

  // ---------- export ----------

  function say(message, bad) { $("result").textContent = message; $("result").className = "result" + (bad ? " bad" : ""); }
  function fileTitle() {
    return [$("date").value, $("title").value.trim() || "Message", $("speaker").value.trim()].filter(Boolean).join(" - ").replace(/\s*:/g, " -").replace(/[\\/|]/g, "-").replace(/[*?"<>\u0000-\u001f]/g, "").trim() + ".mp3";
  }
  async function save(event) {
    if (event) event.preventDefault();
    if (exporting || !wav) return;
    stop();
    const using = choices();
    exporting = true; update(); say("Exporting…"); document.title = "Exporting… Sermon Export"; bar("exportMeter", 0);
    $("another").disabled = $("source").disabled = true;
    const s = source(), file = fileTitle(), title = $("title").value.trim() || "Message", date = $("date").value;
    try {
      const made = await ask({ type: "export", wav, job: {
        start, end, channels: s.channels, mono: s.mono, measured: measured(), target: Number($("target").value), kbps: Number($("kbps").value),
        tags: { TIT2: title, TPE1: $("speaker").value.trim(), TYER: date.slice(0, 4), TDAT: date ? date.slice(8, 10) + date.slice(5, 7) : "" }
      } }, p => bar("exportMeter", p));
      if (lastUrl) URL.revokeObjectURL(lastUrl);
      lastUrl = URL.createObjectURL(new Blob(made.parts, { type: "audio/mpeg" }));
      const link = document.createElement("a");
      link.href = lastUrl; link.download = file; link.textContent = "Save again";
      say("Saved " + file + " to your downloads, at " + made.loudness.toFixed(1).replace("-", "−") + " LUFS. ");
      $("result").append(link);
      link.click();
      exported = using; $("export").textContent = "Export again"; document.title = "Done: " + file;
    } catch (error) {
      document.title = "Sermon Export";
      say("The export didn't finish. " + error.message, true);
    } finally {
      exporting = false; bar("exportMeter", null);
      $("another").disabled = $("source").disabled = false; update();
    }
  }

  // ---------- wiring ----------

  // Safari can lose a file once its picker is cleared, so each pick gets a new one.
  let picker = $("file");
  const picked = () => { if (picker.files[0]) open(picker.files[0]); };
  picker.onchange = picked;
  $("choose").onclick = $("another").onclick = () => {
    if (picker.files[0]) {
      const fresh = picker.cloneNode(); fresh.value = ""; fresh.onchange = picked;
      picker.replaceWith(fresh); picker = fresh;
    }
    picker.click();
  };
  let depth = 0;
  addEventListener("dragenter", e => { e.preventDefault(); depth++; document.body.classList.add("dragging"); });
  addEventListener("dragleave", () => { if (!--depth) document.body.classList.remove("dragging"); });
  addEventListener("dragover", e => e.preventDefault());
  addEventListener("drop", e => {
    e.preventDefault(); depth = 0; document.body.classList.remove("dragging");
    if (e.dataTransfer.files[0] && !$("choose").disabled) open(e.dataTransfer.files[0]);
  });

  $("play").onclick = toggle;
  $("markStart").onclick = () => setStart(cursor);
  $("markEnd").onclick = () => setEnd(cursor);
  $("hearStart").onclick = () => play(start, Math.min(end, start + 6));
  $("hearEnd").onclick = () => play(Math.max(start, end - 6), end);
  $("startTime").onchange = e => { setStart(parseClock(e.target.value)); e.target.value = clock(start, true); };
  $("endTime").onchange = e => { setEnd(parseClock(e.target.value)); e.target.value = clock(end, true); };
  $("form").onsubmit = save;
  addEventListener("keydown", e => {
    if (!wav || $("editor").hidden || e.metaKey || e.ctrlKey || e.altKey || /INPUT|SELECT/.test(e.target.tagName)) return;
    const act = { " ": toggle, "[": () => setStart(cursor), "]": () => setEnd(cursor), ArrowLeft: () => seek(cursor - 5), ArrowRight: () => seek(cursor + 5) }[e.key];
    if (act) { e.preventDefault(); act(); }
  });
  addEventListener("resize", draw);
  addEventListener("beforeunload", e => { if (exporting) e.preventDefault(); });

  $("source").onchange = async () => {
    const s = source(), wanted = s.channels.join();
    stop();
    if (wanted !== channelsShown) {
      $("export").disabled = true; say("Reading those channels…");
      try { scan = await ask({ type: "scan", wav, channels: s.channels }, () => {}); channelsShown = wanted; say(""); }
      catch (error) { say(error.message, true); }
    }
    update();
  };

  for (const id of ["title", "date"]) $(id).addEventListener("change", update);
  try { $("auto").checked = localStorage.getItem("sermon.auto") !== "off"; } catch (e) {}
  $("auto").onchange = e => { try { localStorage.setItem("sermon.auto", e.target.checked ? "on" : "off"); } catch (x) {} };

  // The speaker and settings rarely change, so this browser remembers them.
  for (const id of ["speaker", "target", "kbps"]) {
    try { const old = localStorage.getItem("sermon." + id); if (old) $(id).value = old; } catch (e) {}
    $(id).addEventListener("change", () => { try { localStorage.setItem("sermon." + id, $(id).value); } catch (e) {} update(); });
  }
}());
