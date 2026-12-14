"""Замеры по монотонным часам и квантили методом ближайшего ранга."""

import math
import time


def elapsed(start: float) -> float:
    return round((time.monotonic() - start) * 1000, 3)


def timings(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)
    return {
        f"p{percent}": ordered[math.ceil(len(ordered) * percent / 100) - 1]
        for percent in (50, 95, 99)
    }
