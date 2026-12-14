"""Проверка связей, которые создают общие построители OpenFGA."""

from scripts.gates.authz.backfill_completeness import missing_tuple_helpers


def test_composed_backfill_covers_links_but_ignores_imports_and_literals() -> None:
    builders = """
def link():
    return 'link'

def _branch():
    return [link()]

def permissions():
    return _branch()

def forgotten():
    return 'missing'
"""
    backfill = """
from service.authz.tuples import permissions, forgotten
# forgotten()
print("forgotten()")
write(permissions())
"""
    assert missing_tuple_helpers(builders, backfill) == ["forgotten"]


def test_uncalled_cycle_does_not_count_as_backfill() -> None:
    builders = """
def left():
    return right()

def right():
    return left()
"""
    assert missing_tuple_helpers(builders, "") == ["left", "right"]
    assert not missing_tuple_helpers(builders, "tuples.left()")
