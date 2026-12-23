"""Contract imports remain public. Concrete implementations live behind the AI runtime."""

import pytest

from scripts.gates.kit import REPO_ROOT
from scripts.gates.voice.resolver_usage import check_voice_imports


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("apps/sync/room.py", "from core.clients.voice_resolver import get_stt_client as client"),
        ("apps/flows/run.py", "from core.clients import voice_resolver as resolver"),
        ("apps/voice/request.py", "import core.clients.tts_client as client"),
        ("core/clients/another.py", "from .vad_client import VADClientFactory"),
        ("core/clients/another.py", "from . import stt_client"),
        ("core/ai/runtime.py", "from core.clients.tts_client import InferenceTTSClient"),
        ("core/di/platform_voice.py", "from core.clients.voice_resolver import get_tts_client"),
        ("apps/voice/request.py", "from core.clients.stt_client import NewModelClient"),
        ("apps/voice/request.py", "from core.clients.stt_client import *"),
    ],
)
def test_direct_speech_client_import_rejected(path: str, source: str) -> None:
    (violation,) = check_voice_imports(REPO_ROOT / path, source)
    assert violation.lineno == 1
    assert "core.ai.runtime" in str(violation)


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("apps/voice/request.py", "from core.ai.runtime import create_voice_stt_client"),
        ("apps/voice/request.py", "from core.clients.stt_client import BaseSTTClient"),
        ("core/clients/voice_resolver.py", "from core.clients.tts_client import TTSClientFactory"),
        ("core/ai/runtime.py", "from core.clients.voice_resolver import get_stt_client as create"),
        ("core/di/platform_voice.py", "from core.clients.voice_resolver import install_voice_resolver"),
    ],
)
def test_contract_and_wiring_allowed(path: str, source: str) -> None:
    assert not check_voice_imports(REPO_ROOT / path, source)
