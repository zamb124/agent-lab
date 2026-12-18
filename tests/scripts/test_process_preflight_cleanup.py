"""Port collisions depend on the actual test service bind address."""

import pytest

from scripts.testing.process_preflight_cleanup import _conflicts_with_http_bind


@pytest.mark.parametrize("address", ["0.0.0.0", "::", "127.0.0.1", "::ffff:127.0.0.1"])
def test_local_listener_blocks_stack_reset(address: str) -> None:
    assert _conflicts_with_http_bind(address)


@pytest.mark.parametrize("address", ["192.0.2.1", "fd84:c29d:5301::2", "::1"])
def test_unrelated_interface_does_not_block_preflight(address: str) -> None:
    assert not _conflicts_with_http_bind(address)
