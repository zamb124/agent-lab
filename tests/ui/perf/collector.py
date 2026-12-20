"""Измерения Playwright по документу и взаимодействию."""

from __future__ import annotations

import contextvars
import time
from urllib.parse import urlsplit

from playwright.async_api import BrowserContext, Page, Request, Response

from tests.ui.e2e_worker import ui_e2e_worker_id
from tests.ui.perf.models import (
    UiPerfLongTask,
    UiPerfNavigation,
    UiPerfObservation,
    UiPerfPage,
    UiPerfRequest,
    UiPerfTestReport,
)
from tests.ui.perf.report import rebuild_summary, write_test_report

_SLOWEST_REQUESTS_N = 20
_LONG_TASKS_TOP_N = 30

_PERF_INIT_SCRIPT = """
(() => {
  if (window.__uiPerfSnapshot) return;
  const unavailable = {};
  const longTasks = [];
  const interactions = new Map();
  const observers = [];
  let shift = 0;
  function observe(type, consume, options = {}) {
    if (!window.PerformanceObserver?.supportedEntryTypes?.includes(type)) {
      unavailable[type] = 'unsupported';
      return;
    }
    const observer = new PerformanceObserver(list => list.getEntries().forEach(consume));
    try {
      observer.observe({type, buffered: true, ...options});
      observers.push({observer, consume});
    } catch (error) {
      unavailable[type] = error.name;
    }
  }
  observe('longtask', entry => {
    longTasks.push({duration_ms: entry.duration, start_time_ms: entry.startTime, name: entry.name});
  });
  observe('layout-shift', entry => {
    if (!entry.hadRecentInput) shift += entry.value;
  });
  observe('event', entry => {
    const id = entry.interactionId;
    if (!id) return;
    const previous = interactions.get(id);
    const processing = entry.processingEnd - entry.processingStart;
    if (previous?.duration_ms > entry.duration ||
        (previous?.duration_ms === entry.duration && previous.processing_ms >= processing)) return;
    interactions.set(id, {
      interaction_id: id,
      event: entry.name,
      start_time_ms: entry.startTime,
      duration_ms: entry.duration,
      input_delay_ms: entry.processingStart - entry.startTime,
      processing_ms: processing,
      presentation_ms: Math.max(0, entry.startTime + entry.duration - entry.processingEnd),
    });
  }, {durationThreshold: 16});
  window.__uiPerfSnapshot = () => {
    for (const {observer, consume} of observers) observer.takeRecords().forEach(consume);
    const nav = performance.getEntriesByType('navigation').at(-1);
    const url = location.protocol === 'http:' || location.protocol === 'https:'
      ? location.origin + location.pathname : location.protocol;
    const missing = {...unavailable};
    if (!interactions.size && !missing.event) missing.event = 'no qualifying interaction';
    return {
      navigation: nav ? {
        url, response_start_ms: nav.responseStart,
        dom_content_loaded_ms: nav.domContentLoadedEventEnd, load_ms: nav.loadEventEnd,
        transfer_size: nav.transferSize ?? null,
      } : null,
      long_tasks: longTasks,
      observation: {
        url, reduced_motion: matchMedia('(prefers-reduced-motion: reduce)').matches,
        layout_shift: missing['layout-shift'] ? null : shift,
        interactions: [...interactions.values()],
        unavailable: missing,
      },
    };
  };
})();
"""

_current_collector: contextvars.ContextVar[UiPerfCollector | None] = contextvars.ContextVar(
    "ui_perf_collector",
    default=None,
)


def get_current_collector() -> UiPerfCollector | None:
    return _current_collector.get()


def set_current_collector(collector: UiPerfCollector | None) -> contextvars.Token[UiPerfCollector | None]:
    return _current_collector.set(collector)


def reset_current_collector(token: contextvars.Token[UiPerfCollector | None]) -> None:
    _current_collector.reset(token)


def service_prefix_from_path(path: str) -> str:
    if not path.startswith("/"):
        return ""
    parts = [part for part in path.split("/") if part]
    if not parts:
        return "/"
    return f"/{parts[0]}/"


def public_url(raw_url: str) -> tuple[str, str]:
    """Не переносим параметры, данные авторизации и содержимое data URL в отчёт."""
    split = urlsplit(raw_url)
    if split.scheme not in {"http", "https"}:
        return f"{split.scheme}:", "/"
    path = split.path or "/"
    return f"{split.scheme}://{split.netloc.rsplit('@', 1)[-1]}{path}", path


class UiPerfCollector:
    """Собирает метрики одного UI E2E теста."""

    nodeid: str
    worker_id: str
    _started_at: float
    _pending_started: dict[int, float]
    _requests: list[UiPerfRequest]
    _navigations: list[UiPerfNavigation]
    _long_tasks: list[UiPerfLongTask]
    _observations: list[UiPerfObservation]
    _captured_context_ids: set[int]
    _attached_context_ids: set[int]

    def __init__(self, nodeid: str) -> None:
        self.nodeid = nodeid
        self.worker_id = ui_e2e_worker_id()
        self._started_at = time.monotonic()
        self._pending_started = {}
        self._requests = []
        self._navigations = []
        self._long_tasks = []
        self._observations = []
        self._captured_context_ids = set()
        self._attached_context_ids = set()

    async def attach_to_context(self, context: BrowserContext) -> None:
        context_id = id(context)
        if context_id in self._attached_context_ids:
            return
        self._attached_context_ids.add(context_id)
        _ = await context.add_init_script(_PERF_INIT_SCRIPT)
        context.on("request", self._on_request)
        context.on("response", self._on_response)
        context.on("requestfailed", self._on_request_failed)

    async def capture_context(self, context: BrowserContext) -> None:
        """Снимок navigation/long tasks до context.close() (teardown page-фикстур)."""
        context_id = id(context)
        if context_id in self._captured_context_ids:
            return
        self._captured_context_ids.add(context_id)
        for page in context.pages:
            snapshot = await self.snapshot_page(page)
            if snapshot.navigation is not None:
                self._navigations.append(snapshot.navigation)
            self._long_tasks.extend(snapshot.long_tasks)
            self._observations.append(snapshot.observation)

    def _on_request(self, request: Request) -> None:
        self._pending_started[id(request)] = time.monotonic()

    def _on_response(self, response: Response) -> None:
        request = response.request
        started = self._pending_started.pop(id(request), None)
        duration_ms: float | None = None
        if started is not None:
            duration_ms = (time.monotonic() - started) * 1000.0
        url, path = public_url(response.url)
        transfer_raw = response.headers.get("content-length")
        transfer_size: int | None = None
        if transfer_raw is not None and transfer_raw.isdigit():
            transfer_size = int(transfer_raw)
        self._requests.append(
            UiPerfRequest(
                method=request.method,
                url=url,
                path=path,
                service_prefix=service_prefix_from_path(path),
                status=response.status,
                resource_type=request.resource_type,
                duration_ms=duration_ms,
                transfer_size=transfer_size,
                failed=False,
            )
        )

    def _on_request_failed(self, request: Request) -> None:
        started = self._pending_started.pop(id(request), None)
        duration_ms: float | None = None
        if started is not None:
            duration_ms = (time.monotonic() - started) * 1000.0
        url, path = public_url(request.url)
        failure = request.failure
        failure_text = failure if isinstance(failure, str) else None
        self._requests.append(
            UiPerfRequest(
                method=request.method,
                url=url,
                path=path,
                service_prefix=service_prefix_from_path(path),
                status=None,
                resource_type=request.resource_type,
                duration_ms=duration_ms,
                transfer_size=None,
                failed=True,
                failure_text=failure_text,
            )
        )

    async def snapshot_page(self, page: Page) -> UiPerfPage:
        if not page.is_closed():
            return UiPerfPage.model_validate(
                await page.evaluate("""() => window.__uiPerfSnapshot?.() ?? {
                  navigation: null, long_tasks: [],
                  observation: {url: null, reduced_motion: null, layout_shift: null, interactions: [],
                                unavailable: {document: 'observer not installed'}}
                }"""),
                strict=True,
            )
        return UiPerfPage(
            navigation=None,
            long_tasks=[],
            observation=UiPerfObservation(
                url=None, reduced_motion=None, layout_shift=None, interactions=[],
                unavailable={"document": "closed"},
            ),
        )

    def build_report(self) -> UiPerfTestReport:
        wall_ms = (time.monotonic() - self._started_at) * 1000.0
        error_4xx = 0
        error_5xx = 0
        failed_count = 0
        unique_paths: set[str] = set()
        for req in self._requests:
            unique_paths.add(f"{req.method} {req.path}")
            if req.failed:
                failed_count += 1
            if req.status is None:
                continue
            if 400 <= req.status < 500:
                error_4xx += 1
            elif req.status >= 500:
                error_5xx += 1

        timed = [req for req in self._requests if req.duration_ms is not None]
        slowest = sorted(
            timed,
            key=lambda item: item.duration_ms if item.duration_ms is not None else 0.0,
            reverse=True,
        )[:_SLOWEST_REQUESTS_N]

        long_tasks_sorted = sorted(
            self._long_tasks,
            key=lambda item: item.duration_ms,
            reverse=True,
        )
        long_top = long_tasks_sorted[:_LONG_TASKS_TOP_N]
        long_total = sum(item.duration_ms for item in self._long_tasks)
        long_max = long_tasks_sorted[0].duration_ms if long_tasks_sorted else 0.0

        return UiPerfTestReport(
            nodeid=self.nodeid,
            worker_id=self.worker_id,
            wall_ms=wall_ms,
            request_count=len(self._requests),
            unique_paths=len(unique_paths),
            error_4xx_count=error_4xx,
            error_5xx_count=error_5xx,
            failed_request_count=failed_count,
            long_task_count=len(self._long_tasks),
            long_task_total_ms=long_total,
            long_task_max_ms=long_max,
            requests=self._requests,
            slowest_requests=slowest,
            navigations=list(self._navigations),
            long_tasks=long_top,
            observations=self._observations,
        )

    async def finalize(self) -> UiPerfTestReport:
        report = self.build_report()
        _ = write_test_report(report)
        _ = rebuild_summary()
        return report
