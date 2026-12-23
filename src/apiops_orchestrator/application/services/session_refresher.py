"""Best-effort renewal of the session token before a command runs."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    OrchestratorAuthError,
    OrchestratorAuthPort,
)
from apiops_orchestrator.domain.ports.session_store_port import (
    SessionStoreError,
    SessionStorePort,
)
from apiops_orchestrator.infrastructure.observability.logging import log_duration

logger = logging.getLogger(__name__)

DEFAULT_MARGIN_SECONDS = 120


class SessionRefresher:
    """Renews the stored session when it has a refresh token and is about to expire.

    Any failure is only logged: an expired session then reads as absent.
    """

    def __init__(
        self,
        session_store: SessionStorePort,
        auth: OrchestratorAuthPort,
        *,
        margin_seconds: int = DEFAULT_MARGIN_SECONDS,
    ) -> None:
        self.session_store = session_store
        self.auth = auth
        self.margin = timedelta(seconds=margin_seconds)

    def refresh_if_needed(self, now: Optional[datetime] = None) -> Optional[LoginSession]:
        """The stored session, renewed when needed; None when there is none."""
        moment = now or datetime.now(timezone.utc)
        session = self.session_store.load(now=moment, include_expired=True)
        if session is None:
            return None
        refresh_token = session.token.refreshToken
        if not refresh_token:
            return session
        if session.token.expiresAt - moment > self.margin:
            return session
        return self._renew(session, refresh_token) or session

    def _renew(self, session: LoginSession, refresh_token: str) -> Optional[LoginSession]:
        try:
            with log_duration("auth.session.refresh"):
                token = self.auth.grant_refresh_token(session.provider, refresh_token)
        except OrchestratorAuthError as exc:
            logger.warning("auth.session.refresh_failed reason=%s", type(exc).__name__)
            return None
        if not token.refreshToken:
            token = token.model_copy(update={"refreshToken": refresh_token})
        renewed = session.with_token(token)
        try:
            self.session_store.save(renewed)
        except SessionStoreError:
            logger.warning("auth.session.refresh_not_saved")
            return None
        logger.info("auth.session.refreshed rotated=%s", token.refreshToken != refresh_token)
        return renewed
