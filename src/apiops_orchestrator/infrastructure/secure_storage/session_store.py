import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from apiops_orchestrator.config import settings as settings_module
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.ports.session_store_port import (
    SessionStoreError,
    SessionStorePort,
)

logger = logging.getLogger(__name__)

SESSION_FILE_NAME = ".sen_session"
SAVE_FAILURE_MESSAGE = (
    "Não foi possível gravar a sessão local (verifique as permissões do diretório do aplicativo)."
)
CLEAR_FAILURE_MESSAGE = (
    "Não foi possível remover a sessão local (verifique as permissões do diretório do aplicativo)."
)


class SessionStore(SessionStorePort):
    """Outbound adapter of `SessionStorePort`: the session in a hidden file,
    written atomically with owner-only permissions.

    Defaults to the package directory (`PACKAGE_ROOT`), next to the `.sen`
    credential file; callers may inject another `directory`.
    """

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = Path(directory) if directory else settings_module.PACKAGE_ROOT
        self.session_path = self.directory / SESSION_FILE_NAME

    def save(self, session: LoginSession) -> None:
        payload = session.model_dump_json(exclude_none=True)
        temp_path: Optional[Path] = None
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(
                prefix=f"{SESSION_FILE_NAME}.", suffix=".tmp", dir=str(self.directory)
            )
            temp_path = Path(temp_name)
            with os.fdopen(fd, "w", encoding="utf-8") as file_handle:
                file_handle.write(payload)
                file_handle.flush()
                os.fsync(file_handle.fileno())
            os.chmod(temp_path, 0o600)
            self._mark_hidden_on_windows(temp_path)
            os.replace(temp_path, self.session_path)
            temp_path = None
        except (OSError, UnicodeError) as exc:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("auth.storage.temp_cleanup_failed")
            raise SessionStoreError(SAVE_FAILURE_MESSAGE) from exc

    def load(
        self, now: Optional[datetime] = None, include_expired: bool = False
    ) -> Optional[LoginSession]:
        if not self.session_path.is_file():
            return None
        try:
            raw = self.session_path.read_text(encoding="utf-8")
            session = LoginSession.model_validate_json(raw)
        except (OSError, UnicodeError, ValidationError):
            logger.info("auth.session.file_unreadable")
            return None
        if not include_expired and session.is_expired(now or datetime.now(timezone.utc)):
            logger.info("auth.session.expired")
            return None
        return session

    def clear(self) -> None:
        try:
            self.session_path.unlink(missing_ok=True)
        except OSError as exc:
            raise SessionStoreError(CLEAR_FAILURE_MESSAGE) from exc

    @staticmethod
    def _mark_hidden_on_windows(path: Path) -> None:
        if os.name != "nt":
            return
        try:
            import ctypes

            FILE_ATTRIBUTE_HIDDEN = 0x02
            ctypes.windll.kernel32.SetFileAttributesW(str(path), FILE_ATTRIBUTE_HIDDEN)
        except Exception:
            logger.debug("auth.storage.hidden_attribute_best_effort_failed")
