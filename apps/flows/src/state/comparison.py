"""Общее сравнение значений для объединения веток и журнала workflow."""

from collections.abc import Mapping, Sequence

from a2a.types import Message
from pydantic import BaseModel

from core.types import JsonScalar

type StateValue = JsonScalar | Message | BaseModel | Mapping[str, StateValue] | Sequence[StateValue]


def same_state_value(left: StateValue, right: StateValue) -> bool:
    """Сравнение для дельты сохраняет различия хеша между true, 1, 1.0 и знаками нуля."""
    if left is right:
        return True
    if type(left) is not type(right):
        return False
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same_state_value(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same_state_value(x, y) for x, y in zip(left, right, strict=True))
    if isinstance(left, float) and isinstance(right, float):
        return left.hex() == right.hex()
    return left == right


def map_delta[T: StateValue](before: dict[str, T], after: dict[str, T]) -> tuple[dict[str, T], list[str]]:
    changed = {
        key: value for key, value in after.items()
        if key not in before or not same_state_value(before[key], value)
    }
    return changed, sorted(before.keys() - after.keys())
