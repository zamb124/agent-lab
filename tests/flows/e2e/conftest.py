"""Общие фикстуры flows e2e.

E2E-тесты исполняют flow с code-нодами и tools через RemoteSandboxRunner ->
sandbox. Без sandbox-контура тесты падают с ConnectError
при изолированном запуске. Autouse-зависимость на session-scoped sandbox_services
делает контур детерминированно поднятым для всего пакета.
"""

from __future__ import annotations

from tests.flows.fixtures.sandbox import require_sandbox as require_sandbox
