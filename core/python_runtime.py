"""Free-threaded runtime contract shared by services and deployment tools."""

import sys
import sysconfig


def require_free_threading() -> None:
    """Check both the interpreter ABI and the live GIL after importing native extensions."""
    # Documented CPython runtime probe. The build flag alone cannot detect a GIL re-enabled by an extension.
    gil_enabled = sys._is_gil_enabled()  # pyright: ignore[reportPrivateUsage]
    if not sysconfig.get_config_var("Py_GIL_DISABLED") or gil_enabled:
        raise RuntimeError("The platform requires free-threaded CPython with the GIL disabled")
