# Next update

A reminder, not a feature list: **nothing under "Planned" is built.** Delete each part once it ships.

## Planned: one app for both rooms

Design: https://claude.ai/artifact/MYTxtu9azWhig1wPtL9QS4 (private to Nate)

**Switching rooms**
- The top of the PC sidebar is the logo and the room's name, **Main** or **Kids**, in white. Clicking it opens a small menu to switch.
- Blue is Main, orange is Kids: icons, sliders and selected buttons. Each room has its own menu. Kids: Room, Help, Sound Setup, Room Settings.
- Devices sits under its own **Server** heading, in both rooms.
- A device that can't switch sees the logo and room name with no menu.

**Who can switch**
- Devices page, otherwise unchanged: a collapsed **Room access** section at the bottom. Each device has a Main and a Kids button; both on means it can switch.
- New devices get Main only. Changing the list needs the PIN.
- The server has to enforce it, not just hide the menu. Typing the Kids Room's address must not get around it.
- The Kids touchscreen must keep working when the Main side is down.

**How it could work** (from reading the code, untested)
- Main serves the Kids pages and passes `/api/room...` on to the Kids server, over the link `kids_calls.py` already has. Never pass on `/api/room/calls`.
- The Kids pages then need the Kids PIN, not Main's: `pin.js` always asks `/api/pin`.
- Room access fits in `kids_calls.json`, per screen. A save from an older page must not wipe it.

## Planned: the Kids gear on the server's one network port

- `avcontrol network` only knows a second port. Teach it to add 10.101.90.50/16 to the port already in use, beside its normal address, and to undo that.
- Check first that the iMac is off that switch: it uses the same address.
- Then the Kids server should only answer the Kids gear's network and this computer.

## Ideas, not decided

- Nightly backups to another Mac, with a simple restore.
- A "Ready for Sunday" check, alerts when something breaks, and a list of recent problems.
- Blocking direct access to Companion, so everything goes through the PIN. Off until tested.
- The Plan page stays as it is. A redesign was tried and dropped.

## Built, waiting for that update

- Linux: the server is also on port 80, so `http://controlserver.local` works without `:8080`.
