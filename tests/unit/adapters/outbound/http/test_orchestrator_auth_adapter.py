from unittest.mock import patch

import pytest
from requests.exceptions import ConnectionError as RequestsConnectionError

from apiops_orchestrator.adapters.outbound.http.orchestrator_auth_api.orchestrator_auth_adapter import (
    OrchestratorAuthAdapter,
    build_login_url,
    build_providers_url,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    AuthEndpointNotConfiguredError,
    AuthTransportRejectedError,
    AuthTransportUnavailableError,
    AuthUnexpectedResponseError,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import (
    HttpClient4xxError,
    HttpClientServerError,
)

MOCK_PATH = "apiops_orchestrator.infrastructure.utils.http_client.HttpClient.request"
HOST = "https://auth.example.com"
LOGIN_PATH = "/cli-2/orq-auth/v1/oauth2/token"
BROKER = "https://auth.example.com/cli-2/broker/v1"

BROWSER_WIRE = {
    "name": "entra",
    "type": "browser",
    "default": True,
    "broker_url": BROKER,
    "issuer": "https://login.example.test/tenant/v2.0",
    "client_id": "idp-app",
    "scope": "openid profile email",
}
APP_WIRE = {"name": "esteira", "type": "gateway_app", "default": False, "broker_url": BROKER + "/app"}
TOKEN_WIRE = {
    "access_token": "QUJDREVG",
    "token_type": "Bearer",
    "expires_in": 3600,
    "provider": "entra",
    "refresh_token": "UkVGUkVTSA",
    "id_token": "aGVhZGVy.cGF5bG9hZA.c2ln",
    "scope": "openid profile email",
    "broker_url": BROKER,
}


def browser_provider() -> AuthProvider:
    return AuthProvider(
        name="entra",
        type="browser",
        isDefault=True,
        brokerUrl=BROKER,
        issuer="https://login.example.test/tenant/v2.0",
        clientId="idp-app",
        scope="openid profile email",
    )


def app_provider() -> AuthProvider:
    return AuthProvider(name="esteira", type="gateway_app", brokerUrl=BROKER + "/app")


def grant() -> AuthorizationCodeGrant:
    return AuthorizationCodeGrant(
        code="c0d3", codeVerifier="v" * 43, redirectUri="http://127.0.0.1:5000/callback", nonce="n0nce"
    )


def make_adapter(**overrides) -> OrchestratorAuthAdapter:
    options = dict(
        auth_host=HOST, login_path=LOGIN_PATH, providers_path=None, consumer_client_id="cli-channel", max_retries=3
    )
    options.update(overrides)
    return OrchestratorAuthAdapter(**options)


def rejected(status: int, body=None) -> HttpClient4xxError:
    return HttpClient4xxError(status_code=status, title="Client Error", detail="", url="u", body=body)


# --- URLs --------------------------------------------------------------------


def test_login_url_joins_host_and_path():
    assert build_login_url(HOST + "/", LOGIN_PATH) == HOST + LOGIN_PATH


@pytest.mark.parametrize(
    "host, path, missing",
    [(None, LOGIN_PATH, "AUTH_HOST"), ("  ", LOGIN_PATH, "AUTH_HOST"), (HOST, None, "AUTH_LOGIN_PATH"), (HOST, " ", "AUTH_LOGIN_PATH")],
)
def test_login_url_names_the_missing_key(host, path, missing):
    with pytest.raises(AuthEndpointNotConfiguredError) as excinfo:
        build_login_url(host, path)
    assert excinfo.value.missing_keys == [missing]


def test_providers_url_is_derived_from_the_token_path():
    assert build_providers_url(HOST, LOGIN_PATH) == HOST + "/cli-2/orq-auth/v1/providers"


def test_providers_url_override_wins():
    assert build_providers_url(HOST, LOGIN_PATH, "/other/providers") == HOST + "/other/providers"


def test_providers_url_requires_override_for_unusual_token_path():
    with pytest.raises(AuthEndpointNotConfiguredError) as excinfo:
        build_providers_url(HOST, "/custom/token")
    assert excinfo.value.missing_keys == ["AUTH_PROVIDERS_PATH"]


# --- providers ---------------------------------------------------------------


@patch(MOCK_PATH)
def test_default_provider_query(mock_request):
    mock_request.return_value = {"providers": [BROWSER_WIRE]}
    providers = make_adapter().providers(default_only=True)

    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "GET"
    assert kwargs["url"] == HOST + "/cli-2/orq-auth/v1/providers"
    assert kwargs["params"] == {"default": "true"}
    assert kwargs["headers"]["client_id"] == "cli-channel"
    assert "json" not in kwargs and "data" not in kwargs
    assert len(providers) == 1
    provider = providers[0]
    assert (provider.name, provider.type, provider.isDefault, provider.brokerUrl) == ("entra", "browser", True, BROKER)
    assert (provider.issuer, provider.clientId, provider.scope) == (
        BROWSER_WIRE["issuer"],
        "idp-app",
        "openid profile email",
    )


@patch(MOCK_PATH)
def test_named_provider_query_ignores_the_default_flag(mock_request):
    mock_request.return_value = {"providers": [APP_WIRE]}
    providers = make_adapter().providers(name="esteira", default_only=True)
    assert mock_request.call_args.kwargs["params"] == {"name": "esteira"}
    assert providers[0].type == "gateway_app"
    assert providers[0].isDefault is False


@patch(MOCK_PATH)
def test_unfiltered_query_sends_no_params_and_no_client_id_when_absent(mock_request):
    mock_request.return_value = {"providers": []}
    assert make_adapter(consumer_client_id=None).providers() == []
    kwargs = mock_request.call_args.kwargs
    assert kwargs["params"] is None
    assert "client_id" not in kwargs["headers"]


@patch(MOCK_PATH)
def test_unknown_provider_type_is_returned_as_is(mock_request):
    mock_request.return_value = {"providers": [{**APP_WIRE, "type": "client_credentials"}]}
    assert make_adapter().providers(name="x")[0].supported_type is None


@pytest.mark.parametrize("body", [{}, {"providers": None}, {"providers": "entra"}, [], "text"])
@patch(MOCK_PATH)
def test_providers_outside_the_contract(mock_request, body):
    mock_request.return_value = body
    with pytest.raises(AuthUnexpectedResponseError):
        make_adapter().providers(default_only=True)


@pytest.mark.parametrize(
    "item", [{**BROWSER_WIRE, "issuer": None}, {**APP_WIRE, "broker_url": None}, {**APP_WIRE, "name": ""}, "entra"]
)
@patch(MOCK_PATH)
def test_invalid_provider_item(mock_request, item):
    mock_request.return_value = {"providers": [item]}
    with pytest.raises(AuthUnexpectedResponseError):
        make_adapter().providers(default_only=True)


def test_providers_configuration_guard_runs_before_the_network():
    with patch(MOCK_PATH) as mock_request:
        with pytest.raises(AuthEndpointNotConfiguredError):
            make_adapter(auth_host=None).providers(default_only=True)
        mock_request.assert_not_called()


# --- grants ------------------------------------------------------------------


@patch(MOCK_PATH)
def test_authorization_code_grant_is_a_form_post(mock_request):
    mock_request.return_value = TOKEN_WIRE
    token = make_adapter().grant_authorization_code(browser_provider(), grant())

    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "POST"
    assert kwargs["url"] == HOST + LOGIN_PATH
    assert kwargs["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    assert kwargs["headers"]["client_id"] == "cli-channel"
    assert "Authorization" not in kwargs["headers"]
    assert kwargs["data"] == {
        "grant_type": "authorization_code",
        "provider": "entra",
        "code": "c0d3",
        "code_verifier": "v" * 43,
        "redirect_uri": "http://127.0.0.1:5000/callback",
    }
    assert "nonce" not in kwargs["data"]
    assert "json" not in kwargs
    assert token.accessToken == "QUJDREVG"
    assert token.refreshToken == "UkVGUkVTSA"
    assert token.idToken == TOKEN_WIRE["id_token"]
    assert token.scope == "openid profile email"
    assert token.brokerUrl == BROKER
    assert token.expiresIn == 3600


@patch(MOCK_PATH)
def test_refresh_grant_is_a_form_post(mock_request):
    mock_request.return_value = {k: v for k, v in TOKEN_WIRE.items() if k not in ("id_token", "refresh_token")}
    token = make_adapter().grant_refresh_token(browser_provider(), refresh_token="UkVGUkVTSA")
    assert mock_request.call_args.kwargs["data"] == {
        "grant_type": "refresh_token",
        "provider": "entra",
        "refresh_token": "UkVGUkVTSA",
    }
    assert token.refreshToken is None
    assert token.idToken is None


APP_CREDENTIAL = "QmFzZTY0OmJsb2I="


@patch(MOCK_PATH)
def test_client_credentials_grant_sends_the_basic_intact_and_the_form(mock_request):
    wire = {k: v for k, v in TOKEN_WIRE.items() if k not in ("id_token", "refresh_token")}
    mock_request.return_value = {**wire, "provider": "esteira", "broker_url": BROKER + "/app"}

    token = make_adapter().grant_client_credentials(app_provider(), APP_CREDENTIAL)

    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "POST"
    assert kwargs["url"] == HOST + LOGIN_PATH
    assert kwargs["headers"]["Authorization"] == "Basic " + APP_CREDENTIAL
    assert kwargs["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    assert kwargs["headers"]["client_id"] == "cli-channel"
    assert kwargs["data"] == {"grant_type": "client_credentials", "provider": "esteira"}
    assert "json" not in kwargs
    assert token.brokerUrl == BROKER + "/app"
    assert token.refreshToken is None and token.idToken is None


@patch(MOCK_PATH)
def test_client_credentials_refusal_carries_the_envelope_and_never_the_credential(mock_request, caplog):
    mock_request.side_effect = rejected(401, {"error": "invalid_client", "description": "Unknown client"})

    with caplog.at_level("DEBUG"):
        with pytest.raises(AuthTransportRejectedError) as excinfo:
            make_adapter().grant_client_credentials(app_provider(), APP_CREDENTIAL)

    assert (excinfo.value.status_code, excinfo.value.error) == (401, "invalid_client")
    assert excinfo.value.description == "Unknown client"
    assert APP_CREDENTIAL not in caplog.text and APP_CREDENTIAL not in str(excinfo.value)


@pytest.mark.parametrize(
    "body",
    [
        {**TOKEN_WIRE, "token_type": "Basic"},
        {**TOKEN_WIRE, "access_token": ""},
        {**TOKEN_WIRE, "expires_in": 0},
        {**TOKEN_WIRE, "provider": "other"},
        [],
        "text",
        {},
    ],
)
@patch(MOCK_PATH)
def test_token_outside_the_contract(mock_request, body):
    mock_request.return_value = body
    with pytest.raises(AuthUnexpectedResponseError):
        make_adapter().grant_refresh_token(browser_provider(), "r")


@patch(MOCK_PATH)
def test_token_without_provider_echo_is_accepted(mock_request):
    mock_request.return_value = {k: v for k, v in TOKEN_WIRE.items() if k != "provider"}
    assert make_adapter().grant_refresh_token(browser_provider(), "r").accessToken == "QUJDREVG"


# --- failures ----------------------------------------------------------------


@patch(MOCK_PATH)
def test_4xx_with_oauth_envelope_carries_error_and_description(mock_request):
    mock_request.side_effect = rejected(400, {"error": "invalid_grant", "description": "Código expirado."})
    with pytest.raises(AuthTransportRejectedError) as excinfo:
        make_adapter().grant_refresh_token(browser_provider(), "r")
    assert excinfo.value.status_code == 400
    assert excinfo.value.error == "invalid_grant"
    assert excinfo.value.description == "Código expirado."


@patch(MOCK_PATH)
def test_4xx_with_rfc6749_envelope_is_read_too(mock_request):
    mock_request.side_effect = rejected(401, {"error": "invalid_client", "error_description": "Unknown client"})
    with pytest.raises(AuthTransportRejectedError) as excinfo:
        make_adapter().providers(default_only=True)
    assert (excinfo.value.error, excinfo.value.description) == ("invalid_client", "Unknown client")


@patch(MOCK_PATH)
def test_4xx_without_envelope_has_no_error_fields(mock_request):
    mock_request.side_effect = rejected(404, "not here")
    with pytest.raises(AuthTransportRejectedError) as excinfo:
        make_adapter().providers(default_only=True)
    assert (excinfo.value.error, excinfo.value.description) == (None, None)


@patch(MOCK_PATH)
def test_5xx_becomes_unavailable(mock_request):
    mock_request.side_effect = HttpClientServerError("Failed after 3 retries, with 503 status")
    with pytest.raises(AuthTransportUnavailableError):
        make_adapter().providers(default_only=True)


@patch(MOCK_PATH)
def test_network_failure_becomes_unavailable(mock_request):
    mock_request.side_effect = RequestsConnectionError("boom")
    with pytest.raises(AuthTransportUnavailableError):
        make_adapter().grant_refresh_token(browser_provider(), "r")


@patch(MOCK_PATH)
def test_signals_never_carry_the_wire_values(mock_request, caplog):
    mock_request.return_value = {**TOKEN_WIRE, "token_type": "Basic"}
    with caplog.at_level("INFO"):
        with pytest.raises(AuthUnexpectedResponseError) as excinfo:
            make_adapter().grant_refresh_token(browser_provider(), "r")
    assert TOKEN_WIRE["access_token"] not in str(excinfo.value)
    assert TOKEN_WIRE["access_token"] not in caplog.text
    assert "tokenType" in caplog.text
