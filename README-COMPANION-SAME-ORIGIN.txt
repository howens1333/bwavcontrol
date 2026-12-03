AV CONTROL — SAME-ORIGIN COMPANION EMBED

This package uses the Companion reverse-proxy code already present in server.py.
The Companion iframe now loads from the AV Control origin:

  http://192.168.0.100:8080/companion/emulator/XQxG51Yssza-YdrVysFYb

The Python server forwards HTTP requests and WebSocket upgrades to the real
Companion instance at 192.168.0.100:8000. It sends Companion's documented
Companion-custom-prefix header for subpath hosting.

No Companion buttons, pages, or configuration are recreated.

INSTALL
1. Stop the AV Control Python server.
2. Make a backup of your current AVcontrol folder.
3. Replace it with the AVcontrol folder in this ZIP.
4. Start the server from that folder with: python3 server.py
   (The server now serves files relative to server.py even if launched elsewhere.)
5. On the Mac, verify:
   - http://192.168.0.100:8080/
   - http://192.168.0.100:8080/companion.html
   - http://192.168.0.100:8080/companion/emulator/XQxG51Yssza-YdrVysFYb

Then refresh the Crestron panel. The “Open directly” link is a fallback diagnostic;
the embedded view remains the primary interface.

IMPORTANT
Subpath hosting via Companion-custom-prefix is supported by Companion 4.1 and newer.
If the installed Companion version is older than 4.1, this proxy path may not work
until Companion is upgraded. The package has not been tested against the user's live
Mac or Crestron panel; ZIP integrity and local proxy behavior are tested separately.
