import json
import re
from datetime import datetime, timezone

import pytest
import yaml
from typer.testing import CliRunner

from apiops_orchestrator.adapters.inbound.cli.cli_adapter import app
import apiops_orchestrator.adapters.inbound.cli.cli_adapter as cli_module
from apiops_orchestrator.application.exceptions.login_exceptions import (
    AuthenticationRejectedError,
    CallbackMismatchError,
    CredentialNotFoundError,
    IdTokenMismatchError,
    LoginError,
    LoginProtocolError,
    LoginRefusedError,
    NoDefaultProviderError,
    ProviderNotOfferedError,
    SessionPersistenceError,
    UnexpectedResponseError,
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


AUTHORIZATION_URL = "https://login.example.test/authorize?client_id=idp-app&state=abc"


class FakeService:
    """Records the provider names asked for; `answers` maps a name to a session or an exception."""

    def __init__(self, answers, on_authorization_url=None, announce_url=False):
        self.answers = answers
        self.on_authorization_url = on_authorization_url
        self.announce_url = announce_url
        self.calls = []

    def login(self, provider_name=None):
        self.calls.append(provider_name)
        if self.announce_url and self.on_authorization_url is not None:
            self.on_authorization_url(AUTHORIZATION_URL)
        answer = self.answers[provider_name]
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeFactory:
    def __init__(self, answers=None, announce_url=False):
        self.answers = answers if answers is not None else {None: _session()}
        self.announce_url = announce_url
        self.services = []

    def __call__(self, on_authorization_url=None):
        service = FakeService(self.answers, on_authorization_url, self.announce_url)
        self.services.append(service)
        return service

    @property
    def calls(self):
        return [name for service in self.services for name in service.calls]


def _flat(result) -> str:
    """The output with Rich's line wrapping undone."""
    return " ".join(result.output.split())


def _obj_with(failing_exc=None, session=None, provider=None, factory=None):
    if factory is None:
        answer = failing_exc if failing_exc is not None else (session or _session())
        factory = FakeFactory({provider: answer})
    return {"login_service_factory": factory}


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
    factory = FakeFactory()
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with(factory=factory))
    assert result.exit_code == 0
    assert factory.answers[None].identity.groups == ["Pagamentos", "Lab-tech"]


# --- provider choice ---------------------------------------------------------


def test_provider_option_reaches_the_use_case():
    factory = FakeFactory({"corp": _session()})
    result = runner.invoke(app, ["sen", "login", "--provider", "corp"], obj=_obj_with(factory=factory))
    assert result.exit_code == 0
    assert factory.calls == ["corp"]


def test_short_provider_option_and_default_without_it():
    factory = FakeFactory({"corp": _session(), None: _session()})
    assert runner.invoke(app, ["sen", "login", "-p", "corp"], obj=_obj_with(factory=factory)).exit_code == 0
    assert runner.invoke(app, ["sen", "login"], obj=_obj_with(factory=factory)).exit_code == 0
    assert factory.calls == ["corp", None]


def test_provider_option_is_in_help():
    result = runner.invoke(app, ["sen", "login", "--help"])
    assert result.exit_code == 0
    assert "--provider" in result.output


def _not_offered() -> ProviderNotOfferedError:
    return ProviderNotOfferedError("corp")


def test_provider_not_offered_asks_and_falls_back_to_the_default(monkeypatch):
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    factory = FakeFactory({"corp": _not_offered(), None: _session()})

    result = runner.invoke(app, ["sen", "login", "-p", "corp"], obj=_obj_with(factory=factory), input="s\n")

    assert result.exit_code == 0
    assert "Provedor 'corp' não está disponível." in result.output
    assert "Usar o provedor padrão?" in result.output
    assert "Login realizado com sucesso." in result.output
    assert factory.calls == ["corp", None]


@pytest.mark.parametrize("answer", ["n\n", "\n", "talvez\n"])
def test_provider_not_offered_declined_exits_two(monkeypatch, answer):
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    factory = FakeFactory({"corp": _not_offered(), None: _session()})

    result = runner.invoke(app, ["sen", "login", "-p", "corp"], obj=_obj_with(factory=factory), input=answer)

    assert result.exit_code == 2
    assert "Usar o provedor padrão?" in result.output
    assert "Erro de login:" in result.output
    assert "sem `--provider`" not in result.output
    assert factory.calls == ["corp"]


def test_provider_not_offered_without_a_terminal_exits_two_without_asking(monkeypatch):
    monkeypatch.setattr(cli_module, "_interactive", lambda: False)
    factory = FakeFactory({"corp": _not_offered(), None: _session()})

    result = runner.invoke(app, ["sen", "login", "-p", "corp"], obj=_obj_with(factory=factory), input="s\n")

    assert result.exit_code == 2
    assert "Usar o provedor padrão?" not in result.output
    assert "Provedor 'corp' não está disponível." in result.output
    assert "Rode `sen login` sem `--provider`" in _flat(result)
    assert factory.calls == ["corp"]


@pytest.mark.parametrize("output_format", ["json", "yaml"])
def test_provider_not_offered_in_structured_output_exits_two_without_asking(monkeypatch, output_format):
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    factory = FakeFactory({"corp": _not_offered(), None: _session()})

    result = runner.invoke(
        app, ["sen", "login", "-p", "corp", "-o", output_format], obj=_obj_with(factory=factory), input="s\n"
    )

    assert result.exit_code == 2
    assert "Usar o provedor padrão?" not in result.output
    assert factory.calls == ["corp"]


def test_fallback_login_failure_keeps_its_own_exit_code(monkeypatch):
    monkeypatch.setattr(cli_module, "_interactive", lambda: True)
    factory = FakeFactory({"corp": _not_offered(), None: AuthenticationRejectedError("Login recusado.")})

    result = runner.invoke(app, ["sen", "login", "-p", "corp"], obj=_obj_with(factory=factory), input="s\n")

    assert result.exit_code == 3
    assert "Login recusado." in result.output
    assert factory.calls == ["corp", None]


# --- hints: the use case states the fact, the CLI says what to run -----------


def test_no_default_provider_hint_names_the_option():
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with(failing_exc=NoDefaultProviderError()))
    assert result.exit_code == 2
    assert "Não há provedor de login padrão. Escolha um com `sen login --provider <nome>`." in _flat(result)


@pytest.mark.parametrize("failure", [UnexpectedResponseError(), IdTokenMismatchError(), CallbackMismatchError()])
def test_protocol_failures_hint_to_retry(failure):
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with(failing_exc=failure))
    assert result.exit_code == 4
    assert failure.message in _flat(result)
    assert "Tente `sen login` novamente." in _flat(result)


def test_missing_credential_hints_where_to_put_it():
    result = runner.invoke(
        app,
        ["sen", "login", "--provider", "esteira"],
        obj=_obj_with(failing_exc=CredentialNotFoundError(), provider="esteira"),
    )
    assert result.exit_code == 2
    assert (
        "Credencial não encontrada. Informe a credencial no `.sen` do pacote "
        "ou em `SEN_CREDENTIALS` e rode `sen login` de novo."
    ) in _flat(result)


def test_refusals_carry_no_hint():
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with(failing_exc=LoginRefusedError("Unknown client")))
    assert result.exit_code == 3
    assert "Login recusado: Unknown client" in _flat(result)
    assert "`sen login`" not in _flat(result)


# --- authorization URL -------------------------------------------------------


def test_authorization_url_goes_to_stderr_in_text_mode():
    factory = FakeFactory(announce_url=True)
    result = runner.invoke(app, ["sen", "login"], obj=_obj_with(factory=factory))

    assert result.exit_code == 0
    assert AUTHORIZATION_URL in result.stderr
    assert cli_module.AUTHORIZATION_URL_HINT in result.stderr
    assert AUTHORIZATION_URL not in result.stdout


def test_authorization_url_goes_to_stderr_and_stdout_stays_the_document_in_json():
    factory = FakeFactory(announce_url=True)
    result = runner.invoke(app, ["sen", "login", "-o", "json"], obj=_obj_with(factory=factory))

    assert result.exit_code == 0
    assert AUTHORIZATION_URL in result.stderr
    doc = json.loads(result.stdout)
    assert doc["schema"] == "apiops.sen-login/v1"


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
