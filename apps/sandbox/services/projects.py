"""Публикация снимка Documents в реестре программ компании."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from apps.sandbox.guest.services.deny import assert_source_allowed
from apps.sandbox.services.code import CodeService
from apps.sandbox.services.project_logs import ProjectLogs
from core.billing.service import BillingService
from core.clients.files_client import FilesClient
from core.config.models import DatabaseConfig, SandboxGuestConfig
from core.db.advisory_lock import session_advisory_lock
from core.sandbox.guest.billing import require_project_balance, trace_guest_build_usage
from core.sandbox.guest.models import (
    GuestBuildStatus,
    GuestInvokeKind,
    GuestLogLine,
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuest,
    SandboxGuestLogsResponse,
    SandboxGuestStatusResponse,
    sandbox_guest_id,
)
from core.sandbox.guest.providers.models import SANDBOX_TOML_NAME
from core.sandbox.guest.providers.toml import parse_sandbox_toml
from core.sandbox.guest.source_tree import read_code_agent_files


class ProjectService:
    def __init__(
        self, code: CodeService, files_client: FilesClient, config: SandboxGuestConfig,
        logs: ProjectLogs, billing_service: BillingService, database: DatabaseConfig,
    ) -> None:
        self._code: CodeService = code
        self._files: FilesClient = files_client
        self._config: SandboxGuestConfig = config
        self._database: DatabaseConfig = database
        self._logs: ProjectLogs = logs
        self._billing: BillingService = billing_service

    async def rebuild(self, body: GuestRebuildRequest) -> GuestRebuildResponse:
        await require_project_balance(self._billing, body.company_id, body.user_id)
        started = datetime.now(timezone.utc)
        contents = await read_code_agent_files(body.files, self._files, max_bytes=self._config.max_source_bytes)
        assert_source_allowed(body.files, contents)
        if SANDBOX_TOML_NAME not in contents:
            declaration = [
                "[invoke]", f"kind = {json.dumps(body.invoke_kind)}",
                f"argv = {json.dumps(body.invoke_argv, ensure_ascii=False)}",
            ]
            if body.invoke_listen_port is not None:
                declaration.append(f"listen_port = {body.invoke_listen_port}")
            contents[SANDBOX_TOML_NAME] = "\n".join(declaration).encode()
        manifest = parse_sandbox_toml(contents[SANDBOX_TOML_NAME])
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
        runtime_id = sandbox_guest_id(body.flow_id, body.node_id)
        program = await self._code.publish(body.company_id, body.language, contents, is_function=False)
        runtime = SandboxGuest(
            sandbox_guest_id=runtime_id, company_id=body.company_id,
            flow_id=body.flow_id, node_id=body.node_id, catalog_id=body.catalog_id,
            language=body.language, invoke_kind=body.invoke_kind, invoke_argv=body.invoke_argv,
            invoke_listen_port=body.invoke_listen_port, git_url=body.git_url, source_sha=body.source_sha,
            image_digest=program.manifest_digest, image_bytes=program.image_bytes, build_status=GuestBuildStatus.READY,
        )
        async with session_advisory_lock(
            self._database.shared_url, "sandbox.projects", body.company_id, wait_timeout=30,
        ):
            previous = await SandboxGuest.get(runtime_id)
            if previous is not None and previous.company_id != body.company_id:
                raise ValueError("project belongs to another company")
            projects = await SandboxGuest.company_sandbox_guests(body.company_id)
            digests = {
                project.image_digest for project in projects
                if project.sandbox_guest_id != runtime_id and project.image_digest is not None
            }
            digests.add(program.manifest_digest)
            await self._code.check_budget(body.company_id, digests, self._config.company_image_budget_bytes)
            if not await SandboxGuest.set(runtime):
                raise RuntimeError("failed to persist project")
        if previous is None or previous.image_digest != program.manifest_digest:
            await self._trace_build_usage(body, started)
        await self._logs.append_log(body.flow_id, body.node_id, GuestLogLine(
            ts=datetime.now(timezone.utc), event="published", line=program.program_id,
        ))
        return GuestRebuildResponse(
            program_id=program.program_id, sandbox_guest_id=runtime_id, image_digest=program.manifest_digest,
            image_bytes=program.image_bytes, build_status=GuestBuildStatus.READY,
        )

    async def status(self, flow_id: str, node_id: str) -> SandboxGuestStatusResponse:
        runtime_id = sandbox_guest_id(flow_id, node_id)
        runtime = await SandboxGuest.get(runtime_id)
        return SandboxGuestStatusResponse(runtime=runtime)

    async def logs(
        self,
        flow_id: str,
        node_id: str,
        *,
        task_id: str | None = None,
        session_id: str | None = None,
        context_id: str | None = None,
    ) -> SandboxGuestLogsResponse:
        items = await self._logs.list_logs(flow_id, node_id)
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
        runtime_id = sandbox_guest_id(flow_id, node_id)
        runtime = await SandboxGuest.get(runtime_id)
        if runtime is None:
            return
        deleted = await SandboxGuest.delete_by_id(runtime_id)
        if not deleted:
            raise RuntimeError(f"failed to delete SandboxGuest {runtime_id}")

    async def _trace_build_usage(self, body: GuestRebuildRequest, started: datetime) -> None:
        elapsed = max(1, int((datetime.now(timezone.utc) - started).total_seconds()))
        await trace_guest_build_usage(
            company_id=body.company_id,
            user_id=body.user_id,
            flow_id=body.flow_id,
            node_id=body.node_id,
            build_seconds=elapsed,
        )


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
