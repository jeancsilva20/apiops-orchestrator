import logging
import threading
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from requests.exceptions import ConnectionError as RequestsConnectionError

from apiops_orchestrator.adapters.outbound.oidc.browser_authorization_adapter import (
    BrowserAuthorizationAdapter,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.ports.browser_authorization_port import (
    AuthorizationRefusal,
    AuthorizationRejectedError,
    AuthorizationUnavailability,
    AuthorizationUnavailableError,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import HttpClientServerError

MOCK_PATH = "apiops_orchestrator.infrastructure.utils.http_client.HttpClient.request"
ISSUER = "https://login.example.test/tenant/v2.0"
AUTHORIZE = "https://login.example.test/tenant/oauth2/v2.0/authorize"
DISCOVERY = {"issuer": ISSUER, "authorization_endpoint": AUTHORIZE, "token_endpoint": ISSUER + "/token"}


def provider(**overrides) -> AuthProvider:
    data = dict(
        name="entra",
        type="browser",
        isDefault=True,
        brokerUrl="https://gw.example.test/broker",
        issuer=ISSUER,
        clientId="idp-app",
        scope="openid profile email",
    )
    data.update(overrides)
    return AuthProvider(**data)


class FakeBrowser:
    """Stands in for the person and the IdP: reads the URL and answers the redirect."""

    def __init__(self, answer=None, state=None, headers=None, path=None):
        self.answer = answer or (lambda query: {"code": "c0d3", "state": query["state"]})
        self.state = state
        self.headers = headers
        self.path = path
        self.urls = []
        self.threads = []

    def __call__(self, url: str) -> bool:
        self.urls.append(url)
        query = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        redirect = query["redirect_uri"]
        if self.path:
            redirect = redirect.rsplit("/", 1)[0] + self.path
        params = self.answer(query)
        if self.state is not None:
            params["state"] = self.state

        def redirect_back():
            try:
                requests.get(redirect, params=params, headers=self.headers, timeout=5)
            except requests.RequestException:
                pass

        thread = threading.Thread(target=redirect_back, daemon=True)
        self.threads.append(thread)
        thread.start()
        return True


def make_adapter(browser, timeout=5.0):
    seen = []
    adapter = BrowserAuthorizationAdapter(on_authorization_url=seen.append, timeout_seconds=timeout, open_browser=browser)
    return adapter, seen


@patch(MOCK_PATH)
def test_successful_login_returns_the_grant(mock_request):
    mock_request.return_value = DISCOVERY
    browser = FakeBrowser()
    adapter, seen = make_adapter(browser)

    grant = adapter.authorize(provider())

    assert grant.code == "c0d3"
    assert grant.redirectUri.startswith("http://127.0.0.1:")
    assert grant.redirectUri.endswith("/callback")
    assert len(grant.codeVerifier) >= 43 and grant.nonce
    assert seen == browser.urls
    url = urlsplit(browser.urls[0])
    assert f"{url.scheme}://{url.netloc}{url.path}" == AUTHORIZE
    query = {key: values[0] for key, values in parse_qs(url.query).items()}
    assert query["client_id"] == "idp-app"
    assert query["scope"] == "openid profile email"
    assert query["code_challenge_method"] == "S256"
    assert query["redirect_uri"] == grant.redirectUri
    assert query["nonce"] == grant.nonce
    discovery_call = mock_request.call_args.kwargs
    assert discovery_call["url"] == ISSUER + "/.well-known/openid-configuration"
    assert discovery_call["max_retries"] == 1


@patch(MOCK_PATH)
def test_idp_error_is_a_rejection_with_its_description(mock_request):
    mock_request.return_value = DISCOVERY
    browser = FakeBrowser(
        answer=lambda q: {"error": "access_denied", "error_description": "Cancelado", "state": q["state"]}
    )
    adapter, _ = make_adapter(browser)
    with pytest.raises(AuthorizationRejectedError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationRefusal.ERROR
    assert excinfo.value.description == "Cancelado"


@patch(MOCK_PATH)
def test_state_mismatch_is_a_rejection(mock_request):
    mock_request.return_value = DISCOVERY
    adapter, _ = make_adapter(FakeBrowser(state="forged"))
    with pytest.raises(AuthorizationRejectedError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationRefusal.STATE


@patch(MOCK_PATH)
def test_issuer_mismatch_rejects_before_any_browser(mock_request):
    mock_request.return_value = {**DISCOVERY, "issuer": "https://other.example.test/v2.0"}
    browser = FakeBrowser()
    adapter, seen = make_adapter(browser)
    with pytest.raises(AuthorizationRejectedError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationRefusal.ISSUER
    assert browser.urls == [] and seen == []


@pytest.mark.parametrize("failure", [HttpClientServerError("down"), RequestsConnectionError("boom")])
@patch(MOCK_PATH)
def test_discovery_unreachable_is_unavailable(mock_request, failure):
    mock_request.side_effect = failure
    adapter, _ = make_adapter(FakeBrowser())
    with pytest.raises(AuthorizationUnavailableError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationUnavailability.DISCOVERY


@pytest.mark.parametrize(
    "document",
    ["text", {"issuer": ISSUER}, {"issuer": ISSUER, "authorization_endpoint": "http://plain.example.test/authorize"}],
)
@patch(MOCK_PATH)
def test_discovery_outside_the_contract_is_unavailable(mock_request, document):
    mock_request.return_value = document
    adapter, _ = make_adapter(FakeBrowser())
    with pytest.raises(AuthorizationUnavailableError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationUnavailability.DISCOVERY


@patch(MOCK_PATH)
def test_timeout_without_callback_is_unavailable(mock_request):
    mock_request.return_value = DISCOVERY
    adapter, seen = make_adapter(lambda url: False, timeout=0.3)
    with pytest.raises(AuthorizationUnavailableError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationUnavailability.TIMEOUT
    assert len(seen) == 1


@patch(MOCK_PATH)
def test_requests_on_other_paths_or_hosts_are_ignored(mock_request):
    mock_request.return_value = DISCOVERY
    decoys = [FakeBrowser(path="/other"), FakeBrowser(headers={"Host": "evil.example.test:1"})]
    real = FakeBrowser()

    def browser(url):
        for decoy in decoys:
            decoy(url)
        for decoy in decoys:
            for thread in decoy.threads:
                thread.join(timeout=5)
        return real(url)

    adapter, _ = make_adapter(browser)
    assert adapter.authorize(provider()).code == "c0d3"


@patch(MOCK_PATH)
def test_incomplete_callbacks_keep_the_server_waiting(mock_request):
    mock_request.return_value = DISCOVERY
    probe = FakeBrowser(answer=lambda q: {"state": q["state"]})
    real = FakeBrowser()

    def browser(url):
        probe(url)
        for thread in probe.threads:
            thread.join(timeout=5)
        return real(url)

    adapter, _ = make_adapter(browser)
    assert adapter.authorize(provider()).code == "c0d3"


def test_non_browser_provider_is_refused_without_network():
    with patch(MOCK_PATH) as mock_request:
        adapter, _ = make_adapter(FakeBrowser())
        with pytest.raises(AuthorizationUnavailableError) as excinfo:
            adapter.authorize(provider(type="gateway_app", issuer=None, clientId=None, scope=None))
        assert excinfo.value.reason is AuthorizationUnavailability.PROVIDER
        mock_request.assert_not_called()


@patch(MOCK_PATH)
def test_nothing_secret_reaches_the_logs(mock_request, caplog):
    mock_request.return_value = DISCOVERY
    browser = FakeBrowser()
    adapter, _ = make_adapter(browser)
    with caplog.at_level(logging.DEBUG):
        grant = adapter.authorize(provider())
    own_logs = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("apiops_orchestrator"))
    for secret in (grant.code, grant.codeVerifier, grant.nonce, browser.urls[0]):
        assert secret not in own_logs


@patch(MOCK_PATH)
def test_no_loopback_port_is_unavailable(mock_request, monkeypatch):
    import apiops_orchestrator.adapters.outbound.oidc.browser_authorization_adapter as module

    mock_request.return_value = DISCOVERY

    def refuse(*_, **__):
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(module, "HTTPServer", refuse)
    adapter, _ = make_adapter(FakeBrowser())
    with pytest.raises(AuthorizationUnavailableError) as excinfo:
        adapter.authorize(provider())
    assert excinfo.value.reason is AuthorizationUnavailability.PORT
