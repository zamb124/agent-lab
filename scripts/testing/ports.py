"""Allocate distinct local ports for a batch of independent servers."""

import socket
from contextlib import ExitStack


def local_ports(count: int) -> tuple[int, ...]:
    if count < 1:
        raise ValueError("Expected at least one listener")
    with ExitStack() as stack:
        ports: list[int] = []
        for _ in range(count):
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            if not isinstance(port, int) or port <= 0:
                raise RuntimeError("Failed to allocate listen port")
            ports.append(port)
        return tuple(ports)
