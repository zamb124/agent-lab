"""One routing identity per attempt, inherited by tasks even after their creator exits."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

import httpx2

from core.logging import LogContextScope
from core.logging.attributes import LOG_TEST_SCOPE
from core.test_scope import TEST_SCOPE_HEADER

# Application middleware can clear its logging context while a test is still running.
attempt_scope = ContextVar[str]("test_attempt_scope")


@contextmanager
def bind_attempt(scope: str) -> Generator[str, None, None]:
    token = attempt_scope.set(scope)
    try:
        with LogContextScope(**{LOG_TEST_SCOPE: scope}):
            yield scope
    finally:
        attempt_scope.reset(token)


def scoped_request[**P](build: Callable[P, httpx2.Request]) -> Callable[P, httpx2.Request]:
    @wraps(build)
    def request(*args: P.args, **kwargs: P.kwargs) -> httpx2.Request:
        result = build(*args, **kwargs)
        # A session worker has no attempt. Never lend it the currently running test's queue.
        if (scope := attempt_scope.get(None)) and TEST_SCOPE_HEADER not in result.headers:
            result.headers[TEST_SCOPE_HEADER] = scope
        return result

    return request
