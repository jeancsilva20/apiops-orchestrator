from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.field_types import NonBlankStr
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity


class LoginSession(BaseModel):
    """What a login produced: the provider chosen, the token issued, the identity
    resolved and the broker every command talks to.

    Files written in an earlier shape fail validation and read as "session absent".
    """

    model_config = {"frozen": True}

    provider: AuthProvider
    token: IssuedToken
    identity: UserIdentity
    brokerUrl: NonBlankStr
    """The broker resolved at login, the only one commands read; the token's and the provider's are its inputs."""

    @property
    def scope(self) -> Optional[str]:
        """The token's scope, else the provider's."""
        return self.token.scope or self.provider.scope

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        return self.token.is_expired(now)

    def with_token(self, token: IssuedToken) -> "LoginSession":
        """The same session carrying a renewed token."""
        return self.model_copy(update={"token": token})
