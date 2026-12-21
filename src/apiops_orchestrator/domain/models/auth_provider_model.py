from enum import Enum
from typing import Optional

from pydantic import BaseModel, model_validator

from apiops_orchestrator.domain.models.field_types import NonBlankStr


class ProviderType(str, Enum):
    """Provider types this version of the `sen` can log in with."""

    BROWSER = "browser"
    GATEWAY_APP = "gateway_app"


class AuthProvider(BaseModel):
    """A login provider published by the Auth API (`GET /providers`).

    `type` is kept as published so an unsupported provider can be named in
    the refusal; `browser` providers carry what the OIDC flow needs.
    """

    model_config = {"frozen": True}

    name: NonBlankStr
    type: NonBlankStr
    isDefault: bool = False
    brokerUrl: NonBlankStr
    issuer: Optional[str] = None
    clientId: Optional[str] = None
    scope: Optional[str] = None

    @model_validator(mode="after")
    def _browser_needs_oidc_settings(self) -> "AuthProvider":
        if self.type != ProviderType.BROWSER.value:
            return self
        if not (self.issuer or "").strip().startswith("https://"):
            raise ValueError("browser provider requires an https issuer")
        if not (self.clientId or "").strip():
            raise ValueError("browser provider requires a clientId")
        if "openid" not in (self.scope or "").split():
            raise ValueError("browser provider requires 'openid' in scope")
        return self

    @property
    def supported_type(self) -> Optional[ProviderType]:
        """The known type, or None when this version does not support it."""
        try:
            return ProviderType(self.type)
        except ValueError:
            return None
