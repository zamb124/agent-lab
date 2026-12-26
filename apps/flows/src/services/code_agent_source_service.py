"""Исходники code_agent: каталог Documents, ingest git/zip, публикация программы."""

from __future__ import annotations

import asyncio
import base64
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.resources.merge import branch_nodes
from core.clients.documents_client import DocumentsClient
from core.clients.files_client import FilesClient
from core.clients.sandbox_client import SandboxClient
from core.config.models import SandboxGuestConfig
from core.context import require_active_company, require_context
from core.documents.tree_service import DocumentTreeService
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.registry import default_retention_for_source
from core.files.service import FilesService
from core.files.types import ext_to_mime
from core.http.ssrf import request_outbound_http
from core.sandbox.guest.git_url import (
    normalize_code_agent_git_remote,
    parse_ls_remote_head,
    resolve_code_agent_source_sha,
)
from core.sandbox.guest.models import (
    CodeAgentEnsureSourceResponse,
    CodeAgentNodeStatusResponse,
    CodeAgentRebuildRequest,
    CodeAgentSourceFile,
    DetectionResult,
    GuestBuildStatus,
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuestLogsResponse,
    sandbox_guest_id,
)
from core.sandbox.guest.providers import detect_language
from core.sandbox.guest.source_budget import (
    assert_source_bytes_within_cap,
)
from core.sandbox.guest.source_tree import (
    ensure_code_agent_root,
    read_code_agent_files,
    walk_code_agent_catalog,
)
from core.types import JsonObject, require_json_object
from core.utils.process_env import child_process_env

_DETECTION_ROOT_FILE_MAX_BYTES = 256 * 1024
_DETECTION_ROOT_FILE_MAX_COUNT = 32
_DETECTION_EXECUTABLE_MAX_BYTES = 16 * 1024
_DETECTION_EXECUTABLE_MAX_COUNT = 8
_ARCHIVE_URL_TIMEOUT_SECONDS = 30.0
_ARCHIVE_URL_MAX_REDIRECTS = 3


def _safe_zip_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members: list[zipfile.ZipInfo] = []
    for member in archive.infolist():
        name = member.filename
        parts = [part for part in name.replace("\\", "/").split("/") if part != ""]
        if any(part in {".", ".."} for part in parts) or name.startswith("/"):
            raise ValueError(f"archive member path is unsafe: {name}")
        members.append(member)
    return members


def _extract_archive(payload: bytes, dest: Path) -> None:
    if payload[:4] == b"PK\x03\x04":
        archive_path = dest.parent / "source.zip"
        _ = archive_path.write_bytes(payload)
        with zipfile.ZipFile(archive_path) as archive:
            for member in _safe_zip_members(archive):
                _ = archive.extract(member, dest)
        return
    if payload[:2] == b"\x1f\x8b":
        archive_path = dest.parent / "source.tar.gz"
        _ = archive_path.write_bytes(payload)
        with tarfile.open(archive_path) as archive:
            archive.extractall(dest, filter="data")
        return
    raise ValueError("archive must be zip or tar.gz/tgz")


def _strip_single_root_dir(root: Path) -> Path:
    """GitHub/GitLab архивы распаковываются в `repo-branch/`: спускаемся в единственный корень."""
    entries = [entry for entry in root.iterdir() if entry.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return root


class CodeAgentSourceService:
    def __init__(
        self,
        *,
        files_service: FilesService,
        files_client: FilesClient,
        documents_client: DocumentsClient,
        document_tree_service: DocumentTreeService,
        sandbox_client: SandboxClient,
        sandbox_guest: SandboxGuestConfig,
    ) -> None:
        self._files: FilesService = files_service
        self._file_bytes: FilesClient = files_client
        self._documents: DocumentsClient = documents_client
        self._tree: DocumentTreeService = document_tree_service
        self._sandbox: SandboxClient = sandbox_client
        self._max_source_bytes: int = sandbox_guest.max_source_bytes

    async def ensure_source(
        self, *, flow_id: str, node_id: str, branch_id: str
    ) -> CodeAgentEnsureSourceResponse:
        return await self._ensure_catalog(
            flow_id=flow_id, node_id=node_id, branch_id=branch_id
        )

    async def import_git(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        git_url: str,
        source_sha: str,
    ) -> CodeAgentNodeStatusResponse:
        if not git_url.strip():
            raise ValueError("git_url required")
        resolved_sha = resolve_code_agent_source_sha(
            git_url=git_url, source_sha=source_sha
        )
        git = shutil.which("git")
        if git is None:
            raise RuntimeError("git is required for code_agent import-git")
        dest = Path(tempfile.mkdtemp(prefix="code-agent-git-"))
        env = child_process_env({"GIT_TERMINAL_PROMPT": "0"})
        remote_url = normalize_code_agent_git_remote(git_url)
        try:
            if resolved_sha == "":
                ls_out = await self._run_cmd_output(
                    [git, "ls-remote", remote_url, "HEAD"], cwd=dest, env=env
                )
                resolved_sha = parse_ls_remote_head(ls_out, remote_url=remote_url)
            await self._run_cmd([git, "init"], cwd=dest, env=env)
            await self._run_cmd(
                [git, "remote", "add", "origin", remote_url], cwd=dest, env=env
            )
            await self._run_cmd(
                [git, "fetch", "--depth", "1", "origin", resolved_sha],
                cwd=dest,
                env=env,
            )
            await self._run_cmd(
                [git, "checkout", "--force", "FETCH_HEAD"], cwd=dest, env=env
            )
            await self._replace_tree_from_directory(
                flow_id=flow_id,
                node_id=node_id,
                branch_id=branch_id,
                root=dest,
                skip_names={".git"},
            )
        finally:
            shutil.rmtree(dest, ignore_errors=False)
        await self._patch_node_if_present(
            await self._require_flow(flow_id),
            node_id=node_id,
            branch_id=branch_id,
            fields={"git_url": git_url.strip(), "source_sha": resolved_sha, "program_id": None},
        )
        source = await self._source_status(
            flow_id=flow_id, node_id=node_id, branch_id=branch_id
        )
        return source.model_copy(
            update={"git_url": git_url.strip(), "source_sha": resolved_sha}
        )

    async def import_archive(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        file_id: str | None = None,
        url: str | None = None,
    ) -> CodeAgentNodeStatusResponse:
        if (file_id is None) == (url is None):
            raise ValueError("exactly one of file_id or url is required")
        if file_id is not None:
            payload = await self._file_bytes.get_bytes(file_id)
        else:
            payload = await self._fetch_archive_url(url or "")
        dest = Path(tempfile.mkdtemp(prefix="code-agent-archive-"))
        try:
            unpacked = dest / "unpacked"
            unpacked.mkdir()
            _extract_archive(payload, unpacked)
            root = _strip_single_root_dir(unpacked)
            await self._replace_tree_from_directory(
                flow_id=flow_id,
                node_id=node_id,
                branch_id=branch_id,
                root=root,
                skip_names={"__MACOSX"},
            )
        finally:
            shutil.rmtree(dest, ignore_errors=False)
        await self._patch_node_if_present(
            await self._require_flow(flow_id), node_id=node_id, branch_id=branch_id,
            fields={"git_url": None, "source_sha": None, "program_id": None},
        )
        return await self._source_status(flow_id=flow_id, node_id=node_id, branch_id=branch_id)

    async def _fetch_archive_url(self, url: str) -> bytes:
        """Серверный fetch архива с SSRF-защитой: ревалидация редиректов, потолок дерева."""
        if url.strip() == "":
            raise ValueError("archive url required")
        response = await request_outbound_http(
            "GET",
            url.strip(),
            timeout_seconds=_ARCHIVE_URL_TIMEOUT_SECONDS,
            max_redirects=_ARCHIVE_URL_MAX_REDIRECTS,
        )
        if response.status_code != 200:
            raise ValueError(f"archive url responded {response.status_code}")
        max_bytes = self._max_source_bytes
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes(65536):
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"archive exceeds {max_bytes} bytes")
            chunks.append(chunk)
        return b"".join(chunks)

    async def copy_tree(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        from_catalog_id: str,
    ) -> CodeAgentEnsureSourceResponse:
        ensured = await self.ensure_source(
            flow_id=flow_id, node_id=node_id, branch_id=branch_id
        )
        source_files = await walk_code_agent_catalog(self._documents, from_catalog_id)
        dest_files = await walk_code_agent_catalog(self._documents, ensured.catalog_id)
        assert_source_bytes_within_cap(
            existing_bytes=sum(item.file_size for item in dest_files),
            incoming_bytes=sum(item.file_size for item in source_files),
            max_bytes=self._max_source_bytes,
        )
        for item in source_files:
            parent, filename = _split_relative_path(item.relative_path)
            data = await self._file_bytes.get_bytes(item.file_id)
            await self._create_source_file(
                flow_id=flow_id,
                node_id=node_id,
                branch_id=branch_id,
                relative_dir=parent,
                filename=filename,
                data=data,
            )
        return ensured

    async def list_files(self, *, catalog_id: str) -> list[CodeAgentSourceFile]:
        if not catalog_id.strip():
            raise ValueError("catalog_id required")
        return await walk_code_agent_catalog(self._documents, catalog_id.strip())

    async def snapshot(self, *, catalog_id: str) -> dict[str, bytes]:
        files = await self.list_files(catalog_id=catalog_id)
        return await read_code_agent_files(files, self._file_bytes, max_bytes=self._max_source_bytes)

    async def status(
        self, *, flow_id: str, node_id: str, branch_id: str
    ) -> CodeAgentNodeStatusResponse:
        source = await self._source_status(
            flow_id=flow_id, node_id=node_id, branch_id=branch_id
        )
        farm_status = await self._sandbox.status(_project_id(flow_id, branch_id, node_id))
        runtime = farm_status.runtime
        if runtime is None:
            return source
        return source.model_copy(
            update={
                "image_digest": runtime.image_digest,
                "build_status": runtime.build_status,
                "build_error": runtime.build_error,
            }
        )

    async def _source_status(
        self, *, flow_id: str, node_id: str, branch_id: str
    ) -> CodeAgentNodeStatusResponse:
        node = _project_node(await self._require_flow(flow_id), branch_id, node_id)
        ensured = await ensure_code_agent_root(self._tree, _source_ref(flow_id, branch_id, node_id))
        files = await self.list_files(catalog_id=ensured.catalog_id)
        return CodeAgentNodeStatusResponse(
            catalog_id=ensured.catalog_id,
            git_url=_node_string(node, "git_url") if node is not None else None,
            source_sha=_node_string(node, "source_sha") if node is not None else None,
            image_digest=None,
            build_status=GuestBuildStatus.NONE,
            build_error=None,
            files=files,
            detection=await self._detect_for_files(files),
        )

    async def _detect_for_files(
        self, files: list[CodeAgentSourceFile]
    ) -> DetectionResult | None:
        """Детект по живому дереву: bytes корневых манифестов + presence вложенных путей."""
        if not files:
            return None
        tree: dict[str, bytes] = {item.relative_path: b"" for item in files}
        root_candidates = [
            item
            for item in files
            if "/" not in item.relative_path and item.file_size <= _DETECTION_ROOT_FILE_MAX_BYTES
        ][:_DETECTION_ROOT_FILE_MAX_COUNT]
        # Исполняемые bin/<file>/exe/<file> — маленькие скрипты с shebang: ruby/php/dotnet
        # конвенции кладут точку входа туда, а не в корень.
        executable_candidates = [
            item
            for item in files
            if item.relative_path.count("/") == 1
            and item.relative_path.split("/", 1)[0] in {"bin", "exe"}
            and item.file_size <= _DETECTION_EXECUTABLE_MAX_BYTES
        ][:_DETECTION_EXECUTABLE_MAX_COUNT]
        candidates = [*root_candidates, *executable_candidates]
        if candidates:
            downloaded = await asyncio.gather(
                *(self._file_bytes.get_bytes(item.file_id) for item in candidates),
                return_exceptions=True,
            )
            for item, payload in zip(candidates, downloaded, strict=True):
                if isinstance(payload, bytes):
                    tree[item.relative_path] = payload
        try:
            return detect_language(tree)
        except ValueError:
            return None

    async def rebuild(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        request: CodeAgentRebuildRequest,
    ) -> GuestRebuildResponse:
        ctx = require_context()
        company = require_active_company()
        if not request.invoke_argv:
            raise ValueError("code_agent invoke_argv is required at rebuild")
        for item in request.invoke_argv:
            if item.strip() == "":
                raise ValueError("code_agent invoke_argv items must be non-empty")
        ensured = await self._ensure_catalog(
            flow_id=flow_id, node_id=node_id, branch_id=branch_id
        )
        contents = await self.snapshot(catalog_id=ensured.catalog_id)
        flow = await self._require_flow(flow_id)
        publication = await self._sandbox.rebuild(
            GuestRebuildRequest(
                flow_id=flow_id,
                node_id=node_id,
                branch_id=branch_id,
                company_id=company.company_id,
                user_id=ctx.user.user_id,
                catalog_id=ensured.catalog_id,
                language=request.language,
                invoke_kind=request.invoke_kind,
                invoke_argv=request.invoke_argv,
                invoke_listen_port=request.invoke_listen_port,
                files={path: base64.b64encode(data).decode("ascii") for path, data in contents.items()},
                git_url=request.git_url,
                source_sha=request.source_sha,
            )
        )

        await self._patch_node_if_present(
            flow, node_id=node_id, branch_id=branch_id, fields={"program_id": publication.program_id},
        )
        return publication

    async def logs(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        task_id: str | None = None,
        session_id: str | None = None,
        context_id: str | None = None,
    ) -> SandboxGuestLogsResponse:
        return await self._sandbox.logs(
            _project_id(flow_id, branch_id, node_id),
            task_id=task_id,
            session_id=session_id,
            context_id=context_id,
        )

    async def delete_source(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        catalog_id: str | None = None,
    ) -> None:
        flow = await self._require_flow(flow_id)
        node = _project_node(flow, branch_id, node_id)
        catalog = await ensure_code_agent_root(self._tree, _source_ref(flow_id, branch_id, node_id))
        if catalog_id is not None and catalog_id != catalog.catalog_id:
            raise ValueError("catalog does not belong to this project")
        if node is not None and _node_string(node, "catalog_id") not in (None, catalog.catalog_id):
            raise ValueError("project source belongs to another branch")
        await self._delete_catalog_tree(catalog.catalog_id)
        await self._sandbox.drop(_project_id(flow_id, branch_id, node_id))
        await self._patch_node_if_present(
            flow,
            node_id=node_id,
            branch_id=branch_id,
            fields={"catalog_id": None, "program_id": None},
        )

    async def _replace_tree_from_directory(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        root: Path,
        skip_names: set[str],
    ) -> None:
        paths: list[tuple[Path, str]] = []
        total = 0
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if skip_names.intersection(relative.parts):
                continue
            if path.is_symlink():
                raise ValueError(f"symbolic link in project: {relative}")
            if not path.is_file():
                continue
            total += path.stat().st_size
            assert_source_bytes_within_cap(
                existing_bytes=0, incoming_bytes=total, max_bytes=self._max_source_bytes,
            )
            paths.append((path, relative.as_posix()))
        if not paths or len(paths) > 10_000:
            raise ValueError("code_agent requires between 1 and 10000 source files")
        ensured = await self.ensure_source(flow_id=flow_id, node_id=node_id, branch_id=branch_id)
        existing = await walk_code_agent_catalog(self._documents, ensured.catalog_id)
        for item in existing:
            _ = await self._documents.delete(item.file_id)
        # Keep at most four writes in flight. One slow file must not hold
        # up the other writers, and a large tree must not allocate a task per file.
        pending = iter(paths)

        async def write_files() -> None:
            for path, relative_path in pending:
                parent, filename = _split_relative_path(relative_path)
                await self._create_source_file(
                    flow_id=flow_id, node_id=node_id, branch_id=branch_id,
                    relative_dir=parent, filename=filename, data=await asyncio.to_thread(path.read_bytes),
                )

        async with asyncio.TaskGroup() as writes:
            for _ in range(min(4, len(paths))):
                _ = writes.create_task(write_files())

    async def _create_source_file(
        self,
        *,
        flow_id: str,
        node_id: str,
        branch_id: str,
        relative_dir: str | None,
        filename: str,
        data: bytes,
    ) -> None:
        spec = FileCreateSpec(
            keep_exact_name=True,
            source_kind=FileSourceKind.CODE_AGENT_SOURCE,
            source_ref=_source_ref(flow_id, branch_id, node_id, relative_dir=relative_dir),
            retention=default_retention_for_source(FileSourceKind.CODE_AGENT_SOURCE),
        )
        suffix = Path(filename).suffix.lower()
        _ = await self._files.create(
            spec,
            data,
            original_name=filename,
            content_type=ext_to_mime(suffix),
        )

    async def _delete_catalog_tree(self, catalog_id: str) -> None:
        payload = await self._documents.list_catalog_items(catalog_id)
        documents = payload.get("documents")
        catalogs = payload.get("catalogs")
        if not isinstance(documents, list) or not isinstance(catalogs, list):
            raise ValueError("catalog items required")
        for raw_doc in documents:
            document = require_json_object(raw_doc, "catalog.documents[]")
            file_id = document.get("file_id")
            if not isinstance(file_id, str) or file_id.strip() == "":
                raise ValueError("document file_id required")
            _ = await self._documents.delete(file_id)
        for raw_catalog in catalogs:
            catalog = require_json_object(raw_catalog, "catalog.catalogs[]")
            child_id = catalog.get("catalog_id")
            if not isinstance(child_id, str) or child_id.strip() == "":
                raise ValueError("child catalog_id required")
            await self._delete_catalog_tree(child_id)
        await self._documents.delete_catalog(catalog_id)

    async def _ensure_catalog(
        self, *, flow_id: str, node_id: str, branch_id: str
    ) -> CodeAgentEnsureSourceResponse:
        _ = require_context()
        _ = require_active_company()
        flow = await self._require_flow(flow_id)
        node = _project_node(flow, branch_id, node_id)
        ensured = await ensure_code_agent_root(self._tree, _source_ref(flow_id, branch_id, node_id))
        # Дерево исходников создаётся и до сохранения ноды в графе (редактор ещё не нажал
        # «сохранить»): catalog_id закрепляем на ноде только когда она уже в конфиге.
        if node is not None and _node_string(node, "catalog_id") != ensured.catalog_id:
            await self._patch_node_if_present(
                flow,
                node_id=node_id,
                branch_id=branch_id,
                fields={"catalog_id": ensured.catalog_id, "program_id": None},
            )
        return CodeAgentEnsureSourceResponse(
            catalog_id=ensured.catalog_id,
            flow_id=flow_id,
            node_id=node_id,
            catalog_path=ensured.catalog_path,
        )

    async def _require_flow(self, flow_id: str) -> FlowConfig:
        flow = await FlowConfig.current_for_flow(flow_id)
        if flow is None:
            raise LookupError(f"flow not found: {flow_id}")
        return flow

    async def _patch_node_if_present(
        self,
        flow: FlowConfig,
        *,
        node_id: str,
        branch_id: str,
        fields: JsonObject,
    ) -> None:
        project = _locate_project(flow, branch_id, node_id)
        if project is None:
            return
        root_id, root, node = project
        node.update(fields)
        branch = flow.execution_branch(branch_id)
        target = flow if branch is None else branch
        nodes = dict(target.nodes or {})
        patch = fields if node is root else {"tools": root["tools"]}
        nodes[root_id] = {**nodes.get(root_id, {}), **patch}
        target.nodes = nodes
        if not await FlowConfig.create_version(flow, base_version=flow.version):
            raise RuntimeError("failed to persist flow after code_agent source update")

    async def _run_cmd(
        self, argv: list[str], *, cwd: Path, env: dict[str, str]
    ) -> None:
        _ = await self._run_cmd_output(argv, cwd=cwd, env=env)

    async def _run_cmd_output(
        self, argv: list[str], *, cwd: Path, env: dict[str, str]
    ) -> str:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate()
        stdout_text = out.decode("utf-8", errors="replace")
        stderr_text = err.decode("utf-8", errors="replace")
        if process.returncode != 0:
            raise RuntimeError(f"{argv[0]} failed: {stdout_text}{stderr_text}")
        return stdout_text


def _split_relative_path(relative_path: str) -> tuple[str | None, str]:
    parts = relative_path.split("/")
    filename = parts[-1]
    if filename.strip() == "":
        raise ValueError("relative_path must include a filename")
    parent = "/".join(parts[:-1])
    return (parent if parent else None, filename)


def _source_ref(flow_id: str, branch_id: str, node_id: str, *, relative_dir: str | None = None) -> FileSourceRef:
    return FileSourceRef(flow_id=flow_id, branch_id=branch_id, node_id=node_id, relative_dir=relative_dir)


def _project_id(flow_id: str, branch_id: str, node_id: str) -> str:
    return sandbox_guest_id(require_active_company().company_id, flow_id, branch_id, node_id)


def _locate_project(
    flow: FlowConfig, branch_id: str, node_id: str,
) -> tuple[str, JsonObject, JsonObject] | None:
    """Resolve a unique Documents owner, including projects embedded in tool lists."""
    nodes = branch_nodes(flow.nodes, flow.execution_branch(branch_id))
    found: tuple[str, JsonObject, JsonObject] | None = None
    for root_id, root in nodes.items():
        pending = [root]
        while pending:
            node = pending.pop()
            identity = root_id if node is root else node.get("node_id") or node.get("tool_id")
            if identity == node_id:
                if node.get("node_type") != "code_agent":
                    raise ValueError(f"expected code_agent node: {node_id}")
                if found is not None:
                    raise ValueError(f"ambiguous code_agent node: {node_id}")
                found = root_id, root, node
            tools = node.get("tools")
            if isinstance(tools, list):
                pending.extend(tool for tool in tools if isinstance(tool, dict))
    return found


def _project_node(flow: FlowConfig, branch_id: str, node_id: str) -> JsonObject | None:
    project = _locate_project(flow, branch_id, node_id)
    return project[2] if project is not None else None


def _node_string(node: JsonObject, field: str) -> str | None:
    value = node.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field}: expected string")
    stripped = value.strip()
    return stripped if stripped else None
