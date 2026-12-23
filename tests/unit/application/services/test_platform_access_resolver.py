import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import pytest

from apiops_orchestrator.application.exceptions.login_exceptions import AuthenticationRejectedError
from apiops_orchestrator.application.exceptions.platform_access_exceptions import SessionMissingError
from apiops_orchestrator.application.services.platform_access_resolver import PlatformAccessResolver
from apiops_orchestrator.application.services.session_refresher import SessionRefresher
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    AuthTransportRejectedError,
    OrchestratorAuthPort,
)
from apiops_orchestrator.domain.ports.session_store_port import SessionStorePort

NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
BROKER = "https://auth.example.com/cli-2/broker/v1"
ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
NEW_ACCESS = "TkVXQUNDRVNT"


def token(expires_in_seconds: int, refresh: Optional[str], access: str = ACCESS) -> IssuedToken:
    return IssuedToken(
        accessToken=access, tokenType="Bearer", expiresIn=3600,
        expiresAt=NOW + timedelta(seconds=expires_in_seconds), refreshToken=refresh, brokerUrl=BROKER,
    )


def session(expires_in_seconds: int = 3600, refresh: Optional[str] = REFRESH, provider_type: str = "browser") -> LoginSession:
    provider = AuthProvider(name="entra", type=provider_type, isDefault=True, brokerUrl=BROKER,
                            issuer="https://login.example.test/v2.0", clientId="idp-app", scope="openid")
    return LoginSession(
        provider=provider,
        token=token(expires_in_seconds, refresh),
        identity=UserIdentity(name="ana", email="ana@company.test", groups=["APIOps"]),
        brokerUrl=BROKER,
    )


class FakeStore(SessionStorePort):
    def __init__(self, stored: Optional[LoginSession]):
        self.stored = stored
        self.saved: List[LoginSession] = []

    def save(self, session):
        self.saved.append(session)
        self.stored = session

    def load(self, now=None, include_expired=False):
        if self.stored is None or (not include_expired and self.stored.is_expired(now)):
            return None
        return self.stored

    def clear(self):
        self.stored = None


class FakeAuth(OrchestratorAuthPort):
    def __init__(self, result: Optional[IssuedToken] = None, error=None):
        self.result, self.error = result, error
        self.calls: List[tuple] = []

    def providers(self, name=None, default_only=False):
        raise AssertionError("not part of resolving the access")

    def grant_authorization_code(self, provider, grant):
        raise AssertionError("not part of resolving the access")

    def grant_client_credentials(self, provider, credential_b64):
        raise AssertionError("not part of resolving the access")

    def grant_refresh_token(self, provider, refresh_token):
        self.calls.append((provider.name, refresh_token))
        if self.error is not None:
            raise self.error
        return self.result


def test_valid_session_gives_broker_token_and_channel():
    store, auth = FakeStore(session()), FakeAuth()

    access = PlatformAccessResolver(store, auth, "cli-channel").resolve(NOW)

    assert (access.baseUrl, access.accessToken, access.consumerClientId) == (BROKER, ACCESS, "cli-channel")
    assert auth.calls == []


def test_channel_is_optional():
    assert PlatformAccessResolver(FakeStore(session()), FakeAuth()).resolve(NOW).consumerClientId is None


def test_without_session_refuses_before_any_call():
    with pytest.raises(SessionMissingError) as excinfo:
        PlatformAccessResolver(FakeStore(None), FakeAuth()).resolve(NOW)
    assert excinfo.value.message == "Sessão inválida ou ausente."
    assert isinstance(excinfo.value, AuthenticationRejectedError)
    assert "`" not in excinfo.value.message and "sen " not in excinfo.value.message


def test_expired_session_without_refresh_token_is_absent_and_nothing_is_called():
    store, auth = FakeStore(session(-10, refresh=None, provider_type="gateway_app")), FakeAuth()
    with pytest.raises(SessionMissingError):
        PlatformAccessResolver(store, auth).resolve(NOW)
    assert auth.calls == []


def test_expired_session_with_refresh_token_is_renewed_and_used():
    store = FakeStore(session(-10))
    auth = FakeAuth(result=token(3600, refresh=REFRESH, access=NEW_ACCESS))

    access = PlatformAccessResolver(store, auth).resolve(NOW)

    assert access.accessToken == NEW_ACCESS
    assert auth.calls == [("entra", REFRESH)]
    assert store.stored is not None and store.stored.token.accessToken == NEW_ACCESS


def test_failed_renewal_of_an_expired_session_reads_as_absent():
    store = FakeStore(session(-10))
    auth = FakeAuth(error=AuthTransportRejectedError(400, error="invalid_grant", description="expired"))
    with pytest.raises(SessionMissingError):
        PlatformAccessResolver(store, auth).resolve(NOW)


def test_failed_renewal_of_a_session_still_valid_keeps_the_old_token():
    store = FakeStore(session(60))
    auth = FakeAuth(error=AuthTransportRejectedError(400, error="invalid_grant", description="expired"))
    assert PlatformAccessResolver(store, auth).resolve(NOW).accessToken == ACCESS


def test_injected_refresher_is_used():
    store, auth = FakeStore(session(60)), FakeAuth(result=token(3600, refresh=REFRESH, access=NEW_ACCESS))
    refresher = SessionRefresher(store, auth, margin_seconds=30)

    access = PlatformAccessResolver(store, FakeAuth(), refresher=refresher).resolve(NOW)

    assert access.accessToken == ACCESS
    assert auth.calls == []


def test_logs_name_no_secret(caplog):
    store, auth = FakeStore(session()), FakeAuth()
    with caplog.at_level(logging.DEBUG):
        PlatformAccessResolver(store, auth, "cli-channel").resolve(NOW)
    assert "auth.platform_access.resolved provider_type=browser" in caplog.text
    assert ACCESS not in caplog.text and REFRESH not in caplog.text


def test_denial_is_logged_with_the_reason(caplog):
    with caplog.at_level(logging.INFO):
        with pytest.raises(SessionMissingError):
            PlatformAccessResolver(FakeStore(None), FakeAuth()).resolve(NOW)
        with pytest.raises(SessionMissingError):
            PlatformAccessResolver(FakeStore(session(-10, refresh=None)), FakeAuth()).resolve(NOW)
    assert "auth.platform_access.denied reason=absent" in caplog.text
    assert "auth.platform_access.denied reason=expired" in caplog.text
