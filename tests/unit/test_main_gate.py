import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pydantic
import pytest

import apiops_orchestrator.main as main_mod
from apiops_orchestrator.adapters.inbound.cli.cli_adapter import CliError
from apiops_orchestrator.config.settings import Settings
from apiops_orchestrator.domain.models.platform_access_model import PlatformAccess

REPO_ROOT = Path(__file__).resolve().parents[2]
PYTHONPATH_SRC = str(REPO_ROOT / "src")


class RecordingApp:
    def __init__(self):
        self.calls = []

    def __call__(self, obj=None, prog_name=None):
        self.calls.append(obj)
        self.prog_name = prog_name


def _stub_settings(project_root: Path):
    settings = Settings.__new__(Settings)
    object.__setattr__(settings, "PROJECT_ROOT", project_root)
    object.__setattr__(settings, "AUTH_HOST", "https://auth.example.com")
    object.__setattr__(settings, "AUTH_LOGIN_PATH", "/cli-2/orq-auth/v1/oauth2/token")
    object.__setattr__(settings, "SEN_CREDENTIALS", None)
    object.__setattr__(settings, "AUTH_PROVIDERS_PATH", None)
    object.__setattr__(settings, "MANAGER_CLIENT_ID", "cli-channel")
    object.__setattr__(settings, "MANAGER_PROXY_URL", None)
    return settings


def test_login_service_factory_uses_package_root_for_session_store(monkeypatch, tmp_path):
    settings = _stub_settings(project_root=tmp_path / "repo")
    object.__setattr__(settings, "PACKAGE_ROOT", tmp_path)
    monkeypatch.setattr(main_mod, "_load_settings", MagicMock(return_value=settings))

    factory = main_mod.build_login_service_factory()
    service = factory()

    assert service.session_store.session_path == tmp_path / ".sen_session"
    assert service.session_store.directory == tmp_path


def test_login_service_factory_wires_the_adapters_from_settings(monkeypatch, tmp_path):
    settings = _stub_settings(project_root=tmp_path / "repo")
    object.__setattr__(settings, "PACKAGE_ROOT", tmp_path)
    object.__setattr__(settings, "MANAGER_PROXY_URL", "https://gw.example.com/broker")
    object.__setattr__(settings, "SEN_CREDENTIALS", "QmFzZTY0OmJsb2I=")
    monkeypatch.setattr(main_mod, "_load_settings", MagicMock(return_value=settings))
    seen = []

    service = main_mod.build_login_service_factory()(on_authorization_url=seen.append)

    assert service.auth.auth_host == "https://auth.example.com"
    assert service.auth.login_path == "/cli-2/orq-auth/v1/oauth2/token"
    assert service.auth.consumer_client_id == "cli-channel"
    assert service.identity.consumer_client_id == "cli-channel"
    assert service.fallback_broker_url == "https://gw.example.com/broker"
    assert service.auth_host == "https://auth.example.com"
    assert service.credential_b64 == "QmFzZTY0OmJsb2I="
    service.browser.on_authorization_url("https://idp/authorize")
    assert seen == ["https://idp/authorize"]


def test_login_service_factory_without_a_hook_discards_the_url(monkeypatch, tmp_path):
    settings = _stub_settings(project_root=tmp_path / "repo")
    object.__setattr__(settings, "PACKAGE_ROOT", tmp_path)
    monkeypatch.setattr(main_mod, "_load_settings", MagicMock(return_value=settings))

    service = main_mod.build_login_service_factory()()

    assert service.browser.on_authorization_url("https://idp/authorize") is None


def test_platform_access_is_resolved_from_the_session_store_and_the_auth_api(monkeypatch, tmp_path):
    settings = _stub_settings(project_root=tmp_path / "repo")
    object.__setattr__(settings, "PACKAGE_ROOT", tmp_path)
    resolver = MagicMock()
    resolver_cls = MagicMock(return_value=resolver)
    monkeypatch.setattr(main_mod, "PlatformAccessResolver", resolver_cls)

    access = main_mod._build_platform_access(settings)

    assert access is resolver.resolve.return_value
    store, auth, channel = resolver_cls.call_args.args
    assert store.session_path == tmp_path / ".sen_session"
    assert auth.auth_host == "https://auth.example.com"
    assert auth.consumer_client_id == "cli-channel"
    assert channel == "cli-channel"


def test_platform_adapters_point_at_the_broker_of_the_session():
    access = PlatformAccess(
        baseUrl="https://gw.example.com/broker", accessToken="tok", consumerClientId="cli-channel"
    )

    manager = main_mod._manager_adapter(access)
    governance = main_mod._governance_adapter(access)

    for adapter in (manager, governance):
        assert adapter.host == "https://gw.example.com/broker"
        assert adapter.token == "tok"
        assert adapter.consumer_client_id == "cli-channel"


def test_listing_factory_builds_the_service_on_the_broker_without_a_guard(monkeypatch, tmp_path):
    settings = _stub_settings(project_root=tmp_path / "repo")
    object.__setattr__(settings, "PACKAGE_ROOT", tmp_path)
    monkeypatch.setattr(main_mod, "_load_settings", MagicMock(return_value=settings))
    access = PlatformAccess(baseUrl="https://gw.example.com/broker", accessToken="tok")
    monkeypatch.setattr(main_mod, "_build_platform_access", MagicMock(return_value=access))

    service = main_mod.build_listing_service_factory()()

    assert service.manager_api.host == "https://gw.example.com/broker"
    assert service.governance_api.host == "https://gw.example.com/broker"
    assert service.manager_api.consumer_client_id is None


def test_session_store_factory_does_not_load_settings(monkeypatch):
    monkeypatch.setattr(
        main_mod, "Settings", MagicMock(side_effect=AssertionError("Settings must not load"))
    )
    monkeypatch.delenv("PACKAGE_ROOT", raising=False)

    store = main_mod.build_session_store_factory()()

    assert store.directory == main_mod.PACKAGE_ROOT


def test_session_store_factory_honors_package_root_override(monkeypatch, tmp_path):
    monkeypatch.setenv("PACKAGE_ROOT", str(tmp_path))

    store = main_mod.build_session_store_factory()()

    assert store.session_path == tmp_path / ".sen_session"


def test_session_store_factory_is_in_context(recording_app, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "sen", "whoami"])

    main_mod.main()

    assert callable(recording_app.calls[0]["session_store_factory"])


# ---------------------------------------------------------------------------
# Gate de boot: main() é dispatch puro; Settings só nasce no consumo
# ---------------------------------------------------------------------------


@pytest.fixture
def recording_app(monkeypatch):
    fake_app = RecordingApp()
    monkeypatch.setattr(main_mod, "app", fake_app)
    return fake_app


def test_invoked_argv_builds_lazy_factories(recording_app, monkeypatch):
    fake_app = recording_app
    def login_marker():
        return "LOGIN_SERVICE"

    def listing_marker():
        return "LISTING_SERVICE"

    constructions = []

    def login_factory():
        constructions.append("login")
        return login_marker

    def listing_factory():
        constructions.append("listing")
        return listing_marker

    monkeypatch.setattr(main_mod, "build_login_service_factory", login_factory)
    monkeypatch.setattr(main_mod, "build_listing_service_factory", listing_factory)

    monkeypatch.setattr(sys, "argv", ["main.py", "sen", "login"])
    main_mod.main()

    assert constructions == ["login", "listing"]
    obj = fake_app.calls[0]
    assert obj["login_service_factory"] is login_marker
    assert obj["api_listing_service_factory"] is listing_marker


def test_invoked_argv_other_commands_share_same_gate(recording_app, monkeypatch):
    fake_app = recording_app

    def listing_marker():
        return "LISTING_SERVICE"

    monkeypatch.setattr(
        main_mod, "build_login_service_factory", lambda: lambda: "LOGIN_SERVICE"
    )
    monkeypatch.setattr(main_mod, "build_listing_service_factory", lambda: listing_marker)

    monkeypatch.setattr(sys, "argv", ["main.py", "sen", "list", "api"])
    main_mod.main()

    obj = fake_app.calls[0]
    assert obj["api_listing_service_factory"] is listing_marker


@pytest.mark.parametrize("argv0", ["main.py", r"C:\venv\Scripts\sen.exe"])
def test_no_args_routes_to_sen_help(recording_app, monkeypatch, argv0):
    load_spy = MagicMock(side_effect=AssertionError("Settings must not load"))
    monkeypatch.setattr(main_mod, "_load_settings", load_spy)
    monkeypatch.setattr(sys, "argv", [argv0])

    main_mod.main()

    assert sys.argv == [argv0, "sen"]
    assert len(recording_app.calls) == 1
    load_spy.assert_not_called()


def test_console_script_help_usage_does_not_repeat_sen(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [r"C:\venv\Scripts\sen.exe", "validate", "--help"])
    monkeypatch.setenv("COLUMNS", "200")

    with pytest.raises(SystemExit):
        main_mod.main()

    out = capsys.readouterr().out
    assert "Usage: sen validate" in out
    assert "sen sen" not in out


def test_frozen_binary_is_console_script_even_when_renamed(recording_app, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", [r"C:\ferramentas\sen-0.1.0.exe", "login"])

    main_mod.main()

    assert sys.argv == [r"C:\ferramentas\sen-0.1.0.exe", "sen", "login"]
    assert recording_app.prog_name == ""


def test_load_settings_translates_missing_config_into_educational_cli_error(monkeypatch):
    line_errors = [
        {"type": "missing", "loc": ("AUTH_HOST",), "input": {}},
        {"type": "missing", "loc": ("AUTH_LOGIN_PATH",), "input": {}},
    ]
    monkeypatch.setattr(
        main_mod,
        "Settings",
        MagicMock(
            side_effect=pydantic.ValidationError.from_exception_data(
                title="Settings", line_errors=line_errors
            )
        ),
    )

    with pytest.raises(CliError) as excinfo:
        main_mod._load_settings()

    message = excinfo.value.message
    assert "AUTH_HOST" in message and "AUTH_LOGIN_PATH" in message
    assert "--help" in message
    assert excinfo.value.exit_code == 1


def test_factories_do_not_touch_settings_at_construction(monkeypatch):
    monkeypatch.setattr(
        main_mod,
        "Settings",
        MagicMock(side_effect=AssertionError("Settings must not load eagerly")),
    )

    main_mod.build_login_service_factory()
    main_mod.build_listing_service_factory()


IMPORT_PURITY_SNIPPET = """
import apiops_orchestrator.main as m
from apiops_orchestrator.config.settings import Settings
from apiops_orchestrator.infrastructure.secure_storage.session_store import (
    SessionStore,
)
from apiops_orchestrator.infrastructure.utils.http_client import HttpClient
offenders = [
    name
    for name, value in vars(m).items()
    if isinstance(value, (Settings, SessionStore, HttpClient))
]
print("PURE" if not offenders else offenders)
"""

# O filho ainda encontraria o .env do repo (dotenv caminho absoluto), então a
# prova honesta de D1-a NÃO é "env zerada" — é venenar Settings ANTES de
# importar main: se qualquer caminho do boot tocar Settings, RuntimeError BOOM.
HELP_WITHOUT_SETTINGS_SNIPPET = """
import sys
sys.argv = ["main.py"] + {args!r}
import apiops_orchestrator.config.settings as _cs

class _BoomSettings:
    def __new__(cls):
        raise RuntimeError("BOOM: Settings loaded during --help!")

_cs.Settings = _BoomSettings

from apiops_orchestrator.main import main
main()
"""


def _clean_env() -> dict:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": PYTHONPATH_SRC,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
    for var in ("AUTH_HOST", "AUTH_LOGIN_PATH", "SEN_CREDENTIALS"):
        env.pop(var, None)
    return env


def test_module_import_is_side_effect_free():
    proc = subprocess.run(
        [sys.executable, "-c", IMPORT_PURITY_SNIPPET],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        timeout=60,
    )

    assert proc.returncode == 0, proc.stderr
    assert "PURE" in proc.stdout, proc.stdout


def test_sen_help_booms_if_settings_are_touched():
    """sen --help responde (exit 0) mesmo com Settings venenada — D1-a."""
    snippet = HELP_WITHOUT_SETTINGS_SNIPPET.format(args=["sen", "--help"])
    proc = subprocess.run(
        [sys.executable, "-c", snippet],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        timeout=60,
    )

    assert proc.returncode == 0, proc.stderr
    assert "Usage" in proc.stdout or "usage" in proc.stdout
    assert "BOOM" not in proc.stderr and "BOOM" not in proc.stdout


def test_sen_list_api_help_booms_if_settings_are_touched():
    snippet = HELP_WITHOUT_SETTINGS_SNIPPET.format(args=["sen", "list", "api", "--help"])
    proc = subprocess.run(
        [sys.executable, "-c", snippet],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        timeout=60,
    )

    assert proc.returncode == 0, proc.stderr
    assert "Usage" in proc.stdout or "usage" in proc.stdout
    assert "BOOM" not in proc.stderr and "BOOM" not in proc.stdout


def test_no_args_shows_sen_help_without_touching_settings():
    """Sem argumentos mostra o help do `sen` (exit 2 do Click) com Settings venenada."""
    snippet = HELP_WITHOUT_SETTINGS_SNIPPET.format(args=[])
    proc = subprocess.run(
        [sys.executable, "-c", snippet],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        timeout=60,
    )

    assert proc.returncode == 2, proc.stderr
    assert "Usage" in proc.stdout or "usage" in proc.stdout
    assert "login" in proc.stdout
    assert "BOOM" not in proc.stderr and "BOOM" not in proc.stdout
