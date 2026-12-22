"""Продукты, границы доставки и явная адресация без сети."""

from dataclasses import replace

import pytest

from core.config import BaseSettings
from core.config.models import NativePushProvider, PushConfig
from core.push.apns_service import ApnsPushService
from core.push.channels import build_push_channels
from core.push.message import PushMessage
from core.push.models import PushSubscription
from core.push.products import MobileProduct, ProductCatalog, ProductPush, product_catalog
from core.websocket.publisher import Notification, NotificationType

MESSAGE = PushMessage("e1", "t", "m", "/flows/", "normal", "flows", "task_completed")


def _device(name: str, scheme: str, app_id: str = "") -> PushSubscription:
    return PushSubscription(
        push_subscription_id=name, user_id="u", endpoint=f"{scheme}:{name}",
        keys={"app_id": app_id} if app_id else {},
    )


WEB = _device("web", "https")
IOS = _device("ios", "apns", "io.linnex.app")
AGENTS = _device("agents", "apns", "io.linnex.agents.app")
ANDROID = _device("android", "fcm", "io.linnex.app")
LEGACY = _device("legacy", "fcm")
UNKNOWN = _device("unknown", "fcm", "io.test.unknown.app")


def test_agents_share_id_and_keep_separate_push_transports():
    android = _device("agents_android", "fcm", "io.linnex.agents.app")
    assert product_catalog().select(MESSAGE, [IOS, ANDROID, AGENTS, android], None) == [AGENTS, android]


@pytest.mark.parametrize("service,products,expected", [
    ("flows", None, {"web", "agents", "android", "legacy"}),
    ("networkle", None, {"web", "ios", "android", "legacy"}),
    ("networkle", ("agents",), {"agents"}),
    ("networkle", ("agents", "web"), {"agents", "web"}),
    ("flows", ("*",), {"web", "ios", "agents", "android", "legacy"}),
    ("flows", (), set[str]()),
    ("flows", ("missing",), set[str]()),
])
def test_product_selection_by_transport(
    service: str, products: tuple[str, ...] | None, expected: set[str],
) -> None:
    devices = [WEB, IOS, AGENTS, ANDROID, LEGACY, UNKNOWN]
    message = replace(MESSAGE, service=service, products=products)
    selected = product_catalog().select(message, devices, "linnex")
    assert {s.push_subscription_id for s in selected} == expected


def test_new_product_routes_only_its_kind_without_changing_the_engine():
    product = MobileProduct(
        ios="io.test.tasks", android="io.test.tasks",
        push=ProductPush(routes=["flows/task_completed"], provider="other"),
    )
    catalog = ProductCatalog({"tasks": product, "linnex": product_catalog().products["linnex"]})
    tasks = _device("tasks", "apns", product.ios)
    assert catalog.select(MESSAGE, [IOS, tasks], None) == [tasks]
    assert catalog.select(replace(MESSAGE, kind="system"), [IOS, tasks], None) == [IOS]
    with pytest.raises(ValueError, match="Duplicate apns"):
        _ = ProductCatalog({"new": product, "other": product})


def test_separate_provider_uses_own_topics_and_never_inherits_default_key():
    product = MobileProduct(
        ios="io.test.other", android="io.test.other",
        push=ProductPush(routes=["*"], provider="other"),
    )
    catalog = ProductCatalog({**product_catalog().products, "other": product})
    push = PushConfig(
        apns_team_id="team", apns_key_id="key", apns_private_key="pem",
        apns_bundle_id="io.linnex.app",
    )
    with pytest.raises(ValueError, match="native_providers.other"):
        _ = build_push_channels(BaseSettings(push=push), catalog)
    push.native_providers["other"] = NativePushProvider(
        apns_team_id="second", apns_key_id="second", apns_private_key="second",
    )
    channels = build_push_channels(BaseSettings(push=push), catalog)
    device = _device("other", "apns", product.ios)
    default = channels.channel_for(IOS)
    other = channels.channel_for(device)
    assert isinstance(default, ApnsPushService)
    assert isinstance(other, ApnsPushService)
    assert default.topic_for(AGENTS) == "io.linnex.agents.app"
    assert default.topic_for(device) is None
    assert other.topic_for(device) == "io.test.other"
    assert other.topic_for(AGENTS) is None
    assert channels.channel_for(UNKNOWN) is None


def test_notification_binds_the_native_route_to_the_delivery_recipient() -> None:
    path = "/flows/returns/session/42?tab=log#result"
    notification = Notification(
        type=NotificationType.TASK_COMPLETED, service="flows", title="Готово", message="Открыть", action_url=path,
        data={"company_id": "wrong", "recipient_id": "other", "secret": "private"},
    )
    for recipient in ("alice", "bob"):
        message = PushMessage.from_notification("evt", notification, company_id="shop", recipient_id=recipient)
        expected = {
            "event_id": "evt", "tag": "evt", "url": path, "priority": "normal", "service": "flows",
            "kind": NotificationType.TASK_COMPLETED.value, "company_id": "shop", "recipient_id": recipient,
        }
        assert message.native_metadata() == expected
        assert message.apns_payload() == {
            **expected, "aps": {"alert": {"title": "Готово", "body": "Открыть"}, "sound": "default"},
        }
        assert not {"company_id", "recipient_id", "secret"}.intersection(message.web_payload())
