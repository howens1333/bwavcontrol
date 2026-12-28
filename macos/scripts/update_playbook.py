#!/usr/bin/env python3
"""Copies the editor from the playbookeditor repository into playbook.html.

    python3 macos/scripts/update_playbook.py ../playbookeditor/index.html
"""
import os
import sys

HEAD = '''<meta name="theme-color" content="#181a1e">
<link rel="stylesheet" href="/desktop.css?v={version}">
<link rel="stylesheet" href="/playbook-control.css?v={version}">
<script src="/desktop.js?v={version}"></script>
</head>'''
HOOK = '<script src="/pin.js"></script>\n<script src="/playbook-control.js?v={version}"></script>\n<script>'
root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
page = open(sys.argv[1], encoding="utf-8").read()
at = page.index("\n<script>") + 1
version = open(os.path.join(root, "VERSION")).read().strip()
page = page[:at] + HOOK.format(version=version) + page[at + len("<script>"):]
page = page.replace("</head>", HEAD.format(version=version), 1)
if "window.PlaybookHost" not in page:
    sys.exit("That editor is too old to work with Control.")
open(os.path.join(root, "playbook.html"), "w", encoding="utf-8").write(page)
