from typing import Optional

from apiops_orchestrator.application.enums.manager_failure_kind_enum import (
    ManagerFailureKind,
)
from apiops_orchestrator.application.exceptions.manager_failure_messages import (
    API_NOT_FOUND_TEMPLATE,
    UNAUTHORIZED_MESSAGE,
)


class CompletenessError(Exception):
    """Base dos erros de negócio do `sen completeness` (a CLI mapeia para exit/msg).

    `failure_kind` is the Manager family, when the failure came from one.
    """

    exit_code = 2
    failure_kind: Optional[ManagerFailureKind] = None

    def __init__(self, message: str, failure_kind: Optional[ManagerFailureKind] = None):
        self.message = message
        if failure_kind is not None:
            self.failure_kind = failure_kind
        super().__init__(self.message)


_NOT_FOUND_TEMPLATE = "Revisão {revision_id} não encontrada."


class CompletenessNotFound(CompletenessError):
    def __init__(self, revision_id: int):
        super().__init__(_NOT_FOUND_TEMPLATE.format(revision_id=revision_id))


class CompletenessApiNotFound(CompletenessError):
    def __init__(self, api_id: int):
        super().__init__(API_NOT_FOUND_TEMPLATE.format(api_id=api_id))


class CompletenessUnauthorized(CompletenessError):
    def __init__(self):
        super().__init__(UNAUTHORIZED_MESSAGE, ManagerFailureKind.UNAUTHORIZED)


class CompletenessDenied(CompletenessError):
    def __init__(self, revision_id: int):
        super().__init__(_NOT_FOUND_TEMPLATE.format(revision_id=revision_id))


GOVERNANCE_UNAVAILABLE_MESSAGE = (
    "A checagem de completude não está disponível: cliente não possui o "
    "Adaptive Governance contratado."
)


class CompletenessGovernanceUnavailable(CompletenessError):
    """The Manager has no Adaptive Governance, so there is no completeness."""

    exit_code = 3

    def __init__(self):
        super().__init__(GOVERNANCE_UNAVAILABLE_MESSAGE)


class CompletenessPlatformError(CompletenessError):
    """Falha da plataforma sem leitura de negócio (erro interno ou indisponível).

    Recebe a mensagem padrão da família, já pronta — nunca status/título HTTP.
    """
