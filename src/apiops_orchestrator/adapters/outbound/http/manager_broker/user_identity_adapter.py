"""HTTP adapter of `UserIdentityPort`: the broker's `GET /me`."""

import logging
from typing import Any, Dict, Optional

from pydantic import ValidationError
from requests.exceptions import RequestException

from apiops_orchestrator.adapters.outbound.http.common.error_envelope import error_envelope
from apiops_orchestrator.adapters.outbound.http.common.invalid_fields import invalid_fields
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.domain.ports.user_identity_port import (
    UserIdentityPort,
    UserIdentityRejectedError,
    UserIdentityUnavailableError,
    UserIdentityUnexpectedResponseError,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import (
    HttpClient4xxError,
    HttpClientServerError,
)
from apiops_orchestrator.infrastructure.observability.logging import log_duration
from apiops_orchestrator.infrastructure.utils.http_client import HttpClient

logger = logging.getLogger(__name__)

ME_PATH = "/me"
CONSUMER_CLIENT_ID_HEADER = "client_id"


class UserIdentityAdapter(UserIdentityPort):
    """Asks the broker who a token belongs to and translates the answer to `UserIdentity`."""

    def __init__(self, consumer_client_id: Optional[str] = None, max_retries: int = 3) -> None:
        self.consumer_client_id = consumer_client_id
        self.max_retries = max_retries

    def whoami(self, broker_url: str, access_token: str) -> UserIdentity:
        url = f"{broker_url.rstrip('/')}{ME_PATH}"
        headers: Dict[str, str] = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        if self.consumer_client_id:
            headers[CONSUMER_CLIENT_ID_HEADER] = self.consumer_client_id
        try:
            with log_duration(f"{__name__}.whoami"):
                body = HttpClient.request(method="GET", url=url, headers=headers, max_retries=self.max_retries)
        except HttpClient4xxError as exc:
            error, description = error_envelope(exc.body)
            logger.info("broker.me.rejected status_code=%s error=%s", exc.status_code, error)
            raise UserIdentityRejectedError(exc.status_code, error=error, description=description) from exc
        except HttpClientServerError as exc:
            logger.info("broker.me.unavailable reason=server_error")
            raise UserIdentityUnavailableError(str(exc)) from exc
        except RequestException as exc:
            logger.info("broker.me.unavailable reason=connection_failure")
            raise UserIdentityUnavailableError("Broker connection failed or timed out") from exc
        return self._identity_from_wire(body)

    @staticmethod
    def _identity_from_wire(body: Any) -> UserIdentity:
        if not isinstance(body, dict):
            raise UserIdentityUnexpectedResponseError("Broker answer outside the contract: identity is not an object")
        try:
            return UserIdentity.model_validate(
                {
                    "name": body.get("user_name"),
                    "email": body.get("user_email"),
                    "groups": body.get("user_groups"),
                }
            )
        except ValidationError as exc:
            logger.info("broker.me.invalid fields=%s", invalid_fields(exc))
            raise UserIdentityUnexpectedResponseError("Broker answer outside the contract: invalid identity") from exc
