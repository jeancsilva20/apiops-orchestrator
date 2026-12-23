"""Browser adapter of `BrowserAuthorizationPort`: discovery at the IdP, the
loopback callback and the system browser.

The pure parts (PKCE, authorization URL, callback reading) live in
`domain/services/authorization_code_flow`. Nothing here logs the URL, the
code, the verifier or the nonce.
"""

import logging
import os
import platform
import shutil
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable, Optional, Type
from urllib.parse import urlsplit

from requests.exceptions import RequestException

from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider, ProviderType
from apiops_orchestrator.domain.models.authorization_code_model import AuthorizationCodeCallback
from apiops_orchestrator.domain.models.token_grant_model import AuthorizationCodeGrant
from apiops_orchestrator.domain.ports.browser_authorization_port import (
    AuthorizationRefusal,
    AuthorizationRejectedError,
    AuthorizationUnavailability,
    AuthorizationUnavailableError,
    BrowserAuthorizationPort,
)
from apiops_orchestrator.domain.services.authorization_code_flow import (
    CallbackProblem,
    build_authorization_request,
    callback_problem,
    grant_from_callback,
    parse_callback_query,
)
from apiops_orchestrator.infrastructure.exceptions.http_client_exceptions import HttpClientError
from apiops_orchestrator.infrastructure.utils.http_client import HttpClient

logger = logging.getLogger(__name__)

WELL_KNOWN_SUFFIX = "/.well-known/openid-configuration"
LOOPBACK_HOST = "127.0.0.1"
CALLBACK_PATH = "/callback"
DEFAULT_TIMEOUT_SECONDS = 300

SUCCESS_PAGE = (
    "<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>sen login</title>"
    "<body style='font-family:sans-serif;margin:3em'><h2>Login concluído.</h2>"
    "<p>Pode fechar esta janela e voltar ao terminal.</p></body></html>"
)
FAILURE_PAGE = (
    "<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>sen login</title>"
    "<body style='font-family:sans-serif;margin:3em'><h2>Login não concluído.</h2>"
    "<p>Volte ao terminal para ver o motivo.</p></body></html>"
)


def _is_wsl() -> bool:
    return bool(os.environ.get("WSL_DISTRO_NAME")) or "microsoft" in platform.release().lower()


def open_system_browser(url: str) -> bool:
    """Opens `url` in the person's browser; in WSL without `xdg-open`, through Windows PowerShell."""
    if _is_wsl() and not shutil.which("xdg-open"):
        quoted = url.replace("'", "''")
        command = ["powershell.exe", "-NoProfile", "-Command", f"Start-Process '{quoted}'"]
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            return False
    try:
        return bool(webbrowser.open(url, new=2))
    except Exception:
        return False


class _CallbackServer:
    """Loopback HTTP server that keeps the first complete callback it receives."""

    def __init__(self, timeout_seconds: float) -> None:
        self.timeout_seconds = timeout_seconds
        self.result: Optional[AuthorizationCodeCallback] = None
        self._done = threading.Event()
        try:
            self._server = HTTPServer((LOOPBACK_HOST, 0), self._handler())
        except OSError as exc:
            raise AuthorizationUnavailableError(AuthorizationUnavailability.PORT) from exc
        self.port = self._server.server_address[1]
        self.redirect_uri = f"http://{LOOPBACK_HOST}:{self.port}{CALLBACK_PATH}"
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True
        )

    def __enter__(self) -> "_CallbackServer":
        self._thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    def wait(self) -> AuthorizationCodeCallback:
        if not self._done.wait(self.timeout_seconds) or self.result is None:
            raise AuthorizationUnavailableError(AuthorizationUnavailability.TIMEOUT)
        return self.result

    def _handler(self) -> Type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                """Silenced: the request line carries the code and the state."""

            def do_GET(self) -> None:
                split = urlsplit(self.path)
                if split.path != CALLBACK_PATH:
                    self._answer(404, "")
                    return
                if (self.headers.get("Host") or "").strip() != f"{LOOPBACK_HOST}:{server.port}":
                    self._answer(400, "")
                    return
                callback = parse_callback_query(split.query)
                if not callback.is_complete:
                    self._answer(400, "")
                    return
                if server._done.is_set():
                    self._answer(409, FAILURE_PAGE)
                    return
                server.result = callback
                server._done.set()
                self._answer(200, SUCCESS_PAGE if callback.code else FAILURE_PAGE)

            def _answer(self, status: int, page: str) -> None:
                body = page.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                if body:
                    self.wfile.write(body)

        return Handler


class BrowserAuthorizationAdapter(BrowserAuthorizationPort):
    """Runs the authorization-code flow of a `browser` provider end to end.

    `on_authorization_url` receives the URL before the browser opens, so the
    person can paste it when the browser does not open by itself.
    """

    def __init__(
        self,
        on_authorization_url: Callable[[str], None],
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        open_browser: Optional[Callable[[str], bool]] = None,
        max_retries: int = 1,
    ) -> None:
        self.on_authorization_url = on_authorization_url
        self.timeout_seconds = timeout_seconds
        self.open_browser = open_browser or open_system_browser
        self.max_retries = max_retries

    def authorize(self, provider: AuthProvider) -> AuthorizationCodeGrant:
        if provider.supported_type is not ProviderType.BROWSER:
            raise AuthorizationUnavailableError(AuthorizationUnavailability.PROVIDER)
        authorization_endpoint = self._authorization_endpoint(provider)
        with _CallbackServer(self.timeout_seconds) as server:
            request = build_authorization_request(
                authorization_endpoint=authorization_endpoint,
                client_id=str(provider.clientId),
                scope=str(provider.scope),
                redirect_uri=server.redirect_uri,
            )
            self.on_authorization_url(request.url)
            if not self.open_browser(request.url):
                logger.info("auth.browser.open_failed")
            callback = server.wait()
        problem = callback_problem(callback, request.state)
        if problem is CallbackProblem.ERROR:
            logger.info("auth.browser.rejected reason=error")
            raise AuthorizationRejectedError(
                AuthorizationRefusal.ERROR, callback.errorDescription or callback.error
            )
        if problem is not None:
            logger.info("auth.browser.rejected reason=%s", problem.value)
            raise AuthorizationRejectedError(AuthorizationRefusal(problem.value))
        return grant_from_callback(request, callback)

    def _authorization_endpoint(self, provider: AuthProvider) -> str:
        """Reads the discovery document at the IdP and checks it is the provider's issuer."""
        url = str(provider.issuer).rstrip("/") + WELL_KNOWN_SUFFIX
        try:
            document = HttpClient.request(
                method="GET", url=url, headers={"Accept": "application/json"}, max_retries=self.max_retries
            )
        except (HttpClientError, RequestException) as exc:
            logger.info("auth.browser.discovery_unavailable")
            raise AuthorizationUnavailableError(AuthorizationUnavailability.DISCOVERY) from exc
        if not isinstance(document, dict):
            logger.info("auth.browser.discovery_invalid")
            raise AuthorizationUnavailableError(AuthorizationUnavailability.DISCOVERY)
        if document.get("issuer") != provider.issuer:
            logger.info("auth.browser.rejected reason=issuer")
            raise AuthorizationRejectedError(AuthorizationRefusal.ISSUER)
        endpoint = document.get("authorization_endpoint")
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            logger.info("auth.browser.discovery_invalid")
            raise AuthorizationUnavailableError(AuthorizationUnavailability.DISCOVERY)
        return endpoint
