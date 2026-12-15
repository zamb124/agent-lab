"""Передача канала одной попытки локальному оператору Kata."""

from __future__ import annotations

import json
import socket
import sys


def execute(command: list[str]) -> None:
    request = json.dumps(command).encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.settimeout(630)
        channel.connect("/run/linnex/operator/worker.sock")
        if socket.send_fds(channel, [request], [0, 1]) != len(request):
            raise RuntimeError("incomplete worker request")
        channel.shutdown(socket.SHUT_WR)
        if channel.recv(1) != b"1":
            raise RuntimeError("sandbox worker failed")


if __name__ == "__main__":
    execute(sys.argv[1:])
