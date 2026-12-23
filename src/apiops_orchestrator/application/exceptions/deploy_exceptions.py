"""Erros de negócio do `sen deploy`: `message` em PT-BR e `exit_code` (1 falha, 3 governança)."""

from typing import TYPE_CHECKING, List, Optional

from apiops_orchestrator.application.enums.manager_failure_kind_enum import (
    ManagerFailureKind,
)

if TYPE_CHECKING:  # pragma: no cover
    from apiops_orchestrator.application.models.deploy_view import DeployView

NO_DEPLOYMENT = "Nenhum deploy foi feito."


class DeployError(Exception):
    """Base dos erros do `sen deploy`; `failure_kind` é a família da falha do Manager, quando houve uma."""

    exit_code = 1
    failure_kind: Optional[ManagerFailureKind] = None

    def __init__(self, message: str, failure_kind: Optional[ManagerFailureKind] = None):
        self.message = message
        if failure_kind is not None:
            self.failure_kind = failure_kind
        super().__init__(self.message)


class DeployGovernanceBlockedError(DeployError):
    """O stage da revisão não libera o deploy no ambiente alvo."""

    exit_code = 3

    def __init__(
        self,
        workflow_id: Optional[int],
        stage_id: Optional[int],
        violations: List[str],
    ):
        listed = "\n".join(f"  - {v}" for v in violations) or "  - motivo não informado"
        where = f"workflow {workflow_id}" + (
            f", stage {stage_id}" if stage_id is not None else ""
        )
        super().__init__(
            "A governança do Manager não libera este deploy:\n\n"
            f"{listed}\n\n{NO_DEPLOYMENT} ({where})"
        )
        self.workflow_id = workflow_id
        self.stage_id = stage_id
        self.violations = list(violations)


class DeployFailedError(DeployError):
    """O deploy foi tentado e não terminou conferido; carrega o resultado com `FAILED`."""

    def __init__(
        self, message: str, view: "DeployView", failure_kind: Optional[ManagerFailureKind] = None
    ):
        super().__init__(message, failure_kind)
        self.view = view
