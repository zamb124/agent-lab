"""Установка пакетов редактора и SDK из фиксированного графа npm."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from apps.sandbox.services.libraries import _node_modules


@pytest.mark.timeout(60, func_only=True)
def test_concurrent_npm_install_and_lock_change(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    lock = tmp_path / "package-lock.json"
    _ = (tmp_path / "package.json").write_text(
        '{"name":"local-test","private":true,"dependencies":{}}', encoding="utf-8"
    )
    _ = lock.write_text(
        '{"name":"local-test","lockfileVersion":3,"packages":{"":{"name":"local-test"}}}',
        encoding="utf-8",
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda _: _node_modules(tmp_path, cache), range(8))) == [cache] * 8

    stamp = cache / ".package.sha256"
    first = stamp.read_bytes()
    _ = lock.write_bytes(lock.read_bytes() + b"\n")
    assert _node_modules(tmp_path, cache) == cache
    assert (cache / lock.name).read_bytes() == lock.read_bytes()
    second = stamp.read_bytes()
    assert first != second

    _ = lock.write_bytes(b"broken")
    with pytest.raises(RuntimeError, match="npm"):
        _ = _node_modules(tmp_path, cache)
    assert stamp.read_bytes() == second
    assert (cache / lock.name).read_bytes() != lock.read_bytes()
