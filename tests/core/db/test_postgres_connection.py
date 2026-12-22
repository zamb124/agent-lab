"""Only transient failures before obtaining a PostgreSQL session permit a reconnect."""

import errno
import socket
import ssl

import pytest

from core.db.postgres_service_databases import _transient_connect_error


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionResetError(), ConnectionAbortedError()])
def test_transient_handshake_failure(error: OSError) -> None:
    assert _transient_connect_error(error)


@pytest.mark.parametrize("code", [errno.ETIMEDOUT, errno.ECONNREFUSED])
def test_mixed_address_connect_failure(code: int) -> None:
    error = OSError(f"Multiple exceptions: [Errno 0] Error, [Errno {code}] Connect call failed ('127.0.0.1', 54322)")
    assert _transient_connect_error(error) is (code == errno.ETIMEDOUT)


@pytest.mark.parametrize("error", [ConnectionRefusedError(), socket.gaierror(), ssl.SSLError(), PermissionError()])
def test_permanent_handshake_failure(error: OSError) -> None:
    assert not _transient_connect_error(error)
