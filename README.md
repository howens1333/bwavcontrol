# AVControl

Crosspoint's AV control web app (Planning Center plan, Companion touchscreen
grid, announcements) plus a **native macOS menu bar app** that runs and manages
the server for you. No Terminal, no Python install.

## Install (Mac)

Requires an Apple Silicon Mac (M1 or later) running macOS 13 Ventura or newer.

1. Download `AVControl-<version>-arm64.dmg` from **Releases** (or the *Build Mac app* workflow artifact).
2. Open it and drag **AVControl** into **Applications**.
3. Open AVControl from Applications. It lives in the menu bar (no Dock icon).

**First launch.** Builds from CI are not notarized by Apple, so macOS will say
it can't verify the app. Right-click AVControl › **Open** › **Open**, or go to
System Settings › Privacy & Security › **Open Anyway**. (Or in Terminal:
`xattr -dr com.apple.quarantine /Applications/AVControl.app`.) Apps you build
yourself on your own Mac don't show this.

Then:

1. Menu bar icon › **Configuration…** › enter the Planning Center **Client ID** and **Personal Access Token** › **Save & Restart Server**.
2. When asked about the keychain, choose **Always Allow**.
3. Allow **incoming connections** and **local network** access if macOS asks, so tablets and the Crestron can reach the server.
4. Turn on **Launch at Login** (and keep **Start server when AVControl opens** on) so the Mac comes back by itself after a restart.

The menu shows status, version, uptime and the address to use from other
devices (for example `http://192.168.0.100:8080`, with a copy button), plus
Start / Stop / Restart, **Open AVControl**, and **View Logs…**.

## Configuration

| What | Where |
|---|---|
| Planning Center Client ID + token | macOS Keychain (set in *Configuration…*). Never in a file, the repo, the app, or the logs. |
| Companion address/port | *Configuration…*; blank = server default (`192.168.0.100:8000`). |
| Announcements, plan assignments | `~/Library/Application Support/AVControl/` |
| Server log | `~/Library/Logs/AVControl/server.log` (also *View Logs…*) |

**Moving from the Terminal version:** quit that server first (only one can use
port 8080), then copy `announcements.json` and `plan_annotations.json` from your
old AVcontrol folder into `~/Library/Application Support/AVControl/` (*Configuration… › Show Data Folder in Finder*).

> **Security:** earlier versions of `server.py` had Planning Center credentials
> written into the source, and they are still in this repository's git history.
> **Revoke that token in Planning Center and create a new one.** Rewriting
> history does not undo exposure of a public repo.

## Updating

Install a newer DMG over the old app (quit AVControl first). Settings,
credentials, and data are kept. With a self-signed (ad-hoc) build macOS may ask
for keychain access again: choose **Always Allow**.

## Building from source

Needs a Mac with Xcode or Command Line Tools (Swift 5.9+). Nothing else.

```bash
macos/scripts/build_app.sh     # -> macos/dist/AVControl.app  (downloads + verifies a pinned Python)
macos/scripts/make_dmg.sh      # -> macos/dist/AVControl-<version>-arm64.dmg
```

`build_app.sh` also runs a smoke test of the packaged server using the bundled
Python in an empty environment (port 8080 must be free). Optional:
`SIGN_IDENTITY="Developer ID Application: …"` and `NOTARY_PROFILE=…` for a
signed, notarized build.

**Releasing:** edit `VERSION`, commit to `main`, `git tag v1.0.1 && git push --tags`.
GitHub Actions builds the DMG and attaches it to a Release. The menu shows the
same version because the build stamps it into the app.

**Layout**

```
server.py, *.html, *.js, …   the existing AVControl web app (unchanged behaviour)
VERSION                      single source of truth for the version
macos/AVControlApp/          Swift package: AVControlCore (process manager, logs,
                             network, Keychain) + AVControl (SwiftUI menu bar UI)
macos/scripts/               build_app.sh, make_dmg.sh, fetch_python.sh, verify_app.sh
macos/tests/                 server smoke test (runs against the bundled Python)
```

You can still run the server by hand:
`PCO_CLIENT_ID=… PCO_PAT=… python3 server.py` (set `AVCONTROL_DATA_DIR` to keep data elsewhere).

## Troubleshooting

* **“Port 8080 is already in use”**: another AVControl (often one started in Terminal) is running. Stop it, then Start.
* **“Planning Center credentials are not set”**: open *Configuration…*.
* **Planning Center data is empty / 500 errors**: check *View Logs…* for `PCO Error`; verify the token in Planning Center and that the Mac has internet.
* **Companion page is blank / 502**: Companion must be running on the address in *Configuration…* (default `192.168.0.100:8000`). If the Mac's IP changed, update it there.
* **Other devices can't connect**: check the address shown in the menu; allow incoming connections for AVControl in System Settings › Network › Firewall; make sure the devices are on the same network.
* **Server shows Error right after launch**: *View Logs…* shows the last error; **Copy All** and send it along.
* **Launch at Login won't stay on**: the app must be in `/Applications`; approve it in System Settings › General › Login Items.
* The Mac must stay awake to serve: System Settings › Energy › prevent automatic sleeping when the display is off.
