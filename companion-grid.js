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

      if (request.status === 200) {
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

  function init() {
    var buttons = document.getElementsByClassName("companion-button");
    var i;

    for (i = 0; i < buttons.length; i += 1) {
      (function (button) {
        button.addEventListener("click", function () {
          sendCompanionPress(button);
        }, false);
      }(buttons[i]));
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, false);
  } else {
    init();
  }
}());
