from unittest.mock import MagicMock, call

import pytest

from apiops_orchestrator.adapters.outbound.http.manager_api.manager_api_adapter import (
    _translate_row,
)
from apiops_orchestrator.application.exceptions.completeness_exceptions import (
    CompletenessApiNotFound,
    CompletenessDenied,
    CompletenessError,
    CompletenessGovernanceUnavailable,
    CompletenessNotFound,
    CompletenessPlatformError,
    CompletenessUnauthorized,
)
from apiops_orchestrator.application.exceptions.manager_failure_messages import (
    INTERNAL_ERROR_MESSAGE,
    UNAVAILABLE_MESSAGE,
)
from apiops_orchestrator.application.services.completeness_service import (
    GATE_PERCENT_V1,
    CompletenessService,
)
from apiops_orchestrator.domain.models.catalog_revision_model import (
    CatalogRevisionCompleteness,
)
from apiops_orchestrator.domain.models.completeness_view import CompletenessView
from apiops_orchestrator.domain.models.governance_model import GovernanceAvailability
from apiops_orchestrator.domain.ports.governance_api_port import GovernanceApiPort
from apiops_orchestrator.domain.ports.manager_api_port import (
    ManagerApiPort,
    ManagerApiTransportRejectedError,
    ManagerApiTransportUnavailableError,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity

BROKER = "https://auth.example.com/cli-2/broker/v1"


def _browser_session(groups=None, name="isaac.machado") -> LoginSession:
    """A browser session of `name` in `groups` (APIOps by default)."""
    return LoginSession(
        provider=AuthProvider(
            name="entra", type="browser", isDefault=True, brokerUrl=BROKER,
            issuer="https://login.example.test/v2.0", clientId="idp-app", scope="openid",
        ),
        token=IssuedToken(accessToken="x", tokenType="Bearer", expiresIn=3600),
        identity=UserIdentity(
            name=name, email=f"{name}@example.com", groups=["APIOps"] if groups is None else list(groups)
        ),
        brokerUrl=BROKER,
    )


READING = CatalogRevisionCompleteness(
    score=85.0, suggestions=["primeira dica", "segunda dica", "terceira dica"]
)

IDENTITY_ROW = {
    "apiId": 375,
    "apiName": "Manager Training 1.0",
    "version": "1.0",
    "contextType": "ORGANIZATION",
    "owner": "trainer.sensedia",
    "revisions": [{"id": 5513, "revisionNumber": 3}],
}


@pytest.fixture
def port() -> MagicMock:
    return MagicMock(spec=ManagerApiPort)


def _governance(availability=GovernanceAvailability.ENABLED) -> MagicMock:
    governance = MagicMock(spec=GovernanceApiPort)
    governance.availability.return_value = availability
    return governance


def _entry():
    entry = _translate_row(IDENTITY_ROW)
    assert entry is not None
    return entry


def _sample_view(port: MagicMock) -> CompletenessView:
    port.get_revision_completeness.return_value = READING
    port.list_api_detail.return_value = _entry()
    return CompletenessService(port, _governance()).get_completeness(375, 5513)


class TestHappyPath:
    def test_returns_typed_usecase_response(self, port):
        view = _sample_view(port)

        assert isinstance(view, CompletenessView)
        assert view.schema == "apiops.sen-completeness/v1"
        assert view.revision_id == 5513
        assert view.revision_number == 3  # mapa id→número do frame (IDENTITY_ROW)
        assert view.score == 85.0
        assert view.gate_percent == GATE_PERCENT_V1
        assert [(s.index, s.text) for s in view.suggestions] == [
            (1, "primeira dica"),
            (2, "segunda dica"),
            (3, "terceira dica"),
        ]

    def test_document_projections_matches_v1_tree_and_no_ghosts(self, port):
        view = _sample_view(port)

        document = view.to_document()

        assert document["schema"] == "apiops.sen-completeness/v1"
        assert document["revision"] == {"managerId": 5513, "revisionNumber": 3}
        assert document["maturity"] == {"score": 85.0}
        assert document["gate"] == {"percent": 70.0}
        assert document["suggestions"] == [
            {"index": 1, "text": "primeira dica"},
            {"index": 2, "text": "segunda dica"},
            {"index": 3, "text": "terceira dica"},
        ]
        assert set(document.keys()) == {
            "schema", "generatedAt", "api", "revision",
            "maturity", "gate", "suggestions",
        }

    def test_unmapped_revision_id_yields_number_null_honestly(self, port):
        port.get_revision_completeness.return_value = READING
        port.list_api_detail.return_value = _entry()

        view = CompletenessService(port, _governance()).get_completeness(375, 9100)

        assert view.revision_id == 9100
        assert view.revision_number is None
        assert view.to_document()["revision"] == {
            "managerId": 9100, "revisionNumber": None
        }

    def test_identity_block_maps_strenum_context_as_plain_string(self, port):
        view = _sample_view(port)

        assert view.api.manager_id == 375
        assert view.api.name == "Manager Training 1.0"
        assert view.api.version == "1.0"
        assert view.api.context is not None
        assert view.api.context.type == "organization"  # StrEnum -> str puro
        assert view.api.context.owner == "trainer.sensedia"
    def test_document_echoes_identity_for_machine_channel(self, port):
        view = _sample_view(port)

        api = view.to_document()["api"]
        assert api == {
            "managerId": 375,
            "name": "Manager Training 1.0",
            "version": "1.0",
            "context": {
                "type": "organization", "groupName": None, "owner": "trainer.sensedia",
            },
        }

    def test_only_two_sources_are_contacted_no_ag_no_connect_catalog(self, port):
        _sample_view(port)

        assert port.method_calls == [
            call.get_revision_completeness(5513),
            call.list_api_detail(375),
        ]


class TestDegradableIdentity:
    def test_lookup_failure_yields_blind_identity_view(self, port):
        port.get_revision_completeness.return_value = READING
        port.list_api_detail.side_effect = RuntimeError("finder down")

        view = CompletenessService(port, _governance()).get_completeness(375, 5513)

        assert view.api.manager_id == 375
        assert view.api.name is None
        assert view.api.version is None
        assert view.api.context is None
        assert view.score == 85.0

    def test_blind_document_nulls_identiy_but_keeps_ids(self, port):
        port.get_revision_completeness.return_value = READING
        port.list_api_detail.side_effect = RuntimeError("finder down")

        document = CompletenessService(port, _governance()).get_completeness(375, 5513).to_document()

        assert document["api"] == {
            "managerId": 375, "name": None, "version": None, "context": None
        }
        assert document["revision"] == {"managerId": 5513, "revisionNumber": None}
        assert document["maturity"]["score"] == 85.0


class TestVisibilityMatrix:
    @staticmethod
    def _session(groups=None):
        return _browser_session(groups)

    @classmethod
    def _completeness(
        cls, port, identity_override: dict, revision_id=5513, with_session=True
    ) -> CompletenessView:
        port.get_revision_completeness.return_value = READING
        port.list_api_detail.return_value = _translate_row({**IDENTITY_ROW, **identity_override})
        session = cls._session() if with_session else None
        service = CompletenessService(port, _governance(), session=session)
        return service.get_completeness(375, revision_id)

    def test_dev_reads_the_api_before_the_completeness(self, port):
        view = self._completeness(port, {"contextType": "GROUP", "contextGroupName": "APIOps"})

        assert view.api.name == "Manager Training 1.0"
        assert port.method_calls == [
            call.list_api_detail(375),
            call.get_revision_completeness(5513),
        ]

    def test_group_owned_api_hidden_without_matching_group_is_not_found(self, port):
        with pytest.raises(CompletenessApiNotFound) as excinfo:
            self._completeness(port, {"contextType": "GROUP", "contextGroupName": "AnotherTeam"})

        assert str(excinfo.value) == "API 375 não encontrada ou sem permissão de acesso."
        port.get_revision_completeness.assert_not_called()

    def test_invisible_api_answers_like_a_missing_one(self, port):
        port.list_api_detail.return_value = None
        service = CompletenessService(port, _governance(), session=self._session())

        with pytest.raises(CompletenessApiNotFound) as missing:
            service.get_completeness(375, 5513)
        with pytest.raises(CompletenessApiNotFound) as invisible:
            self._completeness(port, {"contextType": "GROUP", "contextGroupName": "AnotherTeam"})

        assert str(invisible.value) == str(missing.value)
        port.get_revision_completeness.assert_not_called()

    def test_me_owned_api_visible_to_owner_session(self, port):
        view = self._completeness(port, {"contextType": "ME", "owner": "isaac.machado"})

        assert view.api.name == "Manager Training 1.0"
        assert view.api.context is not None and view.api.context.type == "me"

    def test_without_session_sees_regardless_of_context(self, port):
        view = self._completeness(
            port,
            {"contextType": "GROUP", "contextGroupName": "AnotherTeam"},
            with_session=False,
        )

        assert view.api.name == "Manager Training 1.0"

    def test_unknown_context_is_not_found(self, port):
        with pytest.raises(CompletenessApiNotFound):
            self._completeness(port, {"contextType": "UNKNOWN_CONTEXT"})

    def test_revision_of_another_api_is_not_found(self, port):
        with pytest.raises(CompletenessNotFound) as excinfo:
            self._completeness(port, {}, revision_id=9175)

        assert str(excinfo.value) == str(CompletenessNotFound(9175))
        port.get_revision_completeness.assert_not_called()

    def test_without_session_keeps_reading_a_revision_outside_the_frame(self, port):
        view = self._completeness(port, {}, revision_id=9175, with_session=False)

        assert view.revision_number is None
        assert view.score == 85.0

    @pytest.mark.parametrize(
        "failure, expected",
        [
            (ManagerApiTransportUnavailableError("timeout"), CompletenessPlatformError),
            (ManagerApiTransportRejectedError(status_code=401, title="x"), CompletenessUnauthorized),
            (ManagerApiTransportRejectedError(status_code=404, title="x"), CompletenessApiNotFound),
            (ManagerApiTransportRejectedError(status_code=409, title="x"), CompletenessPlatformError),
        ],
    )
    def test_lookup_failure_stops_dev_without_completeness(self, port, failure, expected):
        port.list_api_detail.side_effect = failure
        service = CompletenessService(port, _governance(), session=self._session())

        with pytest.raises(expected) as excinfo:
            service.get_completeness(375, 5513)

        assert excinfo.value.exit_code == 2
        port.get_revision_completeness.assert_not_called()

    def test_lookup_unavailable_shows_the_family_message(self, port):
        port.list_api_detail.side_effect = ManagerApiTransportUnavailableError("timeout")
        service = CompletenessService(port, _governance(), session=self._session())

        with pytest.raises(CompletenessPlatformError) as excinfo:
            service.get_completeness(375, 5513)

        assert excinfo.value.message == UNAVAILABLE_MESSAGE


class TestRefusalMapping:
    def test_404_maps_to_not_found(self, port):
        port.get_revision_completeness.side_effect = ManagerApiTransportRejectedError(
            status_code=404, title="Not Found"
        )

        with pytest.raises(CompletenessNotFound) as excinfo:
            CompletenessService(port, _governance()).get_completeness(375, 5501)
        assert "5501" in str(excinfo.value)

    def test_401_maps_to_unauthorized(self, port):
        port.get_revision_completeness.side_effect = ManagerApiTransportRejectedError(
            status_code=401, title="Unauthorized"
        )

        with pytest.raises(CompletenessUnauthorized):
            CompletenessService(port, _governance()).get_completeness(375, 5513)

    def test_403_maps_to_denied_same_facade_as_not_found(self, port):
        port.get_revision_completeness.side_effect = ManagerApiTransportRejectedError(
            status_code=403, title="Forbidden"
        )

        with pytest.raises(CompletenessDenied) as excinfo:
            CompletenessService(port, _governance()).get_completeness(375, 5513)
        assert str(excinfo.value) == str(CompletenessNotFound(5513))

    def test_409_wraps_into_platform_error(self, port):
        port.get_revision_completeness.side_effect = ManagerApiTransportRejectedError(
            status_code=409, title="Conflict"
        )

        with pytest.raises(CompletenessPlatformError):
            CompletenessService(port, _governance()).get_completeness(375, 5513)

    def test_unavailable_maps_to_platform_error(self, port):
        port.get_revision_completeness.side_effect = (
            ManagerApiTransportUnavailableError("timeout")
        )

        with pytest.raises(CompletenessPlatformError) as excinfo:
            CompletenessService(port, _governance()).get_completeness(375, 5513)
        assert excinfo.value.message == UNAVAILABLE_MESSAGE

    @pytest.mark.parametrize("status", [409, 413, 422, 429])
    def test_other_4xx_show_internal_error_without_http_details(self, port, status):
        port.get_revision_completeness.side_effect = ManagerApiTransportRejectedError(
            status_code=status, title="BACKEND_RESPONSE_TOO_LARGE", code="X", request_id="r-1"
        )

        with pytest.raises(CompletenessPlatformError) as excinfo:
            CompletenessService(port, _governance()).get_completeness(375, 5513)

        message = excinfo.value.message
        assert message == INTERNAL_ERROR_MESSAGE
        assert str(status) not in message and "BACKEND_RESPONSE_TOO_LARGE" not in message
        assert "sen login" not in message
        assert excinfo.value.exit_code == 2


def test_all_errors_share_exit_code_two_bucket():
    assert CompletenessError("x").exit_code == 2
    assert CompletenessApiNotFound(1).exit_code == 2
    assert CompletenessNotFound(1).exit_code == 2
    assert CompletenessUnauthorized().exit_code == 2
    assert CompletenessDenied(1).exit_code == 2
    assert CompletenessPlatformError("boom").exit_code == 2


class TestTenantWithoutGovernance:
    def test_without_governance_exits_3_before_any_manager_call(self, port):
        with pytest.raises(CompletenessGovernanceUnavailable) as excinfo:
            CompletenessService(
                port, _governance(GovernanceAvailability.DISABLED)
            ).get_completeness(375, 5513)

        assert excinfo.value.exit_code == 3
        assert excinfo.value.message == (
            "A checagem de completude não está disponível: cliente não possui "
            "o Adaptive Governance contratado."
        )
        assert isinstance(excinfo.value, CompletenessError)
        port.get_revision_completeness.assert_not_called()
        port.list_api_detail.assert_not_called()

    def test_inconclusive_detection_reads_as_today(self, port):
        port.get_revision_completeness.return_value = READING
        port.list_api_detail.return_value = _entry()

        view = CompletenessService(
            port, _governance(GovernanceAvailability.UNKNOWN)
        ).get_completeness(375, 5513)

        assert view.score == 85.0

    @pytest.mark.parametrize(
        ("availability", "expected"),
        [
            (GovernanceAvailability.ENABLED, True),
            (GovernanceAvailability.UNKNOWN, True),
            (GovernanceAvailability.DISABLED, False),
        ],
    )
    def test_only_a_confirmed_absence_turns_the_governance_off(
        self, port, availability, expected
    ):
        service = CompletenessService(port, _governance(availability))
        assert service.governance_available() is expected
