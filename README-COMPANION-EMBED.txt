AV Control - Companion 5.1 Same-Origin Embed

This build embeds the real Bitfocus Companion emulator through AV Control's
own HTTP server. The iframe URL is /companion/emulator/... and the Python
server forwards HTTP requests and WebSocket upgrades to Companion on port 8000.
It does not recreate Companion buttons or copy Companion configuration.

Network defaults:
  AV Control:  http://192.168.0.100:8080
  Companion:   http://192.168.0.100:8000
  Proxy path:  http://192.168.0.100:8080/companion/

Install:
1. Stop the AV Control Python server.
2. Back up the existing AVcontrol folder.
3. Replace it with the AVcontrol folder from this ZIP. Preserve any local
   configuration files that are not included in this package.
4. Start the server with: python3 server.py
   You may launch it from any Terminal working directory; static files are
   served relative to server.py.
5. On the Mac, open http://192.168.0.100:8080/companion.html and verify the
   Companion emulator appears.
6. Then test the same AV Control page on the Crestron.

The proxy uses Companion's documented Companion-custom-prefix header and
forwards WebSocket upgrades. For the embedded page, it also removes upstream
frame-denial headers (X-Frame-Options and only the frame-ancestors CSP
directive), while preserving other Content-Security-Policy directives. Companion 4.1+ supports subpath reverse proxying;
this project was configured for the reported Companion 5.1 installation.

If the Companion app is listening on a different Mac address or port, set
COMPANION_HOST and/or COMPANION_PORT in the environment before starting
server.py.

Validation performed while preparing this package:
- Python syntax compilation passed.
- Static files returned HTTP 200 when launched from /tmp (not the project dir).
- A local mock upstream confirmed /companion/emulator/... is forwarded as
  /emulator/... with Companion-custom-prefix: companion.
- A local mock upstream confirmed root-relative redirects remain under
  /companion/.
- A local mock WebSocket server returned 101 through the proxy, with the
  prefix stripped and Companion-custom-prefix forwarded.

Not yet verified: connection to the user's live Companion instance or display
on the Crestron TSW-1060. Those require testing on the user's LAN.
