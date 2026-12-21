import re
from urllib.parse import parse_qs, urlsplit

import pytest

from apiops_orchestrator.domain.models.authorization_code_model import AuthorizationCodeCallback
from apiops_orchestrator.domain.services.authorization_code_flow import (
    CallbackProblem,
    build_authorization_request,
    callback_problem,
    code_challenge_s256,
    grant_from_callback,
    new_code_verifier,
    new_random_value,
    parse_callback_query,
)

ENDPOINT = "https://login.example.test/tenant/oauth2/v2.0/authorize"
REDIRECT = "http://127.0.0.1:51234/callback"
UNRESERVED = re.compile(r"^[A-Za-z0-9\-._~]+$")


def test_code_verifier_is_long_random_and_unreserved():
    first, second = new_code_verifier(), new_code_verifier()
    assert first != second
    assert 43 <= len(first) <= 128
    assert UNRESERVED.match(first)


def test_code_challenge_matches_rfc_7636_appendix_b():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert code_challenge_s256(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_random_values_are_random():
    assert new_random_value() != new_random_value()


def test_authorization_url_carries_pkce_state_and_nonce():
    request = build_authorization_request(
        authorization_endpoint=ENDPOINT,
        client_id="cli-app",
        scope="openid profile email",
        redirect_uri=REDIRECT,
    )
    split = urlsplit(request.url)
    assert f"{split.scheme}://{split.netloc}{split.path}" == ENDPOINT
    query = {key: values[0] for key, values in parse_qs(split.query).items()}
    assert query["response_type"] == "code"
    assert query["client_id"] == "cli-app"
    assert query["redirect_uri"] == REDIRECT
    assert query["scope"] == "openid profile email"
    assert query["state"] == request.state
    assert query["nonce"] == request.nonce
    assert query["code_challenge_method"] == "S256"
    assert query["code_challenge"] == code_challenge_s256(request.codeVerifier)
    assert request.redirectUri == REDIRECT


def test_authorization_url_keeps_an_existing_query():
    request = build_authorization_request(
        authorization_endpoint=ENDPOINT + "?p=b2c_1_signin",
        client_id="cli-app",
        scope="openid",
        redirect_uri=REDIRECT,
    )
    query = parse_qs(urlsplit(request.url).query)
    assert query["p"] == ["b2c_1_signin"]
    assert "client_id" in query


def test_given_secrets_are_used_as_is():
    request = build_authorization_request(
        authorization_endpoint=ENDPOINT,
        client_id="cli-app",
        scope="openid",
        redirect_uri=REDIRECT,
        state="st",
        nonce="nc",
        code_verifier="v" * 43,
    )
    assert (request.state, request.nonce, request.codeVerifier) == ("st", "nc", "v" * 43)


def test_each_request_has_fresh_secrets():
    def build():
        return build_authorization_request(
            authorization_endpoint=ENDPOINT, client_id="cli-app", scope="openid", redirect_uri=REDIRECT
        )

    first, second = build(), build()
    assert first.state != second.state
    assert first.nonce != second.nonce
    assert first.codeVerifier != second.codeVerifier


def test_parse_callback_reads_code_and_state():
    callback = parse_callback_query("code=abc&state=xyz")
    assert (callback.code, callback.state, callback.error) == ("abc", "xyz", None)
    assert callback.is_complete is True


def test_parse_callback_reads_error_and_description():
    callback = parse_callback_query("error=access_denied&error_description=User+cancelled&state=xyz")
    assert callback.error == "access_denied"
    assert callback.errorDescription == "User cancelled"
    assert callback.is_complete is True


def test_parse_callback_without_answer_is_incomplete():
    assert parse_callback_query("").is_complete is False
    assert parse_callback_query("state=xyz").is_complete is False


def test_parse_callback_keeps_the_first_repeated_value():
    assert parse_callback_query("code=first&code=second&state=s").code == "first"


@pytest.mark.parametrize(
    "callback, expected",
    [
        (AuthorizationCodeCallback(code="abc", state="xyz"), None),
        (AuthorizationCodeCallback(code="abc", state="other"), CallbackProblem.STATE),
        (AuthorizationCodeCallback(code="abc"), CallbackProblem.STATE),
        (AuthorizationCodeCallback(error="access_denied", state="xyz"), CallbackProblem.ERROR),
        (AuthorizationCodeCallback(error="access_denied", state="other"), CallbackProblem.STATE),
        (AuthorizationCodeCallback(state="xyz"), CallbackProblem.CODE),
        (AuthorizationCodeCallback(code="abc", state="xyá"), CallbackProblem.STATE),
    ],
)
def test_callback_problem(callback, expected):
    assert callback_problem(callback, "xyz") == expected


def test_grant_joins_the_callback_code_with_the_request_secrets():
    request = build_authorization_request(
        authorization_endpoint=ENDPOINT, client_id="cli-app", scope="openid", redirect_uri=REDIRECT
    )
    grant = grant_from_callback(request, AuthorizationCodeCallback(code="abc", state=request.state))
    assert grant.code == "abc"
    assert grant.codeVerifier == request.codeVerifier
    assert grant.redirectUri == REDIRECT
    assert grant.nonce == request.nonce


def test_grant_refuses_a_callback_without_code():
    request = build_authorization_request(
        authorization_endpoint=ENDPOINT, client_id="cli-app", scope="openid", redirect_uri=REDIRECT
    )
    with pytest.raises(ValueError):
        grant_from_callback(request, AuthorizationCodeCallback(state=request.state))

