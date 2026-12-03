CROSSPOINT AV — LANDSCAPE TOUCHSCREEN UPDATE

This update changes the Mac-hosted AV Control web app. The CH5 wrapper on the Crestron still loads the same URL (http://192.168.0.100:8080/index.html), so you do not need to redeploy the CH5 archive for these UI changes.

INSTALL
1. Stop the Python server on the Mac (Ctrl+C in its Terminal window).
2. Make a backup copy of your current AVcontrol folder.
3. Replace the dashboard files with the files in this folder, keeping your existing server.py and any local configuration if they differ. This ZIP includes the original server.py and the current dashboard files; the Planning Center credential is retained as supplied.
4. Start the server again with: python3 server.py
5. Refresh/reopen the Crestron dashboard.

LANDSCAPE CHANGES
- Home launcher uses a landscape two-column card layout. “Plan Tools” is renamed “Today’s Plan”.
- Sunday Services is now a focused room-control screen: Start up and Shut down are the two primary side-by-side actions; Lighting, Audio/Video and Screens are secondary controls; a dedicated Today’s Plan link opens plan.html. The embedded plan drawer is hidden in landscape so it cannot overlap the power controls.
- Plan Tools and Live View use more of the landscape display.
- Portrait/mobile layouts retain their previous behavior.
