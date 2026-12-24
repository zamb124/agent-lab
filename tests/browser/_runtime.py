"""Typed requests for the Browser runtime and its control adapters."""

from apps.browser.models.types import BrowserAcquireRequest, BrowserFetchRequest, ContextSignature


def crawl_signature() -> ContextSignature:
    return ContextSignature(
        shared_storage_key=None,
        anti_bot_tier="white",
        stealth_init_version="v1",
        locale="en-US",
        timezone_id="UTC",
        user_agent=None,
        page_mode="crawl",
        permissions_fingerprint="p",
    )


def acquire_request(
    endpoint_key: str, session_id: str, *, restore_key: str | None = None, initial_url: str | None = None,
) -> BrowserAcquireRequest:
    return BrowserAcquireRequest(
        run_id=f"run-{session_id}",
        task_id=f"task-{session_id}",
        session_id=session_id,
        page_mode="crawl",
        shared_storage_key=None,
        anti_bot_tier="white",
        timeout_ms=60_000,
        endpoint_key=endpoint_key,
        session_mode="restore" if restore_key else "warm",
        restore_state_key=restore_key,
        context_signature=crawl_signature(),
        initial_url=initial_url,
    )


def fetch_request(url: str = "https://example.com") -> BrowserFetchRequest:
    return BrowserFetchRequest(
        url=url,
        wait_policy="domcontentloaded",
        screenshot=False,
        snapshot=False,
        capture_pdf=False,
        navigation_timeout_ms=60_000,
    )
