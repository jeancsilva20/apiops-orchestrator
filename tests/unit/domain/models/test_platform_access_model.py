import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.platform_access_model import PlatformAccess

BROKER = "https://auth.example.com/cli-2/broker/v1"


def test_carries_broker_token_and_channel():
    access = PlatformAccess(baseUrl=BROKER, accessToken="QUJD", consumerClientId="cli-channel")
    assert (access.baseUrl, access.accessToken, access.consumerClientId) == (BROKER, "QUJD", "cli-channel")


def test_channel_is_optional():
    assert PlatformAccess(baseUrl=BROKER, accessToken="QUJD").consumerClientId is None


@pytest.mark.parametrize("field", ["baseUrl", "accessToken"])
def test_blank_values_are_refused(field):
    data = {"baseUrl": BROKER, "accessToken": "QUJD", field: "   "}
    with pytest.raises(ValidationError):
        PlatformAccess(**data)


def test_is_frozen():
    access = PlatformAccess(baseUrl=BROKER, accessToken="QUJD")
    with pytest.raises(ValidationError):
        access.accessToken = "other"  # type: ignore[misc]


def test_repr_masks_the_token_but_not_the_broker_or_the_channel():
    text = repr(PlatformAccess(baseUrl=BROKER, accessToken="QUJD", consumerClientId="cli-channel"))
    assert "QUJD" not in text
    assert "***" in text
    assert BROKER in text and "cli-channel" in text
