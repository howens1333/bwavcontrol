/* Calls for help from the Kids Room (kids_calls.py). desktop.js loads this on
   every page. It shows nothing unless this screen is switched on for calls on
   the Devices page. Plain ES5 for the older Crestron browsers. */
(function () {
  "use strict";
  var app = window.AVDevice || {}, bar, words, about, button, shown = "", told = "", hide = null, timer = null, answered = "", fix, form, ideas, box, sent, typing = "",
    page = Math.random().toString(36).slice(2, 12), version = "", going = false;
  if (window.top !== window) return;

  function make(tag, className, parent) {
    var node = document.createElement(tag);
    node.className = className;
    if (parent) parent.appendChild(node);
    return node;
  }
  function build() {
    var style = document.createElement("style");
    style.textContent =
      ".kids-call{position:fixed;z-index:600;left:0;top:0;right:0;padding:14px 26px;box-sizing:border-box;background:#7a4a0c;border-bottom:2px solid #f2b860;color:#fff;" +
      "display:-webkit-flex;display:flex;-webkit-align-items:center;align-items:center;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif}" +
      ".kids-call.done{background:#1d5941;border-color:#5fc79a}" +
      ".kids-call div{-webkit-flex:1;flex:1;min-width:0}.kids-call b{display:block;font-size:25px;line-height:1.2;font-weight:700;letter-spacing:-.01em}" +
      ".kids-call span{display:block;margin-top:3px;font-size:16px;line-height:1.3;color:#ffe6c2}.kids-call.done span{color:#c9f0dd}" +
      ".kids-call{-webkit-flex-wrap:wrap;flex-wrap:wrap}.kids-call .kids-fix{-webkit-flex:1 0 100%;flex:1 0 100%;padding-top:8px}" +
      ".kids-call .kids-idea{display:block;width:100%;height:auto;min-height:56px;margin:8px 0 0;padding:10px 20px;background:#5e3907;color:#fff;font-size:18px;font-weight:600;text-align:left}" +
      ".kids-call .kids-idea:active{background:#4a2b03}.kids-call form{display:-webkit-flex;display:flex;margin:12px 0 4px}" +
      ".kids-call input{-webkit-flex:1;flex:1;min-width:0;height:60px;box-sizing:border-box;padding:0 18px;border:0;border-radius:14px;background:#fff;color:#1a1206;font-family:inherit;font-size:19px}" +
      ".kids-call form button{height:60px;margin-left:12px}" +
      ".kids-call .kids-other{background:transparent;color:#fff;border:2px solid #f2b860;padding:0 26px;margin-left:12px}.kids-call .kids-other:active{background:#5e3907}" +
      ".kids-call button{height:64px;margin:0 0 0 20px;padding:0 38px;border:0;border-radius:14px;background:#fff;color:#4a2b03;font-family:inherit;font-size:21px;font-weight:700;cursor:pointer}" +
      ".kids-call button:active{background:#ffe6c2}.kids-call button:disabled{opacity:.6}.kids-call button:focus-visible{outline:3px solid #5aa9ff;outline-offset:3px}" +
      "@media (max-width:700px){.kids-call{padding:12px 14px}.kids-call b{font-size:19px}.kids-call button{height:54px;padding:0 20px;font-size:18px;margin-left:12px}}";
    document.head.appendChild(style);
    bar = make("div", "kids-call", document.body);
    bar.setAttribute("role", "alert");
    var text = make("div", "", bar);
    words = make("b", "", text);
    about = make("span", "", text);
    button = make("button", "", bar);
    button.type = "button";
    button.onclick = function () { answer(); };
    fix = make("button", "kids-other", bar);
    fix.type = "button";
    fix.onclick = function () { typing = typing ? "" : shown; layout(); };
    form = make("div", "kids-fix", bar);
    ideas = make("div", "", form);
    var line = make("form", "", form);
    box = make("input", "", line);
    box.type = "text"; box.maxLength = 140;
    box.placeholder = "Or type what they should try";
    box.setAttribute("aria-label", "What they should try");
    sent = make("button", "", line);
    sent.type = "submit"; sent.textContent = "Send";
    line.onsubmit = function () { if (box.value.trim()) answer(box.value); return false; };
    bar.style.display = "none";
  }
  function send(method, path, body, done) {
    var xhr = new XMLHttpRequest();
    xhr.open(method, path, true);
    xhr.timeout = 8000;
    if (body) { xhr.setRequestHeader("Content-Type", "application/json"); xhr.setRequestHeader("X-AVControl", "1"); }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var reply = null;
      try { reply = JSON.parse(xhr.responseText); } catch (e) {}
      done(xhr.status, reply);
    };
    xhr.send(body ? JSON.stringify(body) : null);
  }
  function put(node, text) { if (node.textContent !== text) node.textContent = text; }
  function ago(seconds) { return seconds < 60 ? "Just now" : seconds < 120 ? "1 minute ago" : Math.floor(seconds / 60) + " minutes ago"; }

  function layout() {
    var open = typing === shown && !!shown;
    form.style.display = open ? "" : "none";
    put(fix, open ? "Cancel" : "Suggest a fix");
    button.style.display = open || !shown ? "none" : "";
  }
  function busy(on) {
    var all = bar.getElementsByTagName("button"), i;
    for (i = 0; i < all.length; i += 1) all[i].disabled = on;
  }
  function offer(list) {
    ideas.innerHTML = "";
    list.forEach(function (idea) {
      var b = make("button", "kids-idea", ideas);
      b.type = "button"; b.textContent = idea;
      b.onclick = function () { answer(idea); };
    });
  }

  function show(reply) {
    var call = reply && reply.call, note = reply && reply.told;
    if (!bar && !call && !note) return;
    if (!bar) build();
    if (call && call.id !== answered) {
      if (hide) { clearTimeout(hide); hide = null; }
      if (shown !== call.id) { shown = call.id; typing = ""; box.value = ""; busy(false); told = ""; ideas.reason = null; }
      if (ideas.reason !== call.reason) { ideas.reason = call.reason; offer(call.ideas || []); }
      var tried = call.tried || [];
      bar.className = "kids-call";
      put(words, call.test ? "Test call from the Kids Room" : (tried.length ? "Kids Room still needs help: " : "Kids Room needs help: ") + call.reason);
      put(about, call.test ? "This is only a test." : tried.length ? "Already tried: " + tried[tried.length - 1] : ago(call.seconds));
      put(button, call.test ? "Clear" : "Will be up soon");
      fix.style.display = call.fixes ? "" : "none";
      layout();
      bar.style.display = "";
      return;
    }
    shown = typing = "";
    if (note && note.id !== told) {
      told = note.id;
      bar.className = "kids-call done";
      put(words, note.kind === "solved" ? "Kids Room: resolved" : note.kind === "fix" ? (note.you ? "Sent to the Kids Room" : note.by + " suggested a fix")
        : note.you ? "The Kids Room knows you’ll be up soon" : note.by + " will be up soon");
      put(about, note.text || "Kids Room");
      fix.style.display = "none";
      layout();
      bar.style.display = "";
      hide = setTimeout(function () { hide = null; if (!shown) bar.style.display = "none"; }, 5000);
    }
    if (!hide) bar.style.display = "none";
  }
  function answer(text) {
    var id = shown, body = { id: id, app: app.id || "" };
    if (text) body.fix = text;
    busy(true);
    send("POST", "/api/calls/answer", body, function (status) {
      if (status === 200) { answered = id; look(); return; }
      busy(false);
      put(about, "That didn’t go through. Try again.");
    });
  }
  // The Devices page can refresh a screen. Touchscreens also refresh by themselves once the server has a new version.
  function renew(reply) {
    var newer = reply.touch && version && reply.version && reply.version !== version, at = document.activeElement;
    version = version || reply.version || "";
    if (going || !(reply.refresh || newer) || reply.call || (at && /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName))) return;
    going = true;
    window.location.reload();
  }
  function look() {
    var query = "?at=" + new Date().getTime() + "&page=" + page;
    clearTimeout(timer);
    if (app.id) query += "&app=" + encodeURIComponent(app.id) + "&name=" + encodeURIComponent(app.name || "");
    if (document.hidden) query += "&hidden=1";
    send("GET", "/api/calls" + query, null, function (status, reply) {
      // If the server is busy or restarting, keep what is on the screen.
      if (status === 200 && reply) { show(reply); renew(reply); }
      clearTimeout(timer);
      timer = setTimeout(look, 1000 * (status === 200 && reply ? reply.every : status === 404 ? 60 : 5));
    });
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) look(); }, false);
  look();
}());
