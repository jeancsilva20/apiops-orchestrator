from typing import ClassVar, FrozenSet, Optional

from apiops_orchestrator.domain.models.field_types import MaskedReprModel, NonBlankStr


class AuthorizationCodeRequest(MaskedReprModel):
    """The authorization URL to open plus the per-attempt secrets the callback and the token exchange need."""

    model_config = {"frozen": True}
    secret_fields: ClassVar[FrozenSet[str]] = frozenset({"url", "state", "nonce", "codeVerifier"})

    url: NonBlankStr
    state: NonBlankStr
    nonce: NonBlankStr
    codeVerifier: NonBlankStr
    redirectUri: NonBlankStr


class AuthorizationCodeCallback(MaskedReprModel):
    """What the IdP sent back to the redirect URI."""

    model_config = {"frozen": True}
    secret_fields: ClassVar[FrozenSet[str]] = frozenset({"code", "state"})

    code: Optional[str] = None
    state: Optional[str] = None
    error: Optional[str] = None
    errorDescription: Optional[str] = None

    @property
    def is_complete(self) -> bool:
        """True when the IdP answered, with a code or an error."""
        return bool(self.code or self.error)
