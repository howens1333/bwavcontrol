"""A stand-in XR12, for Kids Room's demo mode and the tests. Holds parameters
and answers the way the mixer does; it makes no sound.

    python3 xair_sim.py          # listens on UDP 10024
"""
import socket
import threading
import time

import xair


class FakeMixer:
    def __init__(self, port=0, host="127.0.0.1"):
        self.values = {"/lr/mix/fader": xair.from_db(-5), "/lr/mix/on": 1}
        for n in range(1, 13):
            ch = "/ch/%02d" % n
            used = n in (1, 5, 6)
            self.values.update({ch + "/mix/fader": xair.from_db(-8) if used else 0.0, ch + "/mix/on": int(used),
                                ch + "/eq/on": 1, ch + "/preamp/hpon": int(n == 1)})
            self.values.update({"%s/eq/%d/g" % (ch, b): 0.5 for b in range(1, 5)})
        self.received = []              # every change asked for: (address, value)
        self.answering = True
        self.lose = 0                   # drop every nth message, like a bad network
        self._count = 0
        self._listeners = {}
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((host, port))
        self.port = self._sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                packet, sender = self._sock.recvfrom(4096)
                address, values = xair.decode(packet)
            except (OSError, ValueError):
                continue
            self._count += 1
            if not self.answering or (self.lose and self._count % self.lose == 0):
                continue
            if address == "/xinfo":
                self._sock.sendto(xair.encode("/xinfo", "127.0.0.1", "Demo", "XR12", "1.17"), sender)
            elif address == "/xremote":
                self._listeners[sender] = time.monotonic() + 10
            elif address in self.values:
                if values:
                    self.values[address] = values[0]
                    self.received.append((address, values[0]))
                    del self.received[:-5000]
                    for to, until in list(self._listeners.items()):
                        if to != sender and until > time.monotonic():
                            self._sock.sendto(xair.encode(address, values[0]), to)
                else:
                    self._sock.sendto(xair.encode(address, self.values[address]), sender)


if __name__ == "__main__":
    print("Fake XR12 on UDP", FakeMixer(xair.PORT, "0.0.0.0").port)
    threading.Event().wait()
