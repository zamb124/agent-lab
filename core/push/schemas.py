"""
Pydantic-схемы для API push-подписок.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, model_validator

from core.models import StrictBaseModel
from core.types import JsonObject, JsonValue, PushSubscriptionKeys, require_json_object
from core.websocket.publisher import PushPresentation

PushTransport = Literal["web_vapid", "ios_apns", "android_fcm"]


def _normalize_apns_device_token(raw: str) -> str:
    s = raw.strip().replace(" ", "").lower()
    if s.startswith("0x"):
        s = s[2:]
    if not re.fullmatch(r"[0-9a-f]{8,200}", s):
        raise ValueError('keys.device_token must be a hex string (8–200 characters)')
    return s


def _normalize_fcm_registration_token(raw: str) -> str:
    s = raw.strip()
    if not re.fullmatch(r"[A-Za-z0-9_:\-]{20,2044}", s):
        raise ValueError(
            'android_fcm: keys.device_token must be an FCM registration token (letters, digits, _, -, :, length 20–2044)'
        )
    return s


def _parse_transport(raw: JsonValue | None) -> PushTransport:
    if raw is None:
        return "web_vapid"
    if raw == "web_vapid":
        return "web_vapid"
    if raw == "ios_apns":
        return "ios_apns"
    if raw == "android_fcm":
        return "android_fcm"
    raise ValueError('transport must be web_vapid, ios_apns, or android_fcm')


def _parse_optional_string(raw: JsonValue | None, field_name: str, default: str) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string")
    return raw


def _parse_push_keys(raw: JsonValue | None) -> PushSubscriptionKeys:
    if raw is None:
        return {}
    raw_keys = require_json_object(raw, "keys")
    keys: PushSubscriptionKeys = {}
    for key, value in raw_keys.items():
        if not isinstance(value, str):
            raise ValueError(f"keys.{key} must be a string")
        keys[key] = value
    return keys


class SubscribeRequest(StrictBaseModel):
    """Тело POST /api/push/subscribe."""

    transport: PushTransport = "web_vapid"
    endpoint: str = ""
    keys: PushSubscriptionKeys = Field(default_factory=dict)
    platform: str = "unknown"

    @model_validator(mode="before")
    @classmethod
    def normalize_by_transport(cls, data: JsonValue) -> JsonObject:
        payload = require_json_object(data, "SubscribeRequest")
        transport = _parse_transport(payload.get("transport"))
        endpoint = _parse_optional_string(payload.get("endpoint"), "endpoint", "")
        keys = _parse_push_keys(payload.get("keys"))
        platform = _parse_optional_string(payload.get("platform"), "platform", "unknown")

        if transport == "web_vapid":
            ep = endpoint.strip()
            if not ep.startswith("https://"):
                raise ValueError('web_vapid: endpoint must start with https://')
            for key_name in ("p256dh", "auth"):
                value = keys.get(key_name)
                if not value or not value.strip():
                    raise ValueError(f"web_vapid: keys.{key_name} is required")
            payload["transport"] = transport
            payload["endpoint"] = ep
            payload["keys"] = {
                "p256dh": keys["p256dh"].strip(),
                "auth": keys["auth"].strip(),
            }
            payload["platform"] = platform
            return payload

        token_raw = keys.get("device_token")
        if not token_raw:
            raise ValueError(f"{transport}: keys.device_token is required")
        ios = transport == "ios_apns"
        normalized = (
            _normalize_apns_device_token(token_raw) if ios
            else _normalize_fcm_registration_token(token_raw)
        )
        native_keys: JsonObject = {"device_token": normalized}
        app_id = keys.get("app_id")
        if app_id is not None:
            if not re.fullmatch(r"[a-zA-Z0-9._-]{1,255}", app_id):
                raise ValueError("Invalid keys.app_id")
            native_keys["app_id"] = app_id
        if "activity_token" in keys or "timer_thread" in keys:
            thread = keys.get("timer_thread", "")
            activity = keys.get("activity_token", "")
            if (not ios or not app_id or not re.fullmatch(r"[0-9a-f]{64}", thread)
                    or not re.fullmatch(r"(?:[0-9a-f]{2}){16,256}", activity) or activity == normalized):
                raise ValueError("Expected a distinct ActivityKit token and scoped timer for iOS")
            native_keys.update(activity_token=activity, timer_thread=thread)
        payload["transport"] = transport
        payload["endpoint"] = ("apns:" if ios else "fcm:") + normalized
        payload["keys"] = native_keys
        if platform == "unknown":
            platform = "ios_native" if ios else "android_native"
        payload["platform"] = platform
        return payload


class VapidPublicKeyResponse(StrictBaseModel):
    publicKey: str


class SubscribeResponse(StrictBaseModel):
    success: bool
    subscription_id: str


class PushSuccessResponse(StrictBaseModel):
    success: bool


class TestPushRequest(StrictBaseModel):
    title: str = "Тестовое уведомление"
    message: str = "Это тестовое push-уведомление"
    presentation: PushPresentation | None = None


class TestPushResponse(StrictBaseModel):
    success: bool
    sent_to_devices: int
    expired_subscriptions: int
    failed: int
    skipped: int
