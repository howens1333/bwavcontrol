"""Runs install.sh the way a person does, typing the answers: sudo python3 type_answers.py BRANCH"""
import os
import pty
import re
import sys
import time

ANSWERS = [("Room \\[", "9"), ("Room \\[", "3"), ("PIN .*: ", "12ab"), ("PIN .*: ", "2468"), ("Client ID: ", "test-client"),
           ("secret .*: ", "test-secret"), ("Reaper Mac.*: ", ""), ("Address of Companion.*: ", ""), ("PIN .*: ", "1357"),
           ("Address of Companion.*: ", ""), ("Time zone.*: ", "")]
pid, fd = pty.fork()
if pid == 0:
    os.environ["AVCONTROL_BRANCH"] = sys.argv[1]
    os.execvp("bash", ["bash", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "install.sh")])
said, at, end = "", 0, time.time() + 300
while time.time() < end:
    try:
        said += os.read(fd, 4096).decode(errors="replace")
    except OSError:
        break
    while ANSWERS and (found := re.search(ANSWERS[0][0], said[at:])):
        at += found.end()
        os.write(fd, (ANSWERS.pop(0)[1] + "\n").encode())
print(said)
assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0, "install.sh failed"
assert not ANSWERS, "never asked: %r" % ANSWERS
assert "2468" not in said and "1357" not in said and "test-secret" not in said, "a secret was shown"
assert said.count(": running") == 2, "both rooms should be running"
print("PASS  installing by hand")
