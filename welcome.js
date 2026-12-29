/* Welcome screen: covers the page after a set time without a touch, and when
   the logo is tapped. The first tap only wakes it (it never reaches a button)
   and always lands on Home. In the Kids Room, kids.js decides when. The time and wording come from AVControl's
   Configuration window. Plain ES5 for the older Crestron browser. */
(function () {
  "use strict";
  var ZONE = "America/Chicago";
  var held = false, awake = null, minutes = 0, title = "Welcome to Crosspoint", timer = null, tick = null, root = null, time, date, heading;
  // Someone watching the program picture isn't touching the screen, so the
  // Cameras page never covers itself; the logo still works there.
  var watching = document.body.className.indexOf("live-page") >= 0;

  function make(parent, className, text) {
    var node = document.createElement("div");
    node.className = className;
    if (text) node.textContent = text;
    parent.appendChild(node);
    return node;
  }
  function clock() {
    var now = new Date();
    time.textContent = now.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: ZONE });
    date.textContent = now.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: ZONE });
  }
  function build() {
    var css = document.createElement("style");
    css.textContent =
      ".welcome{position:fixed;z-index:500;left:0;top:0;right:0;bottom:0;background:#14161a;" +
        "background:linear-gradient(145deg,#252a32 0%,#14161a 70%);color:#f0f2f5;text-align:center;cursor:pointer;" +
        "display:-webkit-flex;display:flex;-webkit-flex-direction:column;flex-direction:column;" +
        "-webkit-align-items:center;align-items:center;-webkit-justify-content:center;justify-content:center;" +
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;-webkit-user-select:none;user-select:none}" +
      ".welcome img{width:96px;height:96px;margin-bottom:34px}" +
      ".welcome-title{padding:0 40px;font-size:52px;line-height:1.1;font-weight:650;letter-spacing:-.035em}" +
      ".welcome-time{margin-top:26px;font-size:30px;font-weight:500}" +
      ".welcome-date{margin-top:6px;color:#a5acb7;font-size:18px}" +
      ".welcome-hint{margin-top:64px;color:#a5acb7;font-size:13px;font-weight:750;letter-spacing:.15em;text-transform:uppercase}";
    document.getElementsByTagName("head")[0].appendChild(css);
    root = make(document.body, "welcome");
    root.setAttribute("role", "button");
    root.setAttribute("aria-label", "Tap to begin");
    var logo = document.createElement("img");
    logo.src = "/assets/crosspoint-white-mark-only.png";
    logo.alt = "";
    root.appendChild(logo);
    heading = make(root, "welcome-title");
    time = make(root, "welcome-time");
    date = make(root, "welcome-date");
    make(root, "welcome-hint", "Tap anywhere to begin");
    root.addEventListener("click", function (event) {
      event.stopPropagation();
      if (document.body.className.indexOf("home-page") < 0) { window.location.href = "index.html"; return; }
      hide();
      if (awake) awake();
    }, false);
  }
  function hide() {
    if (root) root.style.display = "none";
    clearInterval(tick);
    restart();
  }
  function show() {
    clearTimeout(timer);
    if (!root) build();
    heading.textContent = title;
    root.style.display = "";
    clock();
    clearInterval(tick);
    tick = setInterval(clock, 1000);
  }
  function restart() {
    clearTimeout(timer);
    if (minutes > 0 && !watching && !held && (!root || root.style.display === "none")) timer = setTimeout(show, minutes * 60000);
  }

  var events = ["touchstart", "mousedown", "mousemove", "keydown", "wheel"], i;
  for (i = 0; i < events.length; i += 1) document.addEventListener(events[i], restart, true);

  var mark = document.querySelector(".home-mark");
  if (mark) { mark.style.cursor = "pointer"; mark.addEventListener("click", show, false); }

  window.AVWelcome = {
    after: function (n) { if (n !== minutes) { minutes = n; restart(); } },
    onwake: function (run) { awake = run; },
    // While something needs to be seen: uncover the page and leave it uncovered.
    hold: function (on) { if (on !== held) { held = on; if (on) hide(); else restart(); } }
  };

  var xhr = new XMLHttpRequest();
  xhr.open("GET", "/api/welcome", true);
  xhr.onreadystatechange = function () {
    if (xhr.readyState !== 4 || xhr.status !== 200) return;
    try {
      var data = JSON.parse(xhr.responseText);
      minutes = data.minutes || 0;
      title = data.title || title;
    } catch (e) { return; }
    if (heading) heading.textContent = title;
    restart();
  };
  xhr.send(null);
}());
