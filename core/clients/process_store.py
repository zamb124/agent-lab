"""Стек хранилища процесса.

Один экземпляр на открытый DI. Вложенный ``open_di`` кладёт свой экземпляр
сверху и снимает его на выходе, поэтому внешний процесс не теряет своё хранилище.
"""

from __future__ import annotations


class ProcessStore[ComponentT]:
    def __init__(self, component_name: str) -> None:
        self._component_name: str = component_name
        self._stack: list[ComponentT] = []

    def install(self, component: ComponentT) -> None:
        self._stack.append(component)

    def reset(self) -> None:
        if not self._stack:
            raise RuntimeError(f"{self._component_name} install has no matching reset")
        _ = self._stack.pop()

    def installed(self) -> bool:
        return bool(self._stack)

    def require(self) -> ComponentT:
        if not self._stack:
            raise RuntimeError(
                f"{self._component_name} is not installed: the process DI is not open"
            )
        return self._stack[-1]
