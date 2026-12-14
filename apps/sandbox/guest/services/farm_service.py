"""Оркестрация build / lease / A2A invoke фермы code_agent."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx2

from apps.sandbox.guest.services.deny import assert_source_allowed
from apps.sandbox.guest.services.lease_store import GuestLeaseStore
from apps.sandbox.guest.services.shim_build import docker_target_goarch, host_goarch, host_goos
from apps.sandbox.guest.services.slots import (
    GuestSlot,
    build_docker_image,
    docker_file,
    docker_image_inspect,
    docker_image_tag,
    extra_hosts_for_urls,
    maybe_delete_docker_image,
    program_build_digest,
    restore_docker_slot,
    restore_inprocess_slot,
    rewrite_loopback_url,
    signal_process,
    start_docker_slot,
    start_inprocess_slot,
    stop_slot,
)
from core.billing.service import BALANCE_BLOCK_OPERATION_SANDBOX_GUEST, BillingService
from core.capabilities.models import CapabilityExecutionContext
from core.clients.files_client import FilesClient
from core.config import get_settings
from core.config.models import SandboxGuestConfig
from core.errors.boundary import PlatformNotFoundError
from core.logging import get_logger
from core.logging.attributes import (
    LOG_CONTEXT_ID,
    LOG_FLOW_ID,
    LOG_GUEST_LEASE_ID,
    LOG_NODE_ID,
    LOG_REQUEST_ID,
    LOG_SANDBOX_GUEST_ID,
    LOG_SESSION_AGENT,
    LOG_TASK_ID,
    LOG_TEST_SCOPE,
    LOG_TRACE_ID,
)
from core.sandbox.guest.billing import (
    trace_guest_build_usage,
    trace_guest_session_usage,
    trace_guest_start,
)
from core.sandbox.guest.env import (
    apply_inprocess_host_env,
    guest_host_path,
    resolve_idle_ttl_seconds,
    validate_guest_env,
)
from core.sandbox.guest.models import (
    CodeAgentSourceFile,
    GuestBuildBusyError,
    GuestBuildStatus,
    GuestEnsureLeaseRequest,
    GuestEnsureLeaseResponse,
    GuestExecutorKind,
    GuestInvokeKind,
    GuestLanguage,
    GuestLease,
    GuestLeaseCapError,
    GuestLeaseConflictError,
    GuestLogLine,
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuest,
    SandboxGuestLogsResponse,
    SandboxGuestStatusResponse,
    sandbox_guest_id,
)
from core.sandbox.guest.providers.models import SANDBOX_TOML_NAME, SandboxToml, SandboxTomlInvoke
from core.sandbox.guest.providers.toml import parse_sandbox_toml
from core.test_scope import TEST_SCOPE_HEADER, resolve_test_scope
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    parse_json_value,
    require_json_object,
    require_json_value,
)
from core.utils.background import run_with_log_context
from core.utils.process_env import child_process_env

logger = get_logger(__name__)


class GuestFarmService:
    def __init__(
        self,
        *,
        lease_store: GuestLeaseStore,
        files_client: FilesClient,
        farm: SandboxGuestConfig,
        billing_service: BillingService,
    ) -> None:
        self._leases: GuestLeaseStore = lease_store
        self._files: FilesClient = files_client
        self._farm_config: SandboxGuestConfig = farm
        self._billing_service: BillingService = billing_service
        self._slots: dict[str, GuestSlot] = {}

    @property
    def farm_config(self) -> SandboxGuestConfig:
        return self._farm_config

    async def rebuild(self, body: GuestRebuildRequest) -> GuestRebuildResponse:
        # Docker-сборка холодного образа идёт минуты и не влезает ни в один
        # клиентский deadline: rebuild только СТАРТУЕТ сборку и отвечает
        # building сразу. Исход читается через status — состояние персистентно.
        contents = await self._read_files(body.files)
        manifest = parse_sandbox_toml(contents.get(SANDBOX_TOML_NAME, b""))
        runtime = await self._start_build_image(body, contents, manifest)
        return GuestRebuildResponse(
            sandbox_guest_id=runtime.sandbox_guest_id,
            image_digest=runtime.image_digest,
            image_bytes=runtime.image_bytes,
            build_status=runtime.build_status,
        )

    async def ensure_lease(self, body: GuestEnsureLeaseRequest) -> GuestEnsureLeaseResponse:
        farm = self._farm_config
        slot_lock = await self._leases.acquire_slot_lock(
            body.flow_id,
            body.node_id,
            ttl_seconds=farm.max_lifetime_seconds,
        )
        if slot_lock is None:
            raise GuestBuildBusyError("guest lease ensure already running for this node")
        try:
            return await self._ensure_lease_locked(body)
        finally:
            await self._leases.release_slot_lock(body.flow_id, body.node_id, slot_lock)

    async def _ensure_lease_locked(
        self, body: GuestEnsureLeaseRequest
    ) -> GuestEnsureLeaseResponse:
        farm = self._farm_config
        await self._billing_service.require_balance_for_billable_operation(
            body.company_id,
            body.user_id,
            operation_code=BALANCE_BLOCK_OPERATION_SANDBOX_GUEST,
            notification_service="flows",
        )
        existing = await self._leases.get(body.flow_id, body.node_id)
        if existing is not None:
            if existing.stopping or existing.in_flight:
                raise GuestLeaseConflictError("guest lease is busy")
            if existing.company_id != body.company_id or existing.user_id != body.user_id:
                raise GuestLeaseConflictError("guest lease belongs to another owner")
        contents = await self._read_files(body.files)
        manifest = parse_sandbox_toml(contents.get(SANDBOX_TOML_NAME, b""))
        runtime = await self._start_build_image(
            GuestRebuildRequest(
                flow_id=body.flow_id,
                node_id=body.node_id,
                company_id=body.company_id,
                user_id=body.user_id,
                catalog_id=body.catalog_id,
                language=body.language,
                invoke_kind=body.invoke_kind,
                invoke_argv=body.invoke_argv,
                invoke_listen_port=body.invoke_listen_port,
                egress_hosts=body.egress_hosts,
                files=body.files,
            ),
            contents,
            manifest,
        )
        if runtime.build_status == GuestBuildStatus.BUILDING:
            # Lease без образа невозможен: ждём уже идущую сборку того же
            # дерева — параллельный rebuild и первый холодный запуск делят
            # одну сборку вместо busy-ошибки. Лимит — под клиентский timeout.
            runtime = await self._await_build(runtime.sandbox_guest_id)
        if runtime.image_digest is None:
            raise RuntimeError("guest runtime has no image_digest after build")
        if existing is not None and existing.image_digest == runtime.image_digest:
            previous = existing.model_copy(deep=True)
            existing.generation = uuid.uuid4().hex
            slot = await self._live_or_recreate_slot(existing, runtime, body, contents)
            self._slots[existing.guest_lease_id] = slot
            existing.shim_url = slot.shim_url
            existing.process_id = slot.process_id
            existing.container_id = slot.container_id
            existing.executor = slot.executor
            existing.idle_ttl_seconds = self._idle_ttl(body)
            existing.invoke_kind = body.invoke_kind
            existing.invoke_argv = list(body.invoke_argv)
            existing.invoke_listen_port = body.invoke_listen_port
            invocation = self._invocation_context(slot, body, existing, runtime, manifest.invoke)
            await self._leases.replace(previous, existing)
            self._bind_slot_log_scope(slot, body)
            slot.invocation = invocation
            return GuestEnsureLeaseResponse(
                guest_lease_id=existing.guest_lease_id,
                a2a_url=self.a2a_url(existing),
                image_digest=runtime.image_digest,
            )
        if existing is not None:
            await self._stop_lease(existing)
        slot = await self._start_slot(runtime, body, contents)
        now = datetime.now(timezone.utc)
        lease = GuestLease(
            generation=uuid.uuid4().hex,
            guest_lease_id=str(uuid.uuid4()),
            company_id=body.company_id,
            user_id=body.user_id,
            flow_id=body.flow_id,
            node_id=body.node_id,
            image_digest=runtime.image_digest,
            invoke_kind=body.invoke_kind,
            invoke_argv=list(body.invoke_argv),
            invoke_listen_port=body.invoke_listen_port,
            started_at=now,
            last_completed_at=None,
            in_flight=0,
            idle_ttl_seconds=self._idle_ttl(body),
            executor=slot.executor,
            shim_url=slot.shim_url,
            process_id=slot.process_id,
            container_id=slot.container_id,
        )
        try:
            await self._leases.acquire_new(lease, ttl_seconds=self._leases.remaining_ttl(lease))
        except (GuestLeaseCapError, GuestLeaseConflictError):
            await stop_slot(slot)
            raise
        _ = await self._leases.incr_image_ref(
            lease.image_digest, ttl_seconds=farm.max_lifetime_seconds * 24
        )
        self._slots[lease.guest_lease_id] = slot
        self._start_log_drain(slot, body.flow_id, body.node_id)
        self._bind_slot_log_scope(slot, body)
        slot.invocation = self._invocation_context(slot, body, lease, runtime, manifest.invoke)
        await trace_guest_start(
            company_id=body.company_id,
            user_id=body.user_id,
            flow_id=body.flow_id,
            node_id=body.node_id,
        )
        logger.info(
            "guest.lease.acquired",
            **{
                LOG_FLOW_ID: body.flow_id,
                LOG_SANDBOX_GUEST_ID: runtime.sandbox_guest_id,
                LOG_GUEST_LEASE_ID: lease.guest_lease_id,
            },
        )
        return GuestEnsureLeaseResponse(
            guest_lease_id=lease.guest_lease_id,
            a2a_url=self.a2a_url(lease),
            image_digest=runtime.image_digest,
        )

    async def get_lease(self, flow_id: str, node_id: str) -> GuestLease | None:
        return await self._leases.get(flow_id, node_id)

    async def status(self, flow_id: str, node_id: str) -> SandboxGuestStatusResponse:
        runtime_id = sandbox_guest_id(flow_id, node_id)
        runtime = await SandboxGuest.get(runtime_id)
        lease = await self._leases.get(flow_id, node_id)
        return SandboxGuestStatusResponse(runtime=runtime, lease=lease)

    async def logs(
        self,
        flow_id: str,
        node_id: str,
        *,
        task_id: str | None = None,
        session_id: str | None = None,
        context_id: str | None = None,
    ) -> SandboxGuestLogsResponse:
        items = await self._leases.list_logs(flow_id, node_id)
        filtered = [
            line
            for line in items
            if _log_line_matches(
                line,
                task_id=task_id,
                session_id=session_id,
                context_id=context_id,
            )
        ]
        return SandboxGuestLogsResponse(items=filtered)

    async def drop_runtime(self, flow_id: str, node_id: str) -> None:
        lease = await self._leases.get(flow_id, node_id)
        if lease is not None:
            await self._stop_lease(lease)
        runtime_id = sandbox_guest_id(flow_id, node_id)
        runtime = await SandboxGuest.get(runtime_id)
        if runtime is None:
            return
        if lease is None and runtime.image_digest is not None:
            await maybe_delete_docker_image(
                runtime.image_digest, GuestExecutorKind(self._farm_config.executor)
            )
        deleted = await SandboxGuest.delete_by_id(runtime_id)
        if not deleted:
            raise RuntimeError(f"failed to delete SandboxGuest {runtime_id}")

    async def invoke_a2a(
        self,
        lease: GuestLease,
        rpc: JsonObject,
    ) -> JsonObject:
        method = rpc.get("method")
        if method == "SendMessage":
            return await self._send_message(lease, rpc)
        if method == "GetTask":
            return await self._get_task(lease, rpc)
        raise ValueError(f"unsupported A2A method: {method!r}")

    async def reap(self) -> None:
        farm = self._farm_config
        now = datetime.now(timezone.utc)
        for lease in await self._leases.list_all():
            lifetime = (now - lease.started_at).total_seconds()
            if lifetime >= farm.max_lifetime_seconds:
                await self._expire_lease(lease, reason="max_lifetime")
                continue
            if lease.in_flight > 0:
                continue
            if lease.last_completed_at is None:
                idle = (now - lease.started_at).total_seconds()
            else:
                idle = (now - lease.last_completed_at).total_seconds()
            if idle >= lease.idle_ttl_seconds:
                await self._expire_lease(lease, reason="idle")
        await self._leases.rebuild_counts()

    def a2a_url(self, lease: GuestLease) -> str:
        base = get_settings().server.get_service_url("sandbox").rstrip("/")
        return f"{base}{lease.a2a_path()}"

    async def _expire_lease(self, lease: GuestLease, *, reason: str) -> None:
        logger.info(
            "guest.lease.expired",
            reason=reason,
            **{LOG_GUEST_LEASE_ID: lease.guest_lease_id, LOG_FLOW_ID: lease.flow_id},
        )
        try:
            await self._stop_lease(lease)
        except GuestLeaseConflictError:
            logger.info("guest.reaper.stale_generation", guest_lease_id=lease.guest_lease_id)

    async def _stop_lease(self, lease: GuestLease) -> None:
        if lease.stopping:
            raise GuestLeaseConflictError("guest lease is already stopping")
        stopping = lease.model_copy(update={"stopping": True})
        await self._leases.replace(lease, stopping)
        lifetime_seconds = max(
            1,
            int((datetime.now(timezone.utc) - lease.started_at).total_seconds()),
        )
        slot = self._slots.get(lease.guest_lease_id)
        if slot is not None:
            await stop_slot(slot)
        elif lease.executor == GuestExecutorKind.DOCKER and lease.container_id is not None:
            restored = GuestSlot(
                executor=GuestExecutorKind.DOCKER,
                shim_url=lease.shim_url,
                process_id=None,
                container_id=lease.container_id,
            )
            await stop_slot(restored)
        _ = self._slots.pop(lease.guest_lease_id, None)
        if not await self._leases.release(stopping):
            raise GuestLeaseConflictError("guest lease lost during stop")
        await trace_guest_session_usage(
            company_id=lease.company_id,
            user_id=lease.user_id,
            flow_id=lease.flow_id,
            node_id=lease.node_id,
            lifetime_seconds=lifetime_seconds,
        )
        remaining = await self._leases.decr_image_ref(lease.image_digest)
        if remaining == 0:
            await maybe_delete_docker_image(lease.image_digest, lease.executor)
            logger.info("guest.image.gc", digest=lease.image_digest)

    async def _persist_runtime(self, runtime: SandboxGuest) -> SandboxGuest:
        saved = await SandboxGuest.set(runtime)
        if not saved:
            raise RuntimeError("failed to persist SandboxGuest")
        return runtime

    async def _trace_build_usage(self, body: GuestRebuildRequest, started: datetime) -> None:
        elapsed = max(1, int((datetime.now(timezone.utc) - started).total_seconds()))
        await trace_guest_build_usage(
            company_id=body.company_id,
            user_id=body.user_id,
            flow_id=body.flow_id,
            node_id=body.node_id,
            build_seconds=elapsed,
        )

    async def _start_build_image(
        self, body: GuestRebuildRequest, contents: dict[str, bytes], manifest: SandboxToml
    ) -> SandboxGuest:
        farm = self._farm_config
        if manifest.language is not None and manifest.language != body.language:
            raise ValueError("sandbox.toml language conflicts with the program")
        if manifest.invoke.kind is not None and manifest.invoke.kind != body.invoke_kind:
            raise ValueError("sandbox.toml invoke.kind conflicts with the program")
        if body.invoke_kind == GuestInvokeKind.A2A and manifest.invoke.model_fields_set & {"input", "output"}:
            raise ValueError("input and output require a CLI program")
        if manifest.invoke.argv is not None and manifest.invoke.argv != body.invoke_argv:
            raise ValueError("sandbox.toml invoke.argv conflicts with the program")
        if manifest.invoke.listen_port is not None and manifest.invoke.listen_port != body.invoke_listen_port:
            raise ValueError("sandbox.toml invoke.listen_port conflicts with the program")
        if manifest.build.steps or manifest.runtime.apt:
            raise ValueError("build.steps and runtime.apt require a published OCI program")
        if not body.invoke_argv:
            raise ValueError("code_agent invoke_argv is required at runtime")
        total_bytes = sum(map(len, contents.values()))
        assert_source_allowed(body.files, contents)
        executor = GuestExecutorKind(farm.executor)
        if executor == GuestExecutorKind.DOCKER:
            recipe = docker_file(
                body.language, contents, apt=manifest.build.apt,
                base_registry=farm.base_image_registry,
            )
            architecture = f"linux/{docker_target_goarch()}"
        else:
            recipe = executor.value
            architecture = f"{host_goos()}/{host_goarch()}"
        digest_hex = program_build_digest(
            contents,
            company_id=body.company_id,
            language=body.language,
            architecture=architecture,
            recipe=recipe,
        )
        runtime_id = sandbox_guest_id(body.flow_id, body.node_id)
        previous = await SandboxGuest.get(runtime_id)
        if executor == GuestExecutorKind.INPROCESS:
            image_digest = f"inprocess:{digest_hex}"
            image_bytes = total_bytes
            if previous is not None and previous.image_digest == image_digest:
                return previous
            started = datetime.now(timezone.utc)
            try:
                await self._assert_company_budget(body.company_id, image_bytes, image_digest)
                now = datetime.now(timezone.utc)
                return await self._persist_runtime(
                    SandboxGuest(
                        sandbox_guest_id=runtime_id,
                        flow_id=body.flow_id,
                        node_id=body.node_id,
                        company_id=body.company_id,
                        catalog_id=body.catalog_id,
                        language=body.language,
                        invoke_kind=body.invoke_kind,
                        invoke_argv=list(body.invoke_argv),
                        invoke_listen_port=body.invoke_listen_port,
                        egress_hosts=list(body.egress_hosts),
                        git_url=body.git_url,
                        source_sha=body.source_sha,
                        image_digest=image_digest,
                        image_bytes=image_bytes,
                        build_status=GuestBuildStatus.READY,
                        build_error=None,
                        updated_at=now,
                    )
                )
            finally:
                await self._trace_build_usage(body, started)
        if executor != GuestExecutorKind.DOCKER:
            raise RuntimeError(f"unsupported guest executor: {executor}")
        existing_image = await docker_image_inspect(docker_image_tag(digest_hex))
        if (
            existing_image is not None
            and previous is not None
            and previous.image_digest == existing_image[0]
            and previous.build_status == GuestBuildStatus.READY
        ):
            return previous
        lock_owner = await self._leases.read_build_lock()
        lock_digest = lock_owner.partition(":")[0] if lock_owner else None
        if lock_digest == digest_hex and previous is not None and previous.build_status == GuestBuildStatus.BUILDING:
            # Сборка того же дерева уже идёт — вызывающий ждёт её через
            # _await_build вместо старта второй идентичной сборки.
            return previous
        if lock_digest is None and previous is not None and previous.build_status == GuestBuildStatus.BUILDING:
            # BUILDING без живого лока — осиротевшая сборка (процесс умер,
            # docker build умер вместе с ним). Помечаем failed и стартуем заново.
            stale = previous.model_copy(
                update={
                    "build_status": GuestBuildStatus.FAILED,
                    "build_error": "build interrupted",
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            _ = await self._persist_runtime(stale)
        if lock_digest is not None and lock_digest != digest_hex:
            raise GuestBuildBusyError("guest build already running")
        acquired = await self._leases.acquire_build_lock(
            digest_hex, ttl_seconds=farm.build_timeout_seconds + 60
        )
        if acquired is None:
            # Гонка старта: лок только что взяли. Тот же digest — ждём его,
            # чужой — честный busy.
            lock_owner = await self._leases.read_build_lock()
            lock_digest = lock_owner.partition(":")[0] if lock_owner else None
            if lock_digest == digest_hex and previous is not None and previous.build_status == GuestBuildStatus.BUILDING:
                return previous
            raise GuestBuildBusyError("guest build already running")
        started = datetime.now(timezone.utc)
        now = datetime.now(timezone.utc)
        building = SandboxGuest(
            sandbox_guest_id=runtime_id,
            flow_id=body.flow_id,
            node_id=body.node_id,
            company_id=body.company_id,
            catalog_id=body.catalog_id,
            language=body.language,
            invoke_kind=body.invoke_kind,
            invoke_argv=list(body.invoke_argv),
            invoke_listen_port=body.invoke_listen_port,
            egress_hosts=list(body.egress_hosts),
            git_url=body.git_url,
            source_sha=body.source_sha,
            image_digest=previous.image_digest if previous is not None else None,
            image_bytes=previous.image_bytes if previous is not None else None,
            build_status=GuestBuildStatus.BUILDING,
            build_error=None,
            updated_at=now,
        )
        try:
            building = await self._persist_runtime(building)
            task = run_with_log_context(
                self._execute_docker_build(body, building, contents, digest_hex, started, acquired),
                name="sandbox_guest.docker_build",
                background_kind="build",
            )
        except BaseException:
            await self._leases.release_build_lock(acquired)
            raise
        task.add_done_callback(self._log_build_task_result)
        return building

    async def _execute_docker_build(
        self,
        body: GuestRebuildRequest,
        building: SandboxGuest,
        contents: dict[str, bytes],
        digest_hex: str,
        started: datetime,
        owner: str,
    ) -> SandboxGuest:
        farm = self._farm_config

        async def _log_build_line(line: str) -> None:
            # Каждая строка docker build — в живой лог гостя: пользователь
            # смотрит прогресс сборки в реальном времени, а не ждёт финала.
            await self._leases.append_log(
                body.flow_id,
                body.node_id,
                GuestLogLine(ts=datetime.now(timezone.utc), event="build", line=line),
            )

        try:
            await _log_build_line(
                f"сборка образа запущена: язык {GuestLanguage(body.language).value}, дерево {digest_hex[:12]}"
            )
            image_digest, image_bytes = await asyncio.wait_for(
                build_docker_image(
                    language=body.language,
                    contents=contents,
                    data_dir=Path(farm.data_dir),
                    flow_id=body.flow_id,
                    node_id=body.node_id,
                    source_digest_hex=digest_hex,
                    base_registry=farm.base_image_registry,
                    on_line=_log_build_line,
                ),
                timeout=farm.build_timeout_seconds,
            )
            if image_bytes > farm.max_image_bytes:
                raise ValueError(
                    f"code_agent image exceeds {farm.max_image_bytes} bytes: {image_bytes}"
                )
            await self._assert_company_budget(body.company_id, image_bytes, image_digest)
            ready = building.model_copy(
                update={
                    "image_digest": image_digest,
                    "image_bytes": image_bytes,
                    "build_status": GuestBuildStatus.READY,
                    "build_error": None,
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            await _log_build_line(
                f"образ собран: {image_digest[:19]}, {image_bytes} байт"
            )
            if await self._leases.read_build_lock() != owner:
                raise GuestBuildBusyError("guest build ownership expired")
            return await self._persist_runtime(ready)
        except Exception as exc:
            failed = building.model_copy(
                update={
                    "build_status": GuestBuildStatus.FAILED,
                    "build_error": str(exc),
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            try:
                await _log_build_line(f"ошибка сборки: {exc}")
            except Exception:  # лог не должен маскировать исходную ошибку сборки
                pass
            if await self._leases.read_build_lock() == owner:
                _ = await self._persist_runtime(failed)
            raise
        finally:
            await self._leases.release_build_lock(owner)
            await self._trace_build_usage(body, started)

    def _log_build_task_result(self, task: asyncio.Task[SandboxGuest]) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.warning("sandbox_guest.docker_build_failed", error=str(exc))

    async def _await_build(self, runtime_id: str) -> SandboxGuest:
        # Лимит ниже клиентского timeout ensure_lease/rebuild (600s): сервер
        # обязан ответить раньше, чем клиент оборвёт соединение.
        deadline = datetime.now(timezone.utc).timestamp() + 540.0
        while datetime.now(timezone.utc).timestamp() < deadline:
            runtime = await SandboxGuest.get(runtime_id)
            if runtime is None:
                raise PlatformNotFoundError("sandbox guest runtime disappeared during build")
            if runtime.build_status == GuestBuildStatus.READY:
                return runtime
            if runtime.build_status == GuestBuildStatus.FAILED:
                raise RuntimeError(f"guest build failed: {runtime.build_error}")
            if await self._leases.read_build_lock() is None:
                raise RuntimeError("guest build interrupted: lock released without result")
            await asyncio.sleep(2.0)
        raise RuntimeError("guest build did not finish in time")

    async def sweep_interrupted_builds(self) -> int:
        owner = await self._leases.acquire_build_lock("sweep", ttl_seconds=60)
        if owner is None:
            return 0
        try:
            rows = await SandboxGuest.building_sandbox_guests()
            for row in rows:
                if await self._leases.read_build_lock() != owner:
                    raise GuestBuildBusyError("guest build sweep ownership expired")
                failed = row.model_copy(
                    update={
                        "build_status": GuestBuildStatus.FAILED,
                        "build_error": "guest build interrupted",
                        "updated_at": datetime.now(timezone.utc),
                    }
                )
                _ = await self._persist_runtime(failed)
            return len(rows)
        finally:
            await self._leases.release_build_lock(owner)

    async def _assert_company_budget(
        self, company_id: str, candidate_bytes: int, candidate_digest: str
    ) -> None:
        farm = self._farm_config
        used = 0
        runtimes = await SandboxGuest.company_sandbox_guests(company_id)
        for runtime in runtimes:
            if runtime.image_digest == candidate_digest:
                return
            if runtime.image_bytes is not None:
                used += runtime.image_bytes
        if used + candidate_bytes > farm.company_image_budget_bytes:
            raise ValueError(
                f"company image budget {farm.company_image_budget_bytes} exceeded"
            )

    async def _read_files(self, files: list[CodeAgentSourceFile]) -> dict[str, bytes]:
        if sum(item.file_size for item in files) > self._farm_config.max_source_bytes:
            raise ValueError(f"code_agent source exceeds {self._farm_config.max_source_bytes} bytes")
        if len({item.relative_path for item in files}) != len(files):
            raise ValueError("duplicate code_agent source path")
        contents: dict[str, bytes] = {}
        for item in files:
            payload = await self._files.get_bytes(item.file_id)
            if len(payload) != item.file_size:
                raise ValueError(
                    f"file_size mismatch for {item.relative_path}: declared {item.file_size}, actual {len(payload)}"
                )
            contents[item.relative_path] = payload
        return contents

    async def _live_or_recreate_slot(
        self,
        lease: GuestLease,
        runtime: SandboxGuest,
        body: GuestEnsureLeaseRequest,
        contents: dict[str, bytes],
    ) -> GuestSlot:
        existing_slot = self._slots.get(lease.guest_lease_id)
        if existing_slot is not None:
            return existing_slot
        if lease.executor == GuestExecutorKind.INPROCESS:
            restored_inprocess = await restore_inprocess_slot(lease)
            if restored_inprocess is not None:
                self._start_log_drain(restored_inprocess, body.flow_id, body.node_id)
                return restored_inprocess
            if lease.process_id is not None and not signal_process(lease.process_id, 15):
                logger.info(
                    "sandbox_guest_stale_process_absent",
                    guest_lease_id=lease.guest_lease_id,
                    process_id=lease.process_id,
                )
        if lease.executor == GuestExecutorKind.DOCKER and lease.container_id is not None:
            restored = await restore_docker_slot(lease.container_id)
            if restored is not None:
                self._start_log_drain(restored, body.flow_id, body.node_id)
                return restored
        if lease.executor == GuestExecutorKind.DOCKER and lease.container_id is not None:
            await stop_slot(
                GuestSlot(
                    executor=GuestExecutorKind.DOCKER,
                    shim_url=lease.shim_url,
                    process_id=None,
                    container_id=lease.container_id,
                )
            )
        slot = await self._start_slot(runtime, body, contents)
        self._start_log_drain(slot, body.flow_id, body.node_id)
        return slot

    async def _start_slot(
        self, runtime: SandboxGuest, body: GuestEnsureLeaseRequest, contents: dict[str, bytes]
    ) -> GuestSlot:
        farm = self._farm_config
        executor = GuestExecutorKind(farm.executor)
        env = {
            key: value
            for key, value in self._guest_env(body, executor).items()
            if key in {"PATH", "HOME", "XDG_CACHE_HOME", "LANG", "TMPDIR"}
        }
        data_dir = Path(farm.data_dir)
        if executor == GuestExecutorKind.INPROCESS:
            return await start_inprocess_slot(
                data_dir=data_dir,
                flow_id=body.flow_id,
                node_id=body.node_id,
                contents=contents,
                env=env,
            )
        if executor == GuestExecutorKind.DOCKER:
            if runtime.image_digest is None:
                raise RuntimeError("image_digest required for docker slot")
            extra_urls = [
                body.llm_proxy_base_url,
                body.capability_base_url,
                *[f"https://{host}" if "://" not in host else host for host in body.egress_hosts],
            ]
            return await start_docker_slot(
                farm=farm,
                image_digest=runtime.image_digest,
                env=env,
                extra_host_pairs=extra_hosts_for_urls(extra_urls),
            )
        raise RuntimeError(f"unsupported guest executor: {executor}")

    def _guest_env(
        self, body: GuestEnsureLeaseRequest, executor: GuestExecutorKind
    ) -> dict[str, str]:
        if not body.execution_token.strip():
            raise ValueError("execution_token is required")
        if not body.llm_proxy_base_url.strip():
            raise ValueError("llm_proxy_base_url is required")
        if not body.capability_base_url.strip():
            raise ValueError("capability_base_url is required")
        parent = child_process_env()
        _ = guest_host_path(parent)
        llm_url = body.llm_proxy_base_url
        gateway_url = body.capability_base_url
        env: dict[str, str] = {
            "OPENAI_BASE_URL": llm_url,
            "OPENAI_API_KEY": body.execution_token,
            "CAPABILITY_URL": gateway_url,
            "PLATFORM_EXECUTION_TOKEN": body.execution_token,
            "PLATFORM_SESSION_ID": body.session_id,
            "PLATFORM_TASK_ID": body.task_id,
            "PLATFORM_CONTEXT_ID": body.context_id,
            "PLATFORM_FLOW_ID": body.flow_id,
            "PLATFORM_NODE_ID": body.node_id,
            "PLATFORM_COMPANY_ID": body.company_id,
            "PLATFORM_USER_ID": body.user_id,
            "PLATFORM_BRANCH_ID": body.branch_id,
            "PLATFORM_CHANNEL": body.channel,
            "PLATFORM_SOURCE_NODE_ID": body.source_node_id,
            "PLATFORM_REQUEST_ID": body.request_id,
            "PLATFORM_TRACE_ID": body.trace_id,
            "PLATFORM_CAPABILITY_CONTEXT": self._capability_context(body).model_dump_json(),
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        if body.namespace is not None:
            env["PLATFORM_NAMESPACE"] = body.namespace
        if body.durable_execution_branch_id is not None:
            env["PLATFORM_DURABLE_EXECUTION_BRANCH_ID"] = body.durable_execution_branch_id
        if body.durable_node_schedule_sequence is not None:
            env["PLATFORM_DURABLE_NODE_SCHEDULE_SEQUENCE"] = str(
                body.durable_node_schedule_sequence
            )
        if body.durable_superstep_sequence is not None:
            env["PLATFORM_DURABLE_SUPERSTEP_SEQUENCE"] = str(body.durable_superstep_sequence)
        test_scope = resolve_test_scope()
        if test_scope is not None:
            env["PLATFORM_TEST_SCOPE"] = test_scope
        extra = validate_guest_env(body.guest_env)
        overlap = set(extra).intersection(env)
        if overlap:
            joined = ", ".join(sorted(overlap))
            raise ValueError(f"guest_env overlaps platform env: {joined}")
        env.update(extra)
        if executor == GuestExecutorKind.DOCKER:
            env["OPENAI_BASE_URL"] = rewrite_loopback_url(llm_url)
            env["CAPABILITY_URL"] = rewrite_loopback_url(gateway_url)
            for key, value in extra.items():
                env[key] = rewrite_loopback_url(value)
            env["PATH"] = (
                "/src/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
            )
            env["HOME"] = "/tmp"
            env["XDG_CACHE_HOME"] = "/tmp"
            return env
        apply_inprocess_host_env(env, parent)
        return env

    def _start_log_drain(self, slot: GuestSlot, flow_id: str, node_id: str) -> None:
        stream = None
        if slot.process is not None:
            stream = slot.process.stdout
        elif slot.log_follow is not None:
            stream = slot.log_follow.stdout
        if stream is None:
            return
        slot.drain_task = run_with_log_context(
            self._drain_log_stream(stream, flow_id, node_id, slot),
            name="guest.shim.log_drain",
            background_kind="polling",
        )

    async def _drain_log_stream(
        self,
        stream: asyncio.StreamReader,
        flow_id: str,
        node_id: str,
        slot: GuestSlot,
    ) -> None:
        while True:
            raw = await stream.readline()
            if raw == b"":
                return
            text = raw.decode("utf-8", errors="replace").rstrip("\n")
            await self._ingest_shim_line(flow_id, node_id, text, slot=slot)

    async def _ingest_shim_line(
        self, flow_id: str, node_id: str, text: str, *, slot: GuestSlot
    ) -> None:
        now = datetime.now(timezone.utc)
        try:
            parsed = parse_json_value(text, "guest.shim.line")
        except ValueError:
            line = _guest_log_line(now, event="guest.shim.raw", line=text, parsed=None, slot=slot)
            await self._leases.append_log(flow_id, node_id, line)
            _log_guest_line(flow_id, node_id, line)
            return
        if not isinstance(parsed, dict):
            line = _guest_log_line(now, event="guest.shim.raw", line=text, parsed=None, slot=slot)
            await self._leases.append_log(flow_id, node_id, line)
            _log_guest_line(flow_id, node_id, line)
            return
        event_raw = parsed.get("event")
        event = event_raw if isinstance(event_raw, str) and event_raw.strip() else "guest.shim"
        line = _guest_log_line(
            now,
            event=event,
            line=text,
            parsed=require_json_object(parsed, "guest.shim.line"),
            slot=slot,
        )
        await self._leases.append_log(flow_id, node_id, line)
        _log_guest_line(flow_id, node_id, line)

    async def _append_error_log(
        self, flow_id: str, node_id: str, *, event: str, message: str, slot: GuestSlot
    ) -> None:
        await self._leases.append_log(
            flow_id,
            node_id,
            _guest_log_line(
                datetime.now(timezone.utc),
                event=event,
                line=message,
                parsed=None,
                slot=slot,
            ),
        )

    def _idle_ttl(self, body: GuestEnsureLeaseRequest) -> int:
        return resolve_idle_ttl_seconds(
            body.idle_ttl_seconds,
            farm_idle_ttl_seconds=self._farm_config.idle_ttl_seconds,
            farm_max_lifetime_seconds=self._farm_config.max_lifetime_seconds,
        )

    def _capability_context(self, body: GuestEnsureLeaseRequest) -> CapabilityExecutionContext:
        return CapabilityExecutionContext(
            execution_token=body.execution_token,
            company_id=body.company_id,
            user_id=body.user_id,
            flow_id=body.flow_id,
            branch_id=body.branch_id,
            session_id=body.session_id,
            task_id=body.task_id,
            context_id=body.context_id,
            channel=body.channel,
            request_id=body.request_id,
            trace_id=body.trace_id,
            durable_execution_branch_id=body.durable_execution_branch_id,
            durable_node_schedule_sequence=body.durable_node_schedule_sequence,
            durable_superstep_sequence=body.durable_superstep_sequence,
            source_node_id=body.source_node_id,
            namespace=body.namespace,
        )

    def _bind_slot_log_scope(self, slot: GuestSlot, body: GuestEnsureLeaseRequest) -> None:
        slot.log_task_id = body.task_id
        slot.log_session_id = body.session_id
        slot.log_context_id = body.context_id
        slot.log_request_id = body.request_id
        slot.log_trace_id = body.trace_id

    def _invocation_context(
        self,
        slot: GuestSlot,
        body: GuestEnsureLeaseRequest,
        lease: GuestLease,
        runtime: SandboxGuest,
        invoke: SandboxTomlInvoke,
    ) -> JsonObject:
        return {
            "generation": lease.generation,
            "input": invoke.input,
            "output": invoke.output,
            "invoke_kind": GuestInvokeKind(body.invoke_kind).value,
            "invoke_argv": list(body.invoke_argv),
            "invoke_listen_port": body.invoke_listen_port,
            "request_id": body.request_id,
            "trace_id": body.trace_id,
            "session_id": body.session_id,
            "task_id": body.task_id,
            "context_id": body.context_id,
            "flow_id": body.flow_id,
            "sandbox_guest_id": runtime.sandbox_guest_id,
            "guest_lease_id": lease.guest_lease_id,
            "env": self._guest_env(body, slot.executor),
        }

    async def _send_message(self, lease: GuestLease, rpc: JsonObject) -> JsonObject:
        flow_id, node_id = lease.flow_id, lease.node_id
        slot = self._slots.get(lease.guest_lease_id)
        if slot is None:
            raise RuntimeError("guest slot is not running")
        if slot.invocation.get("generation") != lease.generation:
            raise GuestLeaseConflictError("guest generation is stale")
        params = require_json_object(rpc.get("params"), "a2a.params")
        text = _extract_message_text(params)
        metadata = _extract_message_metadata(params)
        platform_task_id, platform_context_id = _extract_message_identity(params)
        invoke_task_id = platform_task_id if platform_task_id is not None else slot.log_task_id
        if invoke_task_id is None or invoke_task_id.strip() == "":
            raise ValueError("guest A2A task_id is required")
        invoke_context_id = (
            platform_context_id if platform_context_id is not None else slot.log_session_id
        )
        if invoke_context_id is None or invoke_context_id.strip() == "":
            raise ValueError("guest A2A context_id is required")

        configuration = params.get("configuration")
        config_obj = (
            require_json_object(configuration, "a2a.configuration")
            if isinstance(configuration, dict)
            else {}
        )
        return_immediately = config_obj.get("returnImmediately") is True
        push_config = config_obj.get("taskPushNotificationConfig")
        if return_immediately:
            # Канон A2A: SendMessage возвращает SUBMITTED сразу; терминал уходит
            # webhook'ом по taskPushNotificationConfig. Без url вызывающий pending-ряд
            # не узнает о терминале и будет ждать sweeper.
            if not isinstance(push_config, dict):
                raise ValueError(
                    "returnImmediately requires configuration.taskPushNotificationConfig"
                )
            push = require_json_object(push_config, "a2a.taskPushNotificationConfig")
            push_url = push.get("url")
            if not isinstance(push_url, str) or not push_url.strip():
                raise ValueError(
                    "taskPushNotificationConfig.url is required when returnImmediately is true"
                )
            submitted: JsonObject = {
                "id": invoke_task_id,
                "contextId": invoke_context_id,
                "status": {"state": "TASK_STATE_SUBMITTED"},
                "artifacts": [],
            }
            await self._leases.store_task(
                lease.generation, invoke_task_id,
                json.dumps(submitted, ensure_ascii=False),
                ttl_seconds=self._farm_config.max_lifetime_seconds,
            )
            _ = run_with_log_context(
                self._invoke_and_notify(
                    lease,
                    slot,
                    flow_id=flow_id,
                    node_id=node_id,
                    task_id=invoke_task_id,
                    context_id=invoke_context_id,
                    text=text,
                    metadata=metadata,
                    push_url=push_url,
                    push_token=push.get("token"),
                ),
                name="farm_a2a_invoke",
                background_kind="a2a_invoke",
                extra={LOG_TEST_SCOPE: resolve_test_scope()},
            )
            return {
                "jsonrpc": "2.0",
                "id": rpc.get("id"),
                "result": {"task": submitted},
            }

        task = await self._invoke_and_build_task(
            lease,
            slot,
            flow_id=flow_id,
            node_id=node_id,
            task_id=invoke_task_id,
            context_id=invoke_context_id,
            text=text,
            metadata=metadata,
        )
        await self._leases.store_task(
            lease.generation, invoke_task_id,
            json.dumps(task, ensure_ascii=False),
            ttl_seconds=self._farm_config.max_lifetime_seconds,
        )
        return {
            "jsonrpc": "2.0",
            "id": rpc.get("id"),
            "result": {"task": task},
        }

    async def _invoke_and_build_task(
        self,
        lease: GuestLease,
        slot: GuestSlot,
        *,
        flow_id: str,
        node_id: str,
        task_id: str,
        context_id: str,
        text: str,
        metadata: JsonObject,
    ) -> JsonObject:
        """shim/invoke + сборка терминального A2A Task (completed/failed)."""
        if lease.stopping or lease.in_flight:
            raise GuestLeaseConflictError("guest lease is busy")
        invocation = slot.invocation
        if invocation.get("generation") != lease.generation:
            raise GuestLeaseConflictError("guest generation is stale")
        running = lease.model_copy(update={"in_flight": 1})
        await self._leases.replace(lease, running)
        try:
            async with httpx2.AsyncClient(timeout=120.0) as client:
                invoke_body: JsonObject = {"context": invocation, "text": text, "metadata": metadata}
                response = await client.post(
                    f"{slot.shim_url}/invoke",
                    json=invoke_body,
                )
            if response.status_code >= 400:
                detail = response.text
                await self._append_error_log(
                    flow_id,
                    node_id,
                    event="guest.invoke.failed",
                    message=detail,
                    slot=slot,
                )
                raise RuntimeError(f"guest invoke failed: {response.status_code} {detail}")
            result_payload = parse_json_object(response.content, "guest.invoke")
        finally:
            completed = lease.model_copy(update={"last_completed_at": datetime.now(timezone.utc)})
            await self._leases.replace(running, completed)
        text_out = result_payload.get("text")
        if not isinstance(text_out, str):
            raise ValueError("guest invoke result.text required")
        task: JsonObject = {
            "id": task_id,
            "contextId": context_id,
            "status": {"state": "TASK_STATE_COMPLETED"},
            "artifacts": [
                {
                    "artifactId": "response",
                    "parts": [{"text": text_out}],
                }
            ],
        }
        effects = result_payload.get("platform_effects")
        artifacts = task["artifacts"]
        if not isinstance(artifacts, list):
            raise RuntimeError("guest task artifacts must be a list")
        if effects is not None:
            artifacts.append(
                {
                    "artifactId": "platform_effects",
                    "parts": [
                        {
                            "data": effects,
                            "metadata": {
                                "mediaType": "application/vnd.platform.effects+json"
                            },
                        }
                    ],
                }
            )
        interrupt = result_payload.get("interrupt")
        if interrupt is not None:
            artifacts.append(
                {
                    "artifactId": "interrupt",
                    "parts": [
                        {
                            "data": interrupt,
                            "metadata": {
                                "mediaType": "application/vnd.platform.interrupt+json"
                            },
                        }
                    ],
                }
            )
        guest_state = _guest_state_from_invoke(result_payload)
        if guest_state:
            artifacts.append(
                {
                    "artifactId": "state",
                    "parts": [
                        {
                            "data": guest_state,
                            "metadata": {"mediaType": "application/json"},
                        }
                    ],
                }
            )
        return task

    async def _invoke_and_notify(
        self,
        lease: GuestLease,
        slot: GuestSlot,
        *,
        flow_id: str,
        node_id: str,
        task_id: str,
        context_id: str,
        text: str,
        metadata: JsonObject,
        push_url: JsonValue,
        push_token: JsonValue,
    ) -> None:
        """Фоновый invoke после SUBMITTED: терминал → store_task + push webhook.

        Push обязан уйти и на FAILED: вызывающий pending-ряд ждёт терминал.
        Потерянный push добивает sweeper через ``deadline_exceeded``.
        """
        try:
            task = await self._invoke_and_build_task(
                lease,
                slot,
                flow_id=flow_id,
                node_id=node_id,
                task_id=task_id,
                context_id=context_id,
                text=text,
                metadata=metadata,
            )
        except Exception as exc:
            task = require_json_object(
                {
                    "id": task_id,
                    "contextId": context_id,
                    "status": {
                        "state": "TASK_STATE_FAILED",
                        "message": {"parts": [{"text": str(exc)}]},
                    },
                    "artifacts": [],
                },
                "guest.task.failed",
            )
        await self._leases.store_task(
            lease.generation, task_id,
            json.dumps(task, ensure_ascii=False),
            ttl_seconds=self._farm_config.max_lifetime_seconds,
        )
        url = push_url if isinstance(push_url, str) and push_url.strip() else None
        token = push_token if isinstance(push_token, str) else None
        if url is None:
            logger.warning(
                "guest.a2a.no_push_config",
                task_id=task_id,
                flow_id=flow_id,
                node_id=node_id,
            )
            return
        headers = {"Content-Type": "application/json"}
        test_scope = resolve_test_scope()
        if test_scope is not None:
            headers[TEST_SCOPE_HEADER] = test_scope
        if token:
            headers["Authorization"] = f"Bearer {token}"
        for attempt in range(3):
            try:
                async with httpx2.AsyncClient(timeout=15.0) as client:
                    response = await client.post(
                        url, json={"task": task}, headers=headers
                    )
                if response.status_code < 500:
                    break
            except Exception as exc:
                logger.warning(
                    "guest.a2a.push_failed",
                    task_id=task_id,
                    attempt=attempt,
                    error=str(exc),
                )
            await asyncio.sleep(0.5 * (attempt + 1))
        else:
            logger.error(
                "guest.a2a.push_exhausted",
                task_id=task_id,
                flow_id=flow_id,
                node_id=node_id,
            )

    async def _get_task(self, lease: GuestLease, rpc: JsonObject) -> JsonObject:
        params = require_json_object(rpc.get("params"), "a2a.params")
        task_id = params.get("id")
        if not isinstance(task_id, str) or task_id.strip() == "":
            raise ValueError("GetTask id is required")
        raw = await self._leases.get_task(lease.generation, task_id.strip())
        if raw is None:
            raise PlatformNotFoundError("task not found", error_code="guest_task_not_found")
        task = parse_json_object(raw, "guest.task")
        return {"jsonrpc": "2.0", "id": rpc.get("id"), "result": task}


def _extract_message_text(params: JsonObject) -> str:
    message = params.get("message")
    if not isinstance(message, dict):
        raise ValueError("SendMessage params.message required")
    parts = message.get("parts")
    if not isinstance(parts, list):
        raise ValueError("SendMessage parts required")
    chunks: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError("SendMessage part must be an object")
        text = part.get("text")
        if isinstance(text, str) and text.strip():
            chunks.append(text)
    if not chunks:
        raise ValueError("SendMessage requires a text part")
    return "\n".join(chunks)


def _extract_message_metadata(params: JsonObject) -> JsonObject:
    raw = params.get("metadata")
    if raw is None:
        message = params.get("message")
        if isinstance(message, dict):
            raw = message.get("metadata")
    if raw is None:
        return {}
    return require_json_object(raw, "SendMessage.metadata")


def _guest_state_from_invoke(result_payload: JsonObject) -> JsonObject:
    reserved = {"text", "platform_effects", "interrupt", "state"}
    extras: JsonObject = {}
    for key, value in result_payload.items():
        if key in reserved:
            continue
        extras[key] = require_json_value(value, f"guest.invoke.{key}")
    raw_state = result_payload.get("state")
    if raw_state is None:
        return extras
    state_obj = require_json_object(raw_state, "guest.invoke.state")
    overlap = set(state_obj).intersection(extras)
    if overlap:
        joined = ", ".join(sorted(overlap))
        raise ValueError(f"guest invoke state overlaps extra keys: {joined}")
    merged = dict(state_obj)
    merged.update(extras)
    return merged


def _extract_message_identity(params: JsonObject) -> tuple[str | None, str | None]:
    message = params.get("message")
    if not isinstance(message, dict):
        raise ValueError("SendMessage params.message required")
    task_raw = message.get("taskId")
    context_raw = message.get("contextId")
    task_id = task_raw if isinstance(task_raw, str) and task_raw.strip() else None
    context_id = context_raw if isinstance(context_raw, str) and context_raw.strip() else None
    return task_id, context_id


def _optional_log_str(value: JsonValue) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _require_filter_id(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped == "":
        raise ValueError(f"{field} must be non-empty when provided")
    return stripped


def _log_line_matches(
    line: GuestLogLine,
    *,
    task_id: str | None,
    session_id: str | None,
    context_id: str | None,
) -> bool:
    want_task = _require_filter_id(task_id, "task_id")
    want_session = _require_filter_id(session_id, "session_id")
    want_context = _require_filter_id(context_id, "context_id")
    if want_task is not None and line.task_id != want_task:
        return False
    if want_session is not None and line.session_id != want_session:
        return False
    if want_context is not None and line.context_id != want_context:
        return False
    return True


def _guest_log_line(
    now: datetime,
    *,
    event: str,
    line: str,
    parsed: JsonObject | None,
    slot: GuestSlot,
) -> GuestLogLine:
    task_id = slot.log_task_id
    session_id = slot.log_session_id
    context_id = slot.log_context_id
    request_id = slot.log_request_id
    trace_id = slot.log_trace_id
    if parsed is not None:
        parsed_task = _optional_log_str(parsed.get("task.id"))
        if parsed_task is None:
            parsed_task = _optional_log_str(parsed.get("task_id"))
        if parsed_task is not None:
            task_id = parsed_task
        parsed_session = _optional_log_str(parsed.get("session_agent"))
        if parsed_session is None:
            parsed_session = _optional_log_str(parsed.get("session_id"))
        if parsed_session is not None:
            session_id = parsed_session
        parsed_context = _optional_log_str(parsed.get("context_id"))
        if parsed_context is not None:
            context_id = parsed_context
        parsed_request = _optional_log_str(parsed.get("request_id"))
        if parsed_request is not None:
            request_id = parsed_request
        parsed_trace = _optional_log_str(parsed.get("trace_id"))
        if parsed_trace is not None:
            trace_id = parsed_trace
    return GuestLogLine(
        ts=now,
        event=event,
        line=line,
        request_id=request_id,
        trace_id=trace_id,
        task_id=task_id,
        session_id=session_id,
        context_id=context_id,
    )


def _log_guest_line(flow_id: str, node_id: str, line: GuestLogLine) -> None:
    fields: dict[str, str] = {
        LOG_FLOW_ID: flow_id,
        LOG_NODE_ID: node_id,
    }
    if line.request_id is not None:
        fields[LOG_REQUEST_ID] = line.request_id
    if line.trace_id is not None:
        fields[LOG_TRACE_ID] = line.trace_id
    if line.task_id is not None:
        fields[LOG_TASK_ID] = line.task_id
    if line.session_id is not None:
        fields[LOG_SESSION_AGENT] = line.session_id
    if line.context_id is not None:
        fields[LOG_CONTEXT_ID] = line.context_id
    logger.info(line.event, **fields)
