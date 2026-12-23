from typing import Optional

from apiops_orchestrator.domain.models.api_visibility_model import ApiVisibility
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.services.api_visibility import visible_to


class ApiAccessGuard:
    """Applies the `api-visibility` rule to the session's identity.

    Returns only the decision: each command answers an invisible API with its
    own exception, as it answers a missing one. Leaves with the change
    `delegate-api-visibility-to-broker`.
    """

    def __init__(self, session: Optional[LoginSession]):
        self._session = session

    def sees_everything(self) -> bool:
        """Without a session nothing is hidden."""
        return self._session is None

    def can_see(self, visibility: ApiVisibility) -> bool:
        """Whether the session's identity sees an API with this visibility."""
        if self._session is None:
            return True
        identity = self._session.identity
        return visible_to(visibility, identity.name, list(identity.groups))
