import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import pytest

from apiops_orchestrator.application.services.session_refresher import SessionRefresher
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    AuthEndpointNotConfiguredError,
    AuthTransportRejectedError,
    AuthTransportUnavailableError,
    AuthUnexpectedResponseError,
    OrchestratorAuthPort,
)
from apiops_orchestrator.domain.ports.session_store_port import SessionStoreError, SessionStorePort

NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
BROKER = "https://auth.example.com/cli-2/broker/v1"
OLD_ACCESS = "QUJDREVG"
OLD_REFRESH = "UkVGUkVTSA"
NEW_ACCESS = "TkVXQUNDRVNT"
NEW_REFRESH = "TkVXUkVGUkVTSA"


def provider() -> AuthProvider:
    return AuthProvider(
        name="entra", type="browser", isDefault=True, brokerUrl=BROKER,
        issuer="https://login.example.test/tenant/v2.0", clientId="idp-app", scope="openid",
    )


def token(expires_in_seconds: int, refresh: Optional[str] = OLD_REFRESH, access: str = OLD_ACCESS) -> IssuedToken:
    return IssuedToken(
        accessToken=access,
        tokenType="Bearer",
        expiresIn=3600,
        expiresAt=NOW + timedelta(seconds=expires_in_seconds),
        refreshToken=refresh,
        brokerUrl=BROKER,
    )


def session(expires_in_seconds: int, refresh: Optional[str] = OLD_REFRESH) -> LoginSession:
    return LoginSession(
        provider=provider(),
        token=token(expires_in_seconds, refresh),
        identity=UserIdentity(name="ana", email="ana@company.test", groups=["APIOps"]),
        brokerUrl=BROKER,
    )


class FakeStore(SessionStorePort):
    def __init__(self, stored: Optional[LoginSession], save_error=None):
        self.stored = stored
        self.save_error = save_error
        self.saved: List[LoginSession] = []
        self.loads: List[tuple] = []

    def save(self, session):
        if self.save_error is not None:
            raise self.save_error
        self.saved.append(session)
        self.stored = session

    def load(self, now=None, include_expired=False):
        self.loads.append((now, include_expired))
        if self.stored is None:
            return None
        if not include_expired and self.stored.is_expired(now):
            return None
        return self.stored

    def clear(self):
        self.stored = None


class FakeAuth(OrchestratorAuthPort):
    def __init__(self, result: Optional[IssuedToken] = None, error=None):
        self.result = result
        self.error = error
        self.calls: List[tuple] = []

    def providers(self, name=None, default_only=False):
        raise AssertionError("providers is not part of the refresh")

    def grant_authorization_code(self, provider, grant):
        raise AssertionError("authorization code is not part of the refresh")

    def grant_client_credentials(self, provider, credential_b64):
        raise AssertionError("client credentials are not part of the refresh")

    def grant_refresh_token(self, provider, refresh_token):
        self.calls.append((provider.name, refresh_token))
        if self.error is not None:
            raise self.error
        return self.result


def refresher(store: FakeStore, auth: FakeAuth) -> SessionRefresher:
    return SessionRefresher(store, auth)


def test_far_from_expiry_is_not_renewed():
    store, auth = FakeStore(session(3600)), FakeAuth()
    result = refresher(store, auth).refresh_if_needed(NOW)
    assert result == store.stored
    assert auth.calls == [] and store.saved == []


@pytest.mark.parametrize("seconds_left", [119, 60, 0, -3600])
def test_within_the_margin_or_expired_is_renewed_keeping_identity_provider_and_broker(seconds_left):
    store = FakeStore(session(seconds_left))
    auth = FakeAuth(result=token(3600, refresh=NEW_REFRESH, access=NEW_ACCESS))

    result = refresher(store, auth).refresh_if_needed(NOW)

    assert auth.calls == [("entra", OLD_REFRESH)]
    assert result is not None
    assert result.token.accessToken == NEW_ACCESS
    assert result.token.refreshToken == NEW_REFRESH
    assert (result.identity, result.provider, result.brokerUrl) == (store.saved[0].identity, provider(), BROKER)
    assert store.saved == [result]
    assert not result.is_expired(NOW)


def test_exactly_at_the_margin_is_not_renewed_yet():
    store, auth = FakeStore(session(121)), FakeAuth()
    refresher(store, auth).refresh_if_needed(NOW)
    assert auth.calls == []


def test_refresh_token_is_kept_when_the_renewal_brings_none():
    store = FakeStore(session(10))
    auth = FakeAuth(result=token(3600, refresh=None, access=NEW_ACCESS))

    result = refresher(store, auth).refresh_if_needed(NOW)

    assert result is not None
    assert result.token.accessToken == NEW_ACCESS
    assert result.token.refreshToken == OLD_REFRESH


def test_session_without_refresh_token_is_never_touched():
    store, auth = FakeStore(session(-10, refresh=None)), FakeAuth()
    result = refresher(store, auth).refresh_if_needed(NOW)
    assert result == store.stored
    assert result is not None and result.is_expired(NOW)
    assert auth.calls == [] and store.saved == []


def test_no_session_gives_none():
    store, auth = FakeStore(None), FakeAuth()
    assert refresher(store, auth).refresh_if_needed(NOW) is None
    assert store.loads == [(NOW, True)]
    assert auth.calls == []


@pytest.mark.parametrize(
    "failure",
    [
        AuthTransportRejectedError(400, error="invalid_grant", description="expired"),
        AuthTransportUnavailableError("down"),
        AuthUnexpectedResponseError("odd"),
        AuthEndpointNotConfiguredError(["AUTH_HOST"], "missing"),
    ],
)
def test_renewal_failure_is_only_logged_and_the_old_session_stays(failure, caplog):
    store, auth = FakeStore(session(-10)), FakeAuth(error=failure)

    with caplog.at_level(logging.WARNING):
        result = refresher(store, auth).refresh_if_needed(NOW)

    assert result == store.stored
    assert result is not None and result.token.accessToken == OLD_ACCESS
    assert store.saved == []
    assert f"auth.session.refresh_failed reason={type(failure).__name__}" in caplog.text


def test_save_failure_is_only_logged_and_the_old_session_stays(caplog):
    store = FakeStore(session(10), save_error=SessionStoreError("disk full"))
    auth = FakeAuth(result=token(3600, access=NEW_ACCESS))

    with caplog.at_level(logging.WARNING):
        result = refresher(store, auth).refresh_if_needed(NOW)

    assert result is not None and result.token.accessToken == OLD_ACCESS
    assert "auth.session.refresh_not_saved" in caplog.text


def test_margin_is_configurable():
    store, auth = FakeStore(session(500)), FakeAuth(result=token(3600, access=NEW_ACCESS))
    SessionRefresher(store, auth, margin_seconds=600).refresh_if_needed(NOW)
    assert auth.calls == [("entra", OLD_REFRESH)]


def test_nothing_secret_reaches_the_logs(caplog):
    store = FakeStore(session(10))
    auth = FakeAuth(result=token(3600, refresh=NEW_REFRESH, access=NEW_ACCESS))

    with caplog.at_level(logging.DEBUG):
        refresher(store, auth).refresh_if_needed(NOW)

    assert "auth.session.refreshed rotated=True" in caplog.text
    for secret in (OLD_ACCESS, OLD_REFRESH, NEW_ACCESS, NEW_REFRESH):
        assert secret not in caplog.text
