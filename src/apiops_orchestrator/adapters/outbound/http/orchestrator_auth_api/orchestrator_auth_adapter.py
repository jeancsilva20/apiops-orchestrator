"""HTTP adapter of `OrchestratorAuthPort` for the Auth API rev3.

`GET /providers` and `POST /oauth2/token` (form, RFC 6749). The wire is
translated here: snake_case keys become the domain models, OAuth error
envelopes become port signals, and nothing from `requests` crosses the port.
"""

import logging
from typing import Any, Dict, List, Optional

from pydantic import ValidationError
from requests.exceptions import RequestException

from apiops_orchestrator.adapters.outbound.http.common.error_envelope import error_envelope
from apiops_orchestrator.adapters.outbound.http.common.invalid_fields import invalid_fields
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant
from apiops_orchestrator.domain.ports.orchestrator_auth_port import (
    AuthEndpointNotConfiguredError,
    AuthTransportRejectedError,
    AuthTransportUnavailableError,
    AuthUnexpectedResponseError,
    OrchestratorAuthPort,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import (
    HttpClient4xxError,
    HttpClientServerError,
)
from apiops_orchestrator.infrastructure.observability.logging import log_duration
from apiops_orchestrator.infrastructure.utils.http_client import HttpClient

logger = logging.getLogger(__name__)

TOKEN_SUFFIX = "/oauth2/token"
PROVIDERS_SUFFIX = "/providers"
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded"
CONSUMER_CLIENT_ID_HEADER = "client_id"


def _join(host: str, path: str) -> str:
    return f"{host.rstrip('/')}/{path.strip().lstrip('/')}"


def build_login_url(auth_host: Optional[str], login_path: Optional[str]) -> str:
    """The token endpoint from `AUTH_HOST` and `AUTH_LOGIN_PATH`; no fallback."""
    if not (auth_host or "").strip():
        raise AuthEndpointNotConfiguredError(
            missing_keys=["AUTH_HOST"],
            message="Auth host not configured: AUTH_HOST missing.",
        )
    if not (login_path or "").strip():
        raise AuthEndpointNotConfiguredError(
            missing_keys=["AUTH_LOGIN_PATH"],
            message="Token path not configured: AUTH_LOGIN_PATH missing.",
        )
    return _join(str(auth_host), str(login_path))


def build_providers_url(
    auth_host: Optional[str], login_path: Optional[str], providers_path: Optional[str] = None
) -> str:
    """The providers endpoint: `AUTH_PROVIDERS_PATH`, else `AUTH_LOGIN_PATH` with `/oauth2/token` replaced by `/providers`."""
    build_login_url(auth_host, login_path)
    if (providers_path or "").strip():
        return _join(str(auth_host), str(providers_path))
    trimmed = str(login_path).strip().rstrip("/")
    if not trimmed.endswith(TOKEN_SUFFIX):
        raise AuthEndpointNotConfiguredError(
            missing_keys=["AUTH_PROVIDERS_PATH"],
            message=(
                f"Providers path not configured: AUTH_LOGIN_PATH does not end in {TOKEN_SUFFIX} "
                "and AUTH_PROVIDERS_PATH is missing."
            ),
        )
    return _join(str(auth_host), trimmed[: -len(TOKEN_SUFFIX)] + PROVIDERS_SUFFIX)


class OrchestratorAuthAdapter(OrchestratorAuthPort):
    """Translation boundary between the Auth API wire and the port.

    Configuration guards raise before any network call; 4xx becomes
    `AuthTransportRejectedError` with the OAuth envelope; 5xx and network
    failures become `AuthTransportUnavailableError`; 2xx outside the contract
    becomes `AuthUnexpectedResponseError`.
    """

    def __init__(
        self,
        auth_host: Optional[str],
        login_path: Optional[str],
        providers_path: Optional[str] = None,
        consumer_client_id: Optional[str] = None,
        max_retries: int = 3,
    ) -> None:
        self.auth_host = auth_host
        self.login_path = login_path
        self.providers_path = providers_path
        self.consumer_client_id = consumer_client_id
        self.max_retries = max_retries

    def providers(self, name: Optional[str] = None, default_only: bool = False) -> List[AuthProvider]:
        url = build_providers_url(self.auth_host, self.login_path, self.providers_path)
        params: Dict[str, str] = {}
        if name:
            params["name"] = name
        elif default_only:
            params["default"] = "true"
        logger.info(
            "auth.providers.request filter=%s", "name" if name else ("default" if default_only else "all")
        )
        body = self._send(
            "GET", url, headers=self._headers(), log_prefix="auth.providers", params=params or None
        )
        return [self._provider_from_wire(item) for item in self._provider_items(body)]

    def grant_authorization_code(self, provider: AuthProvider, grant: AuthorizationCodeGrant) -> IssuedToken:
        form = {
            "grant_type": "authorization_code",
            "provider": provider.name,
            "code": grant.code,
            "code_verifier": grant.codeVerifier,
            "redirect_uri": grant.redirectUri,
        }
        return self._token(form, provider)

    def grant_client_credentials(self, provider: AuthProvider, credential_b64: str) -> IssuedToken:
        form = {"grant_type": "client_credentials", "provider": provider.name}
        return self._token(form, provider, authorization=f"Basic {credential_b64}")

    def grant_refresh_token(self, provider: AuthProvider, refresh_token: str) -> IssuedToken:
        form = {"grant_type": "refresh_token", "provider": provider.name, "refresh_token": refresh_token}
        return self._token(form, provider)

    def _token(
        self, form: Dict[str, str], provider: AuthProvider, authorization: Optional[str] = None
    ) -> IssuedToken:
        url = build_login_url(self.auth_host, self.login_path)
        headers = {**self._headers(), "Content-Type": FORM_CONTENT_TYPE}
        if authorization:
            headers["Authorization"] = authorization
        logger.info("auth.token.request grant_type=%s", form.get("grant_type"))
        body = self._send("POST", url, headers=headers, log_prefix="auth.token", data=form)
        return self._token_from_wire(body, provider.name)

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.consumer_client_id:
            headers[CONSUMER_CLIENT_ID_HEADER] = self.consumer_client_id
        return headers

    @staticmethod
    def _provider_items(body: Any) -> List[Any]:
        items = body.get("providers") if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise AuthUnexpectedResponseError("Auth API answer outside the contract: providers list missing")
        return items

    @staticmethod
    def _provider_from_wire(item: Any) -> AuthProvider:
        if not isinstance(item, dict):
            raise AuthUnexpectedResponseError("Auth API answer outside the contract: provider is not an object")
        try:
            return AuthProvider.model_validate(
                {
                    "name": item.get("name"),
                    "type": item.get("type"),
                    "isDefault": bool(item.get("default", False)),
                    "brokerUrl": item.get("broker_url"),
                    "issuer": item.get("issuer"),
                    "clientId": item.get("client_id"),
                    "scope": item.get("scope"),
                }
            )
        except ValidationError as exc:
            logger.info("auth.providers.invalid_item fields=%s", invalid_fields(exc))
            raise AuthUnexpectedResponseError("Auth API answer outside the contract: invalid provider") from exc

    @staticmethod
    def _token_from_wire(body: Any, provider_name: str) -> IssuedToken:
        if not isinstance(body, dict):
            raise AuthUnexpectedResponseError("Auth API answer outside the contract: token is not an object")
        echoed = body.get("provider")
        if echoed is not None and str(echoed) != provider_name:
            logger.info("auth.token.provider_mismatch")
            raise AuthUnexpectedResponseError("Auth API answer outside the contract: provider mismatch")
        try:
            return IssuedToken.model_validate(
                {
                    "accessToken": body.get("access_token"),
                    "tokenType": body.get("token_type"),
                    "expiresIn": body.get("expires_in"),
                    "scope": body.get("scope"),
                    "refreshToken": body.get("refresh_token"),
                    "idToken": body.get("id_token"),
                    "brokerUrl": body.get("broker_url"),
                }
            )
        except ValidationError as exc:
            logger.info("auth.token.invalid fields=%s", invalid_fields(exc))
            raise AuthUnexpectedResponseError("Auth API answer outside the contract: invalid token") from exc

    def _send(self, method: str, url: str, *, headers: Dict[str, str], log_prefix: str, **kwargs: Any) -> Any:
        try:
            with log_duration(f"{__name__}.{method.lower()}"):
                return HttpClient.request(
                    method=method, url=url, headers=headers, max_retries=self.max_retries, **kwargs
                )
        except HttpClient4xxError as exc:
            error, description = error_envelope(exc.body)
            logger.info("%s.rejected status_code=%s error=%s", log_prefix, exc.status_code, error)
            raise AuthTransportRejectedError(exc.status_code, error=error, description=description) from exc
        except HttpClientServerError as exc:
            logger.info("%s.unavailable reason=server_error", log_prefix)
            raise AuthTransportUnavailableError(str(exc)) from exc
        except RequestException as exc:
            logger.info("%s.unavailable reason=connection_failure", log_prefix)
            raise AuthTransportUnavailableError("Auth API connection failed or timed out") from exc
