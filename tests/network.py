# SPDX-License-Identifier: GPL-2.0-or-later
"""Several computers in one, for the programs of a network game: each of them has a network stack of its own.

The only way from one to another is a line to a router, which is a thread here and as bad as
one wants: packets take their time, overtake each other, get lost or come twice.  This takes
Linux with its TUN devices, and the rights of root; ``available`` says whether it can be done.
Started as a program, this file furnishes such a computer from the inside.
"""

from __future__ import annotations

import fcntl
import heapq
import os
from pathlib import Path
import random
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

DEVICE = "/dev/net/tun"
# From linux/if_tun.h, linux/sockios.h and net/if.h.
TUNSETIFF, IFF_TUN, IFF_NO_PI = 0x400454CA, 0x1, 0x1000
SIOCGIFFLAGS, SIOCSIFFLAGS, SIOCSIFADDR, SIOCSIFNETMASK, IFF_UP = 0x8913, 0x8914, 0x8916, 0x891C, 0x1


def address(number: int) -> str:
    return f"10.9.8.{number + 1}"


def available() -> bool:
    return (
        sys.platform == "linux" and hasattr(socket, "send_fds") and os.access(DEVICE, os.R_OK | os.W_OK) and shutil.which("unshare") is not None
        and subprocess.run(["unshare", "--net", "true"], capture_output=True).returncode == 0
    )


class Network:
    """A router with lines to some computers.  Times are in seconds, and the rest are chances for a packet."""

    def __init__(self, seed: int = 0, delay: tuple[float, float] = (0, 0), lost: float = 0, doubled: float = 0) -> None:
        self.passed = self.lost = self.doubled = self.overtaking = 0
        self._random, self._delay, self._chances = random.Random(seed), delay, (lost, doubled)
        self._directory = tempfile.TemporaryDirectory(prefix="silq-doom-net-")
        self._door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._door.bind(str(Path(self._directory.name) / "door"))
        self._door.listen()
        self._lines: dict[bytes, int] = {}  # by the address of who is at the other end
        self._ends = False
        self._thread = threading.Thread(target=self._route, daemon=True)
        self._thread.start()

    def __enter__(self) -> Network:
        return self

    def __exit__(self, *_) -> None:
        self._ends = True
        self._thread.join()
        for line in self._lines.values():
            os.close(line)
        self._door.close()
        self._directory.cleanup()

    def start(self, number: int, command: list[str], **options) -> subprocess.Popen:
        """Run a program on the computer with this number, which is new; its address is ``address(number)``."""
        inside = [sys.executable, str(Path(__file__).resolve()), self._door.getsockname(), str(number), *map(str, command)]
        return subprocess.Popen(["unshare", "--net", *inside], **options)

    def _route(self) -> None:
        waiting: list[tuple[float, int, bytes, bytes]] = []
        count, last = 0, {}
        while not self._ends:
            pause = max(0, min(0.05, waiting[0][0] - time.monotonic())) if waiting else 0.05
            for ready in select.select([self._door, *self._lines.values()], [], [], pause)[0]:
                if ready is self._door:
                    with self._door.accept()[0] as visitor:
                        name, files, _, _ = socket.recv_fds(visitor, 4, 1)
                        self._lines[name] = files[0]
                    continue
                try:
                    packet = os.read(ready, 65536)
                except OSError:  # this computer is not there any more
                    self._lines = {name: line for name, line in self._lines.items() if line != ready}
                    os.close(ready)
                    continue
                if len(packet) < 20 or packet[0] >> 4 != 4:
                    continue  # this is not IPv4
                lost, doubled = self._chances
                if self._random.random() < lost:
                    self.lost += 1
                    continue
                twice = self._random.random() < doubled
                self.doubled += twice
                for _ in range(1 + twice):
                    heapq.heappush(waiting, (time.monotonic() + self._random.uniform(*self._delay), count, packet[16:20], packet))
                    count += 1
            while waiting and waiting[0][0] <= time.monotonic():
                _, number, there, packet = heapq.heappop(waiting)
                way = packet[12:20]
                self.overtaking += number < last.get(way, -1)
                last[way] = max(number, last.get(way, -1))
                if there in self._lines:
                    try:
                        os.write(self._lines[there], packet)
                        self.passed += 1
                    except OSError:
                        pass


def furnish(door: str, number: int, command: list[str]) -> None:
    """Give the network stack that this process is in a line to the router, and become another program."""
    line = os.open(DEVICE, os.O_RDWR)
    fcntl.ioctl(line, TUNSETIFF, struct.pack("16sH22x", b"line", IFF_TUN | IFF_NO_PI))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        for name, own, mask in ((b"lo", "127.0.0.1", "255.0.0.0"), (b"line", address(number), "255.255.255.0")):
            for request, value in ((SIOCSIFADDR, own), (SIOCSIFNETMASK, mask)):
                fcntl.ioctl(control, request, struct.pack("16sHH4s16x", name, socket.AF_INET, 0, socket.inet_aton(value)))
            flags = struct.unpack("16sH22x", fcntl.ioctl(control, SIOCGIFFLAGS, struct.pack("40s", name)))[1]
            fcntl.ioctl(control, SIOCSIFFLAGS, struct.pack("16sH22x", name, flags | IFF_UP))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as router:
        router.connect(door)
        socket.send_fds(router, [socket.inet_aton(address(number))], [line])
        router.recv(1)  # until it has the line
    os.close(line)
    os.execvp(command[0], command)


if __name__ == "__main__":
    furnish(sys.argv[1], int(sys.argv[2]), sys.argv[3:])
