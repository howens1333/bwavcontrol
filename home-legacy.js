/* Crosspoint AV Home — ES5 compatibility build for older Crestron WebViews.
   Uses XMLHttpRequest instead of fetch and avoids modern syntax/APIs. */
(function () {
  "use strict";
  function byId(id) { return document.getElementById(id); }
  function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); }
  function add(node, child) { if (node && child) node.appendChild(child); return child; }
  function element(tag, className, value) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined && value !== null) node.textContent = value;
    return node;
  }
  function request(method, url, payload, callback) {
    var xhr = new XMLHttpRequest();
    var finished = false;
    function done(error, data) {
      if (finished) return;
      finished = true;
      callback(error, data);
    }
    xhr.open(method, url, true);
    xhr.timeout = 15000;
    xhr.setRequestHeader("Accept", "application/json");
    if (method === "PUT") xhr.setRequestHeader("Content-Type", "application/json");
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      if (xhr.status >= 200 && xhr.status < 300) {
        try { done(null, xhr.responseText ? JSON.parse(xhr.responseText) : {}); }
        catch (error) { done(new Error("The server returned invalid JSON.")); }
      } else {
        done(new Error("HTTP " + xhr.status));
      }
    };
    xhr.onerror = function () { done(new Error("Network request failed.")); };
    xhr.ontimeout = function () { done(new Error("Request timed out.")); };
    try { xhr.send(payload === null || payload === undefined ? null : JSON.stringify(payload)); }
    catch (error) { done(error); }
    return xhr;
  }

  var serviceStartsAt = null;
  var announcements = [];
  var editingAnnouncement = false;
  var idCounter = 0;

  function updateClock() {
    var now = new Date();
    if (byId("clockTime")) byId("clockTime").textContent = now.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/Chicago" });
    if (byId("clockDate")) byId("clockDate").textContent = now.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric", timeZone: "America/Chicago" });
  }
  function formatDate(value) {
    if (!value) return "";
    var date = new Date(value + (String(value).length === 10 ? "T12:00:00" : ""));
    return isNaN(date.getTime()) ? "" : date.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
  }
  function toast(message, kind) {
    var node = byId("toast");
    if (!node) {
      node = element("div");
      node.id = "toast";
      node.setAttribute("role", "status");
      node.setAttribute("aria-live", "polite");
      add(document.body, node);
    }
    node.className = "toast show" + (kind ? " " + kind : "");
    node.textContent = message;
    window.setTimeout(function () { node.className = node.className.replace(/\s*show\b/, ""); }, kind === "err" ? 6000 : 3000);
  }

  function renderSongs(songs) {
    var list = byId("song-list");
    clear(list);
    songs = songs || [];
    var usable = [];
    var i;
    for (i = 0; i < songs.length; i++) if (songs[i] && songs[i].name) usable.push(songs[i]);
    byId("song-count").textContent = usable.length ? usable.length + (usable.length === 1 ? " song" : " songs") : "";
    if (!usable.length) {
      add(list, element("li", "list-message", "No songs have been added to the plan yet."));
      return;
    }
    for (i = 0; i < usable.length; i++) {
      var row = element("li", "song-item");
      add(row, element("span", "song-number", String(i + 1)));
      add(row, element("span", "song-name", usable[i].name));
      if (usable[i].bpm) add(row, element("span", "h-more song-bpm", usable[i].bpm + " BPM"));
      add(list, row);
    }
  }
  // Only seen when the card is expanded.
  function renderTeam(people) {
    var list = byId("team-list"), i, row, shown = 0;
    clear(list);
    people = people || [];
    for (i = 0; i < people.length; i++) {
      if (String(people[i].status || "").charAt(0).toLowerCase() === "d") continue;
      row = element("li", "");
      add(row, element("strong", "", people[i].name));
      add(row, element("span", "", people[i].role || ""));
      add(list, row);
      shown++;
    }
    if (!shown) add(list, element("li", "list-message", "No one has been scheduled yet."));
  }
  function renderTimes(times) {
    var list = byId("service-times"), i, row, at;
    clear(list);
    for (i = 0; i < times.length; i++) {
      at = new Date(times[i].startsAt);
      if (isNaN(at.getTime())) continue;
      row = element("li", at.getTime() < new Date().getTime() ? "past" : "");
      add(row, element("strong", "", at.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })));
      add(row, element("span", "", times[i].name || ""));
      add(list, row);
    }
  }
  function renderLeader(people, matcher, targetId) {
    var found = null;
    people = people || [];
    for (var i = 0; i < people.length; i++) {
      var role = String(people[i].role || "");
      var status = String(people[i].status || "").toLowerCase();
      if (matcher.test(role) && status.charAt(0) !== "d") { found = people[i]; break; }
    }
    byId(targetId).textContent = found ? found.name : "Not assigned";
    byId(targetId).className = found ? "" : "unassigned";
  }
  function updateCountdown() {
    var label = byId("countdown-time");
    var fill = byId("countdown-progress-fill");
    var progress = document.querySelector(".countdown-progress");
    if (!serviceStartsAt) {
      label.textContent = "--:--:--";
      byId("next-label").textContent = "Next service";
      if (fill) fill.style.width = "0%";
      if (progress) progress.setAttribute("aria-valuenow", "0");
      return;
    }
    var today = serviceStartsAt.toDateString() === new Date().toDateString();
    byId("next-label").textContent = "Next service " + (today ? "" : serviceStartsAt.toLocaleDateString("en-US", { weekday: "long" }) + " ") + "at " + serviceStartsAt.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    var remaining = serviceStartsAt.getTime() - new Date().getTime();
    if (remaining <= 0) {
      label.textContent = "00:00:00";
      if (fill) fill.style.width = "100%";
      if (progress) progress.setAttribute("aria-valuenow", "100");
      return;
    }
    var total = Math.floor(remaining / 1000);
    var days = Math.floor(total / 86400);
    var hours = Math.floor((total % 86400) / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var seconds = total % 60;
    var pad = function (n) { return ("0" + n).slice(-2); };
    label.textContent = days > 0 ? pad(days) + ":" + pad(hours) + ":" + pad(minutes) + ":" + pad(seconds) : pad(hours) + ":" + pad(minutes) + ":" + pad(seconds);
    var percent = Math.max(0, Math.min(100, (1 - remaining / (7 * 86400000)) * 100));
    if (fill) fill.style.width = percent + "%";
    if (progress) progress.setAttribute("aria-valuenow", String(Math.round(percent)));
  }

  function loadToday(force) {
    var button = byId("today-refresh");
    if (button) { button.disabled = true; button.className = "hl-btn today-refresh loading"; }
    var url = "/api/pco/sunday" + (force ? "?fresh=1" : "");
    request("GET", url, null, function (error, data) {
      if (error) {
        byId("today-date").textContent = "Unable to load the next plan";
        byId("song-list").innerHTML = '<li class="list-message">Could not load the service plan.</li>';
        byId("countdown-time").textContent = "—";
        byId("producer-name").textContent = "—";
        byId("worship-leader-name").textContent = "—";
      } else {
        byId("today-date").textContent = data.date ? formatDate(data.date) : (data.planTitle || "Upcoming service");
        renderSongs(data.songs || []);
        renderTeam(data.team);
        renderTimes(data.times || []);
        renderLeader(data.team, /producer/i, "producer-name");
        renderLeader(data.team, /worship\s*leader/i, "worship-leader-name");
        var future = [];
        var times = data.times || [];
        for (var i = 0; i < times.length; i++) {
          if (times[i].startsAt && new Date(times[i].startsAt).getTime() > new Date().getTime()) future.push(times[i]);
        }
        future.sort(function (a, b) { return new Date(a.startsAt).getTime() - new Date(b.startsAt).getTime(); });
        if (future.length) serviceStartsAt = new Date(future[0].startsAt);
        else {
          serviceStartsAt = null;
          byId("countdown-time").textContent = times.length ? "00:00:00" : "—";
        }
        updateCountdown();
      }
      if (button) { button.disabled = false; button.className = "hl-btn today-refresh"; }
    });
  }

  function activeAnnouncements() {
    var today = new Date();
    today.setHours(0, 0, 0, 0);
    return announcements.filter(function (item) {
      if (!item.enabled) return false;
      if (!item.expires) return true;
      var expiry = new Date(item.expires + "T23:59:59");
      return !isNaN(expiry.getTime()) && expiry >= today;
    });
  }
  function renderAnnouncements() {
    var list = byId("announcements-list");
    clear(list);
    var visible = activeAnnouncements();
    if (!visible.length) { add(list, element("div", "announcements-empty", "No new announcements")); return; }
    visible.forEach(function (item) {
      var card = element("article", "announcement-item");
      add(card, element("strong", "", item.title));
      add(card, element("p", "", item.message));
      add(list, card);
    });
  }
  function fetchAnnouncements() {
    request("GET", "/api/announcements", null, function (error, data) {
      if (error) { byId("announcements-list").textContent = "Announcements unavailable"; return; }
      announcements = data && data.announcements instanceof Array ? data.announcements : [];
      renderAnnouncements();
      if (byId("announcement-modal").className.indexOf("open") !== -1) renderAnnouncementRecords();
    });
  }
  function resetAnnouncementForm() {
    byId("announcement-form").reset();
    byId("announcement-id").value = "";
    byId("announcement-enabled").checked = true;
    byId("announcement-dialog-title").textContent = "Manage announcements";
    byId("announcement-save").textContent = "Save announcement";
    byId("announcement-cancel").hidden = true;
    editingAnnouncement = false;
  }
  function closeAnnouncementManager() {
    byId("announcement-modal").className = "announcement-modal";
    byId("announcement-modal").setAttribute("aria-hidden", "true");
    resetAnnouncementForm();
  }
  function editAnnouncement(item) {
    byId("announcement-id").value = item.id;
    byId("announcement-title").value = item.title;
    byId("announcement-message").value = item.message;
    byId("announcement-expiration").value = item.expires || "";
    byId("announcement-enabled").checked = !!item.enabled;
    byId("announcement-dialog-title").textContent = "Edit announcement";
    byId("announcement-save").textContent = "Save changes";
    byId("announcement-cancel").hidden = false;
    editingAnnouncement = true;
    byId("announcement-title").focus();
  }
  function saveAnnouncements(next, message) {
    request("PUT", "/api/announcements", { announcements: next }, function (error, data) {
      if (error) { toast("Could not save announcements: " + error.message, "err"); return; }
      announcements = data.announcements || next;
      renderAnnouncementRecords();
      renderAnnouncements();
      toast(message || "Announcement saved", "ok");
    });
  }
  function makeAction(label, handler, disabled, className) {
    var button = element("button", className || "", label);
    button.type = "button";
    button.disabled = !!disabled;
    button.addEventListener("click", handler);
    return button;
  }
  function renderAnnouncementRecords() {
    var container = byId("announcement-records");
    clear(container);
    if (!announcements.length) {
      add(container, element("div", "announcements-empty", "No announcements yet. Add one using the form."));
      return;
    }
    announcements.forEach(function (item, index) {
      var row = element("div", "announcement-record" + (item.enabled ? "" : " disabled"));
      var details = element("div", "announcement-record-copy");
      add(details, element("strong", "", item.title));
      add(details, element("p", "", item.message));
      add(details, element("span", "", (item.enabled ? "Shown on Home" : "Hidden") + (item.expires ? " · Expires " + item.expires : "")));
      var actions = element("div", "announcement-record-actions");
      add(actions, makeAction("Edit", function () { editAnnouncement(item); }));
      add(actions, makeAction(item.enabled ? "Hide" : "Show", function () {
        var next = announcements.map(function (entry) {
          if (entry.id === item.id) return { id: entry.id, title: entry.title, message: entry.message, expires: entry.expires, enabled: !entry.enabled };
          return entry;
        });
        saveAnnouncements(next, "Announcement updated");
      }));
      add(actions, makeAction("↑", function () {
        var next = announcements.slice();
        var temp = next[index - 1]; next[index - 1] = next[index]; next[index] = temp;
        saveAnnouncements(next, "Order updated");
      }, index === 0));
      add(actions, makeAction("↓", function () {
        var next = announcements.slice();
        var temp = next[index + 1]; next[index + 1] = next[index]; next[index] = temp;
        saveAnnouncements(next, "Order updated");
      }, index === announcements.length - 1));
      add(actions, makeAction("Delete", function () {
        if (!window.confirm("Delete this announcement?")) return;
        var next = announcements.filter(function (entry) { return entry.id !== item.id; });
        saveAnnouncements(next, "Announcement deleted");
        if (byId("announcement-id").value === item.id) resetAnnouncementForm();
      }, false, "danger"));
      add(row, details); add(row, actions); add(container, row);
    });
  }

  byId("announcement-manage").addEventListener("click", function () {
    byId("announcement-modal").className = "announcement-modal open";
    byId("announcement-modal").setAttribute("aria-hidden", "false");
    fetchAnnouncements();
    renderAnnouncementRecords();
  });
  byId("announcement-close").addEventListener("click", closeAnnouncementManager);
  byId("announcement-cancel").addEventListener("click", resetAnnouncementForm);
  byId("announcement-modal").addEventListener("click", function (event) {
    if (event.target === byId("announcement-modal")) closeAnnouncementManager();
  });
  byId("announcement-form").addEventListener("submit", function (event) {
    event.preventDefault();
    var title = byId("announcement-title").value.replace(/^\s+|\s+$/g, "");
    var message = byId("announcement-message").value.replace(/^\s+|\s+$/g, "");
    if (!title || !message) return;
    var id = byId("announcement-id").value || String(new Date().getTime()) + "-" + (++idCounter);
    var record = {
      id: id, title: title, message: message,
      expires: byId("announcement-expiration").value,
      enabled: byId("announcement-enabled").checked
    };
    var next;
    if (editingAnnouncement) {
      next = announcements.map(function (item) { return item.id === id ? record : item; });
    } else {
      next = announcements.slice(); next.push(record);
    }
    saveAnnouncements(next, editingAnnouncement ? "Announcement updated" : "Announcement added");
    resetAnnouncementForm();
  });

  byId("today-refresh").addEventListener("click", function () { loadToday(true); });
  updateClock();
  window.setInterval(updateClock, 1000);
  loadToday(false);
  fetchAnnouncements();
  window.setInterval(fetchAnnouncements, 30000);
  window.setInterval(updateCountdown, 1000);
})();