from unittest.mock import patch

import pytest
from requests.exceptions import ConnectionError as RequestsConnectionError

from apiops_orchestrator.adapters.outbound.http.manager_broker.user_identity_adapter import (
    UserIdentityAdapter,
)
from apiops_orchestrator.domain.ports.user_identity_port import (
    UserIdentityRejectedError,
    UserIdentityUnavailableError,
    UserIdentityUnexpectedResponseError,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import (
    HttpClient4xxError,
    HttpClientServerError,
)

MOCK_PATH = "apiops_orchestrator.infrastructure.utils.http_client.HttpClient.request"
BROKER = "https://gw.example.test/cli-2/broker/v1/"
TOKEN = "QUJDREVG"
ME_WIRE = {
    "user_name": "ana.souza",
    "user_email": "ana@company.test",
    "user_groups": ["APIOps", "Dev"],
    "roles": ["Developer"],
    "operations": [{"method": "GET", "path": "/apis"}],
}


def rejected(status: int, body=None) -> HttpClient4xxError:
    return HttpClient4xxError(status_code=status, title="Client Error", detail="", url="u", body=body)


@patch(MOCK_PATH)
def test_whoami_calls_me_with_bearer_and_client_id(mock_request):
    mock_request.return_value = ME_WIRE
    identity = UserIdentityAdapter(consumer_client_id="cli-channel").whoami(BROKER, TOKEN)

    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "GET"
    assert kwargs["url"] == "https://gw.example.test/cli-2/broker/v1/me"
    assert kwargs["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert kwargs["headers"]["client_id"] == "cli-channel"
    assert kwargs["max_retries"] == 3
    assert (identity.name, identity.email, identity.groups) == ("ana.souza", "ana@company.test", ["APIOps", "Dev"])


@patch(MOCK_PATH)
def test_whoami_without_client_id_sends_no_header(mock_request):
    mock_request.return_value = {**ME_WIRE, "user_groups": []}
    identity = UserIdentityAdapter().whoami(BROKER, TOKEN)
    assert "client_id" not in mock_request.call_args.kwargs["headers"]
    assert identity.groups == []


@patch(MOCK_PATH)
def test_missing_groups_read_as_empty(mock_request):
    mock_request.return_value = {"user_name": "svc", "user_email": "svc@company.test"}
    assert UserIdentityAdapter().whoami(BROKER, TOKEN).groups == []


@pytest.mark.parametrize(
    "body",
    [{}, {"user_name": "x"}, {"user_name": "", "user_email": "e@c.test"}, [], "text", {**ME_WIRE, "user_groups": "APIOps"}],
)
@patch(MOCK_PATH)
def test_identity_outside_the_contract(mock_request, body):
    mock_request.return_value = body
    with pytest.raises(UserIdentityUnexpectedResponseError):
        UserIdentityAdapter().whoami(BROKER, TOKEN)


@patch(MOCK_PATH)
def test_401_carries_the_broker_envelope(mock_request):
    mock_request.side_effect = rejected(401, {"error": "invalid_token", "description": "Token expirado."})
    with pytest.raises(UserIdentityRejectedError) as excinfo:
        UserIdentityAdapter().whoami(BROKER, TOKEN)
    assert excinfo.value.status_code == 401
    assert (excinfo.value.error, excinfo.value.description) == ("invalid_token", "Token expirado.")


@patch(MOCK_PATH)
def test_403_without_envelope(mock_request):
    mock_request.side_effect = rejected(403, None)
    with pytest.raises(UserIdentityRejectedError) as excinfo:
        UserIdentityAdapter().whoami(BROKER, TOKEN)
    assert excinfo.value.status_code == 403
    assert excinfo.value.description is None


@pytest.mark.parametrize(
    "failure", [HttpClientServerError("Failed after 3 retries, with 502 status"), RequestsConnectionError("boom")]
)
@patch(MOCK_PATH)
def test_5xx_and_network_failures_are_unavailable(mock_request, failure):
    mock_request.side_effect = failure
    with pytest.raises(UserIdentityUnavailableError):
        UserIdentityAdapter().whoami(BROKER, TOKEN)


@patch(MOCK_PATH)
def test_token_never_reaches_signals_or_logs(mock_request, caplog):
    mock_request.side_effect = rejected(401, {"error": "invalid_token", "description": "Token expirado."})
    with caplog.at_level("INFO"):
        with pytest.raises(UserIdentityRejectedError) as excinfo:
            UserIdentityAdapter().whoami(BROKER, TOKEN)
    assert TOKEN not in str(excinfo.value)
    assert TOKEN not in caplog.text
    assert "Token expirado." not in caplog.text
