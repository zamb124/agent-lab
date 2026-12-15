"""Дескрипторы передаёт только локальный клиент Sandbox. Команду разбирает worker."""

import json
import os
import socket
import stat
import subprocess
import sys


def serve(channel: socket.socket) -> None:
    channel.settimeout(5)
    data, files, flags, _ = socket.recv_fds(channel, 1024, 2)
    try:
        if flags & socket.MSG_CTRUNC or len(files) != 2:
            raise ValueError("invalid channel descriptors")
        source, target = files
        if not stat.S_ISFIFO(os.fstat(target).st_mode):
            raise ValueError("expected output pipe")
        while part := channel.recv(1025 - len(data)):
            data += part
            if len(data) > 1024:
                raise ValueError("worker request too large")
        args = json.loads(data)
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            raise ValueError("invalid worker request")
        if len(args) < 3 or args[0] != "--scope":
            raise ValueError("missing worker scope")
        mode = os.fstat(source).st_mode
        if args[2] == "install":
            if not stat.S_ISREG(mode):
                raise ValueError("expected program archive")
        elif args[2] == "installed":
            if not stat.S_ISCHR(mode) or os.fstat(source).st_rdev != os.stat("/dev/null").st_rdev:
                raise ValueError("unexpected input")
        elif args[2] not in ("build", "run") or not stat.S_ISFIFO(mode):
            raise ValueError("expected input pipe")
        subprocess.run(
            [sys.executable, "-I", "/opt/linnex/worker.py", *args],
            stdin=source, stdout=target, stderr=sys.stderr, timeout=620, check=True,
        )
        channel.sendall(b"1")
    finally:
        for descriptor in files:
            os.close(descriptor)


if __name__ == "__main__":
    with socket.socket(fileno=0) as connection:
        serve(connection)
