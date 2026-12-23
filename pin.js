/* PIN pad. When a control request answers 401, call AVPin.ask(retry): it shows
   the pad and runs retry(pass) once the PIN is right. Whole-system power must
   send that single-use pass back as X-AVControl-Pass. Requests also send
   AVPin.unlock() as X-AVControl-Unlock, so they work even where cookies don't.
   ask(retry, message, true) means "a request was just refused": if that happens
   straight after a right PIN, asking again can't help, so it says so and
   returns false instead of going round in circles. Plain ES5 for the Crestron. */
(function () {
  "use strict";
  var MAX = 8, digits = "", prompt = "", retry = null, busy = false, unlockedAt = 0, unlock = "", root, dots, note;

  try { unlock = sessionStorage.getItem("avcontrol_unlock") || ""; } catch (e) {}

  function make(tag, className, text) {
    var node = document.createElement(tag);
    node.className = className;
    if (text) node.textContent = text;
    return node;
  }
  function show(message) {
    dots.textContent = digits ? new Array(digits.length + 1).join("\u25CF ") : "";
    note.textContent = message || prompt;
  }
  function close() { root.style.display = "none"; digits = ""; retry = null; }

  function submit() {
    if (busy || !digits) return;
    busy = true;
    var xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/pin", true);
    xhr.timeout = 8000;
    xhr.setRequestHeader("Content-Type", "application/json");
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      busy = false;
      if (xhr.status === 200) {
        var next = retry, pass = "";
        try {
          var reply = JSON.parse(xhr.responseText);
          pass = reply.pass;
          unlock = reply.unlock || "";
          sessionStorage.setItem("avcontrol_unlock", unlock);
        } catch (e) {}
        unlockedAt = new Date().getTime();
        close();
        if (next) next(pass);
        return;
      }
      var message = "Can\u2019t reach Control Server.";
      try { message = JSON.parse(xhr.responseText).message; } catch (e) {}
      digits = "";
      show(message);
    };
    xhr.send(JSON.stringify({ pin: digits }));
  }

  function press(key) {
    if (busy) return;
    if (key === "OK") { submit(); return; }
    if (key === "\u232B") digits = digits.slice(0, -1);
    else if (digits.length < MAX) digits += key;
    show();
  }

  function build() {
    var css = document.createElement("style");
    css.textContent =
      ".pin-back{position:fixed;z-index:200;left:0;top:0;right:0;bottom:0;background:rgba(0,0,0,.72);" +
        "display:-webkit-flex;display:flex;-webkit-align-items:center;align-items:center;-webkit-justify-content:center;justify-content:center}" +
      ".pin-box{width:324px;padding:20px;border-radius:20px;background:#1a212a;border:1px solid #41454b;text-align:center}" +
      ".pin-note{min-height:24px;color:#eef1f5;font-size:17px}" +
      ".pin-dots{height:32px;margin:8px 0;color:#7be3b4;font-size:20px;line-height:32px}" +
      ".pin-key{display:inline-block;padding:0;text-align:center;width:80px;height:64px;margin:4px;border:1px solid #59616b;border-radius:12px;" +
        "background:#3b4149;color:#fff;font-size:24px;font-weight:600;cursor:pointer}" +
      ".pin-key:active{background:#505862}.pin-ok{background:#14513c}" +
      ".pin-cancel{margin-top:10px;padding:12px 24px;border:0;background:none;color:#a2acb8;font-size:17px;cursor:pointer}";
    document.getElementsByTagName("head")[0].appendChild(css);
    root = make("div", "pin-back");
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-label", "Enter PIN");
    var box = make("div", "pin-box"), keys = ["1","2","3","4","5","6","7","8","9","\u232B","0","OK"], i;
    note = make("div", "pin-note"); note.setAttribute("role", "status");
    dots = make("div", "pin-dots");
    box.appendChild(note); box.appendChild(dots);
    for (i = 0; i < keys.length; i += 1) {
      (function (key) {
        var button = make("button", "pin-key" + (key === "OK" ? " pin-ok" : ""), key);
        button.type = "button";
        if (key === "\u232B") button.setAttribute("aria-label", "Delete");
        button.addEventListener("click", function () { press(key); }, false);
        box.appendChild(button);
      }(keys[i]));
    }
    var cancel = make("button", "pin-cancel", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", close, false);
    box.appendChild(cancel);
    root.appendChild(box);
    document.body.appendChild(root);
    document.addEventListener("keydown", function (event) {
      if (root.style.display === "none") return;
      var code = event.keyCode;
      if (code >= 48 && code <= 57) press(String(code - 48));
      else if (code >= 96 && code <= 105) press(String(code - 96));
      else if (code === 8) press("\u232B");
      else if (code === 13) press("OK");
      else if (code === 27) close();
      else return;
      event.preventDefault();
    }, false);
  }

  window.AVPin = {
    refused: "The PIN was right, but Control Server still refused. Reload this page and try once more.",
    unlock: function () { return unlock; },
    ask: function (next, message, wasRefused) {
      if (wasRefused && new Date().getTime() - unlockedAt < 10000) {
        if (window.AV && window.AV.toast) window.AV.toast(window.AVPin.refused, "err");
        return false;
      }
      if (!root) build();
      prompt = message || "Enter the PIN to use controls.";
      digits = "";
      retry = next;
      root.style.display = "";
      show();
      return true;
    }
  };
}());
