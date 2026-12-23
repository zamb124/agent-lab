"""Тонкий W3C WebDriver клиент поверх httpx2 — драйвер настоящего окна Tauri.

Embedded-сервер `tauri-plugin-wdio-webdriver` говорит стандартный W3C WebDriver
(47 эндпоинтов, HTTP+JSON), поэтому WebdriverIO и selenium не нужны: хватает
протокола. Клиент покрывает ровно то, что используют native-тесты: сессия,
поиск по css, click, execute/sync, скриншот. Ошибки сервера — WebDriverError
с wire-кодом, никакого молчаливого проглатывания.
"""

from __future__ import annotations

import base64
from typing import Self, final

import httpx2

from core.types import JsonObject, JsonValue, parse_json_value

ELEMENT_KEY = "element-6066-11e4-a52e-4f735466cecf"


class WebDriverError(Exception):
    """Ошибка wire-протокола WebDriver с кодом сервера."""


@final
class WebDriverElement:
    """Найденный элемент окна — операции идут тем же session id."""

    def __init__(self, driver: WebDriver, element_id: str) -> None:
        self._driver = driver
        self._id = element_id

    async def click(self) -> None:
        _ = await self._driver.cmd("POST", f"/element/{self._id}/click", {})  # noqa: SLF001

    async def text(self) -> str:
        value = await self._driver.cmd("GET", f"/element/{self._id}/text", None)  # noqa: SLF001
        assert isinstance(value, str), f"text не строка: {value}"
        return value

    async def visible(self) -> bool:
        value = await self._driver.cmd("GET", f"/element/{self._id}/displayed", None)  # noqa: SLF001
        return bool(value)


@final
class WebDriver:
    """Сессия W3C WebDriver к embedded-серверу настоящего окна."""

    def __init__(self, client: httpx2.AsyncClient, session_id: str) -> None:
        self._client = client
        self._session_id = session_id

    @classmethod
    async def connect(cls, port: int = 4445, timeout: float = 30.0) -> Self:
        client = httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=timeout, trust_env=False)
        capabilities: JsonObject = {
            "capabilities": {"alwaysMatch": {"browserName": "tauri", "tauri:options": {}}}
        }
        try:
            response = await client.post("/session", json=capabilities)
            body = parse_json_value(response.text, "webdriver new session")
            assert isinstance(body, dict), f"ответ /session не объект: {body}"
            value = body.get("value")
            assert isinstance(value, dict), f"нет value в ответе: {body}"
            session_id = value.get("sessionId")
            assert isinstance(session_id, str) and session_id, f"нет sessionId: {body}"
            return cls(client, session_id)
        except BaseException:
            await client.aclose()
            raise

    async def close(self) -> None:
        try:
            _ = await self.cmd("DELETE", "", None)
        finally:
            await self._client.aclose()

    async def cmd(self, method: str, path: str, payload: JsonObject | None) -> JsonValue:
        url = f"/session/{self._session_id}{path}"
        if method == "GET":
            response = await self._client.get(url)
        elif method == "DELETE":
            response = await self._client.delete(url)
        else:
            response = await self._client.post(url, json=payload if payload is not None else {})
        body = parse_json_value(response.text, f"webdriver {method} {path}")
        assert isinstance(body, dict), f"ответ не объект: {body!r}"
        value = body.get("value")
        if isinstance(value, dict) and "error" in value:
            message = value.get("message", "")
            raise WebDriverError(f"{value['error']}: {message}")
        if response.status_code >= 400:
            raise WebDriverError(f"HTTP {response.status_code}: {response.text[:300]}")
        return value

    async def find(self, selector: str) -> WebDriverElement:
        value = await self.cmd("POST", "/element", {"using": "css selector", "value": selector})
        assert isinstance(value, dict) and ELEMENT_KEY in value, f"элемент не найден {selector}: {value}"
        element_id = value[ELEMENT_KEY]
        assert isinstance(element_id, str), f"element id не строка: {value}"
        return WebDriverElement(self, element_id)

    async def execute(self, script: str, args: list[JsonValue] | None = None) -> JsonValue:
        return await self.cmd("POST", "/execute/sync", {"script": script, "args": args or []})

    async def screenshot(self) -> bytes:
        value = await self.cmd("GET", "/screenshot", None)
        assert isinstance(value, str), f"скриншот не base64-строка: {type(value)}"
        return base64.b64decode(value)

    async def title(self) -> str:
        value = await self.cmd("GET", "/title", None)
        assert isinstance(value, str), f"title не строка: {value}"
        return value
