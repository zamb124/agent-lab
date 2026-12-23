"""Run each search twice with independent live Browser sessions and step evidence."""

import json
from pathlib import Path
from typing import Literal

import pytest
from httpx2 import AsyncClient

from core.types import JsonObject, require_json_object

type Engine = Literal["duckduckgo", "ya"]


def _write(path: Path, payload: JsonObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _pick_search_ref(payload: JsonObject, engine: Engine) -> JsonObject:
    snapshot = require_json_object(payload["snapshot"], "observe.snapshot")
    refs = require_json_object(snapshot["refs"], "observe.snapshot.refs")
    candidates: list[tuple[int, str, str, str]] = []
    for ref, meta in refs.items():
        if not isinstance(meta, dict):
            continue
        role, name = meta.get("role"), meta.get("name")
        if not isinstance(role, str) or not isinstance(name, str):
            continue
        rank = {"combobox": 20, "searchbox": 10, "textbox": 0}.get(role.lower())
        if rank is None:
            continue
        label = name.lower()
        if engine == "ya":
            label = label.strip()
            if "ya" in label:
                rank += 5
            if any(word in label for word in ("поиск", "найти", "search")):
                rank += 10
        else:
            if "duckduckgo" in label:
                rank += 10
            if "search" in label or "поиск" in label:
                rank += 5
            if not label and role.lower() != "textbox":
                rank += 1
        if not label and role.lower() == "textbox":
            rank -= 10
        candidates.append((rank, ref, role, name))
    assert candidates, "No search box in snapshot.refs"
    candidates.sort(key=lambda item: (-item[0], item[1]))
    _, ref, role, name = candidates[0]
    return {
        "search_ref": f"@{ref}",
        "chosen": {"ref": f"@{ref}", "role": role, "name": name},
        "candidates": [
            {"ref": f"@{key}", "score": score, "role": kind, "name": text}
            for score, key, kind, text in candidates
        ],
    }


def _is_yandex_captcha(payload: JsonObject) -> bool:
    url = payload.get("url")
    if isinstance(url, str) and "showcaptcha" in url:
        return True
    snapshot = require_json_object(payload["snapshot"], "observe.snapshot")
    refs = require_json_object(snapshot["refs"], "observe.snapshot.refs")
    return any(
        isinstance(node, dict) and node.get("role") == "checkbox"
        and "robot" in str(node.get("name")).lower()
        for node in refs.values()
    )


@pytest.mark.e2e
@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.timeout(360, func_only=True)
@pytest.mark.parametrize("engine", ["duckduckgo", "ya"])
async def test_two_session_search(browser_client_http: AsyncClient, unique_id: str, engine: Engine) -> None:
    ya = engine == "ya"
    query = "playwright cdp"
    wait = 90_000 if ya else 30_000
    path = "/browser/api/v1/control/sessions"
    context: JsonObject = {"page_mode": "interactive", "anti_bot_tier": "gray", "stealth_init_version": "v1"}
    if not ya:
        context["interaction_profile"] = "human"

    for number in (1, 2):
        sid = f"sess-{engine}-{number}-{unique_id}"
        directory = Path(f"artifacts/browser_e2e_two_sessions_{engine}_{unique_id}/steps") / sid
        endpoint = f"{path}/{sid}"

        async def observe(step: str) -> JsonObject:
            response = await browser_client_http.post(f"{endpoint}/observe", json={"include_snapshot_refs": True})
            assert response.status_code == 200, response.text
            payload = require_json_object(response.json(), "observe")
            _write(directory / f"{step}.observe.json", payload)
            return payload

        async def action(step: str, name: str, body: JsonObject) -> None:
            response = await browser_client_http.post(f"{endpoint}/{name}", json=body)
            assert response.status_code == 200, response.text
            _write(directory / f"{step}.json", {"request": body, "response": response.json()})

        created = await browser_client_http.post(path, json={
            "session_id": sid, "run_id": f"run-{sid}", "task_id": f"task-{sid}",
            "page_mode": "interactive", "session_mode": "warm", "timeout_ms": 90_000, "context": context,
        })
        assert created.status_code == 200, created.text
        try:
            _write(directory / "S00_create_session.json", created.json())
            request: JsonObject = {
                "url": "https://ya.ru/" if ya else "https://duckduckgo.com/",
                "wait_policy": "domcontentloaded", "snapshot": True, "capture_pdf": False,
                "navigation_timeout_ms": wait,
            }
            if ya:
                request["screenshot"] = True
            response = await browser_client_http.post(f"{endpoint}/navigate", json=request)
            assert response.status_code == 200, response.text
            nav = response.json()
            _write(directory / "S01_navigate.json", nav)
            assert isinstance(nav.get("snapshot_ref"), str) and nav["snapshot_ref"]
            landing = await observe("S02_observe_landing")
            if ya and _is_yandex_captcha(landing):
                pytest.skip("ya.ru returned a CAPTCHA")
            pick = _pick_search_ref(landing, engine)
            pick.update({"source_observe_step": "S02_observe_landing.observe.json", "input_text": query})
            _write(directory / "S02a_pick_search_ref.json", pick)
            await action("S03_fill_search", "fill", {
                "ref": pick["search_ref"], "text": query, "timeout_ms": 60_000 if ya else 10_000,
            })
            await action("S04_press_enter", "press", {"key": "Enter"})
            await action("S05_wait_results", "wait", {
                "load_state": "domcontentloaded",
                "selector": "li.serp-item, a.Link, input[name='text']" if ya else "a[data-testid='result-title-a'], h2 a",
                "timeout_ms": wait,
            })
            _ = await observe("S06_observe_results")
        finally:
            closed = await browser_client_http.delete(endpoint)
            assert closed.status_code == 200, closed.text
            _write(directory / "S99_close.json", closed.json())
