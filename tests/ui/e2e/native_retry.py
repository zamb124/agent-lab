"""Real network recovery before login. Run on fresh installations before the signed-in series."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from tests.ui.e2e.mobile_session import (
    LOGIN_READY,
    SHELL_ORIGIN,
    Traffic,
    gateway,
    native_device,
    open_view,
    wait_for_frame,
)
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.real_taskiq
@pytest.mark.timeout(100)
@pytest.mark.parametrize("product", ["linnex", "agents"])
async def test_retry(
    frontend_ui: AppUI, flows_ui: AppUI, product: str, tmp_path: Path, unique_id: str,
) -> None:
    """Start with no listener, restore the real gateway, then tap the native control once."""
    directory = Path(os.environ["LINNEX_SIM_DIR"])
    device = native_device(directory, product, SHELL_ORIGIN)
    traffic = Traffic()
    try:
        async with asyncio.timeout(75), asyncio.TaskGroup() as group:
            launch = group.create_task(device.launch())
            while not await device.retry_visible(title="Не удалось подключиться"):
                await asyncio.sleep(.25)
            await device.screenshot(tmp_path / f"{product}-unavailable.png")
            async with gateway(directory, frontend_ui, flows_ui, unique_id, traffic):
                await device.press_retry()
                view = await open_view(device, await launch, LOGIN_READY, origin=SHELL_ORIGIN)
                try:
                    await wait_for_frame(view)
                    assert not await device.retry_visible()
                    assert traffic.launches.count("/login") == traffic.launches.count("/frontend/api/auth/me") == 1
                    assert not traffic.commands and not traffic.attempted and not traffic.disconnects
                finally:
                    await view.close()
    finally:
        # Cancel the launch observer before force-stop. Otherwise an accessibility
        # timeout can be masked by the observer seeing our own process cleanup.
        await device.terminate()
