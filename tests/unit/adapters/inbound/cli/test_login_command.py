import json
import re
from datetime import datetime, timezone

import pytest
import yaml
from typer.testing import CliRunner

from apiops_orchestrator.adapters.inbound.cli.cli_adapter import app
from apiops_orchestrator.application.exceptions.login_exceptions import (
    AuthenticationRejectedError,
    CredentialNotFoundError,
    LoginError,
    LoginProtocolError,
    SessionPersistenceError,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity

runner = CliRunner()

CREDENTIAL = "dXNlcm5hbWU6cGFzc3dvcmQ="
ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
ID_TOKEN = "aGVhZGVy.cGF5bG9hZA.c2ln"
BROKER = "https://gw.example.test/broker"
EXPIRES_AT = datetime(2026, 11, 9, 21, 30, tzinfo=timezone.utc)
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _session() -> LoginSession:
    return LoginSession(
        provider=AuthProvider(
            name="entra",
            type="browser",
            isDefault=True,
            brokerUrl=BROKER,
            issuer="https://login.example.test/v2.0",
            clientId="idp-app",
            scope="openid profile email",
        ),
        token=IssuedToken(
            accessToken=ACCESS,
            tokenType="Bearer",
            expiresIn=43200,
            expiresAt=EXPIRES_AT,
            scope="openid profile",
            refreshToken=REFRESH,
            idToken=ID_TOKEN,
        ),
        identity=UserIdentity(
            name="isaac", email="isaac@company.test", groups=["Pagamentos", "Lab-tech"]
        ),
        brokerUrl=BROKER,
    )


def _obj_with(failing_exc=None, session=None):
    class FakeService:
        def login(self):
            if failing_exc is not None:
                raise failing_exc
            return session or _session()

    return {"login_service_factory": lambda: FakeService()}


def test_login_success_prints_user_provider_and_expiry_without_secrets():
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with())

    assert result.exit_code == 0
    assert ">_  APIOps CLI" in result.output
    assert "Login realizado com sucesso." in result.output
    for expected in (
        "usuário:",
        "isaac (isaac@company.test)",
        "provedor:",
        "entra (browser)",
        "válida até 09/11/2026 21:30 UTC",
    ):
        assert expected in result.output
    for absent in ("grupos:", "Pagamentos", "broker:", "escopo:", "perfil:"):
        assert absent not in result.output
    for secret in (ACCESS, REFRESH, ID_TOKEN, CREDENTIAL, "Bearer"):
        assert secret not in result.output


def test_login_success_session_still_carries_groups():
    captured = {}

    class RecordingService:
        def login(self):
            session = _session()
            captured["session"] = session
            return session

    result = runner.invoke(
        app, ["sen", "login"], obj={"login_service_factory": lambda: RecordingService()}
    )
    assert result.exit_code == 0
    assert captured["session"].identity.groups == ["Pagamentos", "Lab-tech"]


def test_login_service_missing_from_context_exits_one():
    result = runner.invoke(app, ["sen", "login"], obj={})
    assert result.exit_code == 1
    assert "Serviço de login indisponível no contexto." in result.output


@pytest.mark.parametrize(
    "exc, expected_code, expected_fragment",
    [
        (
            CredentialNotFoundError("Credencial não encontrada"),
            2,
            "Credencial não encontrada",
        ),
        (AuthenticationRejectedError("Credencial recusada"), 3, "Credencial recusada"),
        (LoginError("Falha genérica", exit_code=1), 1, "Falha genérica"),
        (LoginProtocolError("Falha na autenticação."), 4, "Falha na autenticação."),
        (SessionPersistenceError("Falha de persistência"), 5, "Falha de persistência"),
    ],
)
def test_login_categories_map_to_exit_codes(exc, expected_code, expected_fragment):
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with(failing_exc=exc))
    assert result.exit_code == expected_code
    assert expected_fragment in result.output


# --- structured output (-o json | yaml) --------------------------------------


def test_output_flag_is_in_help():
    result = runner.invoke(app, ["sen", "login", "--help"])
    assert result.exit_code == 0
    assert "--output" in result.output


def test_json_is_only_the_contract_document():
    result = runner.invoke(app, ["sen", "login", "-o", "json"], obj=_obj_with())

    assert result.exit_code == 0
    doc = json.loads(result.output)  # stdout is the document alone
    assert list(doc) == ["schema", "authenticated", "user", "provider", "broker", "expiresAt"]
    assert doc["schema"] == "apiops.sen-login/v1"
    assert doc["authenticated"] is True
    assert doc["user"] == {"name": "isaac", "email": "isaac@company.test"}
    assert doc["provider"] == {"name": "entra", "type": "browser"}
    assert doc["broker"] == BROKER
    assert ISO_UTC.match(doc["expiresAt"])


def test_yaml_is_the_same_document():
    result = runner.invoke(app, ["sen", "login", "-o", "yaml"], obj=_obj_with())

    assert result.exit_code == 0
    doc = yaml.safe_load(result.output)
    assert list(doc) == ["schema", "authenticated", "user", "provider", "broker", "expiresAt"]
    assert doc["provider"] == {"name": "entra", "type": "browser"}
    assert doc["expiresAt"] == "2026-11-09T21:30:00Z"


@pytest.mark.parametrize("output_format", ["json", "yaml"])
def test_structured_output_has_no_secrets_and_no_visual_elements(output_format):
    result = runner.invoke(app, ["sen", "login", "-o", output_format], obj=_obj_with())

    assert result.exit_code == 0
    for forbidden in (ACCESS, REFRESH, ID_TOKEN, "Bearer", "Autenticando", "Login realizado"):
        assert forbidden not in result.output
    assert "groups" not in result.output.lower()
    assert "profile" not in result.output.lower()


def test_login_error_in_json_keeps_message_and_exit_code():
    result = runner.invoke(
        app,
        ["sen", "login", "-o", "json"],
        obj=_obj_with(failing_exc=AuthenticationRejectedError("Credencial recusada")),
    )
    assert result.exit_code == 3
    assert "Credencial recusada" in result.output
