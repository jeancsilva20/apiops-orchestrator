from typing import ClassVar, FrozenSet, Optional

from apiops_orchestrator.domain.models.field_types import MaskedReprModel, NonBlankStr


class PlatformAccess(MaskedReprModel):
    """What a command needs to call the Manager and the Adaptive Governance through the broker.

    `baseUrl` is the broker recorded in the session; `consumerClientId` identifies the
    channel (CLI, pipeline) to the gateway and is not a secret.
    """

    model_config = {"frozen": True}
    secret_fields: ClassVar[FrozenSet[str]] = frozenset({"accessToken"})

    baseUrl: NonBlankStr
    accessToken: NonBlankStr
    consumerClientId: Optional[str] = None
