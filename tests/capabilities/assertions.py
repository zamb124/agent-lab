"""Assertions for the public capability error contract."""

from collections.abc import Generator
from contextlib import contextmanager

import pytest
from fastapi import HTTPException
from pydantic import ValidationError


@contextmanager
def invalid_arguments(kind: str, *location: str | int, message: str | None = None) -> Generator[None]:
    """Require one precise issue and no input, validation context or URLs in the response."""
    with pytest.raises(HTTPException) as rejected:
        yield
    error = rejected.value
    assert error.status_code == 422
    assert isinstance(error.__cause__, ValidationError)
    issues = error.__cause__.errors(include_input=False, include_url=False, include_context=False)
    assert error.detail == issues
    assert len(issues) == 1
    issue = issues[0]
    assert set(issue) == {"type", "loc", "msg"}
    assert issue["type"] == kind and issue["loc"] == location
    if message is not None:
        assert message in issue["msg"]
