"""
Валидация тела POST /api/push/subscribe (SubscribeRequest).
"""

import pytest
from pydantic import ValidationError

from core.push.schemas import PushTransport, SubscribeRequest

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]


def test_web_vapid_defaults_and_keys():
    body = SubscribeRequest(
        endpoint="https://fcm.googleapis.com/fcm/send/x",
        keys={"p256dh": "abc", "auth": "def"},
        platform="desktop",
    )
    assert body.transport == "web_vapid"
    assert body.endpoint.startswith("https://")


def test_web_vapid_rejects_non_https_endpoint():
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(
            transport="web_vapid",
            endpoint="http://wrong.example/push",
            keys={"p256dh": "a", "auth": "b"},
        )


def test_ios_apns_normalizes_endpoint_and_keys():
    token = "a" * 64
    body = SubscribeRequest(
        transport="ios_apns",
        endpoint="",
        keys={"device_token": token},
    )
    assert body.endpoint == f"apns:{token}"
    assert body.keys == {"device_token": token}
    assert body.platform == "ios_native"


def test_ios_apns_rejects_invalid_token():
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(
            transport="ios_apns",
            keys={"device_token": "not-hex!!!"},
        )


def test_android_fcm_normalizes_endpoint_and_keys():
    token = (
        "eXamPLEfcmToken1234567890_:abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ:0987654321zyxwvutsrqponmlkjihgfedcba"
    )
    body = SubscribeRequest(
        transport="android_fcm",
        endpoint="",
        keys={"device_token": token},
    )
    assert body.endpoint == f"fcm:{token}"
    assert body.keys == {"device_token": token}
    assert body.platform == "android_native"


def test_android_fcm_keeps_explicit_platform():
    token = "abc_def-ghi:" + ("Z" * 30)
    body = SubscribeRequest(
        transport="android_fcm",
        keys={"device_token": token},
        platform="android_capacitor",
    )
    assert body.platform == "android_capacitor"


def test_android_fcm_rejects_short_token():
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(
            transport="android_fcm",
            keys={"device_token": "short"},
        )


def test_android_fcm_rejects_missing_token():
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(
            transport="android_fcm",
            keys={},
        )


@pytest.mark.parametrize("transport, app_id", [
    ("ios_apns", "io.linnex.agents.app"),
    ("android_fcm", "io.linnex.agents.app"),
])
def test_native_subscription_preserves_app_id(transport: PushTransport, app_id: str) -> None:
    keys = {"device_token": "a" * 64, "app_id": app_id}
    assert SubscribeRequest(transport=transport, keys=keys).keys == keys


def test_invalid_native_app_id_rejected():
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(transport="ios_apns", keys={"device_token": "a" * 64, "app_id": "bad\napp"})


def test_live_activity_registration_is_an_optional_pair_on_an_ios_device() -> None:
    device = {"device_token": "ab" * 32, "app_id": "io.linnex.app"}
    activity = {"activity_token": "cd" * 68, "timer_thread": "ef" * 32}
    body = SubscribeRequest(transport="ios_apns", keys={**device, **activity})
    assert body.keys == {**device, **activity}
    assert body.endpoint == "apns:" + device["device_token"]
    for invalid in (
        {"timer_thread": activity["timer_thread"]},
        {"activity_token": activity["activity_token"]},
        {**activity, "activity_token": device["device_token"]},
        {**activity, "activity_token": "../bad"},
        {**activity, "timer_thread": "ef" * 31},
        {**activity, "activity_token": "aa" * 257},
    ):
        with pytest.raises(ValidationError):
            _ = SubscribeRequest(transport="ios_apns", keys={**device, **invalid})
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(transport="android_fcm", keys={**device, **activity})
    with pytest.raises(ValidationError):
        _ = SubscribeRequest(transport="ios_apns", keys={"device_token": device["device_token"], **activity})
