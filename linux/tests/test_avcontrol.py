#!/usr/bin/env python3
"""The parts of the Linux version that can be checked anywhere: python3 linux/tests/test_avcontrol.py"""
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "linux"))
sys.dont_write_bytecode = True
import avcontrol as av      # noqa: E402


class Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = self.temp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def test_same_key_as_the_mac_apps(self):
        with open(os.path.join(ROOT, "macos/Resources/sparkle_public_key.txt")) as f:
            self.assertEqual(av.PUBLIC_KEY, f.read().strip())

    def test_settings_survive_and_are_private(self):
        with mock.patch.object(av, "ETC", self.dir):
            values = {"AVCONTROL_PIN": "2468", "AVCONTROL_MICS": '[{"name": "Pastor $5 \\\\ \\"x\\"", "pack": "1"}]', "EMPTY": ""}
            av.write_env("kids", values)
            del values["EMPTY"]
            self.assertEqual(av.read_env("kids"), values)
            self.assertEqual(os.stat(self.path("kids.env")).st_mode & 0o777, 0o600)
            for bad in ("it's", "a\nB='c'"):
                with self.assertRaises(av.Stop):
                    av.write_env("kids", {"X": bad})
            self.assertEqual(av.read_env("kids"), values)

    def test_versions_compare_as_numbers(self):
        self.assertGreater(av.numbers("1.14.0"), av.numbers("1.9.12"))
        self.assertEqual(av.numbers("1.14.0"), (1, 14, 0))

    def test_unsigned_downloads_are_refused(self):
        with zipfile.ZipFile(self.path("x.zip"), "w") as z:
            z.writestr("a", "b")
        for signature in ("", "not base64!", "QUJD", "A" * 86 + "=="):
            self.assertFalse(av.signed(self.path("x.zip"), signature))
        with self.assertRaises(av.Stop):
            av.download("file://" + self.path("x.zip"), "A" * 86 + "==", tempfile.mkdtemp(dir=self.dir))

    def test_a_download_cannot_write_outside_its_folder(self):
        with zipfile.ZipFile(self.path("x.zip"), "w") as z:
            z.writestr("Control Server.app/Contents/Resources/server/../../../../../evil", "x")
        with mock.patch.object(av, "signed", return_value=True), self.assertRaises(av.Stop):
            av.download("file://" + self.path("x.zip"), "", tempfile.mkdtemp(dir=self.dir))

    def test_an_import_cannot_write_outside_or_link_out(self):
        for kind in ("up", "link"):
            with tarfile.open(self.path(kind), "w:gz") as t:
                info = tarfile.TarInfo("../evil" if kind == "up" else "data/evil")
                if kind == "link":
                    info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
                t.addfile(info, io.BytesIO(b""))
            with self.assertRaises(av.Stop):
                av.bring(self.path(kind))
        with open(self.path("junk"), "w") as f:
            f.write("hello")
        with self.assertRaises(av.Stop):
            av.bring(self.path("junk"))

    def test_second_port_never_becomes_the_way_out(self):
        text = av.netplan("enp2s0", "10.101.90.50")
        self.assertIn("addresses: [10.101.90.50/16]", text)
        for word in ("gateway", "routes", "nameservers", "dhcp4: true"):
            self.assertNotIn(word, text)

    def test_only_known_requests_are_done(self):
        good = {"id": "0123456789abcdef", "do": "restart kids"}
        with mock.patch.object(av, "ASK", self.path("ask.json")):
            self.assertIsNone(av.request())
            for text, wanted in ((json.dumps(good), good), ("junk", None), ("[]", None), ("5", None), (json.dumps(dict(good, do="restart ssh")), None),
                                 (json.dumps(dict(good, do=["update"])), None), (json.dumps(dict(good, id="../x")), None), (json.dumps(dict(good, id=5)), None), (" " * 500 + json.dumps(good), None)):
                with open(av.ASK, "w") as f:
                    f.write(text)
                self.assertEqual(av.request(), wanted, text)
                self.assertFalse(os.path.lexists(av.ASK))           # else systemd would start it again and again
            with open(self.path("real"), "w") as f:
                f.write(json.dumps(good))
            os.symlink(self.path("real"), av.ASK)
            self.assertIsNone(av.request())
            self.assertTrue(os.path.exists(self.path("real")) and not os.path.lexists(av.ASK))
            for odd in (os.mkfifo, os.mkdir):
                odd(av.ASK)
                self.assertIsNone(av.request())
                self.assertFalse(os.path.lexists(av.ASK))

    def test_a_failed_request_says_why(self):
        with mock.patch.object(av, "ASK", self.path("ask.json")), mock.patch.object(av, "JOB", self.path("job/job.json")), mock.patch.object(av, "installed", return_value=[]):
            with open(av.ASK, "w") as f:
                json.dump({"id": "0123456789abcdef", "do": "restart kids"}, f)
            av.helper()
            with open(av.JOB) as f:
                job = json.load(f)
            self.assertEqual((job["state"], job["message"]), ("failed", "This computer doesn't run the Kids Room."))

    @unittest.skipUnless(os.environ.get("ONLINE"), "ONLINE=1 checks a real release")
    def test_a_real_release_is_accepted_and_a_changed_one_is_not(self):
        try:
            version, url, signature = av.newest()
        except av.Stop as stop:
            if "still being built" in str(stop):
                self.skipTest(str(stop))
            raise
        source = av.download(url, signature, self.dir)
        self.assertTrue(os.path.exists(source + "/server.py"), version)
        with open(self.path("update.zip"), "r+b") as f:
            f.seek(1000)
            byte = f.read(1)
            f.seek(1000)
            f.write(bytes([byte[0] ^ 1]))
        self.assertFalse(av.signed(self.path("update.zip"), signature))


if __name__ == "__main__":
    unittest.main()
