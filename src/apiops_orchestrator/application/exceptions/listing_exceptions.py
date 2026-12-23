from typing import Optional

from apiops_orchestrator.application.enums.manager_failure_kind_enum import (
    ManagerFailureKind,
)
from apiops_orchestrator.application.exceptions.manager_failure_messages import (
    API_NOT_FOUND_TEMPLATE,
)


class ListingError(Exception):
    """Base of the listing failures; `failure_kind` is the Manager family, when it came from one."""

    exit_code = 1
    failure_kind: Optional[ManagerFailureKind] = None

    def __init__(
        self,
        message: str,
        exit_code: int | None = None,
        failure_kind: Optional[ManagerFailureKind] = None,
    ):
        self.message = message
        if exit_code is not None:
            self.exit_code = exit_code
        if failure_kind is not None:
            self.failure_kind = failure_kind
        super().__init__(self.message)


class ApiCollectionError(ListingError):
    exit_code = 1


class ApiNotFound(ApiCollectionError):
    def __init__(self, api_id: int):
        super().__init__(API_NOT_FOUND_TEMPLATE.format(api_id=api_id))

class InvalidWindow(ApiCollectionError):
    _TEMPLATES = {
        "ge_zero": "--{param} deve ser maior ou igual a zero.",
        "gt_zero": "--{param} deve ser maior que zero.",
    }

    def __init__(self, param: str, rule: str):
        super().__init__(self._TEMPLATES[rule].format(param=param))
