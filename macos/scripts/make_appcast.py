#!/usr/bin/env python3
"""Sign a release archive and write the Sparkle appcast (appcast.xml).

Sparkle verifies updates with a standard Ed25519 signature over the archive
bytes; this script produces exactly that, so it works on any OS.

    SPARKLE_ED_PRIVATE_KEY=<base64 32-byte seed> \
    make_appcast.py --zip AVControl-1.1.0-arm64.zip --version 1.1.0 \
        --repo owner/name --tag v1.1.0 --notes-file notes.txt \
        --public-key-file macos/Resources/sparkle_public_key.txt --out appcast.xml

Refuses to run if the private key does not match the public key that is
compiled into the app (a mismatched key would publish an update that no
installed copy accepts).
"""
import argparse
import base64
import email.utils
import html
import os
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--app", default="Control Server", help="name shown in the update window")
    ap.add_argument("--version", required=True, help="CFBundleShortVersionString")
    ap.add_argument("--build", help="CFBundleVersion (defaults to --version)")
    ap.add_argument("--repo", required=True, help="owner/name on GitHub")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--notes-file", help="one release note per line")
    ap.add_argument("--public-key-file", required=True)
    ap.add_argument("--min-os", default="13.0")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    secret = os.environ.get("SPARKLE_ED_PRIVATE_KEY", "").strip()
    if not secret:
        sys.exit("SPARKLE_ED_PRIVATE_KEY is not set")
    try:
        seed = base64.b64decode(secret, validate=True)
        key = Ed25519PrivateKey.from_private_bytes(seed)
    except Exception as e:
        sys.exit(f"SPARKLE_ED_PRIVATE_KEY is not a valid base64 32-byte Ed25519 seed ({type(e).__name__})")

    derived = base64.b64encode(key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
    expected = open(a.public_key_file).read().strip()
    if derived != expected:
        sys.exit("The signing key does not match macos/Resources/sparkle_public_key.txt.\n"
                 "Installed apps would reject this update. Fix the SPARKLE_ED_PRIVATE_KEY secret.")

    data = open(a.zip, "rb").read()
    signature = base64.b64encode(key.sign(data)).decode()
    name = os.path.basename(a.zip)
    url = f"https://github.com/{a.repo}/releases/download/{a.tag}/{name}"

    notes = []
    if a.notes_file and os.path.exists(a.notes_file):
        notes = [l.strip() for l in open(a.notes_file, encoding="utf-8") if l.strip()]
    body = "<ul>" + "".join(f"<li>{html.escape(n)}</li>" for n in notes) + "</ul>" if notes \
        else f"<p>{html.escape(a.app)} {html.escape(a.version)}</p>"

    xml = f'''<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>{escape(a.app)}</title>
    <item>
      <title>{escape(a.app)} {escape(a.version)}</title>
      <pubDate>{email.utils.formatdate(usegmt=True)}</pubDate>
      <sparkle:version>{escape(a.build or a.version)}</sparkle:version>
      <sparkle:shortVersionString>{escape(a.version)}</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>{escape(a.min_os)}</sparkle:minimumSystemVersion>
      <description>{escape(body)}</description>
      <enclosure url={quoteattr(url)} length="{len(data)}" type="application/octet-stream" sparkle:edSignature="{signature}"/>
    </item>
  </channel>
</rss>
'''
    ET.fromstring(xml)  # must be well-formed
    open(a.out, "w", encoding="utf-8").write(xml)
    print(f"appcast written: {a.out}\n  version {a.version}, {len(data)} bytes\n  {url}")


if __name__ == "__main__":
    main()
