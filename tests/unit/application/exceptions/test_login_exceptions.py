import inspect
import re

import pytest

from apiops_orchestrator.application.exceptions import login_exceptions as m
from apiops_orchestrator.domain.ports.browser_authorization_port import AuthorizationUnavailability

CATEGORIES = {
    m.LoginError,
    m.AuthenticationRejectedError,
    m.AuthenticationUnavailableError,
    m.LoginProtocolError,
}

SAMPLES = [
    (m.LoginNotConfiguredError(["AUTH_HOST", "AUTH_LOGIN_PATH"]), 1),
    (m.NoDefaultProviderError(), 2),
    (m.ProviderNotOfferedError("corp"), 2),
    (m.UnsupportedProviderError("esteira", "gateway_app"), 1),
    (m.BrowserLoginUnsupportedError(), 1),
    (m.CredentialNotFoundError(), 2),
    (m.ManagerUnreachableError(), 1),
    *[(m.BrowserAuthorizationUnavailableError(reason), 1) for reason in AuthorizationUnavailability],
    (m.LoginRefusedError(), 3),
    (m.LoginRefusedError("Unknown client"), 3),
    (m.IdentityProviderRefusedError(), 3),
    (m.IdentityProviderRefusedError("Cancelado"), 3),
    (m.UnexpectedResponseError(), 4),
    (m.IdTokenMismatchError(), 4),
    (m.IssuerMismatchError(), 4),
    (m.CallbackMismatchError(), 4),
    (m.BrokerUntrustedError(), 4),
    (m.BrokerMissingError(), 1),
    (m.FallbackBrokerNotHttpsError(), 1),
    (m.SessionPersistenceError(), 5),
]


def _sample_id(value):
    return type(value).__name__ if isinstance(value, Exception) else str(value)


@pytest.mark.parametrize("exc, exit_code", SAMPLES, ids=_sample_id)
def test_text_states_the_fact_without_commands_or_internal_components(exc, exit_code):
    text = exc.message
    assert str(exc) == text
    assert exc.exit_code == exit_code
    assert text.endswith(".") or getattr(exc, "description", None)
    assert "`" not in text and "sen " not in text
    assert "auth api" not in text.lower() and "broker" not in text.lower()
    assert not re.search(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b", text), "no setting names"
    assert "https" not in text and "issuer" not in text and "token" not in text


def test_every_failure_is_sampled():
    failures = {
        cls
        for _, cls in inspect.getmembers(m, inspect.isclass)
        if issubclass(cls, m.LoginError) and cls not in CATEGORIES
    }
    assert failures == {type(exc) for exc, _ in SAMPLES}


def test_semantic_arguments_are_kept():
    assert m.ProviderNotOfferedError("corp").provider_name == "corp"
    assert m.LoginNotConfiguredError(["AUTH_HOST"]).missing_keys == ["AUTH_HOST"]
    unsupported = m.UnsupportedProviderError("esteira", "gateway_app")
    assert (unsupported.provider_name, unsupported.provider_type) == ("esteira", "gateway_app")
    port = AuthorizationUnavailability.PORT
    assert m.BrowserAuthorizationUnavailableError(port).reason is port
    assert m.LoginRefusedError("x").description == "x"


def test_descriptions_are_appended_to_the_refusal():
    assert m.LoginRefusedError().message == "Login recusado."
    assert m.LoginRefusedError("Unknown client").message == "Login recusado: Unknown client"
    assert m.IdentityProviderRefusedError("Cancelado").message == (
        "O provedor de identidade recusou o login: Cancelado"
    )


def test_unavailability_text_differs_per_reason():
    texts = m.BrowserAuthorizationUnavailableError.TEXTS
    assert set(texts) == set(AuthorizationUnavailability)
    assert len(set(texts.values())) == len(texts)


def test_categories_keep_the_generic_constructor():
    assert m.LoginError("x", exit_code=9).exit_code == 9
    assert m.AuthenticationRejectedError("x").exit_code == 3
    assert m.SessionPersistenceError("custom").message == "custom"
    assert m.CredentialNotFoundError("custom").message == "custom"
