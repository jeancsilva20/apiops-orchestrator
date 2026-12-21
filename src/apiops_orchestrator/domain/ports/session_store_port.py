from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

from apiops_orchestrator.domain.models.login_session_model import LoginSession


class SessionStoreError(Exception):
    """The local session could not be written or removed.

    Never carries session content, only what to do about it. `load` never
    raises: an absent, corrupt or expired session reads as `None`.
    """


class SessionStorePort(ABC):
    """Outbound port of the persisted session (`sen login`).

    The model is the validation authority: implementations store and read the
    typed state and treat anything it rejects as "session absent".
    """

    @abstractmethod
    def save(self, session: LoginSession) -> None:
        """Persists the whole session atomically; failure raises `SessionStoreError`."""

    @abstractmethod
    def load(self, now: Optional[datetime] = None, include_expired: bool = False) -> Optional[LoginSession]:
        """The stored session, or `None` when absent, invalid or, unless `include_expired`, expired."""

    @abstractmethod
    def clear(self) -> None:
        """Removes the stored session; no session is not an error, failure raises `SessionStoreError`."""
