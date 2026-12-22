/* Shared clock and pop-up messages for Control and Companion. Load before
   page scripts. Plain ES5 for the older Crestron browsers. */
(function () {
  "use strict";
  var ZONE = "America/Chicago", toastTimer;
  function byId(id) { return document.getElementById(id); }

  window.AV = {
    initHeader: function () {
      var time = byId("clockTime"), date = byId("clockDate");
      function tick() {
        var now = new Date();
        if (time) time.textContent = now.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: ZONE });
        if (date) date.textContent = now.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric", timeZone: ZONE });
      }
      tick();
      setInterval(tick, 1000);
    },

    toast: function (message, kind) {
      var node = byId("toast");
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
      toastTimer = setTimeout(function () { node.classList.remove("show"); }, kind === "err" ? 6000 : 3000);
    }
  };
}());
