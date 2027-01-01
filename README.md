# Control

Crosspoint's AV control web app (Planning Center plan, Companion touchscreen
grid, announcements, cameras, sermon tools) and the two Mac apps around it:

| App | Goes on | What it does |
|---|---|---|
| **Control Server** (called AVControl before 1.5) | The one Mac that runs everything | Menu bar app that runs the server the touchscreens and other Macs open |
| **Control** | Any other Mac in the booth | A normal app window onto Control Server. Finds it on the network by itself |

What's planned but not built yet is in [NEXT.md](NEXT.md).

## Install Control Server

Works on Apple Silicon and Intel, macOS 13 Ventura or newer.

1. Download `ControlServer-<version>.dmg` from **Releases** (or the *Build Mac apps* workflow artifact).
2. Open it and drag **Control Server** into **Applications**.
3. Open it from Applications. It lives in the menu bar (no Dock icon).

A Mac that had AVControl gets Control Server through **Check for Updates…**, with its
settings. Its file in Applications keeps the old name; quit it and rename it in
Finder if you like. Don't install Control Server a second time next to it.

## Install Control on the other Macs

Works on Apple Silicon and Intel, macOS 13 or newer.

1. Download `Control-<version>.dmg`, open it and drag **Control** into **Applications**.
2. Open it and allow **local network** access. It connects by itself if there is one Control Server; otherwise pick one or type the address from the Control Server menu.

If Control Server is off, the window says so and reconnects by itself. Saved files go
to that Mac's Downloads. **File › Change Server…** picks another server.

**First launch.** Builds from CI are not notarized by Apple, so macOS will say
it can't verify the app. Go to
System Settings › Privacy & Security › **Open Anyway**. (Or in Terminal:
`xattr -dr com.apple.quarantine "/Applications/Control Server.app"`.) Apps you build
yourself on your own Mac don't show this.

Then:

1. Menu bar icon › **Configuration…** › enter the Planning Center **Client ID** and **Personal Access Token** › **Save & Restart Server**.
2. Allow **incoming connections** and **local network** access if macOS asks, so tablets and the Crestron can reach the server.
3. Turn on **Launch at Login** (and keep **Start server when Control Server opens** on) so the Mac comes back by itself after a restart.

The menu shows status, version, uptime and the address to use from other
devices (for example `http://192.168.0.100:8080`, with a copy button), plus
Start / Stop / Restart, **Open Control**, and **View Logs…**.

## Rooms: Auditorium and Kids Room

One app runs both. Each room has its own Mac, and **Configuration › This server** says
which room that Mac runs. Both get the same updates from `main`; branches are only for
work that isn't finished. A Mac that was never asked is the Auditorium.

The Kids Room (`room.py`, `kids*`) is one touchscreen with volume and mute for a few
XR12 inputs, an Apple TV remote and the TV. Its server serves nothing from the Auditorium.

1. Install Control Server on that Mac. In **Configuration…** choose **Kids Room**, set a **PIN**, then **Save & Restart Server**.
2. Menu › **Room Settings…**: find the mixer, and name the inputs volunteers should see. **Try it without equipment** runs the whole thing on a pretend mixer.
3. On the touchscreen open **Admin**, set the faders and EQ, and press **Save as normal**. **Back to normal**, and every night, returns to that.
4. **Help page** in Room Settings changes the problems and steps volunteers see, and who to call.
5. When Companion is set up on that Mac, enter where each button is (page/row/column) and press **Test**. Until then the TV side says it isn't set up.

**Lights** (`paradigm.py`): turns on presets of an ETC Paradigm processor with the same requests its own
web page makes, so it needs no ETC software. Cable the Mac to the processor's network port, set that Ethernet
connection to Manually (10.101.90.50, mask 255.255.0.0, no router), then enter the processor's address in
**Room Settings › Lights**. The app never records presets or runs macros.

**Calls for help** (`kids_calls.py`): the Help page's button reaches chosen screens in the Auditorium.
The Auditorium's server connects to the Kids Room's, never the other way, so only the Kids router
needs an opening: forward port 8080 to the Kids Mac, for the Auditorium router's address only.
Then in the Auditorium open **Devices**, choose **Kids Room address** in its settings menu, enter the Kids router's address, and press
the bell on each touchscreen and Mac that should get alerts. All are off at first. Test with `python3 macos/tests/test_kids_calls.py`.

Downstairs answers **Will be up soon** or **Suggest a fix** (pick one or type it). A fix goes to the touchscreen,
which answers **Resolved** or **Still need help**; the second calls again and says what was already tried.
The problems and ready-made fixes are `ISSUES` and `IDEAS` in `kids_calls.py`. The mixer is listed only while it isn't answering.

**Logo screen:** the touchscreen shows the Crosspoint logo after 5 minutes without a touch (Room Settings). A TSW-1060
can't show a logo while it sleeps, so stop it sleeping: on the panel's own setup, Standby Timeout 0 and Screensaver off.

Volunteers need no PIN, and the server won't let them past each input's limits. The mixer
is spoken to directly (`xair.py`, UDP 10024), because the sliders need its real levels; the TV
and Apple TV go through Companion. Nothing is sent to the mixer on connecting or
restarting. If this server stops by itself, the app starts it again. Settings are in
`kids_room.json` in the data folder. Test it with `python3 macos/tests/test_kids_room.py`.

## Linux: both rooms on one computer

`linux/` runs the same servers on Ubuntu or Debian, without the Mac app. The Auditorium is on port 8080
and the Kids Room on 8081, each its own service with its own PIN, settings and data.

```
curl -fLO https://raw.githubusercontent.com/howens1333/bwavcontrol/main/linux/install.sh && sudo bash install.sh
```

- `avcontrol status` and `avcontrol logs`: what is running. `sudo avcontrol setup`: change rooms, PINs or logins.
- `sudo avcontrol update`: the newest published version, only if it is signed like the Mac updates. If it doesn't start, the old one comes back.
- Its name works too, with no port: `http://NAME.local`, where NAME is the computer's name (`avcontrol status` shows it). Macs, iPhones and iPads know such names; give touchscreens the number.
- Or press **Update** on the Devices page. The server itself has no rights for that: it leaves a request that `avcontrol-helper` (root) accepts only if it's one of four fixed words.
- `sudo avcontrol network`: gives a second network port 10.101.90.50 for the Kids Room's switch. Unplug the iMac from that switch first.
- Moving a room from its Mac: run `linux/export-from-mac.command` there, then `sudo avcontrol import FILE` here.
- The ATEM picture, sound meter and Reaper stay on Macs that have Control open.

Tests: `linux/tests/`, run on real Ubuntu machines by `.github/workflows/linux.yml`.

## Cameras (program picture and camera buttons)

Shows the ATEM's USB video on every touchscreen at `/live.html`, about 15
frames a second, and a smaller one on Home. Picture only, no sound; nothing is recorded.
The camera presets and tracking are under it: **Hide controls** gives the picture the
whole page, and tapping the picture fills the screen. These are Companion buttons.

1. Run a USB cable from the ATEM's USB port to the Mac running Control Server, or to any Mac that shares its devices (below).
2. Allow **camera** access when macOS asks (it asks only once an ATEM is connected).
3. The menu shows **Program: Live**. Check once that cuts and lower thirds on the Live page match the real screen.

If frames stop, the page says **No program signal** and why; it never leaves an
old picture up. Like the rest of AVControl, anyone on the same network can open it.

## On a PC: sidebar and tools

A computer with a mouse gets a sidebar instead of the bottom bar, with extra
PC-only pages under **Tools**. Touchscreens, tablets and phones keep the bottom
bar and never see those pages. If a device is judged wrong, open any page once
with `?layout=touch`, `?layout=pc` or `?layout=auto`. To add a page, add a line
to `TOOLS` in `desktop.js`.

**Sound Level** (`/sound.html`) shows the Galaxy Audio CM170, records it every
Sunday from 6 AM to 1 PM (changeable) or by hand, and keeps the history with charts
and CSV export. It replaces the [CM170 Meter](https://github.com/howens1333/cm170app)
app: its recordings are copied over by themselves from the Mac it was on. Quit that
app and turn off its login item, since only one app can talk to the meter. For
ProPresenter's stage screen use `http://<server>:8080/display` (the old options
still work: `?bg=transparent`, `?color=ffcc00`, `?label=0`). Recordings are in
`sound.sqlite` in the data folder.

**Devices** (`/devices.html`) shows the server, the touchscreens and the Macs, each with a green, yellow or red dot
(gray is simply off). The bell turns alerts on for a screen or Mac; click a name to rename or remove it. The turning
arrow refreshes a touchscreen; plus adds one by its address, so it is listed even while it's off. Touchscreens also
refresh by themselves after an update. On Linux the page can restart things and update (`machine.py`); that needs the PIN every time.

| Code | What it means |
|---|---|
| A1, A2, A3 | The server isn't answering; its buttons aren't turned on yet (run `sudo avcontrol update` once); a restart didn't work |
| C1 | Companion isn't running |
| K1, K2 | The Kids Room can't be reached; something else answers at its address |
| T1, T2, T3 | A touchscreen is on the network but not showing Control; isn't on the network; didn't come back after a refresh |
| M1–M4 | Sound meter: not answering, blocked by macOS, used by another app, can't be opened |
| M5, M6 | ATEM: no picture, blocked by macOS |
| M7 | macOS is blocking this Mac's alerts |

**Sermon Export** (`/sermon.html`) replaces the Audacity step: drop in the REAPER
recording of the speaker's microphone. It finds the first and last words, keeps 3
seconds on each side, sets the loudness, holds down peaks and downloads the MP3.
Talking more than 45 seconds before the message, or 2.5 minutes after it, is left
out and listed, with a button to include it. You can move the start and end and export again. The
work happens in the browser; the recording is never uploaded. MP3 encoding is by
[lamejs](https://www.npmjs.com/package/@breezystack/lamejs) (LAME, LGPL-3.0) in `lame.js`.

**Sermon Slides** (`/slides.html`) turns a Word outline into a ProPresenter
bundle, styled like a `.probundle` exported from the current series. The browser
remembers that template. It is [docxtoprobundle](https://github.com/howens1333/docxtoprobundle);
its Python is in `slides-python.js` and runs in the browser, which needs internet
the first time.

**Guides** (`/guides.html`) holds the team's PDFs and links, with search that
looks inside the PDFs. Click **Manage** to add, rename, move or remove them;
dropping in a PDF with the same title replaces a link or an older version.
Changing guides needs the PIN if one is set; anyone on the network can read them,
so don't store passwords there. They live in `~/Library/Application Support/AVControl/guides/`
and removed PDFs stay in its `removed` folder. They can also come from a folder on the server's Mac, such as one OneDrive syncs:
choose it in **Configuration › Guides**. **Add Another Folder…** there gives a folder,
such as Training or Projects, its own tab; search covers every tab. Each subfolder is a section, changes show
up by themselves, and nothing in the folders is ever changed (`guides_folder.py`).
Never put guides or SharePoint links
in this repository: it is public. PDF text is read with [PDF.js](https://mozilla.github.io/pdf.js/)
(Apache-2.0) in `vendor/`.

## Playbook

**Playbook** (`/playbook.html`) is the guide editor from the [playbookeditor](https://github.com/howens1333/playbookeditor)
repository. Here it keeps guides in `playbook/` in the data folder, so every computer sees the same
ones, and its sound reports come straight from Control's recordings. `playbook.html` is a copy: change
the editor there, then run `macos/scripts/update_playbook.py`.

## Full screen on an iPad

Open the server's address in Safari, tap Share, **Add to Home Screen**, and leave
**Open as Web App** on. Opened from that icon there is no address bar or tabs. It still
needs the server's network. It counts as its own browser, so where the PIN is needed it asks once more.

## Devices on any Mac

The sound meter, the ATEM's USB and REAPER don't have to be on the server's Mac.
On the Mac that has them, open Control, choose **Control › Devices on This Mac…**
and turn on sharing. It asks for the PIN once, if there is one, and then gets its
own key; click the Mac's name on the Devices page and choose **Remove** to take that back. Control keeps one
connection open that carries readings and video up and requests (restart REAPER)
down. Keep Control open on that Mac; closing its window is fine. If two Macs have
the same kind of device, the first one is used until it stops. See `devices.py`
for the protocol and `DeviceHost.swift` for the Mac side.

## Configuration

| What | Where |
|---|---|
| Planning Center Client ID + token | `~/Library/Application Support/AVControl/credentials.json`, readable only by your Mac user, excluded from backups (set in *Configuration…*). Never in the repo, the app, or the logs. |
| Touchscreen PIN | Optional, set in *Configuration…*. Asked every time for every power button (Main Rack, Lighting, Screens, whole system), and once every 12 hours on each device to change guides, let in a Mac or open Companion's own pages. Cameras, slides, recording and Reaper never ask. Never write it in the repo. |
| Mics on Today's Plan | *Configuration… › Edit Mics…*: names, packs and their order. Kept on that Mac, never in the repo. |
| Welcome screen | Off, or after 15 minutes to 2 hours without a touch, with your own message. Tapping the logo shows it any time. |
| Reaper Mac address | Usually blank: a Mac that shares its devices is found by itself. Only for a Mac that runs its own Control Server, with the same PIN. |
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

Both apps update themselves. Control Server checks GitHub every hour; when a new version is
out, an orange **Update available** button appears in the menu (nothing pops up
on its own). Click it › **Install Update**: Control Server stops the server, replaces
itself, relaunches, and starts the server again. You can also use **Check for
Updates…**, or turn automatic checking off in the menu. Settings, credentials
and data are kept. Updates are signed; a copy that wasn't signed with your key
is rejected.

Keep both apps in **/Applications** (macOS won't let an app update itself from
the Downloads folder or a mounted DMG).

## Building from source

Needs a Mac with Xcode or Command Line Tools (Swift 5.9+). Nothing else.

```bash
macos/scripts/build_app.sh     # -> macos/dist/Control Server.app  (downloads + verifies a pinned Python)
macos/scripts/make_dmg.sh      # -> macos/dist/ControlServer-<version>.dmg
```

`build_app.sh` also runs a smoke test of the packaged server using the bundled
Python in an empty environment (port 8080 must be free). Optional:
`SIGN_IDENTITY="Developer ID Application: …"` and `NOTARY_PROFILE=…` for a
signed, notarized build.

**Releasing an update** (can be done entirely from GitHub, no Mac needed):

1. Change the code, edit `VERSION` (e.g. `1.1.1`), commit to `main`.
2. Create a tag that matches it: `git tag v1.1.1 && git push --tags` (or *Releases › Draft a new release* on GitHub, choosing a new tag `v1.1.1` on `main`).
3. GitHub Actions builds, tests and signs it, and publishes a Release containing the DMG (new installs), a signed zip, and `appcast.xml`. Within an hour every installed copy offers it.

One-time setup: the repository secret **`SPARKLE_ED_PRIVATE_KEY`** holds the
update-signing key; its public half is `macos/Resources/sparkle_public_key.txt`
(built into every app). Keep a backup of the private key somewhere safe: if it
is lost, installed copies can't verify updates and each Mac must be reinstalled
once from a new DMG. If the secret is missing the release build fails on purpose.

**Layout**

```
server.py, *.html, *.js, …   the existing AVControl web app (unchanged behaviour)
VERSION                      single source of truth for the version
macos/AVControlApp/          Swift package: AVControlCore (process manager, logs,
                             network, credentials), AVControl (Control Server) and AVControlClient (Control)
macos/scripts/               build_app.sh, build_client.sh, make_dmg.sh, make_appcast.py, fetch_python.sh, verify_app.sh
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
* The Mac must stay awake to serve. **Keep this Mac awake** in the menu (on by default) does this while AVControl is open; the display can still turn off. A Mac put to sleep by hand can't serve.
