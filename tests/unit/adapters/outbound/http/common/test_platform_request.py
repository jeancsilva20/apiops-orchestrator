from unittest.mock import patch

import pytest

from apiops_orchestrator.adapters.outbound.http.common.platform_request import (
    bearer_headers,
    broker_description,
    platform_request,
)
from apiops_orchestrator.domain.ports.manager_api_port import ManagerApiTransportRejectedError
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import HttpClient4xxError

REQUEST = "apiops_orchestrator.adapters.outbound.http.common.platform_request.HttpClient.request"


def test_bearer_headers_without_channel():
    assert bearer_headers("t0k3n") == {
        "Authorization": "Bearer t0k3n",
        "Content-Type": "application/json",
    }


def test_bearer_headers_with_channel():
    assert bearer_headers("t0k3n", "cli-channel") == {
        "Authorization": "Bearer t0k3n",
        "Content-Type": "application/json",
        "client_id": "cli-channel",
    }


@pytest.mark.parametrize("empty", [None, ""])
def test_blank_channel_sends_no_header(empty):
    assert "client_id" not in bearer_headers("t0k3n", empty)


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"error": "access_denied", "description": "Grupo sem permissão de escrita."}, "Grupo sem permissão de escrita."),
        ({"error": "invalid_token", "error_description": "expired"}, "expired"),
        ({"error": "access_denied"}, None),
        ({"errors": [{"message": "{\"messages\": [\"nome duplicado\"]}"}]}, None),
        ({"result": "failure", "message": "In order to use this resource you must have Governance module enabled."}, None),
        ("texto", None),
        (None, None),
    ],
)
def test_broker_description_reads_only_the_broker_envelope(body, expected):
    assert broker_description(body) == expected


def _rejected(status: int, body) -> HttpClient4xxError:
    return HttpClient4xxError(status, "Forbidden", "refused", code="ERR", request_id="req-1", body=body)


def test_rejection_carries_the_broker_description():
    body = {"error": "access_denied", "description": "Grupo sem permissão de escrita."}
    with patch(REQUEST, side_effect=_rejected(403, body)):
        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            platform_request("GET", "https://broker/x", headers={}, max_retries=1, log_prefix="t")
    assert excinfo.value.status_code == 403
    assert excinfo.value.description == "Grupo sem permissão de escrita."
    assert excinfo.value.messages == []


def test_rejection_keeps_the_manager_messages_without_a_description():
    body = {"errors": [{"message": "{\"messages\": [\"nome duplicado\"], \"path\": \"/apis\"}"}]}
    with patch(REQUEST, side_effect=_rejected(422, body)):
        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            platform_request("GET", "https://broker/x", headers={}, max_retries=1, log_prefix="t")
    assert excinfo.value.messages == ["nome duplicado"]
    assert excinfo.value.description is None
