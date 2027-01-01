"""PostgreSQL transaction settings shared by operations using Oxyde."""

from oxyde import execute_raw


async def set_local_lock_timeout(using: str, milliseconds: int) -> None:
    """Bound PostgreSQL lock waits until the current transaction ends."""
    if milliseconds <= 0:
        raise ValueError("Lock timeout must be positive")
    _ = await execute_raw(
        "SELECT set_config('lock_timeout', $1, true)",
        [f"{milliseconds}ms"],
        using=using,
    )


def is_lock_contention(error: RuntimeError) -> bool:
    """Oxyde's DatabaseError is a RuntimeError without an exposed SQLSTATE."""
    message = str(error)
    return "lock timeout" in message or "deadlock detected" in message
