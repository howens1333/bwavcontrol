/* Guides page. The list and the PDFs live on the server (guides.py). When a PDF
   is added, this browser reads its text so search can look inside it. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const SECTIONS = ["Weekly", "Training", "Stage setup", "Systems", "Reports", "Updates", "Tools"];   // usual order; others follow

  // `guides` is everything; `shown` leaves out links the folder has a PDF for.
  // `tab` is the folder being looked at; search covers all of them.
  const MAIN = "Guides";
  let tabs = [MAIN], tab = MAIN;
  let guides = [], shown = [], text = {}, section = "", editing = false, busy = false, folderProblem = "";

  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, "0")).join("");
  const plain = words => words.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  function say(message, fine) { $("note").textContent = message || ""; $("note").classList.toggle("fine", !!fine); }

  // ---------- server ----------

  /** Sends something, asking for the PIN if this device hasn't entered it. */
  async function send(path, body) {
    for (;;) {
      let answer;
      try { answer = await fetch(path, { method: "PUT", body, headers: { "X-AVControl-Unlock": AVPin.unlock() } }); }
      catch (e) { throw new Error("Can’t reach Control Server."); }
      if (answer.status === 401) {
        await new Promise((done, stop) => {
          if (!AVPin.ask(done, "Enter the PIN to change guides.", true)) stop(new Error(AVPin.refused));
        });
        continue;
      }
      const reply = await answer.json().catch(() => ({}));
      if (!answer.ok) throw new Error(reply.message || "That couldn’t be saved.");
      return reply;
    }
  }
  async function saveList(next) {
    const wanted = (next || guides).filter(g => !g.folder).map(({ id, title, section: s, url }) => ({ id, title, section: s, url: url || "" }));
    take(await send("/api/guides", JSON.stringify({ guides: wanted })));
  }
  function take(reply) {
    guides = reply.guides; folderProblem = reply.folderProblem || "";
    shown = guides.filter(g => !g.replaced);
    tabs = reply.tabs || [MAIN];
    if (!tabs.includes(tab)) tab = MAIN;
  }
  async function load() {
    try {
      take(await (await fetch("/api/guides")).json());
      render();
      text = await (await fetch("/api/guides/text")).json();
      if ($("search").value) render();
      readFolder();
    } catch (e) { if (!guides.length) say("Can’t load the guides. Is Control Server running?"); }
  }
  /** Guides in the folder arrive without their text. The first browser to see
      one reads it for everybody. Online-only files are left alone, since
      reading one would download it. */
  let reading = false;
  async function readFolder() {
    if (reading) return;
    reading = true;
    for (const guide of guides.filter(g => g.folder && !g.read && !g.online)) {
      try {
        const file = await fetch("/guides/" + guide.id + ".pdf");
        if (!file.ok) continue;
        let pages = [];
        try { pages = await readText(file); } catch (e) { console.warn("No text from", guide.title, e); }
        await fetch("/api/guides/" + guide.id + ".json", { method: "PUT", body: JSON.stringify(pages), headers: { "X-Guide-Version": guide.version } });
        text[guide.id] = pages; guide.read = true;
        if ($("search").value) render();
      } catch (e) { break; }
    }
    reading = false;
  }
  /** Runs one change at a time and shows what went wrong, if anything. */
  async function change(work) {
    if (busy) return;
    busy = true; say("");
    try { await work(); }
    catch (error) { await load(); say(error.message); }
    finally { busy = false; render(); }
  }

  // ---------- searching ----------

  function sections() {
    const used = [...new Set(shown.filter(g => g.tab === tab).map(g => g.section))], place = s => { const i = SECTIONS.indexOf(s); return i < 0 ? SECTIONS.length : i; };
    return used.sort((a, b) => place(a) - place(b) || a.localeCompare(b));
  }
  function find(query) {
    const words = plain(query).split(" ").filter(Boolean), found = [];
    for (const guide of shown) {
      const name = plain(guide.title + " " + guide.section + (guide.tab === MAIN ? "" : " " + guide.tab)), pages = text[guide.id] || [];
      if (words.every(w => name.includes(w))) { found.push({ guide, rank: 0 }); continue; }
      // Best: one page with every word. Otherwise the words may be spread out.
      const left = words.filter(w => !name.includes(w)), lower = pages.map(plain);
      let page = lower.findIndex(p => words.every(w => p.includes(w))), rank = 1;
      if (page < 0) { page = lower.findIndex(p => left.every(w => p.includes(w))); rank = 2; }
      if (page < 0 && left.every(w => lower.some(p => p.includes(w)))) { page = lower.findIndex(p => p.includes(left[0])); rank = 3; }
      if (page >= 0) found.push({ guide, rank, page: page + 1, snippet: snippet(pages[page], left) });
    }
    return found.sort((a, b) => a.rank - b.rank);
  }
  function snippet(page, words) {
    const at = Math.max(0, page.toLowerCase().indexOf(words[0])), from = at < 50 ? 0 : page.indexOf(" ", at - 50) + 1;
    const piece = (from ? "…" : "") + page.slice(from, from + 150).trim() + "…", out = make("small", {});
    const parts = piece.split(new RegExp("(" + words.map(w => w.replace(/[^a-z0-9]/g, "")).join("|") + ")", "i"));
    parts.forEach((part, i) => out.append(i % 2 ? make("mark", { textContent: part }) : part));
    return out;
  }

  // ---------- drawing ----------

  function where(url) { try { return /sharepoint\.com$/.test(new URL(url).hostname) ? "SharePoint" : new URL(url).hostname; } catch (e) { return "Link"; } }

  function row({ guide, page, snippet: found, searching }) {
    const place = searching && tabs.length > 1 ? guide.tab : "", note = words => [place, words].filter(Boolean).join(" · ");
    const words = make("div", {}, make("b", { textContent: guide.title }));
    if (found) words.append(found);
    if (guide.pdf) return make("button", { type: "button", className: "row", onclick: () => open(guide, page) }, words, make("span", { textContent: note(page ? "Page " + page : guide.online ? "Online only" : "") }));
    if (guide.url) return make("a", { className: "row", href: guide.url, target: "_blank", rel: "noopener" }, words, make("span", { textContent: note(where(guide.url) + " ↗") }));
    return make("div", { className: "row" }, words, make("span", { textContent: note("No file yet") }));
  }

  function editRow(guide) {
    const save = (key, input) => {
      const value = input.value.trim();
      if (value === guide[key]) return;
      if (!value && key !== "url") { input.value = guide[key]; return; }
      change(() => saveList(guides.map(g => g.id === guide.id ? { ...g, [key]: value } : g)));
    };
    const field = (key, label, extra) => { const input = make("input", { value: guide[key] || "", ...extra }); input.setAttribute("aria-label", label); input.onchange = () => save(key, input); return input; };
    const group = field("section", "Section", { className: "sec" });
    group.setAttribute("list", "sectionNames");
    const line = make("div", { className: "row edit" }, field("title", "Title", { maxLength: 120 }), group);
    if (!guide.pdf) line.append(field("url", "Web address", { type: "url", placeholder: "https://…" }));
    const remove = make("button", { type: "button", textContent: "×", onclick: () => {
      if (confirm("Remove " + guide.title + " from the guides?")) change(() => saveList(guides.filter(g => g.id !== guide.id)));
    } });
    remove.setAttribute("aria-label", "Remove " + guide.title);
    line.append(make("span", { textContent: guide.pdf ? "PDF" : guide.url ? "Link" : "No file" }), remove);
    return line;
  }

  function render() {
    const query = $("search").value.trim(), names = sections();
    if (section && !names.includes(section)) section = "";
    $("shelves").hidden = tabs.length < 2;
    $("shelves").replaceChildren(...tabs.map(name => {
      const button = make("button", { type: "button", textContent: name, onclick: () => {
        tab = name; section = ""; editing = false; $("search").value = ""; close(); render();
      } });
      button.setAttribute("aria-pressed", String(!query && tab === name));
      return button;
    }));
    const here = shown.filter(g => g.tab === tab), all = tab === MAIN ? "All guides" : "Everything";
    $("sections").replaceChildren(...["", ...names].map(name => {
      const button = make("button", { type: "button", onclick: () => { section = name; $("search").value = ""; close(); render(); } },
        name || all, make("span", { textContent: here.filter(g => !name || g.section === name).length }));
      button.setAttribute("aria-pressed", String(!query && section === name));
      return button;
    }));
    $("sectionNames").replaceChildren(...[...new Set([...SECTIONS, ...names])].map(value => make("option", { value })));
    $("heading").textContent = query ? "Results" : section || (tab === MAIN ? all : tab);
    $("eyebrow").textContent = query ? "Search" : tab;
    $("manage").textContent = editing ? "Done" : "Manage";
    // The other tabs come straight from their folders, so there is nothing to manage here.
    $("manage").hidden = tab !== MAIN;
    $("tools").hidden = !editing;

    const rows = [];
    if (query) rows.push(...find(query).map(hit => row({ ...hit, searching: true })));
    else for (const name of section ? [section] : names) {
      if (!section) rows.push(make("h3", { textContent: name }));
      rows.push(...here.filter(g => g.section === name).map(g => editing && !g.folder ? editRow(g) : row({ guide: g })));
    }
    if (!rows.length) rows.push(make("p", { className: "empty", textContent: query ? "Nothing matches that. Try fewer words." : tab === MAIN ? "No guides yet. Click Manage, then add your PDFs." : "Nothing in the " + tab + " folder yet. PDFs you put there show up here by themselves." }));
    $("folderNote").textContent = folderProblem || (editing && here.some(g => g.folder) ? "Guides without boxes come from the guides folder. Change them there and they update here." : "");
    $("rows").replaceChildren(...rows);
  }

  function open(guide, page) {
    const address = "/guides/" + guide.id + ".pdf" + (page ? "#page=" + page : "");
    $("openTitle").textContent = guide.title; $("openSection").textContent = guide.section;
    $("frame").src = address; $("openAlone").href = address;
    $("listCard").hidden = true; $("viewer").hidden = false;
  }
  function close() {
    if ($("viewer").hidden) return;
    $("frame").src = "about:blank"; $("viewer").hidden = true; $("listCard").hidden = false;
  }

  // ---------- adding ----------

  let reader = null;
  async function readText(file) {
    reader = reader || import("./vendor/pdf.min.mjs");
    const pdfjs = await reader;
    pdfjs.GlobalWorkerOptions.workerSrc = "vendor/pdf.worker.min.mjs";
    const task = pdfjs.getDocument({ data: await file.arrayBuffer(), isEvalSupported: false }), pages = [];
    try {
      const pdf = await task.promise;
      for (let n = 1; n <= pdf.numPages; n++) {
        const content = await (await pdf.getPage(n)).getTextContent();
        pages.push(content.items.map(item => item.str + (item.hasEOL ? " " : "")).join("").replace(/\s+/g, " ").trim());
      }
    } finally { task.destroy(); }
    return pages;
  }

  /** A PDF takes the place of a link, or an older PDF, with the same title. */
  async function addPdf(file) {
    const title = file.name.replace(/\.pdf$/i, "").replace(/[_\s]+/g, " ").trim().slice(0, 120) || "Guide";
    const old = guides.find(g => !g.folder && plain(g.title) === plain(title)), id = old ? old.id : newId();
    // The PDF goes up before its link is dropped, so a failed upload loses nothing.
    if (!old) await saveList([...guides, { id, title, section: section || "Weekly", url: "" }]);
    else await saveList();
    await send("/api/guides/" + id + ".pdf", file);
    if (old && old.url) await saveList(guides.map(g => g.id === id ? { ...g, url: "" } : g));
    let pages = [];
    try { pages = await readText(file); } catch (e) { console.warn("No text from", file.name, e); }
    await send("/api/guides/" + id + ".json", JSON.stringify(pages));
    text[id] = pages;
    await saveList();
    return { title, silent: !pages.some(Boolean) };
  }
  /** A starter list: [{ title, section, url }]. Titles already here are left alone. */
  async function addList(file) {
    let items;
    try { items = JSON.parse(await file.text()); } catch (e) { items = null; }
    if (!Array.isArray(items) || !items.every(i => i && i.title && i.section)) throw new Error(file.name + " isn’t a list of guides.");
    const have = new Set(guides.map(g => plain(g.title)));
    const fresh = items.filter(i => !have.has(plain(i.title))).map(i => ({ id: newId(), title: i.title, section: i.section, url: i.url || "" }));
    await saveList([...guides, ...fresh]);
    return fresh.length;
  }
  function add(files) {
    if (tab !== MAIN) { tab = MAIN; section = ""; }
    change(async () => {
      let added = 0, silent = [], skipped = [], n = 0;
      for (const file of files) {
        say("Adding " + file.name + (files.length > 1 ? " (" + ++n + " of " + files.length + ")" : ""), true);
        if (/\.json$/i.test(file.name)) added += await addList(file);
        else if (/\.pdf$/i.test(file.name)) { const made = await addPdf(file); added++; if (made.silent) silent.push(made.title); }
        else skipped.push(file.name);
        render();
      }
      say([added ? "Added " + added + (added === 1 ? " guide." : " guides.") : "Nothing new to add.",
        silent.length ? "Search can only find these by title, because they’re scans: " + silent.join(", ") + "." : "",
        skipped.length ? "Only PDFs can be added, so these were skipped: " + skipped.join(", ") + "." : ""].filter(Boolean).join(" "), !silent.length && !skipped.length);
    });
  }

  // ---------- wiring ----------

  $("manage").onclick = () => { editing = !editing; $("search").value = ""; say(""); render(); };
  $("addFiles").onclick = () => $("files").click();
  $("files").onchange = () => { const picked = [...$("files").files]; if (picked.length) add(picked); };
  $("files").onclick = () => { $("files").value = ""; };
  $("addLink").onclick = () => {
    const url = (prompt("Paste the web address") || "").trim();
    if (!url) return;
    const title = (prompt("What should it be called?") || "").trim();
    if (title) change(() => saveList([...guides, { id: newId(), title, section: section || "Weekly", url }]));
  };
  $("back").onclick = close;
  $("search").oninput = () => { editing = false; close(); render(); };
  document.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
  let depth = 0;
  addEventListener("dragenter", e => { e.preventDefault(); depth++; document.body.classList.add("dragging"); });
  addEventListener("dragleave", () => { if (!--depth) document.body.classList.remove("dragging"); });
  addEventListener("dragover", e => e.preventDefault());
  addEventListener("drop", e => { e.preventDefault(); depth = 0; document.body.classList.remove("dragging"); if (e.dataTransfer.files.length) { close(); add([...e.dataTransfer.files]); } });

  // Follow the folder while this page is left open.
  setInterval(() => { if (!document.hidden && !busy && !editing && $("viewer").hidden) load(); }, 60000);
  render();
  load();
}());
