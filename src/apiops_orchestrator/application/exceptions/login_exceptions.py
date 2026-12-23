"""Categorized failures of the login flow.

Each category keeps a stable `exit_code`; each failure builds its own PT-BR
text here, from semantic arguments. The text is short and names no command,
no setting, no internal component and no mechanism: the detail goes to the
log, and the entry point adds the hint of what to run next.
"""

from typing import Dict, List, Optional

from apiops_orchestrator.domain.ports.browser_authorization_port import (
    AuthorizationUnavailability,
)


class LoginError(Exception):
    """Base of the login failures; subclasses categorize with a stable `exit_code`."""

    exit_code = 1

    def __init__(self, message: str, exit_code: int | None = None):
        self.message = message
        if exit_code is not None:
            self.exit_code = exit_code
        super().__init__(self.message)


# --- categories ----------------------------------------------------------------


class AuthenticationRejectedError(LoginError):
    """The platform or the identity provider refused the login."""

    exit_code = 3


class AuthenticationUnavailableError(LoginError):
    """The platform, the identity provider or the local browser flow could not be reached."""

    exit_code = 1


class LoginProtocolError(LoginError):
    """An answer or a callback that does not match this login."""

    exit_code = 4


class SessionPersistenceError(LoginError):
    """The local session file could not be written."""

    exit_code = 5

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message
            or "Não foi possível gravar a sessão local "
            "(verifique as permissões do diretório do aplicativo)."
        )


# --- before any token request (the previous session is kept) ---------------------


class LoginNotConfiguredError(LoginError):
    """Login settings missing; `missing_keys` carries names only."""

    def __init__(self, missing_keys: List[str]) -> None:
        self.missing_keys = list(missing_keys)
        super().__init__("Configuração de login incompleta. Avise o administrador.")


class NoDefaultProviderError(LoginError):
    """No provider name given and the platform publishes no default provider."""

    exit_code = 2

    def __init__(self) -> None:
        super().__init__("Não há provedor de login padrão.")


class ProviderNotOfferedError(LoginError):
    """The named provider is not published; the default one may be used instead."""

    exit_code = 2

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name
        super().__init__(f"Provedor '{provider_name}' não está disponível.")


class UnsupportedProviderError(LoginError):
    """The provider's type has no flow in this version."""

    def __init__(self, provider_name: str, provider_type: str) -> None:
        self.provider_name = provider_name
        self.provider_type = provider_type
        super().__init__(f"O provedor '{provider_name}' não é suportado nesta versão.")


class BrowserLoginUnsupportedError(LoginError):
    """A browser provider was chosen but this installation has no browser flow."""

    def __init__(self) -> None:
        super().__init__("Login pelo navegador não está disponível nesta instalação.")


class CredentialNotFoundError(LoginError):
    """A `gateway_app` provider was chosen and there is no App credential."""

    exit_code = 2

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(message or "Credencial não encontrada.")


# --- unavailable ------------------------------------------------------------------


class ManagerUnreachableError(AuthenticationUnavailableError):
    """Transport failure or 5xx on the platform."""

    def __init__(self) -> None:
        super().__init__("Erro de comunicação com o Manager. Avise o administrador.")


class BrowserAuthorizationUnavailableError(AuthenticationUnavailableError):
    """The browser flow could not run; `reason` says why."""

    TEXTS: Dict[AuthorizationUnavailability, str] = {
        AuthorizationUnavailability.DISCOVERY: (
            "Não foi possível contatar o provedor de identidade."
        ),
        AuthorizationUnavailability.PORT: "Não foi possível abrir a porta local de retorno do login.",
        AuthorizationUnavailability.TIMEOUT: "Tempo esgotado aguardando o login no navegador.",
        AuthorizationUnavailability.PROVIDER: "O provedor escolhido não usa o navegador.",
    }

    def __init__(self, reason: AuthorizationUnavailability) -> None:
        self.reason = reason
        super().__init__(self.TEXTS[reason])


# --- rejected -----------------------------------------------------------------------


class LoginRefusedError(AuthenticationRejectedError):
    """The platform refused the request; `description` is the envelope's, when any."""

    def __init__(self, description: Optional[str] = None) -> None:
        self.description = description
        super().__init__(_with_description("Login recusado", description))


class IdentityProviderRefusedError(AuthenticationRejectedError):
    """The identity provider answered `error` on the callback."""

    def __init__(self, description: Optional[str] = None) -> None:
        self.description = description
        super().__init__(_with_description("O provedor de identidade recusou o login", description))


# --- protocol -----------------------------------------------------------------------


class UnexpectedResponseError(LoginProtocolError):
    """An answer outside the contract; details go only to the log."""

    def __init__(self) -> None:
        super().__init__("Falha na autenticação.")


class IdTokenMismatchError(LoginProtocolError):
    """The `id_token` does not match this login (issuer, audience or nonce)."""

    def __init__(self) -> None:
        super().__init__("Falha na autenticação.")


class IssuerMismatchError(LoginProtocolError):
    """The identity provider's discovery names another issuer."""

    def __init__(self) -> None:
        super().__init__(
            "O provedor de identidade não corresponde ao configurado."
        )


class CallbackMismatchError(LoginProtocolError):
    """The browser callback carries another `state` or no code."""

    def __init__(self) -> None:
        super().__init__("Erro ao realizar login pelo navegador.")


class BrokerUntrustedError(LoginProtocolError):
    """The broker URL informed on login is not https on the host of `AUTH_HOST`."""

    def __init__(self) -> None:
        super().__init__("Não foi possível estabelecer comunicação com o Manager. Avise o administrador.")


# --- broker configuration -----------------------------------------------------------


class BrokerMissingError(LoginError):
    """Neither the login nor `MANAGER_PROXY_URL` informs the broker."""

    def __init__(self) -> None:
        super().__init__("Não foi possível estabelecer comunicação com o Manager. Avise o administrador.")


class FallbackBrokerNotHttpsError(LoginError):
    """`MANAGER_PROXY_URL` is set but is not https."""

    def __init__(self) -> None:
        super().__init__("Não foi possível estabelecer comunicação com o Manager. Avise o administrador.")


def _with_description(prefix: str, description: Optional[str]) -> str:
    return f"{prefix}: {description}" if description else f"{prefix}."
