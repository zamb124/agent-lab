"""Один адрес диалога для REST, WS и проверок сервиса ссылок Flows."""

from typing import NamedTuple

from httpx2 import AsyncClient

from core.models.flow_ui_share import (
    FlowUIShareCreateRequest,
    FlowUIShareCreateResponse,
    FlowUISharePermission,
)

SHARES = "/flows/api/v1/flow-ui/shares"
SHARE_HOST = {"Host": "linnex.io"}


class ShareFlow(NamedTuple):
    flow_id: str
    context_id: str

    @property
    def session_id(self) -> str:
        return f"{self.flow_id}:{self.context_id}"

    def request(
        self,
        permission: FlowUISharePermission = "viewer",
        *,
        redacted_paths: list[str] | None = None,
    ) -> FlowUIShareCreateRequest:
        return FlowUIShareCreateRequest(
            flow_id=self.flow_id,
            context_id=self.context_id,
            permission=permission,
            redacted_paths=redacted_paths or [],
            expires_in_seconds=300,
        )

    async def create(
        self,
        client: AsyncClient,
        permission: FlowUISharePermission = "viewer",
        *,
        redacted_paths: list[str] | None = None,
    ) -> FlowUIShareCreateResponse:
        request = self.request(permission, redacted_paths=redacted_paths)
        response = await client.post(SHARES, headers=SHARE_HOST, json=request.model_dump(mode="json"))
        assert response.status_code == 200, response.text
        return FlowUIShareCreateResponse.model_validate_json(response.content)

    async def assert_missing_session(self, client: AsyncClient) -> None:
        response = await client.post(
            SHARES,
            headers=SHARE_HOST,
            json={"flow_id": self.flow_id, "context_id": self.context_id, "permission": "viewer"},
        )
        assert response.status_code == 409, response.text
        assert response.json()["error_code"] == "conflict"
