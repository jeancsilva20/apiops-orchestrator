import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.authorization_code_model import (
    AuthorizationCodeCallback,
    AuthorizationCodeRequest,
)

REDIRECT = "http://127.0.0.1:51234/callback"


def test_request_repr_shows_only_the_redirect():
    request = AuthorizationCodeRequest(
        url="https://login.example.test/authorize?client_id=cli-app",
        state="st4t3",
        nonce="n0nc3",
        codeVerifier="v3r1f13r",
        redirectUri=REDIRECT,
    )
    text = repr(request)
    assert REDIRECT in text
    assert "st4t3" not in text and "n0nc3" not in text and "v3r1f13r" not in text
    assert "login.example.test" not in text


@pytest.mark.parametrize("field", ["url", "state", "nonce", "codeVerifier", "redirectUri"])
@pytest.mark.parametrize("blank", ["", "  ", None])
def test_request_fields_are_required(field, blank):
    data = {
        "url": "https://login.example.test/authorize",
        "state": "st",
        "nonce": "nc",
        "codeVerifier": "vf",
        "redirectUri": REDIRECT,
        field: blank,
    }
    with pytest.raises(ValidationError):
        AuthorizationCodeRequest(**data)


def test_callback_repr_masks_code_and_state():
    text = repr(AuthorizationCodeCallback(code="abc", state="xyz", error="access_denied"))
    assert "abc" not in text and "xyz" not in text
    assert "access_denied" in text


@pytest.mark.parametrize(
    "callback, complete",
    [
        (AuthorizationCodeCallback(code="abc"), True),
        (AuthorizationCodeCallback(error="access_denied"), True),
        (AuthorizationCodeCallback(state="xyz"), False),
        (AuthorizationCodeCallback(), False),
    ],
)
def test_callback_is_complete_with_a_code_or_an_error(callback, complete):
    assert callback.is_complete is complete
