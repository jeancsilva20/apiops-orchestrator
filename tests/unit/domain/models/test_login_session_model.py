import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity

ACCESS = "QUJDREVG"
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
    data = {"accessToken": ACCESS, "tokenType": "Bearer", "expiresIn": 3600, "idToken": ID_TOKEN}
    data.update(overrides)
    return IssuedToken(**data)


def identity() -> UserIdentity:
    return UserIdentity(name="isaac", email="isaac@company.test", groups=["APIOps"])


def session(**overrides) -> LoginSession:
    data = {"provider": provider(), "token": token(), "identity": identity(), "brokerUrl": BROKER}
    data.update(overrides)
    return LoginSession(**data)


def test_session_is_composed_of_what_the_login_produced():
    built = session()
    assert built.provider.name == "entra"
    assert built.token.accessToken == ACCESS
    assert built.identity.groups == ["APIOps"]
    assert built.brokerUrl == BROKER


def test_file_shape_is_nested_and_never_carries_the_id_token():
    data = json.loads(session().model_dump_json(exclude_none=True))
    assert set(data) == {"provider", "token", "identity", "brokerUrl"}
    assert data["token"]["accessToken"] == ACCESS
    assert "idToken" not in data["token"]
    assert ID_TOKEN not in json.dumps(data)
    assert "profile" not in data and "adminAccessToken" not in data


def test_session_round_trips_through_json():
    original = session()
    restored = LoginSession.model_validate_json(original.model_dump_json(exclude_none=True))
    assert restored.provider == original.provider
    assert restored.identity == original.identity
    assert restored.brokerUrl == original.brokerUrl
    assert restored.token.accessToken == original.token.accessToken
    assert restored.token.expiresAt == original.token.expiresAt
    assert restored.token.idToken is None


def test_expiry_is_the_tokens():
    fixed = datetime(2030, 1, 1, tzinfo=timezone.utc)
    built = session(token=token(expiresAt=fixed))
    assert built.is_expired(fixed - timedelta(seconds=1)) is False
    assert built.is_expired(fixed) is True


def test_with_token_keeps_provider_identity_and_broker():
    original = session()
    renewed = original.with_token(token(accessToken="TkVXVE9LRU4", refreshToken="bmV3"))
    assert renewed.token.accessToken == "TkVXVE9LRU4"
    assert renewed.token.refreshToken == "bmV3"
    assert renewed.provider == original.provider
    assert renewed.identity == original.identity
    assert renewed.brokerUrl == original.brokerUrl
    assert original.token.accessToken == ACCESS


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_broker_is_required(blank):
    with pytest.raises(ValidationError):
        session(brokerUrl=blank)


@pytest.mark.parametrize("missing", ["provider", "token", "identity"])
def test_every_part_is_required(missing):
    data = {"provider": provider(), "token": token(), "identity": identity(), "brokerUrl": BROKER}
    del data[missing]
    with pytest.raises(ValidationError):
        LoginSession(**data)


def test_previous_file_shapes_fail_validation():
    developer_file = {
        "accessToken": ACCESS,
        "tokenType": "Bearer",
        "expiresIn": 43200,
        "scope": "apis/read",
        "profile": "developer",
        "userName": "ci.runner",
        "userEmail": "runner@company.test",
        "userGroups": ["APIOps"],
    }
    super_admin_file = {**developer_file, "profile": "super-admin", "adminAccessToken": ACCESS}
    for legacy in (developer_file, super_admin_file):
        with pytest.raises(ValidationError):
            LoginSession.model_validate(legacy)


def test_session_is_frozen():
    built = session()
    with pytest.raises(ValidationError):
        built.brokerUrl = "https://other.example.test"


def test_scope_is_the_tokens_else_the_providers():
    assert session().scope == "openid profile email"
    assert session(token=token(scope="openid")).scope == "openid"


def test_scope_is_none_when_nobody_has_one():
    gateway = AuthProvider(name="esteira", type="gateway_app", brokerUrl=BROKER)
    assert session(provider=gateway).scope is None
