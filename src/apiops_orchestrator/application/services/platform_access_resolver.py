"""The single point where a command obtains its access to the platform."""

import logging
from datetime import datetime, timezone
from typing import Optional

from apiops_orchestrator.application.exceptions.platform_access_exceptions import (
    SessionMissingError,
)
from apiops_orchestrator.application.services.session_refresher import SessionRefresher
from apiops_orchestrator.domain.models.platform_access_model import PlatformAccess
from apiops_orchestrator.domain.ports.orchestrator_auth_port import OrchestratorAuthPort
from apiops_orchestrator.domain.ports.session_store_port import SessionStorePort

logger = logging.getLogger(__name__)


class PlatformAccessResolver:
    """Broker, token and channel of the stored session, renewed first when needed."""

    def __init__(
        self,
        session_store: SessionStorePort,
        auth: OrchestratorAuthPort,
        consumer_client_id: Optional[str] = None,
        *,
        refresher: Optional[SessionRefresher] = None,
    ) -> None:
        self.session_store = session_store
        self.consumer_client_id = consumer_client_id
        self.refresher = refresher or SessionRefresher(session_store, auth)

    def resolve(self, now: Optional[datetime] = None) -> PlatformAccess:
        moment = now or datetime.now(timezone.utc)
        session = self.refresher.refresh_if_needed(moment)
        if session is None or session.is_expired(moment):
            logger.info("auth.platform_access.denied reason=%s", "absent" if session is None else "expired")
            raise SessionMissingError()
        logger.info("auth.platform_access.resolved provider_type=%s", session.provider.type)
        return PlatformAccess(
            baseUrl=session.brokerUrl,
            accessToken=session.token.accessToken,
            consumerClientId=self.consumer_client_id,
        )
