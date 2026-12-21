import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant

CODE = "c0d3-from-idp"
VERIFIER = "v3r1f13r-" * 6
NONCE = "n0nc3-value"
REDIRECT = "http://127.0.0.1:51234/callback"


def test_grant_carries_what_the_token_exchange_needs():
    grant = AuthorizationCodeGrant(code=CODE, codeVerifier=VERIFIER, redirectUri=REDIRECT, nonce=NONCE)
    assert (grant.code, grant.codeVerifier, grant.redirectUri, grant.nonce) == (CODE, VERIFIER, REDIRECT, NONCE)


@pytest.mark.parametrize("field", ["code", "codeVerifier", "redirectUri", "nonce"])
@pytest.mark.parametrize("blank", ["", "  ", None])
def test_every_field_is_required(field, blank):
    data = {"code": CODE, "codeVerifier": VERIFIER, "redirectUri": REDIRECT, "nonce": NONCE, field: blank}
    with pytest.raises(ValidationError):
        AuthorizationCodeGrant(**data)


def test_repr_masks_the_secrets_but_shows_the_redirect():
    text = repr(AuthorizationCodeGrant(code=CODE, codeVerifier=VERIFIER, redirectUri=REDIRECT, nonce=NONCE))
    assert CODE not in text and VERIFIER not in text and NONCE not in text
    assert REDIRECT in text
