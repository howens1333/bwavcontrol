(function () {
  "use strict";

  function showToast(message, kind) {
    if (window.AV && typeof window.AV.toast === "function") {
      window.AV.toast(message, kind || "");
    }
  }

  function removeClass(element, name) {
    var current = " " + element.className + " ";
    element.className = current.replace(" " + name + " ", " ").replace(/^\s+|\s+$/g, "");
  }

  function sendCompanionPress(button) {
    if (button.disabled) return;

    var page = button.getAttribute("data-page");
    var row = button.getAttribute("data-row");
    var column = button.getAttribute("data-column");
    var label = button.getAttribute("data-label") || "Button";

    if (page === null || row === null || column === null) return;

    var path = "/companion/api/location/" + page + "/" + row + "/" + column + "/press";
    var request = new XMLHttpRequest();
    var settled = false;

    button.disabled = true;
    button.className += " is-sending";

    function finish() {
      if (settled) return false;
      settled = true;
      button.disabled = false;
      removeClass(button, "is-sending");
      return true;
    }

    request.open("POST", path, true);
    request.timeout = 8000;

    request.onreadystatechange = function () {
      if (request.readyState !== 4 || settled) return;

      finish();

      if (request.status === 401) {
        window.AVPin.ask(function () { sendCompanionPress(button); });
      } else if (request.status === 200) {
        showToast(label + " command sent to Companion.", "ok");
      } else if (request.status === 204) {
        showToast("No Companion button found at that position.", "err");
      } else {
        showToast("Could not send " + label + ". Check Companion connection.", "err");
      }
    };

    request.onerror = function () {
      if (!finish()) return;
      showToast("Could not reach Companion. Check its connection.", "err");
    };

    request.ontimeout = function () {
      if (!finish()) return;
      showToast("Companion did not respond. Try again.", "err");
    };

    try {
      request.send(null);
    } catch (error) {
      if (!finish()) return;
      showToast("Could not send the Companion command.", "err");
    }
  }

  // Quit & Reopen Reaper is done by AV Control itself, not Companion. It ends
  // any recording, so it needs a second tap within 4 seconds.
  function restartReaper(button) {
    if (button.disabled) return;
    var label = button.getAttribute("data-label");

    if (!button.armTimer) {
      button.textContent = "Stops recording. Tap again";
      button.armTimer = setTimeout(function () {
        button.armTimer = null;
        button.textContent = label;
      }, 4000);
      return;
    }
    clearTimeout(button.armTimer);
    button.armTimer = null;
    sendRestart(button);
  }

  function sendRestart(button) {
    var label = button.getAttribute("data-label");
    button.textContent = "Restarting Reaper...";
    button.disabled = true;
    button.className += " is-sending";

    var request = new XMLHttpRequest();
    request.open("POST", "/api/reaper/restart", true);
    request.timeout = 75000;
    request.setRequestHeader("X-AVControl", "1");
    request.onreadystatechange = function () {
      if (request.readyState !== 4) return;
      var message = "Could not reach AV Control. Check the Mac.";
      try { message = JSON.parse(request.responseText).message || message; } catch (error) {}
      button.disabled = false;
      button.textContent = label;
      removeClass(button, "is-sending");
      if (request.status === 401) {
        window.AVPin.ask(function () { sendRestart(button); });
        return;
      }
      showToast(message, request.status === 200 ? "ok" : "err");
    };
    request.send(null);
  }

  // ------------------------------------------------------------------
  // Layout: size every button to fill the space that is really available.
  //
  // The grid is rows x columns of buttons (8 columns, one row per
  // .companion-grid-row). We measure the scroll area, work out the largest
  // button that lets the whole grid fit, and write those sizes into one
  // <style> element. If the screen is too small for readable buttons we keep
  // a minimum size instead and the area scrolls (sideways or down).
  // Written in plain ES5 for the older browser on the Crestron panel.
  // ------------------------------------------------------------------
  var MIN_W = 84;      // narrowest / shortest button we will draw
  var MIN_H = 64;
  var MAX_TALL = 1.2;  // button height can be at most 1.2 x its width
  var MAX_WIDE = 1.8;  // ...and its width at most 1.8 x its height
  var resizeTimer = null;

  function applyStyle(css) {
    var el = document.getElementById("companionSizing");
    if (!el) {
      el = document.createElement("style");
      el.id = "companionSizing";
      document.getElementsByTagName("head")[0].appendChild(el);
    }
    if (el.styleSheet) {
      el.styleSheet.cssText = css;
    } else {
      el.textContent = css;
    }
  }

  function layout() {
    var area = document.getElementsByClassName("companion-controls")[0];
    var rowEls = document.getElementsByClassName("companion-grid-row");
    var rows = rowEls.length;
    var cols = 0;
    var i;

    if (!area || !rows) return;

    for (i = 0; i < rows; i += 1) {
      if (rowEls[i].children.length > cols) cols = rowEls[i].children.length;
    }

    var availW = area.clientWidth - 2;   // 2px of slack so rounding never forces a scrollbar
    var availH = area.clientHeight - 2;
    if (availW <= 0 || availH <= 0) return;

    var gap = availW < 900 ? 5 : 8;
    var byW = Math.floor((availW - gap * (cols - 1)) / cols);
    var byH = Math.floor((availH - gap * (rows - 1)) / rows);

    var w = Math.max(MIN_W, byW);
    var h = Math.min(byH, Math.round(w * MAX_TALL));
    w = Math.max(MIN_W, Math.min(w, Math.round(h * MAX_WIDE)));
    h = Math.max(MIN_H, h);

    var font = Math.max(12, Math.min(20, Math.floor(Math.min(w, h * 1.15) / 8.5)));
    var radius = Math.max(8, Math.min(14, Math.round(Math.min(w, h) / 10)));

    applyStyle(
      ".companion-button,.companion-grid-empty{" +
        "width:" + w + "px;height:" + h + "px;min-width:0;min-height:0;margin-right:" + gap + "px}" +
      ".companion-grid-row{margin-bottom:" + gap + "px}" +
      ".companion-grid-row:last-child{margin-bottom:0}" +
      ".companion-grid-row>:last-child{margin-right:0}" +
      ".companion-button{font-size:" + font + "px;border-radius:" + radius + "px}"
    );
  }

  function scheduleLayout() {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(layout, 60);
  }

  function init() {
    var buttons = document.getElementsByClassName("companion-button");
    var i;

    for (i = 0; i < buttons.length; i += 1) {
      (function (button) {
        button.addEventListener("click", function () {
          if (button.getAttribute("data-reaper-restart")) restartReaper(button);
          else sendCompanionPress(button);
        }, false);
      }(buttons[i]));
    }

    layout();
    setTimeout(layout, 300);   // once more after fonts and the header have settled
    window.addEventListener("resize", scheduleLayout, false);
    window.addEventListener("orientationchange", scheduleLayout, false);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, false);
  } else {
    init();
  }
}());
