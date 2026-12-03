/* Crosspoint AV shared behaviour. Load before a page's own script.
   Pages call AV.initHeader() for the clock and Back button, and AV.toast(msg, kind)
   for messages (kind: "ok" or "err"). The Plan Tools page and the Live view share the
   plan helpers (fetchPlan, enrich, renderItems). Styles live in theme.css. */
(() => {
  const $ = id => document.getElementById(id);
  const timeFmt = new Intl.DateTimeFormat([], { hour: "numeric", minute: "2-digit" });
  const dateFmt = new Intl.DateTimeFormat([], { weekday: "long", month: "short", day: "numeric" });
  let toastTimer;

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
  };
  const idOf = (it, i) => (it.id !== undefined && it.id !== null && it.id !== "") ? String(it.id) : `idx-${i}`;

  window.AV = {
    esc, store, idOf,
    tagKey: (planId, id) => `pco-notes:${planId}:${id}`,
    tags(planId, id) { return store.get(this.tagKey(planId, id), []); },

    // Latest plan from the server. { raw, data }; raw lets callers skip identical reloads.
    async fetchPlan(fresh) {
      const res = await fetch("/api/pco/plan" + (fresh ? "?fresh=1" : ""), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const raw = await res.text();
      return { raw, data: JSON.parse(raw) };
    },

    // Artist and album art from iTunes (cached on this device). Optional: failures are ignored.
    async enrich(song) {
      const ck = "itunes:" + song.title, hit = store.get(ck, null);
      if (hit) { song.artist = hit.artist; song.art = hit.art; return; }
      try {
        const res = await fetch(`https://itunes.apple.com/search?term=${encodeURIComponent(song.title)}&entity=song&limit=1`);
        const r = ((await res.json()).results || [])[0];
        if (r) {
          const info = { artist: r.artistName, art: r.artworkUrl100 ? r.artworkUrl100.replace("100x100bb", "300x300bb") : null };
          song.artist = info.artist; song.art = info.art;
          store.set(ck, info);
        }
      } catch (e) { /* not on iTunes, or offline */ }
    },

    // Plan rows into a .plist element. Pass o.extra(id, tags) to make rows tappable and
    // append expandable content (used for the mic and pad chips on Plan Tools).
    renderItems(el, items, o = {}) {
      const planId = o.planId || "no-plan", open = o.open || new Set(), extra = o.extra;
      if (!items.length) { el.innerHTML = '<div class="empty">No plan items yet.</div>'; return; }
      const tag = extra ? "button" : "div", toggle = extra ? " data-toggle" : "", chev = extra ? '<span class="chev">▶</span>' : "";
      el.innerHTML = items.map((it, i) => {
        const id = idOf(it, i), tags = this.tags(planId, id), cls = open.has(id) ? " open" : "";
        const more = extra ? extra(id, tags) : "";
        if (it.type === "header") {
          return `<div class="row${cls}" data-id="${esc(id)}"><${tag} class="head"${toggle}><span>${esc(it.title)}</span>${chev}</${tag}>${more}</div>`;
        }
        const song = it.type === "song", bpm = Number(it.bpm);
        const art = song ? (it.art ? `<img class="art" src="${esc(it.art)}" alt="">` : '<div class="art">♪</div>') : "";
        const songKey = song && typeof it.key === "string" ? it.key.trim() : "";
        const sub = song ? [
          it.artist ? esc(it.artist) : "",
          songKey ? `Key: ${esc(songKey)}` : "",
          bpm > 0 ? `${esc(it.bpm)} BPM` : '<span class="nobpm">no BPM set</span>'
        ].filter(Boolean).join(" · ") : "";
        const ms = song && bpm > 0 ? `<div class="ms"><b>${Math.round(60000 / bpm)}</b><span>ms</span></div>` : "";
        const tagHtml = tags.map(t => `<span class="tag${t.startsWith("Pad ") ? " pad" : ""}">${esc(t.replace("Pad ", ""))}</span>`).join("");
        return `<div class="row${song ? " song" : ""}${cls}" data-id="${esc(id)}">
          <${tag} class="main"${toggle}>${art}
            <div class="text"><div class="title">${esc(it.title)}</div>${sub ? `<div class="sub">${sub}</div>` : ""}<div class="tags">${tagHtml}</div></div>
            ${ms}${chev}
          </${tag}>${more}</div>`;
      }).join("");
    },

    initHeader() {
      const time = $("clockTime"), date = $("clockDate"), back = $("back");
      const tick = () => {
        const now = new Date();
        if (time) time.textContent = timeFmt.format(now);
        if (date) date.textContent = dateFmt.format(now);
      };
      tick();
      setInterval(tick, 1000);
      if (back) back.addEventListener("click", () => { window.location.href = "index.html"; });
    },

    toast(message, kind) {
      let node = $("toast");
      if (!node) {
        node = document.createElement("div");
        node.id = "toast";
        node.setAttribute("role", "status");
        node.setAttribute("aria-live", "polite");
        document.body.appendChild(node);
      }
      node.className = "toast show" + (kind ? " " + kind : "");
      node.textContent = message;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => node.classList.remove("show"), kind === "err" ? 6000 : 3000);
    }
  };
})();
