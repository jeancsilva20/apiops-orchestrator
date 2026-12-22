import json
from datetime import datetime, timedelta, timezone

import pytest
import yaml
from typer.testing import CliRunner

from apiops_orchestrator.adapters.inbound.cli.cli_adapter import app
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.infrastructure.secure_storage.session_store import SessionStore

runner = CliRunner()

ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
ID_TOKEN = "aGVhZGVy.cGF5bG9hZA.c2ln"
BROKER = "https://gw.example.test/broker"
EXPIRES_AT = datetime(2026, 11, 9, 21, 30, tzinfo=timezone.utc)


def _browser_session(expires_at: datetime = EXPIRES_AT) -> LoginSession:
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
            expiresAt=expires_at,
            scope="openid profile",
            refreshToken=REFRESH,
            idToken=ID_TOKEN,
        ),
        identity=UserIdentity(
            name="isaac", email="isaac@company.test", groups=["Pagamentos", "Lab-tech"]
        ),
        brokerUrl=BROKER,
    )


def _gateway_session() -> LoginSession:
    return LoginSession(
        provider=AuthProvider(name="esteira", type="gateway_app", brokerUrl=BROKER),
        token=IssuedToken(
            accessToken=ACCESS, tokenType="Bearer", expiresIn=7200, expiresAt=EXPIRES_AT
        ),
        identity=UserIdentity(name="svc", email="svc@company.test"),
        brokerUrl=BROKER,
    )


class _FakeStore:
    def __init__(self, session=None, error=None):
        self.session = session
        self.error = error

    def load(self, now=None, include_expired=False):
        if self.error is not None:
            raise self.error
        return self.session


def _obj_with(session=None, error=None):
    return {"session_store_factory": lambda: _FakeStore(session, error)}


def test_panel_shows_identity_groups_provider_broker_scope_and_expiry():
    result = runner.invoke(app, ["sen", "whoami"], obj=_obj_with(_browser_session()))

    assert result.exit_code == 0
    for expected in (
        "usuário:",
        "isaac (isaac@company.test)",
        "grupos:",
        "Pagamentos, Lab-tech",
        "provedor:",
        "entra (browser)",
        "broker:",
        BROKER,
        "escopo:",
        "openid profile",
        "válida até 09/11/2026 21:30 UTC",
    ):
        assert expected in result.output
    assert "perfil:" not in result.output
    assert "Login realizado" not in result.output
    assert "sen --help" not in result.output


def test_panel_omits_scope_when_nobody_has_one():
    result = runner.invoke(app, ["sen", "whoami"], obj=_obj_with(_gateway_session()))

    assert result.exit_code == 0
    assert "escopo:" not in result.output
    assert "grupos:" in result.output
    assert "esteira (gateway_app)" in result.output


def test_without_session_guides_login_and_exits_one():
    result = runner.invoke(app, ["sen", "whoami"], obj=_obj_with(None))

    assert result.exit_code == 1
    assert "Nenhuma sessão válida: faça `sen login`." in result.output


def test_json_document():
    result = runner.invoke(
        app, ["sen", "whoami", "-o", "json"], obj=_obj_with(_browser_session())
    )

    assert result.exit_code == 0
    doc = json.loads(result.output)
    assert list(doc) == [
        "schema",
        "authenticated",
        "user",
        "groups",
        "provider",
        "broker",
        "scope",
        "expiresAt",
    ]
    assert doc["schema"] == "apiops.sen-whoami/v1"
    assert doc["authenticated"] is True
    assert doc["user"] == {"name": "isaac", "email": "isaac@company.test"}
    assert doc["groups"] == ["Pagamentos", "Lab-tech"]
    assert doc["provider"] == {"name": "entra", "type": "browser"}
    assert doc["broker"] == BROKER
    assert doc["scope"] == "openid profile"
    assert doc["expiresAt"] == "2026-11-09T21:30:00Z"


def test_yaml_document_without_scope():
    result = runner.invoke(
        app, ["sen", "whoami", "-o", "yaml"], obj=_obj_with(_gateway_session())
    )

    assert result.exit_code == 0
    doc = yaml.safe_load(result.output)
    assert list(doc) == [
        "schema",
        "authenticated",
        "user",
        "groups",
        "provider",
        "broker",
        "expiresAt",
    ]
    assert doc["groups"] == []
    assert doc["provider"] == {"name": "esteira", "type": "gateway_app"}


@pytest.mark.parametrize("output_format", ["json", "yaml"])
def test_structured_without_session_is_unauthenticated_document(output_format):
    result = runner.invoke(
        app, ["sen", "whoami", "-o", output_format], obj=_obj_with(None)
    )

    assert result.exit_code == 1
    doc = yaml.safe_load(result.output)  # YAML also parses the JSON document
    assert doc == {"schema": "apiops.sen-whoami/v1", "authenticated": False}


@pytest.mark.parametrize("output_format", ["text", "json", "yaml"])
@pytest.mark.parametrize("session", [_browser_session, _gateway_session])
def test_no_token_in_any_output(output_format, session):
    result = runner.invoke(
        app, ["sen", "whoami", "-o", output_format], obj=_obj_with(session())
    )

    assert result.exit_code == 0
    for forbidden in (ACCESS, REFRESH, ID_TOKEN, "Bearer", "43200", "7200", "profile:"):
        assert forbidden not in result.output


def test_reads_session_persisted_by_the_real_store(tmp_path):
    valid = _browser_session(expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    SessionStore(directory=tmp_path).save(valid)

    result = runner.invoke(
        app,
        ["sen", "whoami", "-o", "json"],
        obj={"session_store_factory": lambda: SessionStore(directory=tmp_path)},
    )

    assert result.exit_code == 0
    doc = json.loads(result.output)
    assert doc["user"]["name"] == "isaac"
    assert doc["broker"] == BROKER


def test_unexpected_failure_shows_generic_message_without_details():
    result = runner.invoke(
        app, ["sen", "whoami"], obj=_obj_with(error=RuntimeError("detalhe interno"))
    )

    assert result.exit_code == 1
    assert "detalhe interno" not in result.output
    assert "Erro:" in result.output


def test_store_missing_from_context_exits_one():
    result = runner.invoke(app, ["sen", "whoami"], obj={})

    assert result.exit_code == 1
    assert "Leitura da sessão indisponível no contexto." in result.output
