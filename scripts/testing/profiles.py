"""Explicit variants that cannot be inferred from a pytest filename."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass

from scripts.testing.file_acceptance import ROOT


def native_capacity(*, cpus: int, memory: int) -> int:
    """Reserve the stack and browser budget before admitting native builds and disposable OS images."""
    # On a 48 GiB host, two AVDs, Simulator and the updater together used
    # 24 GiB of swap. Leave 24 GiB for services and 16 GiB per native job.
    return max(1, min(3, (cpus - 4) // 4, (memory // (1 << 30) - 24) // 16))


def native_pytest_paths(options: dict[str, str]) -> tuple[str, ...]:
    """One selection for the device launcher and its independent result audit."""
    if options.get("TIMER_REPLAY") == "1" or options.get("DELIVERY") == "1":
        return ()
    if options.get("CALENDAR") == "1":
        return ("tests/ui/e2e/native_calendar.py",)
    if options.get("COMPANY") != "1":
        return ("tests/ui/e2e/native_resume.py",)
    company = "tests/ui/e2e/native_company.py"
    if options.get("SLOW") == "1" and not options.get("PUSH"):
        return ("tests/ui/e2e/native_retry.py", company)
    return (company,)


def standalone_native_paths() -> tuple[str, ...]:
    prefix = "LINNEX_SIM_"
    return native_pytest_paths({key.removeprefix(prefix): value for key, value in os.environ.items() if key.startswith(prefix)})


@dataclass(frozen=True, slots=True)
class DeviceCase:
    platform: str
    name: str
    options: dict[str, str]

    @property
    def push(self) -> bool:
        return self.options.get("PUSH") in ("apns", "fcm")

    @property
    def pytest_paths(self) -> tuple[str, ...]:
        return native_pytest_paths(self.options)

    def environment(self, index: int) -> dict[str, str]:
        # Each platform enumerates its own queue from zero.
        slot = index * 2 + int(self.platform == "ios")
        return {
            "UI_E2E_WORKER": f"native{slot}",
            "LINNEX_SIM_PORT": str(19484 + slot),
            "LINNEX_ANDROID_PORT": str(5584 + 2 * slot),
            "LINNEX_ANDROID_API": "36" if self.name == "timer-replay" else "35",
            **{f"LINNEX_SIM_{key}": value for key, value in self.options.items()},
        }


def device_cases(platform: str) -> Iterator[DeviceCase]:
    if platform not in ("android", "ios"):
        raise ValueError(platform)
    push = "apns" if platform == "ios" else "fcm"
    company = {"FILES": "1", "COMPANY": "1"}
    yield DeviceCase(platform, "resume", {})
    yield DeviceCase(platform, "files", {"FILES": "1"})
    yield DeviceCase(platform, "company", company)
    yield DeviceCase(platform, "retry", {**company, "SLOW": "1"})
    notification = {"PUSH": "simctl"} if platform == "ios" else {"PUSH": push, "COLD": "both"}
    yield DeviceCase(platform, "notification", {**company, **notification})
    yield DeviceCase(platform, "calendar", {**company, "CALENDAR": "1", "PUSH": push})
    yield DeviceCase(platform, "delivery", {"DELIVERY": "1", "FILES": "1", "PUSH": push})
    yield DeviceCase(
        platform, "timer-replay", {"TIMER_REPLAY": "1", "DELIVERY": str(int(platform == "android"))}
    )


STRESS_PROFILES = ("smoke", "local", "hard")


def stress_environment(profile: str, directory: str) -> dict[str, str]:
    if profile not in STRESS_PROFILES:
        raise ValueError(profile)
    # Only the test signing key, scoped to a seeded test account and loopback.
    from core.config.models import AuthConfig
    from core.utils.tokens import TokenService
    from tests.fixtures.test_database_env import TEST_HS256_JWT_SECRET

    token = TokenService(AuthConfig(jwt_secret_key=TEST_HS256_JWT_SECRET)).create_token(
        "test_user", company_id="system", roles=["owner", "admin"], expires_in=900,
    )
    return {
        "PROFILE": profile,
        "STRESS_COMPANY_ID": "system",
        "K6_NO_USAGE_REPORT": "true",
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "no_proxy": "localhost,127.0.0.1,::1",
        "SERVICE": "flows",
        "URL": "http://127.0.0.1:9001",
        "STRESS_NON_INTERACTIVE": "1",
        "STRESS_USE_MOCK": "true",
        "RESULTS_DIR": directory,
        "TOKEN": token,
        "STRESS_TOKEN": token,
        "RPS": "",
        "STRESS_RPS": "",
        "RATE": "",
        "DURATION": "",
        "DRY_RUN": "0",
        "PRE_ALLOCATED_VUS": "",
        "MAX_VUS": "",
    }


_SANDBOX = (
    "tests/flows/api/test_platform_assistant_skills.py::test_platform_assistant_skill_load_docs_viz_and_depends_on",
    "tests/flows/tools/test_capability_routed_tools.py::test_sandbox_codegen_tool_via_gateway",
    "tests/sandbox",
)
LIVE_SPEECH = (
    "tests/sync/live_employee_voice.py",
    "tests/ui/e2e/live_sync_employee.py",
)

LIVE_CRAWL = (
    "tests/search/integration/test_crawl_enrichment_e2e.py",
    "tests/search/integration/test_crawl_enrichment_skip_e2e.py",
    "tests/search/integration/test_crawl_multi_site_two_layer_strict_e2e.py::test_crawl_multi_site_two_layer_parse_search_then_llm_strict",
)

_SLICES = {
    "": ("tests",),
    "ui": ("tests/ui",),
    "kit": ("tests/ui/design-system/components",),
    "router": ("tests/router",),
    "sandbox": _SANDBOX,
    "agent-access": (
        "tests/sdk",
        "tests/ui/e2e/test_desktop_download.py",
        "tests/capabilities/test_action_engine.py",
        "tests/capabilities/test_wiki_capabilities.py",
        "tests/flows/services/test_tool_definition_builder.py",
        "tests/flows/api/test_company_assistant.py",
        "tests/capabilities/test_sandbox_exec_services.py::test_builtin_ids_match_the_executable_catalog",
        "tests/capabilities/test_sandbox_exec_services.py::test_capability_manifest_and_docs_are_served_by_gateway",
        "tests/capabilities/test_language_capabilities.py::test_sdk_contains_every_manifest_capability",
        "tests/capabilities/test_codegen.py",
        "tests/capabilities/test_worktracker_capabilities.py",
        "tests/realtime/test_worktracker_commands.py",
        "tests/flows/tools/test_capability_routed_tools.py::test_codegen_only_delegates_reviewed_wave_tools",
        "tests/realtime/test_flows_commands.py::test_every_flows_operation_has_live_case",
        "tests/realtime/test_flows_commands.py::test_flows_op_ws_rest_identical[flows/flows/create_assistant_requested]",
        "tests/realtime/test_flows_commands.py::test_flows_op_ws_rest_identical[flows/flows/run_assistant_requested]",
        "tests/realtime/test_flows_commands.py::test_flows_op_ws_rest_identical[flows/flows/revise_assistant_requested]",
    ),
    "voice": (
        "tests/sync/test_employee_call_actions.py",
        "tests/sync/test_employee_room.py",
        *LIVE_SPEECH,
        "tests/sync/test_flow_employee_dispatch.py",
        "tests/ui/e2e/test_sync_calls.py::test_employee_picker_two_tiles_and_removal",
        "tests/core/llm_context/",
        "tests/flows/core/resources/test_llm_context_runtime.py",
    ),
    "crawl": (
        *LIVE_CRAWL,
        "tests/search/integration/test_crawl_multi_site_two_layer_strict_e2e.py::test_crawl_multi_site_layer1_parse_and_index_search_strict",
    ),
    "kata": (
        "tests/files/test_chunked_upload_api.py",
        "tests/files/test_docs_placement_paths.py",
        "tests/sandbox/test_kata_publication.py::test_registry_artifacts_in_guest",
        "tests/sandbox/test_kata_publication.py::test_locked_project",
        "tests/flows/e2e/test_code_agent_e2e.py::test_code_agent_project_tool",
        "tests/flows/e2e/test_code_agent_cheetah_e2e.py::test_code_agent_cheetah_flow_ui_chat",
    ),
    "web": (),
    "static": (),
    "rust": (),
    "desktop-rust": (),
}


def intersects(paths: tuple[str, ...], target: str) -> bool:
    """A directory selects descendants. A module also selects its parametrized cases."""

    def contains(parent: str, child: str) -> bool:
        return child == parent or child.startswith((parent + "/", parent + "::", parent + "["))

    return any(contains(path, target) or contains(target, path) for path in paths)


def file_vision_route() -> str:
    """Resolve the same explicit vision model in the runner and the Files tests."""
    from core.config import get_settings
    from core.config.llm_openai_compat import llm_provider_block

    provider = os.environ.get("FILES_LIVE_PROVIDER", "google")
    config = llm_provider_block(get_settings().llm, provider)
    model = os.environ.get("FILES_LIVE_MODEL") or (config.smoke_model if config else None)
    if not provider or not model or model.startswith("mock-"):
        raise ValueError("Configure a real provider and model for live file recognition")
    return f"{provider}:{model}"


def needs_live_catalog(paths: tuple[str, ...]) -> bool:
    return any(intersects(paths, module) for module in (
        "tests/core/ai/test_platform_model_scoring_live.py",
        "tests/core/clients/test_llm_external_provider_live.py",
        "tests/core/clients/test_llm_provider_live_report.py",
        "tests/flows/core/clients/test_llm_providers.py::TestLLMModelsServiceRealAPI",
        "tests/router/test_flow_auto.py",
        *LIVE_CRAWL,
    ))


def needs_live_speech(paths: tuple[str, ...]) -> bool:
    return any(intersects(paths, module) for module in LIVE_SPEECH)


def selection(only: str) -> tuple[str, ...]:
    if only in _SLICES:
        return _SLICES[only]
    selected: list[str] = []
    # Preserve spaces in parametrized node IDs. Only another tests/ token starts a path.
    for item in re.split(r"\s+(?=tests/)", only):
        module, separator, case = item.partition("::")
        path = ROOT / module
        if (
            not module.startswith("tests/")
            or ".." in path.parts
            or not path.resolve().is_relative_to(ROOT / "tests")
            or not path.exists()
            or (separator and (not case or not path.is_file()))
        ):
            raise ValueError(
                f"Неизвестный набор {item!r}. Выберите {sorted(filter(bool, _SLICES))} или путь tests/..."
            )
        node = path.relative_to(ROOT).as_posix() + separator + case
        if intersects(tuple(selected), node):
            raise ValueError(f"Повторная выборка тестов {item!r}")
        selected.append(node)
    return tuple(selected)
