"""
Учёт аренды страниц: session_id, TTL, блокировка гонок, kill_session.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from weakref import WeakValueDictionary

from playwright.async_api import (
    ConsoleMessage,
    Request,
    Response,
    SourceLocation,
)
from playwright.async_api import (
    Error as PlaywrightError,
)

from apps.browser.models.types import (
    BrowserContextHandle,
    BrowserHandle,
    BrowserPage,
    BrowserStorageState,
    ContextSignature,
    SessionMode,
)
from apps.browser.services.context_factory import ContextFactory
from apps.browser.services.session_store import browser_owner_id
from core.logging import get_logger
from core.types import JsonObject

logger = get_logger(__name__)

ConsoleHandler = Callable[[ConsoleMessage], None]
PageErrorHandler = Callable[[PlaywrightError], None]
RequestHandler = Callable[[Request], None]
ResponseHandler = Callable[[Response], None]
PageEventListeners = tuple[ConsoleHandler, PageErrorHandler, RequestHandler, ResponseHandler]
PageEventLogger = Callable[[str, JsonObject], None]

# Сколько секунд помним закрытые сессии, чтобы status API мог отличить
# «сессия существовала и закрыта» (closed=true) от неизвестного session_id (404).
# Совпадает с TTL preview-токена flows (6 часов).
CLOSED_SESSION_RETENTION_SEC = 6 * 60 * 60

# Страница в цикле ошибок (reload-цикл SPA, битый трекер) может генерировать
# console/requestfailed-события неограниченно. Первые N событий логируем
# verbatim, дальше — только счётчики по сигнатуре, слитые при detach:
# события не теряются, но debug-сink не превращается в пожарный шланг.
_PAGE_EVENT_BUDGET = 100
# Верхняя граница разных сигнатур подавленных событий на страницу.
_PAGE_EVENT_SUPPRESSED_KINDS = 50


@dataclass
class _PageEventBudget:
    """Бюджет debug-событий одной страницы."""

    session_id: str
    emitted: int = 0
    suppressed: Counter[str] = field(default_factory=Counter)


def _page_event_signature(kind: str, event: JsonObject) -> str:
    """Сигнатура события для дедупликации: kind + начало главного поля."""
    main = event.get("text") or event.get("url") or event.get("message") or ""
    return f"{kind}:{str(main)[:160]}"


@dataclass
class LeaseRecord:
    """
    Запись об активной аренде страницы.

    Мотивация:
    - Нужна единая структура, чтобы управлять TTL, release и привязкой к session_id
      без обхода внутренних структур runtime.

    Переиспользование:
    - Стоит: как внутренний runtime-record для трекинга активных lease.
    - Не стоит: как внешний API-контракт.

    Связи:
    - Хранится в `PageLeaseManager._leases`.
    - Используется для release/TTL sweep/kill_session.

    Состояние:
    - Идентификаторы сессии и endpoint-а, сигнатура контекста, ссылка на page.
    - Момент acquire и TTL, режим жизненного цикла (`warm`/`restore`).

    Инварианты:
    - Запись существует только пока страница находится в активном lease.
    """
    session_id: str
    endpoint_key: str
    context_signature: ContextSignature
    page: BrowserPage
    acquired_monotonic: float
    ttl_sec: int
    session_mode: SessionMode


@dataclass
class SessionContextRecord:
    """
    Запись о контексте, закреплённом за бизнес-сессией.

    Инвариант:
    - Ровно один `BrowserContext` на один `session_id`.
    """
    session_id: str
    endpoint_key: str
    context_signature: ContextSignature
    owner_id: str
    context: BrowserContextHandle
    idle_deadline_monotonic: float | None
    session_mode: SessionMode


@dataclass(frozen=True)
class HumanTakeoverRecord:
    """
    Маркер ручного управления browser-сессией.

    Пока запись активна, агентские control/MCP-команды не должны выполнять
    навигацию или семантические действия в этой сессии. Preview-канал при этом
    продолжает читать screenshot/status и отправлять raw pointer/keyboard input.
    """
    session_id: str
    owner: str
    started_monotonic: float


class PageLeaseManager:
    """
    Учёт активных page lease и связь `session_id -> page`.

    Мотивация:
    - Разделить concerns: `ContextFactory` управляет контекстами, а этот класс —
      логическими арендами страниц и правилами session-level доступа.
    - Дать deterministic поведение control API: одна сессия -> одна выбранная page.

    Связи:
    - Делегирует фактическое создание/закрытие страниц в `ContextFactory`.
    - Используется interactor-ом, lifecycle-менеджером и HTTP API.

    Модель изоляции и очистки (важно):
    - Контекст привязан к бизнес-сессии: один `session_id` -> один `BrowserContext`.
      Переиспользование контекста между разными сессиями отключено.
    - TTL относится к *lease страницы* и считается от момента `lease_page()`
      (поле `LeaseRecord.acquired_monotonic`). В этой модели нет heartbeats/touch:
      использование страницы не продлевает lease.
    - `sweep_expired()` освобождает (close) страницы, чей lease истёк.
    - `BrowserContext` закрывается, когда у сессии нет активных страниц и:
      - `session_mode == "restore"` — сразу,
      - `session_mode == "warm"` — по истечении `warm_idle_sec` (idle TTL для контекста).
    - Если потребуется оптимизация старта, можно рассмотреть отдельный слой реюза
      `BrowserContext` (по сигнатуре) с явными инвариантами изоляции и eviction.

    Состояние:
    - `_leases`: map `id(page) -> LeaseRecord`.
    - `_session_pages`: map `session_id -> set[id(page)]`.
    - `_allow_acquire`: глобальный флаг запрета новых выдач (на случай полного shutdown/drain).
    - `_draining_endpoints`: endpoint-ы, где временно запрещены новые lease.
    - `_session_contexts`: активные BrowserContext по session_id.

    Инварианты:
    - Освобождение неизвестной страницы считается ошибкой.
    - Для control API `get_page_for_session` не делает неявный выбор между несколькими страницами.
    - Во время endpoint-drain новые lease запрещены только для выбранного endpoint-а.

    Важно про ограничение control API:
    - Ограничение "одна активная страница" относится к одному `session_id`.
    - Это не ограничение по URL: разные `session_id` могут одновременно держать страницы
      на одном и том же URL без конфликта.

    Переиспользование:
    - Стоит: в любом сценарии, где есть несколько параллельных сессий и нужен
      контроль TTL/drain/kill_session.
    - Не стоит: в одноразовых скриптах без сессионного API, где lifecycle страницы
      полностью локален и не требует общего учёта.
    """
    def __init__(
        self,
        context_factory: ContextFactory,
        *,
        page_event_logger: PageEventLogger | None = None,
        max_contexts: int = 0,
    ) -> None:
        if max_contexts < 0:
            raise ValueError("max_contexts must be >= 0 (0 — no limit)")
        self._factory: ContextFactory = context_factory
        self._lock: asyncio.Lock = asyncio.Lock()
        self._leases: dict[int, LeaseRecord] = {}
        self._session_pages: dict[str, set[int]] = {}
        self._allow_acquire: bool = True
        self._draining_endpoints: set[str] = set()
        self._session_contexts: dict[str, SessionContextRecord] = {}
        self._changes: dict[str, asyncio.Event] = {}
        self._creating: set[str] = set()
        # Потолок одновременно живых контекстов (0 — без лимита), чтобы рантайм
        # не рос неограниченно.
        self._max_contexts: int = max_contexts
        # Debug-события страницы (console/pageerror/network) уходят в sink
        # (Loki через page_event_logger) с бюджетом на страницу: первые
        # _PAGE_EVENT_BUDGET verbatim, дальше — счётчики по сигнатуре.
        self._console_listeners_by_page: dict[int, PageEventListeners] = {}
        self._page_event_budgets: dict[int, _PageEventBudget] = {}
        self._page_event_logger: PageEventLogger | None = page_event_logger
        self._navigate_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._human_takeovers: dict[str, HumanTakeoverRecord] = {}
        # session_id -> monotonic-время закрытия последней страницы сессии.
        # Нужно, чтобы control status для уже закрытой сессии отвечал closed=true,
        # а не 404 (preview-виджет различает «закрыто» и «не существует»).
        self._closed_session_ids: dict[str, float] = {}

    def _mark_session_closed_locked(self, session_id: str) -> None:
        """Пометить сессию закрытой; вызывать только под `self._lock`."""
        now = time.monotonic()
        expired = [
            sid
            for sid, closed_at in self._closed_session_ids.items()
            if now - closed_at > CLOSED_SESSION_RETENTION_SEC
        ]
        for sid in expired:
            _ = self._closed_session_ids.pop(sid, None)
        self._closed_session_ids[session_id] = now

    async def is_session_recently_closed(self, session_id: str) -> bool:
        if not session_id:
            raise ValueError("session_id is required")
        async with self._lock:
            closed_at = self._closed_session_ids.get(session_id)
            if closed_at is None:
                return False
            return time.monotonic() - closed_at <= CLOSED_SESSION_RETENTION_SEC

    @staticmethod
    def _console_location(msg: ConsoleMessage) -> JsonObject:
        """
        Нормализовать location console-msg, если движок поддерживает.
        """
        loc: SourceLocation = msg.location
        out: JsonObject = {}
        url = loc.get("url")
        line = loc.get("lineNumber")
        col = loc.get("columnNumber")
        if url:
            out["url"] = url
        if line >= 0:
            out["line"] = line
        if col >= 0:
            out["column"] = col
        return out

    def _append_console_event(
        self, session_id: str, page: BrowserPage, event: JsonObject
    ) -> None:
        if not session_id:
            raise ValueError("session_id is required")
        budget = self._page_event_budgets.get(id(page))
        if budget is not None:
            if budget.emitted >= _PAGE_EVENT_BUDGET:
                kind = str(event.get("kind") or "unknown")
                sig = _page_event_signature(kind, event)
                if len(budget.suppressed) < _PAGE_EVENT_SUPPRESSED_KINDS:
                    budget.suppressed[sig] += 1
                else:
                    budget.suppressed["other"] += 1
                return
            budget.emitted += 1
        if self._page_event_logger is not None:
            payload: JsonObject = dict(event)
            payload["ts_ms"] = int(time.time() * 1000)
            self._page_event_logger(session_id, payload)

    def _flush_suppressed_page_events(self, page: BrowserPage) -> None:
        """Слить агрегат подавленных событий страницы одной записью при detach."""
        budget = self._page_event_budgets.pop(id(page), None)
        if (
            budget is None
            or not budget.suppressed
            or self._page_event_logger is None
        ):
            return
        top = budget.suppressed.most_common(10)
        self._page_event_logger(
            budget.session_id,
            {
                "kind": "events_suppressed",
                "ts_ms": int(time.time() * 1000),
                "suppressed_total": sum(budget.suppressed.values()),
                "top": [{"signature": sig, "count": n} for sig, n in top],
            },
        )

    def _attach_console_listeners(self, *, session_id: str, page: BrowserPage) -> None:
        pid = id(page)
        if pid in self._console_listeners_by_page:
            raise RuntimeError("Console listeners are already registered for the page")
        self._page_event_budgets[pid] = _PageEventBudget(session_id=session_id)

        def on_console(msg: ConsoleMessage) -> None:
            self._append_console_event(
                session_id,
                page,
                {
                    "kind": "console",
                    "type": msg.type,
                    "text": msg.text,
                    "location": self._console_location(msg),
                },
            )

        def on_page_error(err: PlaywrightError) -> None:
            message = err.message
            stack = err.stack or ""
            payload: JsonObject = {"kind": "pageerror", "message": message}
            if stack:
                payload["stack"] = stack
            self._append_console_event(session_id, page, payload)

        def on_request_failed(req: Request) -> None:
            failure = req.failure or ""
            self._append_console_event(
                session_id,
                page,
                {
                    "kind": "requestfailed",
                    "url": req.url,
                    "method": req.method,
                    "failure": failure,
                },
            )

        def on_response(resp: Response) -> None:
            status = resp.status
            if status < 400:
                return
            self._append_console_event(
                session_id,
                page,
                {
                    "kind": "http_error",
                    "url": resp.url,
                    "status": status,
                },
            )

        page.on("console", on_console)
        page.on("pageerror", on_page_error)
        page.on("requestfailed", on_request_failed)
        page.on("response", on_response)
        self._console_listeners_by_page[pid] = (on_console, on_page_error, on_request_failed, on_response)

    def _detach_console_listeners(self, page: BrowserPage) -> None:
        self._flush_suppressed_page_events(page)
        pid = id(page)
        listeners = self._console_listeners_by_page.pop(pid, None)
        if listeners is None:
            return
        on_console, on_page_error, on_request_failed, on_response = listeners
        page.remove_listener("console", on_console)
        page.remove_listener("pageerror", on_page_error)
        page.remove_listener("requestfailed", on_request_failed)
        page.remove_listener("response", on_response)

    @asynccontextmanager
    async def session_navigate_exclusive(self, session_id: str) -> AsyncGenerator[None, None]:
        """
        Сериализация navigate (и kill_session для того же session_id) на одной сессии.

        Назначение:
        - Исключить гонку двух navigate на одном session_id (общая страница до swap).
        - Согласовать kill_session с in-flight navigate.
        """
        if not session_id:
            raise ValueError("session_id is required")
        lock = self._navigate_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            yield

    def _owned_context_locked(self, session_id: str, *, closing: bool = False) -> SessionContextRecord | None:
        context = self._session_contexts.get(session_id)
        if context is not None and context.owner_id != browser_owner_id():
            raise KeyError("No active page for session")
        if context is not None and not closing and not self._factory.permits(context.endpoint_key, context.context_signature):
            raise RuntimeError("Browser route has been revoked")
        return context

    async def begin_human_takeover(self, session_id: str, *, owner: str) -> HumanTakeoverRecord:
        if not session_id:
            raise ValueError("session_id is required")
        takeover_owner = owner.strip() if owner.strip() else "human"
        async with self._lock:
            _ = self._control_page_locked(session_id)
            record = HumanTakeoverRecord(
                session_id=session_id,
                owner=takeover_owner,
                started_monotonic=time.monotonic(),
            )
            self._human_takeovers[session_id] = record
            return record

    async def end_human_takeover(self, session_id: str) -> HumanTakeoverRecord | None:
        if not session_id:
            raise ValueError("session_id is required")
        async with self._lock:
            # A repeated release is idempotent only while this session owns a page.
            _ = self._control_page_locked(session_id)
            return self._human_takeovers.pop(session_id, None)

    async def human_takeover_for_session(self, session_id: str) -> HumanTakeoverRecord | None:
        if not session_id:
            raise ValueError("session_id is required")
        async with self._lock:
            _ = self._owned_context_locked(session_id)
            return self._human_takeovers.get(session_id)

    async def swap_active_page_for_session(self, session_id: str) -> BrowserPage:
        """
        Закрыть текущую вкладку сессии, открыть новую в том же BrowserContext и вернуть page.

        Инвариант:
        - После успешного swap у session_id снова ровно одна активная страница в менеджере.
        """
        async with self._lock:
            ctx_rec = self._owned_context_locked(session_id)
            if ctx_rec is None:
                raise KeyError(f"No context for session_id={session_id}")
            pids = self._session_pages.get(session_id)
            if pids is None or len(pids) != 1:
                raise RuntimeError(
                    "swap_active_page_for_session: expected exactly one page for "
                    + f"session_id={session_id}, active {0 if pids is None else len(pids)}",
                )
            replaced_pid = next(iter(pids))
            replaced_rec = self._leases.pop(replaced_pid, None)
            if replaced_rec is None:
                raise RuntimeError("swap_active_page_for_session: lease record is missing")
            replaced_page = replaced_rec.page
            _ = self._session_pages.pop(session_id, None)

        self._detach_console_listeners(replaced_page)
        await self._factory.close_page(replaced_page)

        fresh_page = await self._factory.create_page(ctx_rec.context)
        self._attach_console_listeners(session_id=session_id, page=fresh_page)
        fresh_rec = LeaseRecord(
            session_id=session_id,
            endpoint_key=replaced_rec.endpoint_key,
            context_signature=replaced_rec.context_signature,
            page=fresh_page,
            acquired_monotonic=time.monotonic(),
            ttl_sec=replaced_rec.ttl_sec,
            session_mode=replaced_rec.session_mode,
        )
        fresh_pid = id(fresh_page)
        async with self._lock:
            current_ctx = self._session_contexts.get(session_id)
            if current_ctx is not ctx_rec:
                raise RuntimeError("swap_active_page_for_session: session context changed during swap")
            self._leases[fresh_pid] = fresh_rec
            self._session_pages[session_id] = {fresh_pid}
        return fresh_page

    def set_allow_acquire(self, value: bool) -> None:
        self._allow_acquire = value

    @property
    def allow_acquire(self) -> bool:
        return self._allow_acquire

    def set_endpoint_drain(self, endpoint_key: str, value: bool) -> None:
        if not endpoint_key:
            raise ValueError("endpoint_key is required")
        if value:
            self._draining_endpoints.add(endpoint_key)
            return
        self._draining_endpoints.discard(endpoint_key)

    def endpoint_is_draining(self, endpoint_key: str) -> bool:
        return endpoint_key in self._draining_endpoints

    async def context_signature_for_context(
        self,
        context: BrowserContextHandle,
    ) -> ContextSignature:
        async with self._lock:
            for record in self._session_contexts.values():
                if record.context is context:
                    _ = self._owned_context_locked(record.session_id)
                    return record.context_signature
        raise RuntimeError("BrowserContext is not registered in PageLeaseManager")

    @asynccontextmanager
    async def _change_session(self, session_id: str) -> AsyncGenerator[None]:
        """Serialize lease changes for one session without holding the registry lock across CDP."""
        while (pending := self._changes.get(session_id)) is not None:
            _ = await pending.wait()
        self._changes[session_id] = asyncio.Event()
        try:
            yield
        finally:
            self._creating.discard(session_id)
            self._changes.pop(session_id).set()

    async def lease_page(
        self,
        browser: BrowserHandle,
        endpoint_key: str,
        signature: ContextSignature,
        session_id: str,
        *,
        storage_state: BrowserStorageState | None,
        restore_signature_hash: str | None = None,
        initial_url: str | None = None,
        session_mode: SessionMode,
        page_ttl_sec: int,
        warm_idle_sec: int,
    ) -> tuple[BrowserContextHandle, BrowserPage, bool]:
        await self._release_expired_leases(
            warm_idle_sec=warm_idle_sec,
        )
        await self._evict_idle_contexts()
        async with self._change_session(session_id):
            if not self._allow_acquire:
                raise RuntimeError("New leases are forbidden (drain)")
            if endpoint_key in self._draining_endpoints:
                raise RuntimeError(f"New leases are forbidden for endpoint={endpoint_key} (drain)")
            async with self._lock:
                ctx_rec = self._owned_context_locked(session_id)
            cold_start = ctx_rec is None
            if ctx_rec is None:
                route_id, proxy = await self._factory.route(
                    browser, endpoint_key, signature, restore_signature_hash=restore_signature_hash,
                    initial_url=initial_url,
                )
                signature = replace(signature, route_id=route_id)
                self._creating.add(session_id)
                await self._enforce_context_ceiling()
                context = await self._factory.create_context(
                    browser,
                    proxy,
                    signature,
                    storage_state,
                )
                ctx_rec = SessionContextRecord(
                    owner_id=browser_owner_id(),
                    session_id=session_id,
                    endpoint_key=endpoint_key,
                    context_signature=signature,
                    context=context,
                    idle_deadline_monotonic=None,
                    session_mode=session_mode,
                )
            else:
                if ctx_rec.endpoint_key != endpoint_key:
                    raise RuntimeError(
                        f"Session is bound to another endpoint: session_id={session_id} "
                        + f"endpoint={ctx_rec.endpoint_key} (requested {endpoint_key})"
                    )
                if restore_signature_hash is not None:
                    raise ValueError("Session restore requires a new context")
                signature = replace(signature, route_id=ctx_rec.context_signature.route_id)
                if ctx_rec.context_signature.stable_hash() != signature.stable_hash():
                    raise RuntimeError(
                        f"Session is bound to another context signature: session_id={session_id} "
                        + f"signature_hash={ctx_rec.context_signature.stable_hash()} (requested {signature.stable_hash()})"
                    )
                context = ctx_rec.context

            try:
                page = await self._factory.create_page(context)
            except BaseException:
                if cold_start:
                    await self._factory.close_context(context)
                raise
            self._attach_console_listeners(session_id=session_id, page=page)
            rec = LeaseRecord(
                session_id=session_id,
                endpoint_key=endpoint_key,
                context_signature=signature,
                page=page,
                acquired_monotonic=time.monotonic(),
                ttl_sec=page_ttl_sec,
                session_mode=session_mode,
            )
            pid = id(page)
            async with self._lock:
                ctx_rec.idle_deadline_monotonic = None
                ctx_rec.session_mode = session_mode
                self._session_contexts[session_id] = ctx_rec
                self._leases[pid] = rec
                self._session_pages.setdefault(session_id, set()).add(pid)
            return context, page, cold_start

    async def release_page(
        self,
        page: BrowserPage,
        *,
        warm_idle_sec: int,
        session_mode_override: SessionMode | None = None,
    ) -> None:
        pid = id(page)
        ctx_to_close: BrowserContextHandle | None = None
        if (lease := self._leases.get(pid)) is None:
            raise RuntimeError("Page is not registered in the lease manager")
        async with self._change_session(lease.session_id), self._lock:
            rec = self._leases.pop(pid, None)
            if rec is None:
                raise RuntimeError("Page is not registered in the lease manager")
            sess = self._session_pages.get(rec.session_id)
            if sess is not None:
                sess.discard(pid)
                if len(sess) == 0:
                    _ = self._session_pages.pop(rec.session_id, None)
                    _ = self._human_takeovers.pop(rec.session_id, None)
                    self._mark_session_closed_locked(rec.session_id)
            session_mode = session_mode_override if session_mode_override is not None else rec.session_mode
            ctx_rec = self._session_contexts.get(rec.session_id)
            if ctx_rec is not None and (sess is None or len(sess) == 0):
                if session_mode == "warm" and warm_idle_sec > 0:
                    ctx_rec.idle_deadline_monotonic = time.monotonic() + warm_idle_sec
                else:
                    ctx_to_close = ctx_rec.context
                    _ = self._session_contexts.pop(rec.session_id, None)
        self._detach_console_listeners(page)
        if ctx_to_close is not None:
            await self._factory.close_context(ctx_to_close)
        else:
            await self._factory.close_page(page)

    async def sweep_expired(self, *, warm_idle_sec: int) -> None:
        await self._release_expired_leases(
            warm_idle_sec=warm_idle_sec,
        )

    async def _release_expired_leases(
        self,
        *,
        warm_idle_sec: int,
    ) -> None:
        now = time.monotonic()
        async with self._lock:
            expired = [
                rec
                for rec in list(self._leases.values())
                if now - rec.acquired_monotonic > rec.ttl_sec
            ]
        for rec in expired:
            await self.release_page(
                rec.page,
                warm_idle_sec=warm_idle_sec,
                session_mode_override="restore",
            )

    async def kill_session(self, session_id: str) -> None:
        await self._close_session(session_id, lifecycle=False)

    async def _close_session(self, session_id: str, *, lifecycle: bool) -> None:
        async with self.session_navigate_exclusive(session_id), self._change_session(session_id):
            async with self._lock:
                if not lifecycle:
                    _ = self._owned_context_locked(session_id, closing=True)
                record = self._session_contexts.pop(session_id, None)
                pages = [self._leases.pop(pid).page for pid in self._session_pages.pop(session_id, set())]
                _ = self._human_takeovers.pop(session_id, None)
                if record is not None:
                    self._mark_session_closed_locked(session_id)
            for page in pages:
                self._detach_console_listeners(page)
            if record is not None:
                await self._factory.close_context(record.context)

    async def close_all(self) -> None:
        """
        Закрыть все активные страницы и контексты.

        Используется при остановке runtime процесса.
        """
        async with self._lock:
            session_ids = list(self._session_contexts.keys())
        for sid in session_ids:
            await self._close_session(sid, lifecycle=True)

    async def kill_endpoint(self, endpoint_key: str) -> None:
        """
        Принудительно закрыть все страницы/контексты для endpoint.

        Используется для lifecycle disconnect/terminate: сначала закрываем всё, затем
        отключаем транспорт/браузер на уровне `CDPConnectionPool`.
        """
        async with self._lock:
            session_ids = [sid for sid, ctx in self._session_contexts.items() if ctx.endpoint_key == endpoint_key]
        for sid in session_ids:
            await self._close_session(sid, lifecycle=True)

    async def close_idle_contexts_for_endpoint(self, endpoint_key: str) -> None:
        await self._evict_idle_contexts(endpoint_key)

    async def evict_idle_contexts(self) -> None:
        await self._evict_idle_contexts()

    async def _evict_idle_contexts(self, endpoint_key: str | None = None) -> None:
        now = time.monotonic()
        async with self._lock:
            to_close = [
                (sid, ctx.context)
                for sid, ctx in self._session_contexts.items()
                if sid not in self._changes
                and (endpoint_key is None or ctx.endpoint_key == endpoint_key)
                and ctx.idle_deadline_monotonic is not None
                and ctx.idle_deadline_monotonic <= now
                and len(self._session_pages.get(sid, set())) == 0
            ]
            for sid, _ in to_close:
                _ = self._session_contexts.pop(sid, None)
        for _, context in to_close:
            await self._factory.close_context(context)
        if to_close:
            logger.info("browser.lease.idle_contexts_evicted", count=len(to_close))

    async def _enforce_context_ceiling(self) -> None:
        """
        Удержать число живых контекстов в пределах `_max_contexts`.

        Перед созданием нового контекста освобождаем место за счёт самых старых
        idle-контекстов (без активных страниц). Если свободных нет — это перегрузка
        конкуренции, и мы падаем явной ошибкой, а не растём бесконечно.
        """
        if self._max_contexts <= 0:
            return
        to_close: list[BrowserContextHandle] = []
        async with self._lock:
            overflow = len(self._session_contexts) + len(self._creating) - self._max_contexts
            if overflow <= 0:
                return
            idle = [
                (sid, ctx)
                for sid, ctx in self._session_contexts.items()
                if sid not in self._changes and not self._session_pages.get(sid)
            ]
            idle.sort(key=lambda item: item[1].idle_deadline_monotonic or 0.0)
            if len(idle) < overflow:
                raise RuntimeError(
                    f"Context ceiling reached ({self._max_contexts}): "
                    + f"active without idle reserve, cannot free (need {overflow}, idle {len(idle)})"
                )
            for sid, ctx in idle[:overflow]:
                _ = self._session_contexts.pop(sid, None)
                to_close.append(ctx.context)
        for context in to_close:
            await self._factory.close_context(context)
        logger.info(
            "browser.lease.context_ceiling_evicted",
            count=len(to_close),
            max_contexts=self._max_contexts,
        )

    def active_lease_count_for_endpoint(self, endpoint_key: str) -> int:
        return sum(1 for rec in self._leases.values() if rec.endpoint_key == endpoint_key)

    def total_active_leases(self) -> int:
        return len(self._leases)

    def total_active_contexts(self) -> int:
        return len(self._session_contexts)

    def active_session_ids(self) -> set[str]:
        """session_id с живым контекстом или страницей — владельцы per-session состояния."""
        return set(self._session_contexts) | set(self._session_pages)

    async def get_page_for_session(self, session_id: str) -> BrowserPage:
        """
        Одна активная страница на session_id для Browser Control HTTP API.
        При нуле или нескольких страницах — ошибка (zero-guess).
        """
        async with self._lock:
            return self._control_page_locked(session_id)

    def _control_page_locked(self, session_id: str) -> BrowserPage:
        _ = self._owned_context_locked(session_id)
        pids = self._session_pages.get(session_id)
        if pids is None or len(pids) == 0:
            raise KeyError(f"No active page for session_id={session_id}")
        if len(pids) > 1:
            raise RuntimeError(
                f"Expected one page for session_id={session_id}, "
                + f"active {len(pids)} (control API does not pick implicitly)",
            )
        pid = next(iter(pids))
        rec = self._leases.get(pid)
        if rec is None:
            raise RuntimeError(f"Lease record is missing for page id={pid}")
        return rec.page
