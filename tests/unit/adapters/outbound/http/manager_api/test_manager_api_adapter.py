import json
from pathlib import Path

import pytest
from unittest.mock import patch
from apiops_orchestrator.adapters.outbound.http.manager_api.manager_api_adapter import (
    ManagerApiAdapter,
    _translate_completeness,
)
from apiops_orchestrator.domain.ports.manager_api_port import (
    ManagerApiGovernanceBlockedError,
    ManagerApiResponseTooLargeError,
    ManagerApiTransportRejectedError,
    ManagerApiTransportUnavailableError,
    ManagerApiUnexpectedResponseError,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import (
    HttpClient4xxError,
    HttpClientServerError,
)

FIXTURES_DIR = Path(__file__).parents[5] / "fixtures"


def load_completeness_fixture() -> dict:
    return json.loads((FIXTURES_DIR / "completeness_bean_payload.json").read_text(encoding="utf-8"))

MOCK_PATH = "apiops_orchestrator.infrastructure.utils.http_client.HttpClient.request"

@pytest.fixture
def host():
    return "http://urltest.com"


def test_get_api_calls_retry_util_correctly(host):
    token = "password123"
    adapter = ManagerApiAdapter(token=token, base_path="/api-manager/api/v3/", max_retries=3,
                                host=host)
    expected_response = {"id": 123, "status": "ok"}

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = expected_response
        result = adapter.get_api_by_id(123)

        assert result.to_wire() == expected_response
        mock_request.assert_called_once_with(
            method="GET",
            url="http://urltest.com/api-manager/api/v3/apis/123",
            headers={"Authorization": "Bearer password123", "Content-Type": "application/json"},
            max_retries=3
        )


def test_get_api_translates_a_4xx_into_the_port_signal(host):
    adapter = ManagerApiAdapter(
        token="token",
        base_path="/base/",
        max_retries=1,
        host=host
    )
    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=401, title="Unauthorized", detail="Authentication required"
        )

        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            adapter.get_api_by_id(123)

        assert excinfo.value.status_code == 401


def test_channel_header_goes_with_the_bearer(host):
    adapter = ManagerApiAdapter(
        host=host, token="t", base_path="/api-manager/api/v3/", max_retries=3, consumer_client_id="cli-channel"
    )
    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = {"id": 123, "status": "ok"}
        adapter.get_api_by_id(123)
        assert mock_request.call_args.kwargs["headers"] == {
            "Authorization": "Bearer t",
            "Content-Type": "application/json",
            "client_id": "cli-channel",
        }


def test_broker_url_with_trailing_slash_is_joined_once():
    adapter = ManagerApiAdapter(
        host="https://gw.example.com/cli-2/broker/v1/", token="t", base_path="/api-manager/api/v3/", max_retries=3
    )
    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = {"id": 123, "status": "ok"}
        adapter.get_api_by_id(123)
        assert mock_request.call_args.kwargs["url"] == (
            "https://gw.example.com/cli-2/broker/v1/api-manager/api/v3/apis/123"
        )

def test_get_custom_interceptor_by_id_success(host):
    adapter = ManagerApiAdapter(token="password123", base_path="/api-manager/api/v3/", max_retries=3,
                                host=host)
    api_response = {"id": "8", "name": "test-interceptor", "script": "ok"}

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = api_response
        result = adapter.get_custom_interceptor_by_id(8)

        assert result == api_response

def test_get_api_by_id_with_param_success(host):
    adapter = ManagerApiAdapter(token="token123", base_path="/api-manager/api/v3/", max_retries=3,
                                host=host)
    api_id = 456
    expected_response = {"id": api_id, "name": "API 456"}

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = expected_response
        result = adapter.get_api_by_id(api_id=api_id)

        assert result.to_wire() == expected_response
        mock_request.assert_called_once_with(
            method="GET",
            url=f"http://urltest.com/api-manager/api/v3/apis/{api_id}",
            headers={"Authorization": "Bearer token123", "Content-Type": "application/json"},
            max_retries=3
        )


# ---------------------------------------------------------------------------
# Catalogo api-finder (fonte da listagem) — sondas r5 ancoradas
# ---------------------------------------------------------------------------

def test_list_catalog_apis_hits_finder_with_params_and_reads_count(host):
    adapter = ManagerApiAdapter(
        token="tok", base_path="/api-manager/api/v3/", max_retries=3,
        host=host,
    )

    with patch(MOCK_PATH) as mock_req:
        mock_req.return_value = ([{"apiId": 1}], {"count": "108"})

        page = adapter.list_catalog_apis(limit=95)

        assert page.total == 108
        assert len(page.rows) == 1 and page.rows[0].id == 1  # tipado (D4)
        mock_req.assert_called_once_with(
            method="GET",
            url="http://urltest.com/api-finder/api/v3/apis",
            headers={"Authorization": "Bearer tok", "Content-Type": "application/json"},
            max_retries=3,
            return_headers=True,
            params={
                "_limit": "95",
                "_offset": "0",
                "orderBy": "apiId",
                "sort": "asc",
                "onlyMyContextApi": "false",
            },
        )


def test_list_catalog_apis_default_orders_by_api_id_asc(host):
    adapter = ManagerApiAdapter(
        token="tok", base_path="/api-manager/api/v3/", max_retries=3,
        host=host,
    )

    with patch(MOCK_PATH) as mock_req:
        mock_req.return_value = ([], {"count": "0"})

        adapter.list_catalog_apis(limit=1)

        params = mock_req.call_args.kwargs["params"]
        assert params["orderBy"] == "apiId" and params["sort"] == "asc"


def test_list_catalog_apis_degrades_total_without_count_header(host):
    adapter = ManagerApiAdapter(
        token="tok", base_path="/api-manager/api/v3/", max_retries=3,
        host=host,
    )

    with patch(MOCK_PATH) as mock_req:
        mock_req.return_value = ([{"apiId": 7}], {})

        page = adapter.list_catalog_apis(limit=1)

        assert page.total == -1  # sem header: degrada, comando segue
        assert len(page.rows) == 1 and page.rows[0].id == 7


def test_list_catalog_apis_non_list_payload_normalizes_to_empty(host):
    adapter = ManagerApiAdapter(
        token="tok", base_path="/api-manager/api/v3/", max_retries=3,
        host=host,
    )

    with patch(MOCK_PATH) as mock_req:
        mock_req.return_value = ({"result": "failure"}, {"count": "1"})

        page = adapter.list_catalog_apis(limit=1)

        assert page.rows == []


def test_list_catalog_apis_hits_finder_with_window_defaults(host):
    adapter = ManagerApiAdapter(
        token="tok", base_path="/api-manager/api/v3/", max_retries=3,
        host=host,
    )

    with patch(MOCK_PATH) as mock_req:
        mock_req.return_value = ([], {"count": "0"})

        adapter.list_catalog_apis(limit=1)

        params = mock_req.call_args.kwargs["params"]
        assert params["_limit"] == "1" and params["orderBy"] == "apiId"


def _make_adapter(host):
    return ManagerApiAdapter(
        token="token123", base_path="/api-manager/api/v3/", max_retries=3,
        host=host,
    )


# ---------------------------------------------------------------------------
# Completeness por revisão
# ---------------------------------------------------------------------------

def test_get_revision_completeness_hits_manager_endpoint_with_fixture_payload(host):
    adapter = _make_adapter(host)
    bean = load_completeness_fixture()

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = bean
        reading = adapter.get_revision_completeness(5513)

        assert type(reading).__name__ == "CatalogRevisionCompleteness"
        assert reading.score == 85.0
        assert reading.suggestions == bean["suggestions"]
        mock_request.assert_called_once_with(
            method="GET",
            url="http://urltest.com/api-manager/api/v3/revisions/5513/completeness",
            headers={"Authorization": "Bearer token123", "Content-Type": "application/json"},
            max_retries=3,
        )


def test_translate_completeness_discards_blank_suggestions():
    raw = {
        "completenessScore": 142.0,
        "suggestions": ["dica real", "   ", None, "segunda dica"],
    }

    reading = _translate_completeness(raw)

    assert reading.score == 142.0  # model é honesto: sanitizar é trabalho do render
    assert reading.suggestions == ["dica real", "segunda dica"]


def test_translate_completeness_anomalous_wire_degrades_to_zero(monkeypatch=None):
    reading = _translate_completeness({"completenessScore": "not-a-number", "suggestions": None})

    assert reading.score == 0.0
    assert reading.suggestions == []

    empty = _translate_completeness(None)
    assert empty.score == 0.0 and empty.suggestions == []


def test_get_revision_completeness_4xx_raises_transport_rejected_signal(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=404, title="Not Found", detail="revision 5513 not found"
        )

        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            adapter.get_revision_completeness(5513)

        assert excinfo.value.status_code == 404


def test_get_revision_completeness_exhausted_5xx_raises_transport_unavailable_signal(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClientServerError("Bad Gateway: upstream exploded")

        with pytest.raises(ManagerApiTransportUnavailableError):
            adapter.get_revision_completeness(5513)

def test_list_catalog_apis_sends_offset_for_paging(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = ([], {"count": "127"})

        adapter.list_catalog_apis(limit=25, offset=50, query="pagamentos")

        params = mock_request.call_args.kwargs["params"]
        assert params["_limit"] == "25"
        assert params["_offset"] == "50"
        assert "pagamentos" in params["customSearch"]


def test_413_raises_response_too_large_signal_still_a_rejection(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=413,
            title="BACKEND_RESPONSE_TOO_LARGE",
            detail="Backend response was too large to process safely",
            code="BACKEND_RESPONSE_TOO_LARGE",
            request_id="143ba864-1f30",
        )

        with pytest.raises(ManagerApiResponseTooLargeError) as excinfo:
            adapter.list_catalog_apis(limit=127)

    assert isinstance(excinfo.value, ManagerApiTransportRejectedError)
    assert excinfo.value.status_code == 413
    assert excinfo.value.code == "BACKEND_RESPONSE_TOO_LARGE"
    assert excinfo.value.request_id == "143ba864-1f30"


def test_rejection_diagnostics_are_logged_at_info_without_token(host, caplog):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=400, title="Bad Request", detail="x",
            code="INVALID_QUERY", request_id="req-42",
        )
        with caplog.at_level("INFO"):
            with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
                adapter.list_catalog_apis(limit=1)

    assert not isinstance(excinfo.value, ManagerApiResponseTooLargeError)
    records = [r for r in caplog.records if "manager_api.transport.rejected" in r.getMessage()]
    assert records and all(r.levelname == "INFO" for r in records)
    message = records[0].getMessage()
    assert "status_code=400" in message and "code=INVALID_QUERY" in message
    assert "request_id=req-42" in message
    assert "token123" not in caplog.text


# --- Envelope de erro da plataforma (V-23 §1) --------------------------------

# Corpo real do 412 (caderno de testes, T03): o motivo vem num JSON dentro de string.
GOVERNANCE_412_BODY = {
    "result": "failure",
    "errors": [{
        "type": "INVALID",
        "message": '{"timestamp":1792068778625,"status":412,"error":"PRECONDITION_FAILED",'
                   '"messages":["API must contain attribute My new"],'
                   '"path":"/api-governance/api/v3/workflows/500/validate"}',
    }],
    "status": 412,
}


def test_governance_412_becomes_governance_signal_with_workflow_and_raw(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=412, title="failure", detail="x", body=GOVERNANCE_412_BODY
        )
        with pytest.raises(ManagerApiGovernanceBlockedError) as excinfo:
            adapter.update_revision(9161, {"api": {}})

    signal = excinfo.value
    assert isinstance(signal, ManagerApiTransportRejectedError)
    assert signal.workflow_id == 500
    assert signal.messages == ["API must contain attribute My new"]
    assert signal.raw == GOVERNANCE_412_BODY


def test_412_without_governance_path_stays_a_plain_rejection(host):
    adapter = _make_adapter(host)
    body = {"errors": [{"message": "revision is locked"}]}

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=412, title="x", detail="x", body=body
        )
        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            adapter.update_revision(9161, {})

    assert not isinstance(excinfo.value, ManagerApiGovernanceBlockedError)
    assert excinfo.value.messages == ["revision is locked"]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"code": "BACKEND_RESPONSE_TOO_LARGE", "message": "too large"}, ["too large"]),
        ({"errors": [{"message": "Invalid basePath"}]}, ["Invalid basePath"]),
        ({"errors": [{"message": "{broken json"}]}, ["{broken json"]),
        ({"messages": ["a", "a", " b "]}, ["a", "b"]),
        (None, []),
        ("plain text body", []),
    ],
)
def test_platform_messages_unwraps_envelope_defensively(host, body, expected):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=400, title="x", detail="x", body=body
        )
        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            adapter.update_revision(9161, {})

    assert excinfo.value.messages == expected


# ---------------------------------------------------------------------------
# Deploy
# ---------------------------------------------------------------------------


def test_deploy_revision_posta_o_corpo_da_ui_e_devolve_o_id(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = {"id": 267}
        deployment_id = adapter.deploy_revision(7, 9327)

    assert deployment_id == 267
    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "POST"
    assert kwargs["url"] == "http://urltest.com/api-manager/api/v3/deployments"
    assert kwargs["json"] == {"environmentId": 7, "revisionId": 9327, "status": "DEPLOYED"}


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (
            400,
            {"result": "failure", "errors": [{"path": "environment", "type": "INVALID",
             "message": "Environment Variable '$backend' have not found"}], "status": 400},
            ["Environment Variable '$backend' have not found"],
        ),
        (
            404,
            {"result": "failure", "errors": [{"path": "environment", "type": "INVALID",
             "message": "Environment not found."}], "status": 404},
            ["Environment not found."],
        ),
    ],
)
def test_deploy_revision_recusa_carrega_a_mensagem_da_plataforma(
    host, status, body, expected
):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(
            status_code=status, title="x", detail="x", body=body
        )
        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            adapter.deploy_revision(7, 9327)

    assert excinfo.value.status_code == status
    assert excinfo.value.messages == expected


def test_deploy_revision_5xx_esgotado_vira_indisponivel(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClientServerError("Internal Server Error")
        with pytest.raises(ManagerApiTransportUnavailableError):
            adapter.deploy_revision(7, None)


def test_get_revision_swagger_reads_the_revision_swagger(host):
    adapter = _make_adapter(host)
    swagger = {"openapi": "3.0.0", "paths": {}}

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = swagger
        assert adapter.get_revision_swagger(9554) == swagger

    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "GET"
    assert kwargs["url"] == "http://urltest.com/api-manager/api/v3/revisions/9554/swagger"


def test_get_revision_swagger_outside_json_is_an_unexpected_response(host):
    adapter = _make_adapter(host)

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = "openapi: 3.0.0"
        with pytest.raises(ManagerApiUnexpectedResponseError):
            adapter.get_revision_swagger(9554)


def test_update_revision_swagger_puts_the_whole_document(host):
    adapter = _make_adapter(host)
    document = {"openapi": "3.0.0", "paths": {"/t": {}}}

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = {"result": "success"}
        adapter.update_revision_swagger(9554, document)

    kwargs = mock_request.call_args.kwargs
    assert kwargs["method"] == "PUT"
    assert kwargs["url"] == "http://urltest.com/api-manager/api/v3/revisions/9554/swagger"
    assert kwargs["json"] == document


def test_update_revision_swagger_rejection_carries_the_platform_reasons(host):
    adapter = _make_adapter(host)
    body = {"result": "failure", "errors": [{"message": "Invalid swagger"}], "status": 400}

    with patch(MOCK_PATH) as mock_request:
        mock_request.side_effect = HttpClient4xxError(status_code=400, title="x", detail="x", body=body)
        with pytest.raises(ManagerApiTransportRejectedError) as excinfo:
            adapter.update_revision_swagger(9554, {})

    assert excinfo.value.messages == ["Invalid swagger"]


def test_list_custom_interceptors_returns_catalog_models(host):
    adapter = ManagerApiAdapter(token="t", base_path="/api-manager/api/v3/", max_retries=3,
                                host=host)
    wire = [
        {"id": 32, "name": "Release Notes", "script": "//release", "abort": False, "tags": ["APIOps"]},
        {"id": 33, "name": "CyberArk", "script": "//auth"},
    ]

    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = wire
        result = adapter.list_custom_interceptors()

    assert [(c.id, c.name) for c in result] == [(32, "Release Notes"), (33, "CyberArk")]
    assert [c.to_wire() for c in result] == wire
    assert mock_request.call_args.kwargs["url"] == "http://urltest.com/api-manager/api/v3/custom-interceptors"


def test_list_custom_interceptors_rejects_non_list(host):
    adapter = ManagerApiAdapter(token="t", base_path="/api-manager/api/v3/", max_retries=3,
                                host=host)
    with patch(MOCK_PATH) as mock_request:
        mock_request.return_value = {"message": "x"}
        with pytest.raises(ManagerApiUnexpectedResponseError):
            adapter.list_custom_interceptors()
