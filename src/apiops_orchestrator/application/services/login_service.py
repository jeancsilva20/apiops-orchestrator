"""Use cases of `sen login`: choose the provider, obtain a token, resolve the
broker, identify the person at the broker and persist the session.

Depends only on ports and on values received by the constructor.
"""

import logging
from typing import Callable, Dict, Optional, TypeVar
from urllib.parse import urlsplit

from apiops_orchestrator.application.exceptions.login_exceptions import (
    BrokerMissingError,
    BrokerUntrustedError,
    BrowserAuthorizationUnavailableError,
    BrowserLoginUnsupportedError,
    CallbackMismatchError,
    CredentialNotFoundError,
    FallbackBrokerNotHttpsError,
    IdentityProviderRefusedError,
    IdTokenMismatchError,
    IssuerMismatchError,
    LoginError,
    LoginNotConfiguredError,
    LoginRefusedError,
    ManagerUnreachableError,
    NoDefaultProviderError,
    ProviderNotOfferedError,
    SessionPersistenceError,
    UnexpectedResponseError,
    UnsupportedProviderError,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider, ProviderType
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity
from apiops_orchestrator.domain.ports.browser_authorization_port import (
    AuthorizationRefusal,
    AuthorizationRejectedError,
    AuthorizationUnavailableError,
    BrowserAuthorizationPort,
)
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    AuthEndpointNotConfiguredError,
    AuthTransportRejectedError,
    AuthTransportUnavailableError,
    AuthUnexpectedResponseError,
    OrchestratorAuthPort,
)
from apiops_orchestrator.domain.ports.session_store_port import (
    SessionStoreError,
    SessionStorePort,
)
from apiops_orchestrator.domain.ports.user_identity_port import (
    UserIdentityPort,
    UserIdentityRejectedError,
    UserIdentityUnavailableError,
    UserIdentityUnexpectedResponseError,
)
from apiops_orchestrator.domain.services.auth_id_token_validator import id_token_problems
from apiops_orchestrator.infrastructure.observability.logging import (
    clear_operation_context,
    log_duration,
    set_span_id,
    set_status,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")
TokenFlow = Callable[[], IssuedToken]


class LoginService:
    """`login(provider_name)`: the provider's `type` chooses the flow; every
    failure after the token is requested discards the previous session, while
    what fails before it (no browser flow, no App credential) keeps it.

    Failures are the subclasses of `LoginError`, which carry the text.
    """

    def __init__(
        self,
        auth: OrchestratorAuthPort,
        identity: UserIdentityPort,
        session_store: SessionStorePort,
        browser: Optional[BrowserAuthorizationPort] = None,
        *,
        fallback_broker_url: Optional[str] = None,
        auth_host: Optional[str] = None,
        credential_b64: Optional[str] = None,
    ) -> None:
        self.auth = auth
        self.identity = identity
        self.session_store = session_store
        self.browser = browser
        self.fallback_broker_url = fallback_broker_url
        self.auth_host = auth_host
        self.credential_b64 = credential_b64

    def login(self, provider_name: Optional[str] = None) -> LoginSession:
        set_span_id()
        set_status("IN PROGRESS")
        logger.info("auth.login.started")
        try:
            provider = self._choose_provider((provider_name or "").strip() or None)
            flow = self._flow_for(provider)
            try:
                token = flow()
                broker_url = self._resolve_broker(provider, token)
                identity = self._identify(broker_url, token)
                session = LoginSession(
                    provider=provider, token=token, identity=identity, brokerUrl=broker_url
                )
                self._persist(session)
            except LoginError:
                self._discard_previous_session()
                raise
        except LoginError as exc:
            set_status("FAILURE")
            logger.info("auth.login.failure category=%s", type(exc).__name__)
            clear_operation_context()
            raise
        set_status("SUCCESS")
        logger.info("auth.login.success provider_type=%s", provider.type)
        clear_operation_context()
        return session

    # --- provider ------------------------------------------------------------

    def _choose_provider(self, name: Optional[str]) -> AuthProvider:
        candidates = self._call_auth(
            "auth.login.providers",
            lambda: self.auth.providers(name=name) if name else self.auth.providers(default_only=True),
        )
        if not candidates:
            if name:
                raise ProviderNotOfferedError(name)
            raise NoDefaultProviderError()
        if len(candidates) > 1:
            logger.error("auth.login.providers_ambiguous count=%s", len(candidates))
            raise UnexpectedResponseError()
        provider = candidates[0]
        logger.info("auth.login.provider_chosen type=%s", provider.type)
        return provider

    def _flow_for(self, provider: AuthProvider) -> TokenFlow:
        flows: Dict[ProviderType, Callable[[AuthProvider], TokenFlow]] = {
            ProviderType.BROWSER: self._browser_flow,
            ProviderType.GATEWAY_APP: self._app_flow,
        }
        supported = provider.supported_type
        builder = flows.get(supported) if supported is not None else None
        if builder is None:
            logger.error("auth.login.provider_unsupported type=%s", provider.type)
            raise UnsupportedProviderError(provider.name, provider.type)
        return builder(provider)

    # --- browser -------------------------------------------------------------

    def _browser_flow(self, provider: AuthProvider) -> TokenFlow:
        browser = self.browser
        if browser is None:
            raise BrowserLoginUnsupportedError()

        def run() -> IssuedToken:
            try:
                with log_duration("auth.login.browser"):
                    grant = browser.authorize(provider)
            except AuthorizationRejectedError as exc:
                raise _browser_rejection(exc) from exc
            except AuthorizationUnavailableError as exc:
                raise BrowserAuthorizationUnavailableError(exc.reason) from exc
            token = self._call_auth(
                "auth.login.token", lambda: self.auth.grant_authorization_code(provider, grant)
            )
            self._check_id_token(provider, token, grant.nonce)
            return token

        return run

    @staticmethod
    def _check_id_token(provider: AuthProvider, token: IssuedToken, nonce: str) -> None:
        if not token.idToken:
            return
        problems = id_token_problems(
            token.idToken, issuer=str(provider.issuer), client_id=str(provider.clientId), nonce=nonce
        )
        if problems:
            logger.error("auth.login.id_token_invalid checks=%s", ",".join(p.value for p in problems))
            raise IdTokenMismatchError()

    # --- gateway app ----------------------------------------------------------

    def _app_flow(self, provider: AuthProvider) -> TokenFlow:
        credential = (self.credential_b64 or "").strip()
        if not credential:
            logger.error("auth.login.credential_missing")
            raise CredentialNotFoundError()

        def run() -> IssuedToken:
            return self._call_auth(
                "auth.login.token", lambda: self.auth.grant_client_credentials(provider, credential)
            )

        return run

    # --- token, broker, identity ---------------------------------------------

    @staticmethod
    def _call_auth(label: str, call: Callable[[], T]) -> T:
        """Runs a call of the auth port translating its signals."""
        try:
            with log_duration(label):
                return call()
        except AuthEndpointNotConfiguredError as exc:
            logger.error("auth.login.not_configured keys=%s", ",".join(exc.missing_keys))
            raise LoginNotConfiguredError(exc.missing_keys) from exc
        except AuthTransportRejectedError as exc:
            raise LoginRefusedError(exc.description) from exc
        except AuthTransportUnavailableError as exc:
            raise ManagerUnreachableError() from exc
        except AuthUnexpectedResponseError as exc:
            raise UnexpectedResponseError() from exc

    def _resolve_broker(self, provider: AuthProvider, token: IssuedToken) -> str:
        for candidate, origin in ((token.brokerUrl, "token"), (provider.brokerUrl, "provider")):
            if not candidate:
                continue
            if not self._trusted_broker(candidate):
                logger.error("auth.login.broker_untrusted origin=%s", origin)
                raise BrokerUntrustedError()
            logger.info("auth.login.broker origin=%s", origin)
            return candidate
        if self.fallback_broker_url:
            if urlsplit(self.fallback_broker_url).scheme != "https":
                logger.error("auth.login.broker_fallback_not_https")
                raise FallbackBrokerNotHttpsError()
            logger.info("auth.login.broker origin=fallback")
            return self.fallback_broker_url
        logger.error("auth.login.broker_missing")
        raise BrokerMissingError()

    def _trusted_broker(self, url: str) -> bool:
        """https and on the host of `AUTH_HOST`."""
        candidate = urlsplit(url)
        expected = urlsplit(self.auth_host or "")
        return (
            candidate.scheme == "https"
            and bool(candidate.hostname)
            and candidate.hostname == expected.hostname
        )

    def _identify(self, broker_url: str, token: IssuedToken) -> UserIdentity:
        try:
            with log_duration("auth.login.identity"):
                return self.identity.whoami(broker_url, token.accessToken)
        except UserIdentityRejectedError as exc:
            raise LoginRefusedError(exc.description) from exc
        except UserIdentityUnavailableError as exc:
            raise ManagerUnreachableError() from exc
        except UserIdentityUnexpectedResponseError as exc:
            raise UnexpectedResponseError() from exc

    # --- session -------------------------------------------------------------

    def _persist(self, session: LoginSession) -> None:
        try:
            self.session_store.save(session)
        except SessionStoreError as exc:
            raise SessionPersistenceError() from exc

    def _discard_previous_session(self) -> None:
        try:
            self.session_store.clear()
        except SessionStoreError:
            logger.warning("auth.login.previous_session_not_cleared")


def _browser_rejection(exc: AuthorizationRejectedError) -> LoginError:
    if exc.reason is AuthorizationRefusal.ERROR:
        return IdentityProviderRefusedError(exc.description)
    if exc.reason is AuthorizationRefusal.ISSUER:
        return IssuerMismatchError()
    return CallbackMismatchError()
