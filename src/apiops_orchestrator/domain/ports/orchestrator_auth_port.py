from abc import ABC, abstractmethod
from typing import List, Optional

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant


class OrchestratorAuthError(Exception):
    """Base of the contract signals of the Auth API port."""


class AuthEndpointNotConfiguredError(OrchestratorAuthError):
    """Auth host or path missing from configuration; raised before any network call.

    `missing_keys` carries key names only, never values.
    """

    def __init__(self, missing_keys: List[str], message: str) -> None:
        self.missing_keys = list(missing_keys)
        super().__init__(message)


class AuthTransportRejectedError(OrchestratorAuthError):
    """The Auth API refused the request (HTTP 4xx).

    `error` and `description` come from the OAuth error envelope when the body
    carried one; the description is the text meant for people.
    """

    def __init__(
        self,
        status_code: int,
        error: Optional[str] = None,
        description: Optional[str] = None,
    ) -> None:
        self.status_code = status_code
        self.error = error
        self.description = description
        detail = f": {error}" if error else ""
        super().__init__(f"Auth API rejected the request (HTTP {status_code}{detail})")


class AuthTransportUnavailableError(OrchestratorAuthError):
    """Auth API unreachable or 5xx after the retries."""


class AuthUnexpectedResponseError(OrchestratorAuthError):
    """The Auth API answered 2xx in a shape outside the rev3 contract."""


class OrchestratorAuthPort(ABC):
    """Outbound port for the Auth API: login providers and OAuth grants.

    Implementations raise only the signals above; transport exceptions never
    cross the port.
    """

    @abstractmethod
    def providers(self, name: Optional[str] = None, default_only: bool = False) -> List[AuthProvider]:
        """`GET /providers` filtered by `name` or by the default flag; empty when nothing matches."""

    @abstractmethod
    def grant_authorization_code(self, provider: AuthProvider, grant: AuthorizationCodeGrant) -> IssuedToken:
        """Exchanges the authorization code grant (PKCE) for a token of `provider`."""

    @abstractmethod
    def grant_client_credentials(self, provider: AuthProvider, credential_b64: str) -> IssuedToken:
        """Exchanges the App credential, sent intact as `Authorization: Basic`, for a token of `provider`."""

    @abstractmethod
    def grant_refresh_token(self, provider: AuthProvider, refresh_token: str) -> IssuedToken:
        """Renews a token of `provider`."""
