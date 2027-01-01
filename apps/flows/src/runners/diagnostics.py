"""Only an editor run collects diagnostics. Never put frames into workflow state."""

from bisect import insort_right
from contextvars import ContextVar
from dataclasses import dataclass, field

from core.capabilities.diagnostic import ExecutionFailure
from core.errors import CodeExecutionRuntimeError


@dataclass(slots=True)
class ExecutionDiagnostics:
    count: int = 0
    failures: list[ExecutionFailure] = field(default_factory=list)
    _bytes_left: int = 48 * 1024

    def capture(self, exc: CodeExecutionRuntimeError, index: int | None = None) -> None:
        self.count += 1
        if len(self.failures) >= 16:
            return
        item = ExecutionFailure(item_index=index, error=exc.envelope)
        size = len(item.model_dump_json().encode())
        if size <= self._bytes_left:
            self._bytes_left -= size
            insort_right(self.failures, item, key=lambda failure: failure.item_index or 0)


active_diagnostics: ContextVar[ExecutionDiagnostics | None] = ContextVar("active_diagnostics", default=None)
