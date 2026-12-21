import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider, ProviderType


def browser_payload() -> dict:
    return {
        "name": "entra",
        "type": "browser",
        "isDefault": True,
        "brokerUrl": "https://gw.example.test/broker",
        "issuer": "https://login.example.test/tenant/v2.0",
        "clientId": "cli-app",
        "scope": "openid profile email",
    }


def gateway_app_payload() -> dict:
    return {"name": "esteira", "type": "gateway_app", "brokerUrl": "https://gw.example.test/broker/app"}


def test_browser_provider_is_supported():
    provider = AuthProvider(**browser_payload())
    assert provider.supported_type is ProviderType.BROWSER
    assert provider.isDefault is True


def test_gateway_app_provider_needs_no_oidc_fields():
    provider = AuthProvider(**gateway_app_payload())
    assert provider.supported_type is ProviderType.GATEWAY_APP
    assert provider.isDefault is False
    assert provider.issuer is None and provider.clientId is None and provider.scope is None


def test_unknown_type_is_kept_but_not_supported():
    provider = AuthProvider(**{**gateway_app_payload(), "type": "client_credentials"})
    assert provider.type == "client_credentials"
    assert provider.supported_type is None


@pytest.mark.parametrize("field", ["name", "type", "brokerUrl"])
@pytest.mark.parametrize("blank", ["", "   ", None])
def test_required_text_fields(field, blank):
    with pytest.raises(ValidationError):
        AuthProvider(**{**gateway_app_payload(), field: blank})


def test_text_fields_are_stripped():
    provider = AuthProvider(**{**gateway_app_payload(), "name": "  esteira  "})
    assert provider.name == "esteira"


@pytest.mark.parametrize(
    "overrides",
    [
        {"issuer": None},
        {"issuer": "http://login.example.test"},
        {"clientId": ""},
        {"scope": None},
        {"scope": "profile email"},
        {"scope": "openidx"},
    ],
)
def test_browser_provider_requires_https_issuer_client_id_and_openid_scope(overrides):
    with pytest.raises(ValidationError):
        AuthProvider(**{**browser_payload(), **overrides})


def test_provider_is_frozen():
    provider = AuthProvider(**gateway_app_payload())
    with pytest.raises(ValidationError):
        provider.name = "outro"
