"""REAPER restart logic, with small stand-ins for the macOS commands."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import reaper


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.flag = os.path.join(self.dir.name, "running")
        sh = lambda cmd: ["/bin/sh", "-c", cmd]
        self.sh = sh
        reaper.RUNNING = sh(f"test -e {self.flag}")
        reaper.QUIT = sh(f"rm -f {self.flag}")
        reaper.OPEN = sh(f"touch {self.flag}")
        reaper.QUIT_SECONDS = reaper.OPEN_SECONDS = 1

    def start(self):
        open(self.flag, "w").close()

    def test_restarts_a_running_app(self):
        self.start()
        self.assertEqual(reaper._restart()[0], 200)
        self.assertTrue(os.path.exists(self.flag))

    def test_opens_it_after_a_crash(self):
        self.assertEqual(reaper._restart()[0], 200)
        self.assertTrue(os.path.exists(self.flag))

    def test_save_question_leaves_it_alone(self):
        self.start()
        reaper.QUIT = self.sh("exec sleep 30")
        reaper.OPEN = self.sh("exit 99")       # must not be reached
        status, message = reaper._restart()
        self.assertEqual(status, 409)
        self.assertIn("save", message)

    def test_macos_permission_is_explained(self):
        self.start()
        reaper.QUIT = self.sh("echo 'Not authorized (-1743)' >&2; exit 1")
        self.assertIn("Automation", reaper._restart()[1])

    def test_not_installed(self):
        reaper.OPEN = self.sh("exit 1")
        self.assertEqual(reaper._restart()[0], 502)


if __name__ == "__main__":
    unittest.main()
