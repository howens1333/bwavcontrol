/* Lets the Playbook editor (playbook.html) keep its guides on Control Server
   (playbook.py) and read Control's sound level recordings. The editor itself is
   a copy: see macos/scripts/update_playbook.py. */
(function () {
  "use strict";
  const revs = new Map(), saved = new Map();     // guide id -> its version there, and exactly what was saved
  let unlocked = true, asking = false, queue = Promise.resolve();
  const printing = /[?&]print\b/.test(location.search);     // a tab opened only to print
  // Control's Mac app is a bare web view, which can't print. Browsers name themselves.
  const bare = !printing && /Macintosh/.test(navigator.userAgent) && !/Safari\/|Chrome\/|Firefox\//.test(navigator.userAgent);

  function askPin(message, next) {
    if (asking && document.querySelector(".pin-back") && document.querySelector(".pin-back").style.display !== "none") return;
    asking = true;
    if (document.activeElement) document.activeElement.blur();     // or the digits get typed into the guide
    AVPin.ask(() => { asking = false; unlocked = true; if (next) next(); }, message);
  }
  async function call(path, options = {}) {
    let answer;
    try { answer = await fetch(path, { ...options, headers: { "X-AVControl-Unlock": AVPin.unlock(), ...options.headers } }); }
    catch (e) { throw new Error("Can’t reach Control Server."); }
    if (answer.status === 401) {
      unlocked = false;
      askPin("Enter the PIN to save guides.", () => { const save = document.querySelector("#saveStatus"); if (save) window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true })); });
      throw new Error("Enter the PIN, then try again.");
    }
    if (!answer.ok && answer.status !== 409) throw new Error((await answer.json().catch(() => ({}))).message || "Control Server couldn’t do that.");
    return answer;
  }
  async function put(guide) {
    const body = JSON.stringify(guide);
    if (saved.get(guide.id) === body) return;
    const answer = await call("/api/playbook/" + guide.id, { method: "PUT", body, headers: { "X-Playbook-Rev": revs.get(guide.id) || "" } });
    if (answer.status === 409) {
      // Someone saved it from another computer. Keep theirs, and this one as a copy.
      guide.id = crypto.randomUUID ? crypto.randomUUID() : "copy" + Date.now() + Math.random().toString(36).slice(2);
      guide.title += " (my copy)";
      const name = document.querySelector("#documentName");
      if (name) name.value = guide.title;
      await put(guide);
      alert("Someone else changed this guide while you had it open. Theirs is untouched, and yours is now “" + guide.title + "”.");
      return;
    }
    revs.set(guide.id, (await answer.json()).rev);
    saved.set(guide.id, body);
  }

  // Control's sidebar, on computers. desktop.js fills in the rest of it.
  const nav = document.createElement("nav");
  nav.className = "bottom-nav";
  nav.setAttribute("aria-label", "Main navigation");
  for (const [href, name, label] of [["index.html", "home", "Home"], ["services.html", "control", "Power"], ["plan.html", "plan", "Today's Plan"], ["live.html", "live", "Cameras"], ["companion.html", "companion", "Companion"]]) {
    const link = document.createElement("a");
    link.href = href; link.dataset.nav = name; link.textContent = label;
    nav.append(link);
  }
  document.body.classList.add("hl");
  document.body.dataset.page = "playbook";
  document.body.append(nav);

  window.PlaybookHost = {
    home: "index.html",
    open: async () => {},
    async all() {
      const reply = await (await call("/api/playbook")).json();
      unlocked = reply.unlocked;
      return reply.guides;
    },
    async load(id) {
      const answer = await call("/api/playbook/" + id), text = await answer.text();
      revs.set(id, answer.headers.get("X-Playbook-Rev"));
      saved.set(id, text);
      return JSON.parse(text);
    },
    // One at a time, so an older save can never land after a newer one.
    save(guide) { const run = queue.then(() => put(guide)); queue = run.catch(() => {}); return run; },
    async remove(id) { await call("/api/playbook/" + id, { method: "DELETE" }); revs.delete(id); saved.delete(id); },
    opened() { if (!unlocked && !printing) askPin("Enter the PIN to make changes. Cancel to just look."); },
    async recordings() { return (await (await call("/api/spl/history")).json()).recordings; },
    async csv(id) { return (await call("/api/spl/csv?id=" + encodeURIComponent(id))).text(); },
    printElsewhere: bare ? id => { window.open("/playbook.html?print&guide=" + encodeURIComponent(id), "_blank"); } : null
  };
}());
