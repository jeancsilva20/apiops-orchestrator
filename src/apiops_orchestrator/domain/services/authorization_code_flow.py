"""Pure pieces of the OAuth authorization code flow with PKCE (RFC 7636), `state` and OIDC `nonce`."""

import base64
import hashlib
import secrets
from enum import Enum
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlsplit

from apiops_orchestrator.domain.models.authorization_code_model import (
    AuthorizationCodeCallback,
    AuthorizationCodeRequest,
)
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant

CODE_CHALLENGE_METHOD = "S256"


class CallbackProblem(str, Enum):
    """Why a callback cannot be accepted."""

    STATE = "state"
    ERROR = "error"
    CODE = "code"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def new_code_verifier() -> str:
    """A fresh PKCE verifier: 86 unreserved characters (RFC 7636 §4.1)."""
    return _b64url(secrets.token_bytes(64))


def code_challenge_s256(code_verifier: str) -> str:
    """The S256 challenge of a verifier (RFC 7636 §4.2)."""
    return _b64url(hashlib.sha256(code_verifier.encode("ascii")).digest())


def new_random_value() -> str:
    """A fresh unguessable value for `state` or `nonce`."""
    return _b64url(secrets.token_bytes(32))


def build_authorization_request(
    *,
    authorization_endpoint: str,
    client_id: str,
    scope: str,
    redirect_uri: str,
    state: Optional[str] = None,
    nonce: Optional[str] = None,
    code_verifier: Optional[str] = None,
) -> AuthorizationCodeRequest:
    """Builds the authorization URL; secrets not given are generated."""
    state = state or new_random_value()
    nonce = nonce or new_random_value()
    code_verifier = code_verifier or new_code_verifier()
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge_s256(code_verifier),
        "code_challenge_method": CODE_CHALLENGE_METHOD,
    }
    separator = "&" if urlsplit(authorization_endpoint).query else "?"
    return AuthorizationCodeRequest(
        url=f"{authorization_endpoint}{separator}{urlencode(params)}",
        state=state,
        nonce=nonce,
        codeVerifier=code_verifier,
        redirectUri=redirect_uri,
    )


def parse_callback_query(query: str) -> AuthorizationCodeCallback:
    """Reads the callback query string; repeated keys keep the first value."""
    values = parse_qs(query or "", keep_blank_values=False)

    def first(key: str) -> Optional[str]:
        found = values.get(key)
        return found[0] if found else None

    return AuthorizationCodeCallback(
        code=first("code"),
        state=first("state"),
        error=first("error"),
        errorDescription=first("error_description"),
    )


def callback_problem(callback: AuthorizationCodeCallback, expected_state: str) -> Optional[CallbackProblem]:
    """Why the callback cannot be accepted; None when it can."""
    if not callback.state or not secrets.compare_digest(
        callback.state.encode("utf-8"), expected_state.encode("utf-8")
    ):
        return CallbackProblem.STATE
    if callback.error:
        return CallbackProblem.ERROR
    if not callback.code:
        return CallbackProblem.CODE
    return None


def grant_from_callback(
    request: AuthorizationCodeRequest, callback: AuthorizationCodeCallback
) -> AuthorizationCodeGrant:
    """The grant to exchange, from an accepted callback and the request it answers."""
    if not callback.code:
        raise ValueError("callback carries no code; check callback_problem first")
    return AuthorizationCodeGrant(
        code=callback.code,
        codeVerifier=request.codeVerifier,
        redirectUri=request.redirectUri,
        nonce=request.nonce,
    )
