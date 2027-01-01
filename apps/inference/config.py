"""Process settings for the private Router backend."""

from __future__ import annotations

from pydantic import Field, SecretStr, model_validator

from core.config import BaseSettings


class InferenceServiceSettings(BaseSettings):
    router_warmup_private_key: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    router_permit_public_key: str = Field(default="", exclude=True, repr=False)
    router_inference_token: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)

    @model_validator(mode="after")
    def _align_server_with_gateway(self) -> "InferenceServiceSettings":
        infra = self.inference.infra
        self.server.name = "inference"
        self.server.host = infra.host
        self.server.port = infra.gateway_port
        return self
