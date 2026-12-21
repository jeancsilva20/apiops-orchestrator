from abc import ABC, abstractmethod
from enum import Enum
from typing import Optional

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant


class BrowserAuthorizationError(Exception):
    """Base of the contract signals of the browser authorization port."""


class AuthorizationRefusal(str, Enum):
    """Why the browser flow produced no grant."""

    ERROR = "error"
    """The IdP answered with `error`: the person cancelled or a policy denied."""
    STATE = "state"
    """The callback does not belong to this attempt."""
    CODE = "code"
    """The callback carried neither a code nor an error."""
    ISSUER = "issuer"
    """The issuer published by the IdP differs from the provider's."""


class AuthorizationRejectedError(BrowserAuthorizationError):
    """The IdP refused, or its answer does not bind to this attempt.

    `description` is the IdP text when it sent one.
    """

    def __init__(self, reason: AuthorizationRefusal, description: Optional[str] = None) -> None:
        self.reason = reason
        self.description = description
        super().__init__(f"Browser authorization rejected ({reason.value})")


class AuthorizationUnavailableError(BrowserAuthorizationError):
    """The flow could not run: discovery unreachable, no loopback port, or the person did not finish in time."""


class BrowserAuthorizationPort(ABC):
    """Outbound port for the interactive part of the `browser` provider.

    Implementations raise only the signals above.
    """

    @abstractmethod
    def authorize(self, provider: AuthProvider) -> AuthorizationCodeGrant:
        """Runs the browser flow for a `browser` provider and returns the grant to exchange."""
