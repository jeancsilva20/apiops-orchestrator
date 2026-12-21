import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.issued_token_model import IssuedToken

ACCESS = "QUJDREVG"
REFRESH = "UkVGUkVTSA"
ID_TOKEN = "aGVhZGVy.cGF5bG9hZA.c2ln"


def payload(**overrides) -> dict:
    data = {"accessToken": ACCESS, "tokenType": "Bearer", "expiresIn": 3600}
    data.update(overrides)
    return data


def test_expiry_is_stamped_on_receipt():
    before = datetime.now(timezone.utc)
    token = IssuedToken(**payload())
    after = datetime.now(timezone.utc)
    assert before + timedelta(seconds=3600) <= token.expiresAt <= after + timedelta(seconds=3600)


def test_given_expiry_is_kept():
    fixed = datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert IssuedToken(**payload(expiresAt=fixed)).expiresAt == fixed


def test_naive_expiry_is_read_as_utc():
    token = IssuedToken(**payload(expiresAt=datetime(2030, 1, 1)))
    assert token.expiresAt == datetime(2030, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize("field, value", [("accessToken", ""), ("accessToken", "  "), ("tokenType", "Basic"), ("tokenType", ""), ("expiresIn", 0), ("expiresIn", -1)])
def test_contract_violations_are_rejected(field, value):
    with pytest.raises(ValidationError):
        IssuedToken(**payload(**{field: value}))


def test_bearer_is_case_insensitive():
    assert IssuedToken(**payload(tokenType="bearer")).tokenType == "bearer"


def test_is_expired_at_the_boundary():
    fixed = datetime(2030, 1, 1, tzinfo=timezone.utc)
    token = IssuedToken(**payload(expiresAt=fixed))
    assert token.is_expired(fixed - timedelta(seconds=1)) is False
    assert token.is_expired(fixed) is True
    assert token.is_expired(fixed + timedelta(seconds=1)) is True


def test_id_token_is_never_serialized():
    token = IssuedToken(**payload(refreshToken=REFRESH, idToken=ID_TOKEN))
    assert token.idToken == ID_TOKEN
    assert "idToken" not in token.model_dump()
    assert ID_TOKEN not in token.model_dump_json()
    assert json.loads(token.model_dump_json())["refreshToken"] == REFRESH


def test_repr_masks_secrets():
    text = repr(IssuedToken(**payload(refreshToken=REFRESH, idToken=ID_TOKEN, scope="openid")))
    assert ACCESS not in text and REFRESH not in text and ID_TOKEN not in text
    assert "scope='openid'" in text


def test_token_is_frozen():
    token = IssuedToken(**payload())
    with pytest.raises(ValidationError):
        token.accessToken = "x"
