"""Failures of resolving the access to the platform before a command runs."""

from apiops_orchestrator.application.exceptions.login_exceptions import (
    AuthenticationRejectedError,
)


class SessionMissingError(AuthenticationRejectedError):
    """No valid session: nothing is sent to the platform."""

    def __init__(self) -> None:
        super().__init__("Sessão inválida ou ausente.")
