from abc import ABC, abstractmethod
from typing import Optional

from apiops_orchestrator.domain.models.user_identity_model import UserIdentity


class UserIdentityError(Exception):
    """Base of the contract signals of the user identity port."""


class UserIdentityRejectedError(UserIdentityError):
    """The broker refused the token (HTTP 4xx).

    `error` and `description` come from the broker envelope when the body
    carried one.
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
        super().__init__(f"Broker rejected the identity request (HTTP {status_code}{detail})")


class UserIdentityUnavailableError(UserIdentityError):
    """Broker unreachable or 5xx after the retries."""


class UserIdentityUnexpectedResponseError(UserIdentityError):
    """The broker answered 2xx in a shape outside the contract."""


class UserIdentityPort(ABC):
    """Outbound port for the broker's `GET /me`.

    Implementations raise only the signals above.
    """

    @abstractmethod
    def whoami(self, broker_url: str, access_token: str) -> UserIdentity:
        """Who `access_token` belongs to, according to the broker at `broker_url`."""
