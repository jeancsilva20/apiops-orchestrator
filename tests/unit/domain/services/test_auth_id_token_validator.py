import base64
import json

import pytest

from apiops_orchestrator.domain.services.auth_id_token_validator import (
    IdTokenProblem,
    decode_claims,
    id_token_problems,
)

ISSUER = "https://login.example.test/tenant/v2.0"
CLIENT = "cli-app"
NONCE = "n0nc3"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def jwt(claims: dict) -> str:
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = _b64url(json.dumps(claims).encode())
    return f"{header}.{payload}.c2ln"


def claims(**overrides) -> dict:
    data = {"iss": ISSUER, "aud": CLIENT, "exp": 1893499200, "nonce": NONCE, "sub": "user-1"}
    data.update(overrides)
    return data


def problems(token: str) -> list:
    return id_token_problems(token, issuer=ISSUER, client_id=CLIENT, nonce=NONCE)


def test_token_bound_to_this_login_has_no_problems():
    assert problems(jwt(claims())) == []


def test_decode_claims_reads_the_payload_without_padding():
    assert decode_claims(jwt(claims()))["sub"] == "user-1"


@pytest.mark.parametrize("token", ["", "abc", "a.b", "a.b.c.d", "h.!!!.s", f"h.{_b64url(b'[1,2]')}.s", f"h.{_b64url(b'not json')}.s"])
def test_malformed_tokens_report_format_only(token):
    assert problems(token) == [IdTokenProblem.FORMAT]


@pytest.mark.parametrize("literal", ["Infinity", "-Infinity", "NaN", "1e400"])
def test_non_standard_json_numbers_report_format(literal):
    payload = _b64url(f'{{"iss":"{ISSUER}","aud":"{CLIENT}","exp":{literal},"nonce":"{NONCE}"}}'.encode())
    assert problems(f"h.{payload}.s") == [IdTokenProblem.FORMAT]


def test_wrong_issuer():
    assert problems(jwt(claims(iss="https://other.example.test"))) == [IdTokenProblem.ISS]


def test_wrong_audience():
    assert problems(jwt(claims(aud="other-app"))) == [IdTokenProblem.AUD]


def test_audience_list_with_matching_azp_is_fine():
    assert problems(jwt(claims(aud=[CLIENT, "other-app"], azp=CLIENT))) == []


def test_single_audience_in_a_list_needs_no_azp():
    assert problems(jwt(claims(aud=[CLIENT]))) == []


def test_audience_list_without_azp_is_rejected():
    assert problems(jwt(claims(aud=[CLIENT, "other-app"]))) == [IdTokenProblem.AZP]


def test_azp_present_must_match_even_with_single_audience():
    assert problems(jwt(claims(azp="other-app"))) == [IdTokenProblem.AZP]


@pytest.mark.parametrize("exp", [0, None, "soon"])
def test_expiry_is_not_checked(exp):
    data = claims(exp=exp)
    if exp is None:
        del data["exp"]
    assert problems(jwt(data)) == []


def test_wrong_nonce():
    assert problems(jwt(claims(nonce="other"))) == [IdTokenProblem.NONCE]


def test_missing_nonce():
    data = claims()
    del data["nonce"]
    assert problems(jwt(data)) == [IdTokenProblem.NONCE]


def test_all_failures_are_reported_together():
    token = jwt({"iss": "x", "aud": "y", "nonce": "z"})
    assert problems(token) == [IdTokenProblem.ISS, IdTokenProblem.AUD, IdTokenProblem.NONCE]
