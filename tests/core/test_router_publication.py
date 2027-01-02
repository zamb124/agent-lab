"""Configuration boundaries shared by the publisher and the HTTP control service."""

import base64

import pytest
from pydantic import SecretStr

from core.ai.router_publication import RoutePublisher
from core.ai.router_routes import RouterDeployment

_OFFER = SecretStr("o" * 32)
_PUBLICATION = SecretStr(base64.urlsafe_b64encode(b"p" * 32).decode("ascii"))


def _deployment(key: SecretStr, *, shared: bool) -> RouterDeployment:
    return RouterDeployment(
        service_token=key if shared else None, offer_key=None if shared else key,
        network="test", inference_project="test",
    )


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("offer", [_PUBLICATION, SecretStr("p" * 32)], ids=["encoded", "raw"])
def test_publication_material_cannot_sign_offers(shared: bool, offer: SecretStr) -> None:
    with pytest.raises(ValueError, match="must be distinct") as rejected:
        _ = RoutePublisher.configured(
            _deployment(offer, shared=shared), release="r1", secret=_PUBLICATION,
            identity_public_key="identity" if shared else None,
        )
    assert offer.get_secret_value() not in str(rejected.value)
    assert _PUBLICATION.get_secret_value() not in str(rejected.value)


@pytest.mark.parametrize("shared", [True, False])
def test_publisher_requires_a_pinned_and_consistent_mode(shared: bool) -> None:
    deployment = _deployment(_OFFER, shared=shared)
    identity = "identity" if shared else None
    publisher = RoutePublisher.configured(deployment, release="r1", secret=_PUBLICATION, identity_public_key=identity)
    assert publisher and publisher.readiness_proof("r1")
    with pytest.raises(ValueError, match="pinned release"):
        _ = RoutePublisher.configured(deployment, release=None, secret=_PUBLICATION, identity_public_key=identity)
    with pytest.raises(ValueError, match="Identity|control identity"):
        _ = RoutePublisher.configured(
            deployment, release="r1", secret=_PUBLICATION, identity_public_key=None if shared else "identity",
        )


def test_retired_control_cannot_start_without_publication() -> None:
    with pytest.raises(ValueError, match="Publisher-only"):
        _ = RoutePublisher.configured(
            _deployment(_OFFER, shared=False), release="r1", secret=None, identity_public_key=None,
        )
    assert RoutePublisher.configured(None, release=None, secret=None, identity_public_key=None) is None
    assert RoutePublisher.configured(
        _deployment(_OFFER, shared=True), release="r1", secret=None, identity_public_key="identity",
    ) is None
