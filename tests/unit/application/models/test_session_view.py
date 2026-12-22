import json
from datetime import datetime, timedelta, timezone

from apiops_orchestrator.application.models.session_view import (
    SCHEMA_SEN_LOGIN_V1,
    SCHEMA_SEN_WHOAMI_V1,
    iso_utc,
    login_document,
    whoami_document,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity

ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
ID_TOKEN = "aGVhZGVy.cGF5bG9hZA.c2ln"
BROKER = "https://gw.example.test/broker"
EXPIRES_AT = datetime(2026, 11, 9, 21, 30, tzinfo=timezone.utc)


def browser_session(token_scope="openid profile", groups=("APIOps", "Lab")) -> LoginSession:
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
            expiresIn=3600,
            expiresAt=EXPIRES_AT,
            scope=token_scope,
            refreshToken=REFRESH,
            idToken=ID_TOKEN,
        ),
        identity=UserIdentity(name="isaac", email="isaac@company.test", groups=list(groups)),
        brokerUrl=BROKER,
    )


def gateway_session() -> LoginSession:
    return LoginSession(
        provider=AuthProvider(name="esteira", type="gateway_app", brokerUrl=BROKER),
        token=IssuedToken(accessToken=ACCESS, tokenType="Bearer", expiresIn=3600, expiresAt=EXPIRES_AT),
        identity=UserIdentity(name="svc", email="svc@company.test"),
        brokerUrl=BROKER,
    )


def test_login_document_contract():
    document = login_document(browser_session())

    assert list(document) == ["schema", "authenticated", "user", "provider", "broker", "expiresAt"]
    assert document["schema"] == SCHEMA_SEN_LOGIN_V1
    assert document["authenticated"] is True
    assert document["user"] == {"name": "isaac", "email": "isaac@company.test"}
    assert document["provider"] == {"name": "entra", "type": "browser"}
    assert document["broker"] == BROKER
    assert document["expiresAt"] == "2026-11-09T21:30:00Z"


def test_login_document_has_no_groups_scope_or_profile():
    document = login_document(browser_session())
    assert "groups" not in document
    assert "scope" not in document
    assert "profile" not in document


def test_whoami_document_contract():
    document = whoami_document(browser_session())

    assert list(document) == [
        "schema",
        "authenticated",
        "user",
        "groups",
        "provider",
        "broker",
        "scope",
        "expiresAt",
    ]
    assert document["schema"] == SCHEMA_SEN_WHOAMI_V1
    assert document["authenticated"] is True
    assert document["user"] == {"name": "isaac", "email": "isaac@company.test"}
    assert document["groups"] == ["APIOps", "Lab"]
    assert document["provider"] == {"name": "entra", "type": "browser"}
    assert document["broker"] == BROKER
    assert document["scope"] == "openid profile"
    assert document["expiresAt"] == "2026-11-09T21:30:00Z"
    assert "profile" not in document


def test_whoami_document_without_session():
    assert whoami_document(None) == {"schema": SCHEMA_SEN_WHOAMI_V1, "authenticated": False}


def test_documents_never_carry_tokens():
    text = json.dumps(login_document(browser_session())) + json.dumps(whoami_document(browser_session()))
    for forbidden in (ACCESS, REFRESH, ID_TOKEN, "tokenType", "expiresIn", "refreshToken", "idToken"):
        assert forbidden not in text


def test_whoami_scope_falls_back_to_the_provider_scope():
    assert whoami_document(browser_session(token_scope=None))["scope"] == "openid profile email"


def test_whoami_omits_scope_when_nobody_has_one():
    document = whoami_document(gateway_session())

    assert "scope" not in document
    assert document["groups"] == []
    assert document["provider"] == {"name": "esteira", "type": "gateway_app"}


def test_iso_utc_converts_other_offsets():
    moment = datetime(2026, 11, 9, 18, 30, tzinfo=timezone(timedelta(hours=-3)))
    assert iso_utc(moment) == "2026-11-09T21:30:00Z"
