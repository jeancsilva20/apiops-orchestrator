import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.infrastructure.secure_storage.session_store import (
    SESSION_FILE_NAME,
    SessionStore,
    SessionStoreError,
)

ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
ID_TOKEN = "aGVhZGVy.cGF5bG9hZA.c2ln"
BROKER = "https://gw.example.test/broker"


def provider() -> AuthProvider:
    return AuthProvider(
        name="entra",
        type="browser",
        isDefault=True,
        brokerUrl=BROKER,
        issuer="https://login.example.test/tenant/v2.0",
        clientId="cli-app",
        scope="openid profile email",
    )


def token(**overrides) -> IssuedToken:
    data = {
        "accessToken": ACCESS,
        "tokenType": "Bearer",
        "expiresIn": 3600,
        "scope": "openid profile",
        "refreshToken": REFRESH,
        "idToken": ID_TOKEN,
    }
    data.update(overrides)
    return IssuedToken(**data)


def identity() -> UserIdentity:
    return UserIdentity(name="isaac", email="isaac@company.test", groups=["APIOps"])


def session(**overrides) -> LoginSession:
    data = {"provider": provider(), "token": token(), "identity": identity(), "brokerUrl": BROKER}
    data.update(overrides)
    return LoginSession(**data)


def expired_token() -> IssuedToken:
    return token(expiresAt=datetime.now(timezone.utc) - timedelta(seconds=10))


def test_save_writes_the_nested_session_atomically(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session())

    text = (tmp_path / SESSION_FILE_NAME).read_text(encoding="utf-8")
    raw = json.loads(text)
    assert set(raw) == {"provider", "token", "identity", "brokerUrl"}
    assert raw["provider"]["name"] == "entra"
    assert raw["token"]["accessToken"] == ACCESS
    assert raw["token"]["refreshToken"] == REFRESH
    assert "expiresAt" in raw["token"]
    assert raw["identity"] == {"name": "isaac", "email": "isaac@company.test", "groups": ["APIOps"]}
    assert raw["brokerUrl"] == BROKER
    leftovers = [p for p in tmp_path.iterdir() if p.name != SESSION_FILE_NAME]
    assert leftovers == []


def test_save_never_writes_the_id_token(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session())

    text = (tmp_path / SESSION_FILE_NAME).read_text(encoding="utf-8")
    assert ID_TOKEN not in text
    assert "idToken" not in text


def test_saved_session_reloads_whole(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session())

    loaded = store.load()

    assert loaded is not None
    assert loaded.provider == provider()
    assert loaded.identity == identity()
    assert loaded.brokerUrl == BROKER
    assert loaded.token.accessToken == ACCESS
    assert loaded.token.refreshToken == REFRESH
    assert loaded.token.idToken is None


def test_load_returns_none_when_absent(tmp_path):
    store = SessionStore(directory=tmp_path)
    assert store.load() is None


def test_default_directory_is_package_root(tmp_path, monkeypatch):
    monkeypatch.setattr("apiops_orchestrator.config.settings.PACKAGE_ROOT", tmp_path)
    store = SessionStore()

    assert store.directory == tmp_path
    assert store.session_path == tmp_path / SESSION_FILE_NAME

    store.save(session())
    assert (tmp_path / SESSION_FILE_NAME).is_file()
    loaded = store.load()
    assert loaded is not None
    assert loaded.token.accessToken == ACCESS


def test_load_treats_expired_session_as_absent(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session(token=expired_token()))
    assert store.load() is None


def test_load_with_include_expired_returns_the_expired_session(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session(token=expired_token()))

    loaded = store.load(include_expired=True)

    assert loaded is not None
    assert loaded.token.refreshToken == REFRESH
    assert loaded.is_expired() is True


def test_load_judges_expiry_against_the_given_now(tmp_path):
    expires_at = datetime(2026, 11, 9, 21, 30, tzinfo=timezone.utc)
    store = SessionStore(directory=tmp_path)
    store.save(session(token=token(expiresAt=expires_at)))

    assert store.load(now=expires_at - timedelta(minutes=1)) is not None
    assert store.load(now=expires_at) is None


def test_load_treats_corrupted_file_as_absent(tmp_path):
    store = SessionStore(directory=tmp_path)
    (tmp_path / SESSION_FILE_NAME).write_text("{ not-json", encoding="utf-8")
    assert store.load() is None


FLAT_LEGACY = {
    "access_token": ACCESS,
    "token_type": "Bearer",
    "expires_in": 3600,
    "user_groups": ["APIOps"],
    "user_email": "isaac@company.test",
    "username": "isaac",
}
PROFILE_SHAPE = {
    "accessToken": ACCESS,
    "tokenType": "Bearer",
    "expiresIn": 3600,
    "expiresAt": "2099-01-01T00:00:00Z",
    "scope": "apis/read",
    "profile": "developer",
    "userName": "isaac",
    "userEmail": "isaac@company.test",
    "userGroups": ["APIOps"],
}


@pytest.mark.parametrize("previous", [FLAT_LEGACY, PROFILE_SHAPE], ids=["flat", "profile"])
def test_load_treats_previous_file_shapes_as_absent(tmp_path, previous):
    store = SessionStore(directory=tmp_path)
    (tmp_path / SESSION_FILE_NAME).write_text(json.dumps(previous), encoding="utf-8")
    assert store.load() is None


def test_load_never_logs_the_file_content(tmp_path, caplog):
    store = SessionStore(directory=tmp_path)
    (tmp_path / SESSION_FILE_NAME).write_text(json.dumps(PROFILE_SHAPE), encoding="utf-8")

    with caplog.at_level(logging.DEBUG):
        assert store.load() is None

    assert "auth.session.file_unreadable" in caplog.text
    assert ACCESS not in caplog.text
    assert "isaac" not in caplog.text


def test_replace_leaves_no_temp_leftovers(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session(token=token(scope="apis/read")))
    store.save(session(token=token(scope="apis/write")))
    loaded = store.load()
    assert loaded is not None
    assert loaded.token.scope == "apis/write"
    leftovers = [p for p in tmp_path.iterdir() if p.name != SESSION_FILE_NAME]
    assert leftovers == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_saved_file_has_owner_only_permissions(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session())
    mode = (tmp_path / SESSION_FILE_NAME).stat().st_mode & 0o777
    assert mode == 0o600


def test_io_failure_maps_to_sanitized_categorized_error(tmp_path, monkeypatch):
    store = SessionStore(directory=tmp_path)

    def boom(src, dst):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(SessionStoreError) as excinfo:
        store.save(session())
    assert ACCESS not in str(excinfo.value)
    assert "não foi possível gravar" in str(excinfo.value).lower()
    leftovers = [p for p in tmp_path.iterdir() if p.name != SESSION_FILE_NAME]
    assert leftovers == []


def test_clear_removes_the_session(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.save(session())

    store.clear()

    assert not (tmp_path / SESSION_FILE_NAME).exists()
    assert store.load(include_expired=True) is None


def test_clear_without_session_is_not_an_error(tmp_path):
    store = SessionStore(directory=tmp_path)
    store.clear()
    assert store.load() is None


def test_clear_failure_maps_to_sanitized_categorized_error(tmp_path, monkeypatch):
    store = SessionStore(directory=tmp_path)
    store.save(session())

    def boom(self, missing_ok=False):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "unlink", boom)
    with pytest.raises(SessionStoreError) as excinfo:
        store.clear()
    assert ACCESS not in str(excinfo.value)
    assert "não foi possível remover" in str(excinfo.value).lower()
