from typing import ClassVar, FrozenSet

from apiops_orchestrator.domain.models.field_types import MaskedReprModel, NonBlankStr


class AuthorizationCodeGrant(MaskedReprModel):
    """What the token exchange needs after the browser flow: code, PKCE verifier, redirect and nonce."""

    model_config = {"frozen": True}
    secret_fields: ClassVar[FrozenSet[str]] = frozenset({"code", "codeVerifier", "nonce"})

    code: NonBlankStr
    codeVerifier: NonBlankStr
    redirectUri: NonBlankStr
    nonce: NonBlankStr
