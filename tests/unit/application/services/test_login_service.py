import base64
import json
import logging
from typing import List, Optional

import pytest

from apiops_orchestrator.application.exceptions.login_exceptions import (
    AuthenticationRejectedError,
    AuthenticationUnavailableError,
    BrokerMissingError,
    BrokerUntrustedError,
    BrowserAuthorizationUnavailableError,
    BrowserLoginUnsupportedError,
    CallbackMismatchError,
    CredentialNotFoundError,
    FallbackBrokerNotHttpsError,
    IdentityProviderRefusedError,
    IdTokenMismatchError,
    IssuerMismatchError,
    LoginError,
    LoginNotConfiguredError,
    LoginProtocolError,
    LoginRefusedError,
    ManagerUnreachableError,
    NoDefaultProviderError,
    ProviderNotOfferedError,
    SessionPersistenceError,
    UnexpectedResponseError,
    UnsupportedProviderError,
)
from apiops_orchestrator.application.services.login_service import LoginService
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.domain.ports.browser_authorization_port import (
    AuthorizationRefusal,
    AuthorizationRejectedError,
    AuthorizationUnavailability,
    AuthorizationUnavailableError,
    BrowserAuthorizationPort,
)
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    AuthEndpointNotConfiguredError,
    AuthTransportRejectedError,
    AuthTransportUnavailableError,
    AuthUnexpectedResponseError,
    OrchestratorAuthPort,
)
from apiops_orchestrator.domain.ports.session_store_port import SessionStoreError, SessionStorePort
from apiops_orchestrator.domain.ports.user_identity_port import (
    UserIdentityPort,
    UserIdentityRejectedError,
    UserIdentityUnavailableError,
    UserIdentityUnexpectedResponseError,
)

AUTH_HOST = "https://auth.example.com"
BROKER = "https://auth.example.com/cli-2/broker/v1"
ISSUER = "https://login.example.test/tenant/v2.0"
CLIENT_ID = "idp-app"
ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
CODE = "c0d3"
VERIFIER = "v" * 43
NONCE = "n0nce"
UNREACHABLE = "Erro de comunicação com o Manager. Avise o administrador."
UNEXPECTED = "Falha na autenticação."


def browser_provider(**overrides) -> AuthProvider:
    data = dict(
        name="entra",
        type="browser",
        isDefault=True,
        brokerUrl=BROKER,
        issuer=ISSUER,
        clientId=CLIENT_ID,
        scope="openid profile email",
    )
    data.update(overrides)
    return AuthProvider(**data)


def app_provider(**overrides) -> AuthProvider:
    data = dict(name="esteira", type="gateway_app", brokerUrl=BROKER + "/app")
    data.update(overrides)
    return AuthProvider(**data)


def grant() -> AuthorizationCodeGrant:
    return AuthorizationCodeGrant(
        code=CODE, codeVerifier=VERIFIER, redirectUri="http://127.0.0.1:5000/callback", nonce=NONCE
    )


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).rstrip(b"=").decode("ascii")


def id_token(**claims) -> str:
    payload = {"iss": ISSUER, "aud": CLIENT_ID, "nonce": NONCE, **claims}
    return _b64url('{"alg":"none"}') + "." + _b64url(json.dumps(payload)) + ".sig"


def token(**overrides) -> IssuedToken:
    data = dict(
        accessToken=ACCESS,
        tokenType="Bearer",
        expiresIn=3600,
        scope="openid profile",
        refreshToken=REFRESH,
        brokerUrl=BROKER,
    )
    data.update(overrides)
    return IssuedToken(**data)


def identity() -> UserIdentity:
    return UserIdentity(name="ana", email="ana@company.test", groups=["APIOps"])


class FakeAuth(OrchestratorAuthPort):
    def __init__(self, providers=None, token_result=None, providers_error=None, grant_error=None):
        self.providers_result = providers if providers is not None else [browser_provider()]
        self.token_result = token_result or token()
        self.providers_error = providers_error
        self.grant_error = grant_error
        self.providers_calls: List[tuple] = []
        self.grants: List[tuple] = []
        self.credentials: List[tuple] = []

    def providers(self, name: Optional[str] = None, default_only: bool = False):
        self.providers_calls.append((name, default_only))
        if self.providers_error is not None:
            raise self.providers_error
        return list(self.providers_result)

    def grant_authorization_code(self, provider, grant):
        self.grants.append((provider.name, grant))
        if self.grant_error is not None:
            raise self.grant_error
        return self.token_result

    def grant_client_credentials(self, provider, credential_b64):
        self.credentials.append((provider.name, credential_b64))
        if self.grant_error is not None:
            raise self.grant_error
        return self.token_result

    def grant_refresh_token(self, provider, refresh_token):
        raise AssertionError("refresh is not part of login")


class FakeBrowser(BrowserAuthorizationPort):
    def __init__(self, error=None):
        self.error = error
        self.calls: List[str] = []

    def authorize(self, provider):
        self.calls.append(provider.name)
        if self.error is not None:
            raise self.error
        return grant()


class FakeIdentity(UserIdentityPort):
    def __init__(self, error=None):
        self.error = error
        self.calls: List[tuple] = []

    def whoami(self, broker_url, access_token):
        self.calls.append((broker_url, access_token))
        if self.error is not None:
            raise self.error
        return identity()


class FakeStore(SessionStorePort):
    def __init__(self, save_error=None, clear_error=None):
        self.save_error = save_error
        self.clear_error = clear_error
        self.saved: List[LoginSession] = []
        self.cleared = 0

    def save(self, session):
        if self.save_error is not None:
            raise self.save_error
        self.saved.append(session)

    def load(self, now=None, include_expired=False):
        return self.saved[-1] if self.saved else None

    def clear(self):
        self.cleared += 1
        if self.clear_error is not None:
            raise self.clear_error


class Deps:
    def __init__(self, auth=None, browser=None, identity_port=None, store=None, with_browser=True, **options):
        self.auth = auth or FakeAuth()
        self.browser = browser or FakeBrowser()
        self.identity = identity_port or FakeIdentity()
        self.store = store or FakeStore()
        settings = dict(fallback_broker_url=None, auth_host=AUTH_HOST)
        settings.update(options)
        self.service = LoginService(
            self.auth,
            self.identity,
            self.store,
            self.browser if with_browser else None,
            **settings,
        )


def rejected(status: int, error: str, description: Optional[str]) -> AuthTransportRejectedError:
    return AuthTransportRejectedError(status, error=error, description=description)


def not_configured(key: str) -> AuthEndpointNotConfiguredError:
    return AuthEndpointNotConfiguredError([key], f"{key} missing")


# --- happy path --------------------------------------------------------------


def test_default_provider_runs_the_whole_browser_login():
    deps = Deps()

    session = deps.service.login()

    assert deps.auth.providers_calls == [(None, True)]
    assert deps.browser.calls == ["entra"]
    assert deps.auth.grants == [("entra", grant())]
    assert deps.identity.calls == [(BROKER, ACCESS)]
    assert deps.store.saved == [session]
    assert deps.store.cleared == 0
    assert session.provider == browser_provider()
    assert session.token.accessToken == ACCESS
    assert session.identity == identity()
    assert session.brokerUrl == BROKER


@pytest.mark.parametrize("name, expected", [("corp", ("corp", False)), ("  corp ", ("corp", False)), ("  ", (None, True)), (None, (None, True))])
def test_provider_name_decides_the_providers_query(name, expected):
    deps = Deps()
    deps.service.login(provider_name=name)
    assert deps.auth.providers_calls == [expected]


def test_valid_id_token_is_accepted():
    deps = Deps(auth=FakeAuth(token_result=token(idToken=id_token())))
    assert deps.service.login().token.idToken == id_token()


# --- provider choice (before anything is attempted: the session is kept) -----


def test_no_default_provider():
    deps = Deps(auth=FakeAuth(providers=[]))
    with pytest.raises(NoDefaultProviderError) as excinfo:
        deps.service.login()
    assert excinfo.value.message == "Não há provedor de login padrão."
    assert excinfo.value.exit_code == 2
    assert deps.browser.calls == [] and deps.store.cleared == 0


def test_named_provider_not_offered():
    deps = Deps(auth=FakeAuth(providers=[]))
    with pytest.raises(ProviderNotOfferedError) as excinfo:
        deps.service.login("corp")
    assert excinfo.value.provider_name == "corp"
    assert excinfo.value.exit_code == 2
    assert excinfo.value.message == "Provedor 'corp' não está disponível."
    assert deps.browser.calls == [] and deps.store.cleared == 0


def test_more_than_one_provider_is_a_protocol_error():
    deps = Deps(auth=FakeAuth(providers=[browser_provider(), app_provider()]))
    with pytest.raises(UnexpectedResponseError) as excinfo:
        deps.service.login()
    assert isinstance(excinfo.value, LoginProtocolError)
    assert deps.store.cleared == 0


@pytest.mark.parametrize(
    "provider, fragment",
    [
        (app_provider(name="legacy", type="client_credentials"), "O provedor 'legacy' não é suportado nesta versão."),
        (app_provider(name="saml", type="saml"), "O provedor 'saml' não é suportado nesta versão."),
    ],
)
def test_unsupported_provider_types_are_named_in_the_refusal(provider, fragment, caplog):
    deps = Deps(auth=FakeAuth(providers=[provider]))
    with caplog.at_level(logging.ERROR):
        with pytest.raises(UnsupportedProviderError) as excinfo:
            deps.service.login()
    assert excinfo.value.message == fragment
    assert (excinfo.value.provider_name, excinfo.value.provider_type) == (provider.name, provider.type)
    assert f"auth.login.provider_unsupported type={provider.type}" in caplog.text
    assert deps.browser.calls == [] and deps.store.cleared == 0


def test_missing_settings_go_to_the_log_not_to_the_message(caplog):
    deps = Deps(auth=FakeAuth(providers_error=not_configured("AUTH_PROVIDERS_PATH")))
    with caplog.at_level(logging.ERROR):
        with pytest.raises(LoginNotConfiguredError) as excinfo:
            deps.service.login()
    assert excinfo.value.missing_keys == ["AUTH_PROVIDERS_PATH"]
    assert "AUTH_PROVIDERS_PATH" not in excinfo.value.message
    assert "auth.login.not_configured keys=AUTH_PROVIDERS_PATH" in caplog.text


def test_browser_missing_in_this_installation():
    deps = Deps(with_browser=False)
    with pytest.raises(BrowserLoginUnsupportedError):
        deps.service.login()
    assert deps.store.cleared == 0


@pytest.mark.parametrize(
    "failure, category, message",
    [
        (not_configured("AUTH_HOST"), LoginNotConfiguredError, "Configuração de login incompleta. Avise o administrador."),
        (rejected(401, "invalid_client", "Unknown client"), LoginRefusedError, "Login recusado: Unknown client"),
        (rejected(403, "forbidden", None), LoginRefusedError, "Login recusado."),
        (AuthTransportUnavailableError("down"), ManagerUnreachableError, UNREACHABLE),
        (AuthUnexpectedResponseError("odd"), UnexpectedResponseError, UNEXPECTED),
    ],
)
def test_providers_failures_map_to_categories_without_touching_the_session(failure, category, message):
    deps = Deps(auth=FakeAuth(providers_error=failure))
    with pytest.raises(category) as excinfo:
        deps.service.login()
    assert excinfo.value.message == message
    assert deps.store.cleared == 0


# --- browser flow failures (after the provider: the previous session goes) ---


@pytest.mark.parametrize(
    "refusal, category, message",
    [
        (AuthorizationRejectedError(AuthorizationRefusal.ERROR, "Cancelado"), IdentityProviderRefusedError, "O provedor de identidade recusou o login: Cancelado"),
        (AuthorizationRejectedError(AuthorizationRefusal.ERROR), IdentityProviderRefusedError, "O provedor de identidade recusou o login."),
        (AuthorizationRejectedError(AuthorizationRefusal.STATE), CallbackMismatchError, "Erro ao realizar login pelo navegador."),
        (AuthorizationRejectedError(AuthorizationRefusal.CODE), CallbackMismatchError, "Erro ao realizar login pelo navegador."),
        (AuthorizationRejectedError(AuthorizationRefusal.ISSUER), IssuerMismatchError, "O provedor de identidade não corresponde ao configurado."),
    ],
)
def test_browser_refusals_map_to_categories_and_clear_the_session(refusal, category, message):
    deps = Deps(browser=FakeBrowser(error=refusal))
    with pytest.raises(category) as excinfo:
        deps.service.login()
    assert excinfo.value.message == message
    assert deps.store.cleared == 1
    assert deps.auth.grants == []


def test_identity_provider_refusal_is_a_rejection_and_the_rest_a_protocol_failure():
    assert issubclass(IdentityProviderRefusedError, AuthenticationRejectedError)
    assert issubclass(CallbackMismatchError, LoginProtocolError)
    assert issubclass(IssuerMismatchError, LoginProtocolError)


@pytest.mark.parametrize("reason", list(AuthorizationUnavailability))
def test_browser_unavailability_keeps_the_reason_and_clears_the_session(reason):
    deps = Deps(browser=FakeBrowser(error=AuthorizationUnavailableError(reason)))
    with pytest.raises(BrowserAuthorizationUnavailableError) as excinfo:
        deps.service.login()
    assert excinfo.value.reason is reason
    assert isinstance(excinfo.value, AuthenticationUnavailableError)
    assert deps.store.cleared == 1


@pytest.mark.parametrize(
    "failure, category, message",
    [
        (rejected(400, "invalid_grant", "Código expirado."), LoginRefusedError, "Login recusado: Código expirado."),
        (AuthTransportUnavailableError("down"), ManagerUnreachableError, UNREACHABLE),
        (AuthUnexpectedResponseError("odd"), UnexpectedResponseError, UNEXPECTED),
        (not_configured("AUTH_LOGIN_PATH"), LoginNotConfiguredError, "Configuração de login incompleta. Avise o administrador."),
    ],
)
def test_token_exchange_failures_map_to_categories_and_clear_the_session(failure, category, message):
    deps = Deps(auth=FakeAuth(grant_error=failure))
    with pytest.raises(category) as excinfo:
        deps.service.login()
    assert excinfo.value.message == message
    assert deps.store.cleared == 1
    assert deps.identity.calls == []


@pytest.mark.parametrize(
    "claims, check",
    [
        ({"nonce": "other"}, "nonce"),
        ({"iss": "https://other.example.test"}, "iss"),
        ({"aud": "someone-else"}, "aud"),
        ({"aud": [CLIENT_ID, "other"], "azp": "other"}, "azp"),
    ],
)
def test_id_token_problems_fail_the_login_and_clear_the_session(claims, check, caplog):
    deps = Deps(auth=FakeAuth(token_result=token(idToken=id_token(**claims))))
    with caplog.at_level(logging.INFO):
        with pytest.raises(IdTokenMismatchError):
            deps.service.login()
    assert deps.store.cleared == 1
    assert deps.identity.calls == []
    assert f"checks={check}" in caplog.text


def test_malformed_id_token_is_a_protocol_error():
    deps = Deps(auth=FakeAuth(token_result=token(idToken="not-a-jwt")))
    with pytest.raises(IdTokenMismatchError):
        deps.service.login()
    assert deps.store.cleared == 1


# --- gateway app -------------------------------------------------------------

APP_CREDENTIAL = "QmFzZTY0OmJsb2I="


def test_app_provider_runs_the_client_credentials_login():
    app_token = token(refreshToken=None, idToken=None, brokerUrl=BROKER + "/app")
    deps = Deps(
        auth=FakeAuth(providers=[app_provider()], token_result=app_token), credential_b64=APP_CREDENTIAL
    )

    session = deps.service.login("esteira")

    assert deps.auth.providers_calls == [("esteira", False)]
    assert deps.auth.credentials == [("esteira", APP_CREDENTIAL)]
    assert deps.auth.grants == [] and deps.browser.calls == []
    assert deps.identity.calls == [(BROKER + "/app", ACCESS)]
    assert session.provider.type == "gateway_app"
    assert session.brokerUrl == BROKER + "/app"
    assert session.token.refreshToken is None
    assert deps.store.saved == [session]


@pytest.mark.parametrize("credential", [None, "", "   "])
def test_app_provider_without_credential_fails_before_the_token_and_keeps_the_session(credential, caplog):
    deps = Deps(auth=FakeAuth(providers=[app_provider()]), credential_b64=credential)

    with caplog.at_level(logging.ERROR):
        with pytest.raises(CredentialNotFoundError) as excinfo:
            deps.service.login("esteira")

    assert excinfo.value.exit_code == 2
    assert excinfo.value.message == "Credencial não encontrada."
    assert deps.auth.providers_calls == [("esteira", False)]
    assert deps.auth.credentials == [] and deps.identity.calls == []
    assert deps.store.cleared == 0 and deps.store.saved == []
    assert "auth.login.credential_missing" in caplog.text


def test_credential_is_ignored_by_a_browser_provider():
    deps = Deps(credential_b64=APP_CREDENTIAL)

    deps.service.login()

    assert deps.auth.credentials == []
    assert len(deps.auth.grants) == 1 and deps.browser.calls == ["entra"]


def test_app_token_refusal_shows_the_description_and_clears_the_session():
    refusal = rejected(401, "invalid_client", "Unknown client")
    deps = Deps(auth=FakeAuth(providers=[app_provider()], grant_error=refusal), credential_b64=APP_CREDENTIAL)

    with pytest.raises(LoginRefusedError) as excinfo:
        deps.service.login("esteira")

    assert excinfo.value.message == "Login recusado: Unknown client"
    assert deps.store.cleared == 1 and deps.store.saved == []


def test_the_app_credential_never_reaches_the_logs(caplog):
    deps = Deps(auth=FakeAuth(providers=[app_provider()]), credential_b64=APP_CREDENTIAL)

    with caplog.at_level(logging.DEBUG):
        deps.service.login("esteira")

    assert APP_CREDENTIAL not in caplog.text and ACCESS not in caplog.text


# --- broker resolution -------------------------------------------------------


def test_broker_from_the_token_wins_over_the_provider():
    deps = Deps(auth=FakeAuth(token_result=token(brokerUrl=BROKER + "/token")))
    session = deps.service.login()
    assert session.brokerUrl == BROKER + "/token"
    assert deps.identity.calls == [(BROKER + "/token", ACCESS)]


def test_broker_from_the_provider_when_the_token_has_none():
    deps = Deps(auth=FakeAuth(providers=[browser_provider(brokerUrl=BROKER + "/p")], token_result=token(brokerUrl=None)))
    assert deps.service.login().brokerUrl == BROKER + "/p"


@pytest.mark.parametrize("url", ["http://auth.example.com/broker", "https://other.example.com/broker", "https:///broker"])
def test_untrusted_broker_is_a_protocol_error_and_clears_the_session(url):
    deps = Deps(auth=FakeAuth(token_result=token(brokerUrl=url)))
    with pytest.raises(BrokerUntrustedError) as excinfo:
        deps.service.login()
    assert excinfo.value.exit_code == 4
    assert deps.store.cleared == 1
    assert deps.identity.calls == []


def _provider_without_broker() -> AuthProvider:
    return AuthProvider.model_construct(
        name="entra", type="browser", isDefault=True, brokerUrl=None, issuer=ISSUER, clientId=CLIENT_ID, scope="openid"
    )


def test_fallback_broker_is_used_when_nobody_informs_one():
    deps = Deps(
        auth=FakeAuth(providers=[_provider_without_broker()], token_result=token(brokerUrl=None)),
        fallback_broker_url="https://gw.example.com/broker",
    )
    assert deps.service.login().brokerUrl == "https://gw.example.com/broker"


def test_fallback_broker_must_be_https(caplog):
    deps = Deps(
        auth=FakeAuth(providers=[_provider_without_broker()], token_result=token(brokerUrl=None)),
        fallback_broker_url="http://gw.example.com/broker",
    )
    with caplog.at_level(logging.ERROR):
        with pytest.raises(FallbackBrokerNotHttpsError):
            deps.service.login()
    assert "auth.login.broker_fallback_not_https" in caplog.text
    assert deps.store.cleared == 1


def test_missing_broker_everywhere(caplog):
    deps = Deps(auth=FakeAuth(providers=[_provider_without_broker()], token_result=token(brokerUrl=None)))
    with caplog.at_level(logging.ERROR):
        with pytest.raises(BrokerMissingError):
            deps.service.login()
    assert "auth.login.broker_missing" in caplog.text
    assert deps.store.cleared == 1


def test_broker_problems_share_one_short_text_and_differ_in_exit_code():
    texts = {BrokerUntrustedError().message, BrokerMissingError().message, FallbackBrokerNotHttpsError().message}
    assert texts == {"Não foi possível estabelecer comunicação com o Manager. Avise o administrador."}
    assert (BrokerUntrustedError().exit_code, BrokerMissingError().exit_code) == (4, 1)


# --- identity and session ----------------------------------------------------


@pytest.mark.parametrize(
    "failure, category, message",
    [
        (UserIdentityRejectedError(401, "invalid_token", "Token expirado."), LoginRefusedError, "Login recusado: Token expirado."),
        (UserIdentityRejectedError(403), LoginRefusedError, "Login recusado."),
        (UserIdentityUnavailableError("down"), ManagerUnreachableError, UNREACHABLE),
        (UserIdentityUnexpectedResponseError("odd"), UnexpectedResponseError, UNEXPECTED),
    ],
)
def test_identity_failures_map_to_categories_and_clear_the_session(failure, category, message):
    deps = Deps(identity_port=FakeIdentity(error=failure))
    with pytest.raises(category) as excinfo:
        deps.service.login()
    assert excinfo.value.message == message
    assert deps.store.cleared == 1
    assert deps.store.saved == []


def test_persistence_failure_maps_to_category_5_and_clears_the_session():
    deps = Deps(store=FakeStore(save_error=SessionStoreError("disk full")))
    with pytest.raises(SessionPersistenceError) as excinfo:
        deps.service.login()
    assert excinfo.value.exit_code == 5
    assert "gravar a sessão local" in excinfo.value.message
    assert "disk full" not in excinfo.value.message
    assert deps.store.cleared == 1


def test_clear_failure_is_only_logged(caplog):
    store = FakeStore(clear_error=SessionStoreError("Não foi possível remover a sessão local."))
    deps = Deps(identity_port=FakeIdentity(error=UserIdentityUnavailableError("down")), store=store)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(AuthenticationUnavailableError):
            deps.service.login()
    assert "auth.login.previous_session_not_cleared" in caplog.text


def test_nothing_secret_reaches_the_logs(caplog):
    deps = Deps(auth=FakeAuth(token_result=token(idToken=id_token())))
    with caplog.at_level(logging.DEBUG):
        deps.service.login()
    assert "auth.login.success provider_type=browser" in caplog.text
    for secret in (ACCESS, REFRESH, CODE, VERIFIER, NONCE, id_token()):
        assert secret not in caplog.text


def test_the_service_carries_no_text_and_names_no_internal_component():
    import apiops_orchestrator.application.services.login_service as module

    assert not [name for name in dir(module) if name.endswith(("_MESSAGE", "_MESSAGES", "_TEMPLATE", "_PREFIX"))]
    deps = Deps(identity_port=FakeIdentity(error=UserIdentityUnavailableError("broker down")))
    with pytest.raises(LoginError) as excinfo:
        deps.service.login()
    assert "broker" not in excinfo.value.message.lower()
