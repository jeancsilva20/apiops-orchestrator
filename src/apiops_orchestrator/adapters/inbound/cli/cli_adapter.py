import importlib.metadata
import logging
import platform
import re
import sys
from collections import Counter
from contextlib import contextmanager
import time
from datetime import timezone
from pathlib import Path

import yaml
import typer
from typing import Any, Callable, Dict, List, NoReturn, Optional, Tuple, Type, cast
from rich import print as rprint
from rich import box
from rich import get_console
from rich.align import Align
from rich.console import Console, Group
from rich.live import Live
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from apiops_orchestrator.domain.models.api_model import as_wire
from apiops_orchestrator.application.services.api_listing_service import (
    ApiListingService,
)
from apiops_orchestrator.application.services.completeness_service import (
    CompletenessService,
)
from apiops_orchestrator.adapters.inbound.cli.output_format import OutputFormat
from apiops_orchestrator.adapters.inbound.cli.output_display import display_output
from apiops_orchestrator.application.models.session_view import (
    login_document,
    whoami_document,
)
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.application.exceptions.login_exceptions import (
    CallbackMismatchError,
    CredentialNotFoundError,
    IdTokenMismatchError,
    LoginError,
    NoDefaultProviderError,
    ProviderNotOfferedError,
    UnexpectedResponseError,
)
from apiops_orchestrator.application.exceptions.platform_access_exceptions import (
    SessionMissingError,
)
from apiops_orchestrator.application.exceptions.completeness_exceptions import (
    CompletenessDenied,
    CompletenessError,
    CompletenessNotFound,
)
from apiops_orchestrator.application.exceptions.validate_exceptions import (
    PublishOutsidePipelineError,
    ValidateError,
)
from apiops_orchestrator.application.exceptions.deploy_exceptions import (
    DeployError,
    DeployFailedError,
)
from apiops_orchestrator.application.models.completeness_view import CompletenessView
from apiops_orchestrator.application.models.deploy_view import DeployState, DeployView
from apiops_orchestrator.application.exceptions.sync_exceptions import (
    EXIT_DIFFERENCES,
    InvalidRepositoryError,
    MissingApiIdError,
    SyncError,
)
from apiops_orchestrator.application.models.sync_view import MODE_CHECK, SyncView
from apiops_orchestrator.domain.services.revision_diff import (
    ABSENT,
    CUSTOM_TYPE,
    Difference,
    equivalent,
)
from apiops_orchestrator.application.models.publish_view import PublishView
from apiops_orchestrator.application.models.validate_view import (
    DOCUMENTATION_SCOPE,
    DOCUMENTATION_UNCHANGED,
    DOCUMENTATION_UPDATED,
    REPOSITORY_SCOPE,
    SEVERITY_WARNING,
    DocumentationResult,
    Finding,
    ValidateView,
)
from apiops_orchestrator.domain.models.api_catalog_model import ApiCatalogEntry
from apiops_orchestrator.domain.models.catalog_revision_model import CatalogRevisionInfo
from apiops_orchestrator.application.exceptions.listing_exceptions import (
    ApiCollectionError,
)
from apiops_orchestrator.application.enums.manager_failure_kind_enum import (
    ManagerFailureKind,
)
from apiops_orchestrator.application.exceptions.manager_failure_messages import (
    API_NOT_FOUND_TEMPLATE,
    INTERNAL_ERROR_MESSAGE,
)
from apiops_orchestrator.application.services.manager_failure_translator import (
    classify_manager_failure,
    manager_failure_text,
)
from apiops_orchestrator.domain.ports.manager_api_port import ManagerApiError

logger = logging.getLogger(__name__)

main_app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
)

sen_app = typer.Typer(
    name="sen",
    help="CLI do APIOps: framework GitOps para automatizar, padronizar e gerenciar suas APIs.",
    no_args_is_help=True,
)

list_app = typer.Typer(name="list", help="Lista recursos.")


@list_app.callback(invoke_without_command=True)
def list_callback(ctx: typer.Context):
    if ctx.invoked_subcommand is None:
        rprint(
            "[bold yellow]Nenhum subcomando informado.[/bold yellow] "
            "O disponível hoje é: sen list api "
            "(consulte: sen list api --help)"
        )
        raise typer.Exit(code=2)


sen_app.add_typer(list_app)

main_app.add_typer(sen_app)

app = main_app

WELCOME_TITLE = "BEM-VINDO AO SENSEDIA API ORCHESTRATOR"

_CLI_PACKAGE = "apiops-orchestrator"


def cli_version() -> str:
    """Single source of truth: version declared in pyproject.toml, resolved
    from the installed package metadata; falls back for frozen/dev runs
    where metadata is unavailable."""
    try:
        return importlib.metadata.version(_CLI_PACKAGE)
    except importlib.metadata.PackageNotFoundError:
        return "-"


WELCOME_LOGO = """\
  ████    ██████    ██████    ████    ██████    ████████               ███████  ██        ██████
██    ██  ██    ██    ██    ██    ██  ██    ██  ██                    ██        ██          ██
████████  ██████      ██    ██    ██  ██████    ████████   ████████   ██        ██          ██
██    ██  ██          ██    ██    ██  ██              ██              ██        ██          ██
██    ██  ██        ██████    ████    ██        ████████               ███████  ████████  ██████\
"""

WELCOME_HINT = (
    "Digite um comando para começar ou utilize "
    "[italic dark_orange]sen --help[/italic dark_orange] para obter ajuda"
)


def print_welcome() -> None:
    rprint()
    rprint(Align.center(Text(WELCOME_TITLE, style="bold magenta")))
    rprint()
    rprint(Align.center(_framed_logo()))
    rprint()


_BOX_ASCII_REPLACEMENTS = {
    "\u2500": "=",  # ─
    "\u2502": "|",  # │
    "\u250c": "+",  # ┌
    "\u2510": "+",  # ┐
    "\u2514": "+",  # └
    "\u2518": "+",  # ┘
}


def _framed_logo() -> str:
    """Logo de letras cercado por moldura dupla com 1 coluna de folga.

    Todas as medidas são calculadas em runtime a partir do tamanho real das
    linhas do logo; todas as linhas do resultado têm o mesmo comprimento,
    o que torna o desalinhamento impossível.
    """
    lines = [
        "",
        *WELCOME_LOGO.splitlines(),
        "",
    ]  # margem vertical: 1 linha em cima e 1 embaixo
    max_len = max(len(line) for line in lines)
    content_len = max_len + 8  # │ + 3 espaços + logo + 3 espaços + │
    content = ["\u2502   " + line.ljust(max_len) + "   \u2502" for line in lines]
    inner_horizontal = "\u2500" * (content_len - 2)
    framed = [
        "\u250c" + inner_horizontal + "\u2510",
        *content,
        "\u2514" + inner_horizontal + "\u2518",
    ]
    outer_horizontal = "\u2500" * (content_len + 2)
    boxed = ["\u2502 " + line + " \u2502" for line in framed]
    result = [
        "\u250c" + outer_horizontal + "\u2510",
        *boxed,
        "\u2514" + outer_horizontal + "\u2518",
    ]
    return _adapt_encoding("\n".join(result))


def _supports_text(text: str) -> bool:
    """True when stdout can fully render `text`, glyph by glyph.

    Single source of terminal-glyph capability detection: treats utf*/latin*
    as capable without probing, conservatively reports False on unknown
    encodings, and keeps every glyph consumer (logo, panels, loader) in
    sync so visual degradation is all-or-nothing.
    """
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
    if encoding.startswith(("utf", "latin")):
        return True
    if not encoding:
        return False
    try:
        text.encode(encoding)
        return True
    except UnicodeEncodeError:
        return False


def _adapt_encoding(text: str) -> str:
    """Adapta box-drawing/blocos quando o stdout não é UTF-8 (cp1252 etc.)."""
    if _supports_text(text):
        return text
    for original, replacement in _BOX_ASCII_REPLACEMENTS.items():
        text = text.replace(original, replacement)
    return text.replace("\u2588", "#")


class CliError(Exception):
    """Basic exception for friendly CLI errors."""

    def __init__(self, message: str, exit_code: int = 1):
        self.message = message
        self.exit_code = exit_code
        super().__init__(self.message)


def _literal(value: Any) -> str:
    """Valor externo pronto para entrar numa string com marcação Rich: colchetes saem como texto."""
    return escape(str(value))


def _print_error(message: Any, label: str = "Erro:") -> None:
    """Imprime o rótulo de erro em destaque seguido da mensagem, sem interpretar marcação nela."""
    rprint(f"[bold red]{label}[/bold red] {_literal(message)}")


def _exit_on_unexpected(exc: Exception, command: str, exit_code: int = 1) -> NoReturn:
    """Last-resort handler of a command: never shows raw exception text.

    Two categorized errors can still arrive here because service factories
    run inside the command's `try`: incomplete configuration (`CliError`) and
    the platform access refusal (`LoginError`, completed here with the hint of
    what to run). Both keep their educational message. A Manager signal that
    no use case translated (e.g. a 401 on a call the service does not wrap)
    gets the shared family message and the family's hint, so an expired
    session still points to the login. Anything else is an internal error for the user; type and
    stacktrace go to the log only, at INFO (with logging not wired, WARNING+
    would leak to stderr).
    """
    if isinstance(exc, CliError):
        _print_error(exc.message)
        raise typer.Exit(code=exc.exit_code)
    if isinstance(exc, LoginError):
        _print_error(_with_hint(exc))
        raise typer.Exit(code=1)
    if isinstance(exc, ManagerApiError):
        message = manager_failure_text(exc) or INTERNAL_ERROR_MESSAGE
        hint = FAMILY_HINTS.get(classify_manager_failure(exc))
        logger.info(
            "cli.manager_failure command=%s type=%s", command, type(exc).__name__
        )
        _print_error(f"{message} {hint}" if hint else message)
        raise typer.Exit(code=exit_code)
    logger.info(
        "cli.unexpected_error command=%s type=%s",
        command,
        type(exc).__name__,
        exc_info=exc,
    )
    rprint(f"[bold red]Erro:[/bold red] {INTERNAL_ERROR_MESSAGE}")
    raise typer.Exit(code=exit_code)


class _WaitingFeedback:
    """Spinner shown while a command waits, only when stdout is a terminal.

    In non-interactive stdout (CI runner, redirected output, docker logs),
    Rich's Live turns each animation frame into plain new lines polluting
    machine-readable output, so a single dim status line is printed instead.

    With `narrate=False` (`-o json`/`-o yaml`) there is no feedback at all: stdout
    carries only the document the pipeline will parse.
    """

    def __init__(self, label: str, narrate: bool = True) -> None:
        self.label = label
        self.narrate = narrate
        self._live: Optional[Live] = None

    def __enter__(self) -> "_WaitingFeedback":
        if not self.narrate:
            return self
        if not get_console().is_terminal:
            rprint(f"[dim]{self.label}[/dim]")
            return self
        self._start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._stop()

    def announce(self, text: str, label: Optional[str] = None) -> None:
        """Prints `text` on stderr; the spinner, when shown, pauses and resumes with `label`."""
        shown = self._live is not None
        self._stop()
        _stderr_console().print(text, markup=False, highlight=False)
        if label:
            self.label = label
        if shown:
            self._start()

    def _start(self) -> None:
        self._live = Live(
            Align.center(_LoadingBar(self.label)),
            console=get_console(),
            refresh_per_second=10,
            transient=True,
        )
        self._live.start()

    def _stop(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None


def _run_with_feedback(work: Callable[[], Any], label: str, narrate: bool = True):
    """Runs `work` with the waiting feedback."""
    with _WaitingFeedback(label, narrate):
        return work()


AUTHORIZATION_URL_HINT = "Abra esta URL no navegador se ele não abrir sozinho:"
BROWSER_WAIT_LABEL = "Aguardando o login no navegador..."


def _login_with_feedback(
    service_factory: Callable[..., Any], provider_name: Optional[str], narrate: bool = True
):
    """Runs the login flow with the waiting feedback; the authorization URL goes to stderr."""
    with _WaitingFeedback("Autenticando...", narrate) as feedback:

        def on_authorization_url(url: str) -> None:
            feedback.announce(f"{AUTHORIZATION_URL_HINT}\n{url}", label=BROWSER_WAIT_LABEL)

        service = service_factory(on_authorization_url=on_authorization_url)
        return service.login(provider_name=provider_name)


def _interactive() -> bool:
    """True when a person can answer a question: terminal on both stdout and stdin."""
    return get_console().is_terminal and sys.stdin.isatty()


def _confirm_default_provider() -> bool:
    answer = typer.prompt("Usar o provedor padrão? [s/N]", default="", show_default=False)
    return answer.strip().lower() in ("s", "sim", "y", "yes")


RETRY_LOGIN_HINT = "Tente `sen login` novamente."
REVISION_ID_HINT = "Redescubra um REV ID válido com `sen list api --id <api-id> --revisions`."
# The command to run next, by failure type: the use cases' texts name none (D17).
COMMAND_HINTS: Tuple[Tuple[Type[Exception], str], ...] = (
    (SessionMissingError, "Faça `sen login` e rode o comando novamente."),
    (NoDefaultProviderError, "Escolha um com `sen login --provider <nome>`."),
    (ProviderNotOfferedError, "Rode `sen login` sem `--provider` para usar o provedor padrão."),
    (
        CredentialNotFoundError,
        "Informe a credencial no `.sen` do pacote ou em `SEN_CREDENTIALS` e rode `sen login` de novo.",
    ),
    (UnexpectedResponseError, RETRY_LOGIN_HINT),
    (IdTokenMismatchError, RETRY_LOGIN_HINT),
    (CallbackMismatchError, RETRY_LOGIN_HINT),
    (CompletenessNotFound, REVISION_ID_HINT),
    (CompletenessDenied, REVISION_ID_HINT),
    (MissingApiIdError, "Use `sen sync --id <api-id> --revision <n>`."),
    (InvalidRepositoryError, "Para refazer a carga, rode `sen sync` sem `--check`."),
    (PublishOutsidePipelineError, "Para validar o repositório na sua máquina, use `sen validate`."),
)
# The same by Manager failure family, which reaches the CLI through the
# exceptions of several commands (`failure_kind`).
FAMILY_HINTS: Dict[ManagerFailureKind, str] = {
    ManagerFailureKind.UNAUTHORIZED: "Faça `sen login` novamente.",
    ManagerFailureKind.FORBIDDEN: (
        "Rode `sen login` e tente de novo; se continuar negado, acione o time de acesso."
    ),
}


def _hint_for(exc: Exception) -> Optional[str]:
    """The command to run next: by the failure's type, else by the Manager family it carries."""
    by_type = next((hint for kind, hint in COMMAND_HINTS if isinstance(exc, kind)), None)
    family: Optional[ManagerFailureKind] = getattr(exc, "failure_kind", None)
    return by_type or (FAMILY_HINTS.get(family) if family is not None else None)


def _with_hint(exc: Exception, with_hint: bool = True) -> str:
    """The use case's text followed by the command to run next, when there is one."""
    message = getattr(exc, "message", None) or str(exc)
    hint = _hint_for(exc) if with_hint else None
    return f"{message} {hint}" if hint else message


def _exit_on_login_error(exc: LoginError, with_hint: bool = True) -> NoReturn:
    _print_error(_with_hint(exc, with_hint), label="Erro de login:")
    raise typer.Exit(code=exc.exit_code)


def _user_label(session: LoginSession) -> str:
    return f"{session.identity.name} ({session.identity.email})"


def _provider_label(session: LoginSession) -> str:
    return f"{session.provider.name} ({session.provider.type})"


def _login_rows(session: LoginSession) -> list:
    """Label/value rows of the `sen login` panel."""
    return [
        ("usuário:", _user_label(session)),
        ("provedor:", _provider_label(session)),
        ("sessão:", f"válida até {_expiry_label(session)}"),
    ]


@sen_app.command("login")
def login(
    ctx: typer.Context,
    provider: Optional[str] = typer.Option(
        None,
        "--provider",
        "-p",
        help="Nome do provedor de login publicado pelo Manager; sem ele, o provedor padrão.",
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
):
    """
    Autentica pelo provedor de login do Manager e guarda a sessão local.
    No login pelo navegador, a URL de autorização também é impressa no stderr.
    """
    structured = output is not OutputFormat.TEXT
    login_service_factory = (ctx.obj or {}).get("login_service_factory")
    if not callable(login_service_factory):
        rprint("[bold red]Erro:[/bold red] Serviço de login indisponível no contexto.")
        raise typer.Exit(code=1)
    factory = cast(Callable[..., Any], login_service_factory)

    if not structured:
        print_welcome()
    try:
        session = _login_with_feedback(factory, provider, narrate=not structured)
    except ProviderNotOfferedError as e:
        if structured or not _interactive():
            _exit_on_login_error(e)
        rprint(f"[yellow]{_literal(e.message)}[/yellow]")
        if not _confirm_default_provider():
            _exit_on_login_error(e, with_hint=False)
        try:
            session = _login_with_feedback(factory, None, narrate=True)
        except LoginError as retry_error:
            _exit_on_login_error(retry_error)
    except LoginError as e:
        _exit_on_login_error(e)

    if structured:
        display_output(login_document(session), output_format=output)
        return

    rprint(Align.center(_session_panel(_login_rows(session), width=_framed_logo_width())))
    rprint()


def _expiry_label(session: LoginSession) -> str:
    """Session expiry shown in the panels, in UTC."""
    return session.token.expiresAt.astimezone(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")


NO_SESSION_MESSAGE = "Nenhuma sessão válida: faça `sen login`."


def _whoami_rows(session: LoginSession) -> list:
    """Label/value rows of the `sen whoami` panel."""
    rows = [
        ("usuário:", _user_label(session)),
        ("grupos:", ", ".join(session.identity.groups) or "-"),
        ("provedor:", _provider_label(session)),
        ("broker:", session.brokerUrl),
    ]
    if session.scope:
        rows.append(("escopo:", session.scope))
    rows.append(("sessão:", f"válida até {_expiry_label(session)}"))
    return rows


@sen_app.command("whoami")
def whoami(
    ctx: typer.Context,
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
):
    """
    Mostra os dados da sessão aberta pelo `sen login`, sem tokens.
    Lê só a sessão local: não acessa a rede nem exige o .sen.
    """
    try:
        store_factory = (ctx.obj or {}).get("session_store_factory")
        if not callable(store_factory):
            _print_error("Leitura da sessão indisponível no contexto.")
            raise typer.Exit(code=1)
        session = store_factory().load()
    except typer.Exit:
        raise
    except Exception as exc:
        _exit_on_unexpected(exc, command="whoami")

    if output is not OutputFormat.TEXT:
        display_output(whoami_document(session), output_format=output)
    elif session is None:
        rprint(NO_SESSION_MESSAGE)
    else:
        rprint(_session_panel(_whoami_rows(session), status=None, show_hint=False))
    if session is None:
        raise typer.Exit(code=1)


_LOADER_FADE_STYLES = ("white", "grey78", "grey53", "grey35")
_LOADER_TRACK_STYLE = "grey23"


class _LoadingBar:
    """Loader estilo opencode: 'Autenticando...' à esquerda e trilha longa
    onde um trem de blocos brancos desliza com rastro de cinza.

    Renderable Rich: o frame é calculado por time.monotonic(), então o
    refresher do Live anima em thread própria sem bloquear a autenticação.
    """

    TRACK_WIDTH = 20
    TRAIN_WIDTH = 4
    GAP_LABEL_TRACK = "      "

    def __init__(self, label: str = "Autenticando..."):
        self.label = label
        self.block = "\u2588" if _supports_text("\u2588") else "#"

    def __rich_console__(self, console, options):
        yield self._frame(time.monotonic())

    def _frame(self, now: float) -> Text:
        head = int(now * 8)
        styles = [_LOADER_TRACK_STYLE] * self.TRACK_WIDTH
        for offset in range(self.TRAIN_WIDTH):
            position = (head - offset) % self.TRACK_WIDTH
            styles[position] = _LOADER_FADE_STYLES[offset]
        text = Text(self.label, style="white")
        text.append(self.GAP_LABEL_TRACK)
        for style in styles:
            text.append(self.block, style=style)
        return text


def _stdout_supports_rounded_box() -> bool:
    """True quando o stdout aceita os glifos de box-drawing arredondado."""
    return _supports_text("\u256d\u2500")


def _framed_logo_width() -> int:
    """Largura do quadro do logo — referência de alinhamento dos outros painéis."""
    return len(_framed_logo().splitlines()[0])


def _session_panel(
    field_rows: list,
    width: Optional[int] = None,
    status: Optional[str] = "Login realizado com sucesso.",
    show_hint: bool = True,
) -> Panel:
    """Painel de sessão estilo '>_ produto': header, status e campos alinhados.

    Toda a tipografia é branca; os rótulos ('usuário:', 'sessão:', etc.)
    ficam em negrito. Em consoles sem suporte aos cantos arredondados,
    cai para box ASCII ('+', '-', '|'). Quando `width` é fornecido, o
    painel usa exatamente essa largura; sem ele, ajusta-se ao conteúdo.
    """
    header = Text.assemble(
        (">_  ", "bold white"),
        ("APIOps CLI", "bold white"),
        (f" (v{cli_version()})", "white"),
    )
    grid = Table.grid(padding=(0, 1))
    grid.add_column(justify="left", min_width=10, no_wrap=True)
    for label, value in field_rows:
        grid.add_row(
            f"[bold white]{label}[/bold white]",
            f"[white]{_literal(value)}[/white]",
        )
    parts: list = [header, Text("")]
    if status:
        parts += [Text(status, style="white"), Text("")]
    parts.append(grid)
    if show_hint:
        parts += [Text(""), Text.from_markup(WELCOME_HINT, style="white")]
    return Panel(
        Group(*parts),
        box=box.ROUNDED if _stdout_supports_rounded_box() else box.ASCII,
        border_style="grey53",
        padding=(0, 1),
        width=width,
        expand=width is not None,
    )


LIST_HEADER = ("ID", "NAME", "VERSION", "BASE PATH", "LAST REV")
DEFAULT_WINDOW_LIMIT = 10
DEFAULT_WINDOW_OFFSET = 0


def _listing_cells(api: ApiCatalogEntry) -> tuple:
    return (
        str(api.id if api.id is not None else ""),
        str(api.name or ""),
        str(api.version or "-"),
        str(api.basePath or ""),
        str(api.last_revision_number() or "-"),
    )


_GRADE_BOX = box.ROUNDED if _stdout_supports_rounded_box() else box.ASCII


def _score_cell(value: str) -> Text:
    """Coloração decorativa do score (≤80 verde, 50–79 amarelo, <50 vermelho).

    Política puramente de render — os limiares fixos NÃO substituem o gate
    real por revisão (que vive no `sen completeness`); o dado cru segue idêntico.
    """
    if not value.endswith("%"):
        return Text(value)
    try:
        score = float(value[:-1])
    except ValueError:
        return Text(value)
    style = "green" if score >= 80 else "yellow" if score >= 50 else "red"
    return Text(value, style=style)


def _render_grade(
    cells_rows,
    header=LIST_HEADER,
    column_justify: Optional[tuple] = None,
    column_decorators: Optional[tuple] = None,
) -> None:
    """Grade Rich (estilização da grade canônica C2; mesmas colunas do §4).

    Cai para box ASCII em consoles sem glifos arredondados, coerente com o
    resto do CLI (`_stdout_supports_rounded_box`). Sem `cell_style` os valores
    não recebem marcação — conteúdos ordinários cruzam como str simples.
    `show_lines` separa cada linha: em células que quebram (nome, sugestão)
    é o que mostra onde um item termina e o próximo começa. Células `str`
    viram `Text`: dado do Manager com colchetes sai literal, nunca como marcação.
    """
    table = Table(
        box=_GRADE_BOX,
        header_style="bold cyan",
        border_style="grey53",
        padding=(0, 1),
        pad_edge=False,
        show_lines=True,
    )
    for index, column in enumerate(header):
        table.add_column(
            column,
            justify=(column_justify[index] if column_justify else None) or "left",
        )
    for row in cells_rows:
        values = row if isinstance(row, tuple) else tuple(row)
        decorated = []
        for index, value in enumerate(values):
            decorator = (
                column_decorators[index]
                if column_decorators and index < len(column_decorators)
                else None
            )
            if decorator:
                decorated.append(decorator(value))
            else:
                decorated.append(Text(value) if isinstance(value, str) else value)
        table.add_row(*decorated)
    rprint(table)


def _window_footer(
    limit_value: Optional[int], offset_value: Optional[int], all_visible: bool = False
) -> None:
    if all_visible:
        rprint("[dim]janela: todas as APIs visíveis (--all)[/dim]")
        return
    shown_limit = limit_value if limit_value is not None else DEFAULT_WINDOW_LIMIT
    shown_offset = offset_value if offset_value is not None else DEFAULT_WINDOW_OFFSET
    if limit_value is None and offset_value is None:
        rprint(
            f"[dim]usando padrões: --limit {shown_limit} "
            f"--offset {shown_offset}  ->  detalhes: sen list api --help[/dim]"
        )
    else:
        rprint(f"[dim]janela: --limit {shown_limit} --offset {shown_offset}[/dim]")


@list_app.command("api")
def list_apis(
    ctx: typer.Context,
    api_id: Optional[int] = typer.Option(None, "--id", help="Filtra pelo ID da API."),
    query: Optional[str] = typer.Option(
        None, "--query", help="Busca por nome ou descrição, feita pelo Manager."
    ),
    limit: Optional[int] = typer.Option(None, "--limit", help="Quantidade de itens por página."),
    offset: Optional[int] = typer.Option(None, "--offset", help="A partir de qual item exibir."),
    all_apis: bool = typer.Option(
        False, "--all", help="Lista todas as APIs visíveis (não combina com --limit, --offset ou --id)."
    ),
    revisions: bool = typer.Option(
        False, "--revisions", "-r", help="Mostra as revisões da API informada em --id."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
):
    """
    Lista as APIs do Sensedia Manager.
    """
    try:
        service_factory = (ctx.obj or {}).get("api_listing_service_factory")
        if not callable(service_factory):
            rprint(
                "[bold red]Erro:[/bold red] Serviço de listagem de APIs "
                "indisponível no contexto."
            )
            raise typer.Exit(code=1)
        service = cast(Callable[[], ApiListingService], service_factory)()

        # Validações pré-rede (A3-3, A3-1)
        if query and api_id is not None:
            rprint(
                "[bold red]Erro:[/bold red] Use --query OU --id, nunca os dois "
                "juntos. Consulte: sen list api --help"
            )
            raise typer.Exit(code=1)
        if all_apis and (limit is not None or offset is not None or api_id is not None):
            rprint(
                "[bold red]Erro:[/bold red] --all lista todas as APIs visíveis e não "
                "combina com --limit, --offset ou --id. Consulte: sen list api --help"
            )
            raise typer.Exit(code=1)
        if limit is not None and limit <= 0:
            rprint(
                "[bold red]Erro:[/bold red] --limit deve ser maior que zero. "
                "Consulte: sen list api --help"
            )
            raise typer.Exit(code=1)
        if offset is not None and offset < 0:
            rprint(
                "[bold red]Erro:[/bold red] --offset deve ser maior ou igual a "
                "zero. Consulte: sen list api --help"
            )
            raise typer.Exit(code=1)
        if revisions and api_id is None:
            rprint(
                "[bold red]Erro:[/bold red] --revisions/-r exige --id (drill-down "
                "revisa UMA API). Consulte: sen list api --help"
            )
            raise typer.Exit(code=1)

        if api_id is not None:
            if revisions:
                _render_revisions_grade(service, api_id, output)
                return
            apis = service.list_apis(api_id=api_id)
        elif all_apis:
            # Sem janela: o service lê o catálogo em páginas até o fim.
            apis = service.list_apis(query=query, offset=0, limit=None)
        else:
            # Caso desnudo envia os defaults AO PIPELINE (A3-2): a janela
            # client-side so eh real se os valores alcancarem o window().
            apis = service.list_apis(
                query=query,
                offset=offset if offset is not None else DEFAULT_WINDOW_OFFSET,
                limit=limit if limit is not None else DEFAULT_WINDOW_LIMIT,
            )

        if not apis:
            rprint("[yellow]Nenhuma API encontrada.[/yellow]")
            return

        def print_text():
            _render_grade(
                [_listing_cells(entry) for entry in apis],
                column_justify=("right", None, None, None, "right"),
                column_decorators=(
                    (lambda v: Text(str(v), style="dim")),
                    None,
                    None,
                    None,
                    None,
                ),
            )
            if api_id is None:
                _window_footer(limit, offset, all_visible=all_apis)

        display_output(
            [entry.to_listing_dict() for entry in apis],
            output_format=output,
            text_callback=print_text,
        )

    except typer.Exit:
        raise
    except ApiCollectionError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=1)
    except Exception as e:
        _exit_on_unexpected(e, command="list api")


REVISIONS_HEADER = (
    "REV #",
    "REV ID",
    "STAGE",
    "ENVS",
    "COMPLETE",
)
# STAGE and COMPLETE come from the Adaptive Governance.
_GOVERNANCE_COLUMNS = frozenset({2, 4})


def _revision_columns(values: tuple, with_governance: bool) -> tuple:
    """The values of the columns shown: without Adaptive Governance, STAGE and COMPLETE leave."""
    if with_governance:
        return values
    return tuple(v for i, v in enumerate(values) if i not in _GOVERNANCE_COLUMNS)


def _format_score(score):
    return "-" if score is None else f"{score:.1f}%"


def _revision_cells(row: CatalogRevisionInfo) -> tuple:
    return (
        str(row.revision_number),
        str(row.revision_id),
        str(row.stage_name),
        str(row.environments or "-"),
        _format_score(row.completeness_score),
    )


def _missing_completeness_note(api_id: int, rows: List[CatalogRevisionInfo]) -> None:
    """Explica as células COMPLETE vazias: o Manager não respondeu por aquelas revisões."""
    missing = sum(1 for row in rows if row.completeness_score is None)
    if not missing:
        return
    subject = "1 revisão" if missing == 1 else f"{missing} revisões"
    rprint(
        f"[yellow]{subject} sem completeness: o Manager não respondeu. Consulte com "
        f"sen completeness --id {api_id} --revision <REV ID>.[/yellow]"
    )


def _render_revisions_grade(
    service: ApiListingService, api_id: int, output: OutputFormat
) -> None:
    with_governance = service.governance_available()
    rows = _run_with_feedback(
        lambda: service.api_revisions(api_id),
        label=(
            "Consultando completeness das revisões..."
            if with_governance
            else "Consultando as revisões..."
        ),
        narrate=output is OutputFormat.TEXT,
    )
    if not rows:
        rprint(f"[yellow]Nenhuma revisão encontrada para a API {api_id}.[/yellow]")
        return

    def print_text():
        _render_grade(
            [_revision_columns(_revision_cells(row), with_governance) for row in rows],
            header=_revision_columns(REVISIONS_HEADER, with_governance),
            column_justify=_revision_columns(
                (None, None, None, None, "right"), with_governance
            ),
            column_decorators=_revision_columns(
                (
                    (lambda v: Text(str(v), style="bold white")),
                    None,
                    None,
                    None,
                    _score_cell,
                ),
                with_governance,
            ),
        )
        if with_governance:
            _missing_completeness_note(api_id, rows)

    display_output(
        [row.to_dict() for row in rows], output_format=output, text_callback=print_text
    )


def display_version():
    rprint(f"sen {cli_version()}")
    rprint(f"apiops-orchestrator {cli_version()}")
    rprint(f"python {platform.python_version()}")


def version_callback(value: bool):
    if value:
        display_version()
        raise typer.Exit()


@sen_app.callback()
def main_callback(
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Aumenta o detalhamento dos logs."
    ),
    version: bool = typer.Option(
        None,
        "--version",
        callback=version_callback,
        is_eager=True,
        help="Mostra a versão da CLI.",
    ),
):
    """
    APIOps CLI Sensedia.
    """
    if verbose:
        # TODO: Ajustar nível de log quando houver integração com logging
        pass


# ---------------------------------------------------------------------------
# sen completeness — espelho integral de completude por revisão
# ---------------------------------------------------------------------------

COMPLETENESS_BAR_WIDTH = 30


def _completeness_glyph(kind: str) -> str:
    """Glifo ASCII-seguro: portável em cp1252 sem adaptations especiais."""
    return {"fill": "#", "empty": ".", "gate": "|", "warn": "!"}[kind]


def _completeness_bar(score: float, gate_percent: float) -> Text:
    """Barra de 30 glifos escalada ao score, com marcador fixo de gate.

    Honesto com o wire: percentuais fora de 0..100 saturam na borda — o
    clamp é política de RENDER (o dado cru permanece no contrato).
    """
    clamped = max(0.0, min(100.0, score))
    filled = round(clamped / 100 * COMPLETENESS_BAR_WIDTH)
    gate_index = round(gate_percent / 100 * COMPLETENESS_BAR_WIDTH)
    cells = []
    for position in range(COMPLETENESS_BAR_WIDTH):
        if position == gate_index:
            cells.append(_completeness_glyph("gate"))
        elif position < filled:
            cells.append(_completeness_glyph("fill"))
        else:
            cells.append(_completeness_glyph("empty"))
    text = Text("", style="white")
    text.append(f"[{''.join(cells)}]")
    return text


def _completeness_below_gate(score: float, gate_percent: float) -> Optional[str]:
    if score >= gate_percent:
        return None
    deficit = round(gate_percent - max(0.0, min(100.0, score)), 1)
    return f"faltam {deficit} pts para o gate"


def _completeness_field_grid(view: CompletenessView) -> Table:
    api = view.api
    grid = Table.grid(padding=(0, 1))
    grid.add_column(justify="left", min_width=11, no_wrap=True)
    grid.add_column(justify="left")

    name = api.name or "-"
    version = api.version or "-"
    grid.add_row(
        Text("API:", style="bold white"),
        Text(f"{name} ({version}) · #{api.manager_id}"),
    )
    revision_label = str(view.revision_id)
    if view.revision_number is not None:
        revision_label += f" (#{view.revision_number})"
    grid.add_row(Text("REVISÃO:", style="bold white"), Text(revision_label))
    if api.context:
        label_bits = [bit for bit in (api.context.type,) if bit]
        owner_bits = [bit for bit in (api.context.group_name, api.context.owner) if bit]
        possession = " · ".join(label_bits + owner_bits) or "-"
        grid.add_row(Text("POSSE:", style="bold white"), Text(possession))
    return grid


def _render_completeness_headline(view: CompletenessView) -> Group:
    body_bits: list[Any] = [_completeness_field_grid(view), Text("")]

    bar_line = Text.assemble(
        ("COMPLETUDE  ", "bold white"),
        (f"{view.score:.1f}%", "bold white"),
        ("  ", "white"),
        _completeness_bar(view.score, view.gate_percent),
        (f" (gate: ≥{view.gate_percent:.0f}%)", "white"),
    )
    body_bits.append(bar_line)

    deficit = _completeness_below_gate(view.score, view.gate_percent)
    if deficit:
        body_bits.append(
            Text(f"{_completeness_glyph('warn')} {deficit}", style="yellow")
        )
    return Group(*body_bits)


SUGGESTIONS_HEADER = ("#", "SUGESTÃO")


def _render_completeness_text(view: CompletenessView, score_only: bool) -> None:
    """Painel da revisão à esquerda e, abaixo, as sugestões na grade do `list`."""
    rprint(
        Panel(
            _render_completeness_headline(view),
            box=_GRADE_BOX,
            border_style="grey53",
            padding=(0, 1),
            expand=False,
        )
    )
    if score_only:
        return

    suggestions = [item for item in view.suggestions if item.text]
    if not suggestions:
        rprint("Nenhuma sugestão de melhoria para esta revisão.")
        return

    rprint(Text(f"SUGESTÕES ({len(suggestions)})", style="bold white"))
    _render_grade(
        [(str(item.index), item.text) for item in suggestions],
        header=SUGGESTIONS_HEADER,
        column_justify=("right", None),
        column_decorators=((lambda v: Text(str(v), style="dim")), None),
    )


MISSING_TARGET_MESSAGE = (
    "Informe a API e a revisão: --id e --revision são obrigatórios. "
    "Para descobrir os REV ID: sen list api --id <api-id> --revisions. "
    "Detalhes: sen completeness --help"
)


@sen_app.command("completeness")
def completeness(
    ctx: typer.Context,
    api_id: Optional[int] = typer.Option(None, "--id", help="ID da API no Manager."),
    revision: Optional[int] = typer.Option(
        None, "--revision", help="ID da revisão (REV ID do detalhe de revisões)."
    ),
    score_only: bool = typer.Option(
        False, "--score-only", help="Mostra só a nota e a barra com o mínimo exigido."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Aumenta o detalhamento da saída."),
):
    """
    Mostra o completeness de uma revisão de API (Sensedia Manager).
    """
    if api_id is None or revision is None:
        _print_error(MISSING_TARGET_MESSAGE)
        raise typer.Exit(code=1)

    try:
        service_factory = (ctx.obj or {}).get("completeness_service_factory")
        if not callable(service_factory):
            rprint(
                "[bold red]Erro:[/bold red] Serviço de completude indisponível "
                "no contexto."
            )
            raise typer.Exit(code=1)

        service = cast(Callable[[], CompletenessService], service_factory)()
        view = service.get_completeness(api_id=api_id, revision_id=revision)

        display_output(
            view.to_document(),
            output_format=output,
            text_callback=lambda: _render_completeness_text(view, score_only),
        )

    except typer.Exit:
        raise
    except CompletenessError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except Exception as e:
        _exit_on_unexpected(e, command="completeness", exit_code=CompletenessError.exit_code)


# ---------------------------------------------------------------------------
# sen validate
# ---------------------------------------------------------------------------

_SEVERITY_STYLE = {"WARNING": "yellow", "INFO": "cyan"}


def _validate_panel(title: str, body, width=None) -> Panel:
    """Caixa de seção, no mesmo desenho do painel de sessão do `sen login`."""
    return Panel(
        body,
        title=f"[bold white]{title}[/bold white]",
        title_align="left",
        box=box.ROUNDED if _stdout_supports_rounded_box() else box.ASCII,
        border_style="grey53",
        padding=(0, 1),
        width=width,
    )


def _field_grid(lines) -> Table:
    """Pares rótulo/valor alinhados — mesma grade do `_session_panel`."""
    grid = Table.grid(padding=(0, 1))
    grid.add_column(justify="left", min_width=12, no_wrap=True)
    grid.add_column(justify="left", overflow="fold")
    for label, value in lines:
        grid.add_row(f"[bold white]{label}[/bold white]", value)
    return grid


def _validate_width() -> int:
    """Largura única das seções do `validate`.

    Tudo — painel, tabela e avisos — usa a mesma referência do `sen login`, e
    nunca ultrapassa o terminal. Sem isso o painel sai com 108 colunas e a
    tabela com a largura do console, e as bordas não se alinham.
    """
    return min(_framed_logo_width(), get_console().width)


def _findings_table(findings, width: Optional[int] = None) -> Table:
    """Achados em tabela, como o `sen list` faz com as APIs.

    Em lista corrida de 38 achados nada se distingue; em colunas, o olho varre
    a severidade e para no que interessa.
    """
    table = Table(
        box=_GRADE_BOX,
        header_style="bold cyan",
        border_style="grey53",
        padding=(0, 1),
        pad_edge=False,
        show_lines=True,
        width=width,
    )
    # ONDE quebra em vez de truncar: `POST /tarefas/{id}/atribuicao-responsible`
    # cortado em "…atribuicao-res…" não identifica rota nenhuma.
    table.add_column("SEVERIDADE", no_wrap=True, width=10)
    table.add_column("ONDE", overflow="fold", max_width=30)
    table.add_column("O QUE", overflow="fold", ratio=1)
    for finding in findings:
        style = _SEVERITY_STYLE.get(finding.severity, "white")
        table.add_row(
            Text(finding.severity, style=style),
            Text(finding.scope or "-", style="white"),
            Text(finding.message, style="white"),
        )
    return table


def _render_repo_warnings(warnings) -> None:
    """Avisos do repositório, em blocos — não em tabela.

    São textos de várias frases, com quebra de linha própria, que dizem o que
    vai mudar na plataforma. Espremidos numa coluna de tabela viram uma coluna
    de palavras soltas; em bloco, de largura inteira, continuam legíveis.
    """
    marker = "▸" if _supports_text("▸") else "!"
    grid = Table.grid(padding=(0, 1))
    grid.width = _validate_width()
    grid.add_column(justify="left", width=1, no_wrap=True)
    grid.add_column(overflow="fold", ratio=1)
    for finding in warnings:
        grid.add_row(f"[yellow]{marker}[/yellow]", Text(finding.message, style="white"))
    rprint(grid)


def _render_documentation(documentation: DocumentationResult) -> None:
    """Whether the API documentation was updated, why not, and the warnings already shown before."""
    if documentation.status == DOCUMENTATION_UPDATED:
        status = "[green]sim[/green]"
    elif documentation.status == DOCUMENTATION_UNCHANGED:
        status = "[cyan]sem mudança[/cyan] [grey53](o repositório já está igual ao Manager)[/grey53]"
    else:
        status = "[yellow]não[/yellow]"
    rprint(f"[bold]Documentação atualizada[/bold]  {status}")
    messages = [documentation.reason] if documentation.reason else []
    messages += [w for w in documentation.warnings if w != documentation.reason]
    if messages:
        _render_repo_warnings(
            [Finding(severity=SEVERITY_WARNING, scope=DOCUMENTATION_SCOPE, message=m) for m in messages]
        )
    rprint()


def _render_validate_text(view: ValidateView) -> None:
    """Renderiza a resposta do `validate` para leitura no terminal.

    Mesma árvore que alimenta `json`/`yaml` — os três formatos nunca divergem.
    O desenho segue o do `sen login` e do `sen list`: caixa para identidade,
    tabela para itens repetidos, grade de rótulos para pares chave/valor.
    """
    width = _validate_width()

    # --- identidade: quem está sendo validado, e onde ------------------------
    identity = [("API", f"[bold white]{_literal(view.api.name or '-')}[/bold white]")]
    detail = f"id {view.api.manager_id}"
    if view.api.version:
        detail += f"  ·  v{_literal(view.api.version)}"
    if view.api.base_path:
        detail += f"  ·  {_literal(view.api.base_path)}"
    identity.append(("", f"[grey53]{detail}[/grey53]"))

    revision = f"[white]#{view.revision.revision_number}[/white]" if (
        view.revision.revision_number is not None
    ) else "[white]-[/white]"
    identity.append(
        ("Rascunho", f"{revision} [grey53](id {view.revision.manager_id})[/grey53]")
    )

    if view.ruler.template_id is not None:
        target = f"[white]API {view.ruler.template_id}[/white]"
        details = []
        if view.ruler.revision_number is not None:
            details.append(f"revisão #{view.ruler.revision_number}")
        if view.ruler.interceptors_count is not None:
            details.append(f"{view.ruler.interceptors_count} interceptor(es)")
        if view.ruler.flow_hash:
            # O snapshot é o que torna um achado reproduzível depois (D-4/P-3).
            details.append(_literal(view.ruler.flow_hash))
        if details:
            target += f"  [grey53]{'  ·  '.join(details)}[/grey53]"
    else:
        target = "[grey53]não vinculada — conformidade não executada[/grey53]"
    identity.append(("Template", target))

    rprint()
    rprint(_validate_panel("Validação", _field_grid(identity), width=width))
    rprint()

    # --- conformidade: nunca bloqueia (V-11 §3) ------------------------------
    from_repo = [a for a in view.findings if a.scope == REPOSITORY_SCOPE]
    from_template = [
        a for a in view.findings if a.scope not in (REPOSITORY_SCOPE, DOCUMENTATION_SCOPE)
    ]

    if from_template:
        warnings = sum(
            1 for a in from_template if a.severity == SEVERITY_WARNING
        )
        rprint(
            f"[bold]Conformidade com a API-template[/bold]  "
            f"[yellow]{warnings} aviso(s)[/yellow] · "
            f"[cyan]{len(from_template) - warnings} informativo(s)[/cyan]"
        )
        rprint(_findings_table(from_template, width=width))
        rprint("[grey53]Nenhum deles impede a publicação.[/grey53]")
        rprint()
    elif view.ruler.template_id is not None:
        rprint(
            "[bold]Conformidade com a API-template[/bold]  "
            "[green]sem divergências[/green]"
        )
        rprint()

    # --- o que o repositório vai mudar na plataforma -------------------------
    if from_repo:
        rprint(
            f"[bold]O que vai mudar no Manager[/bold]  "
            f"[yellow]{len(from_repo)} aviso(s)[/yellow]"
        )
        _render_repo_warnings(from_repo)
        rprint()

    # --- governança: o faltante é calculado, não extraído de texto (V-23 §4) --
    gov = view.governance
    if gov.stage_id is not None:
        if gov.missing:
            missing_names = ", ".join((m.name or str(m.attribute_id)) for m in gov.missing)
            rprint(f"[bold red]Governança[/bold red]  falta: {_literal(missing_names)}")
        else:
            rprint(
                f"[bold]Governança[/bold]  [green]liberada[/green] "
                f"[grey53]({len(gov.required)} atributo(s) exigido(s), nenhum "
                "faltando)[/grey53]"
            )
        rprint(
            f"  [grey53]workflow {gov.workflow_id} · stage {gov.stage_id} "
            "(lidos da revisão)[/grey53]"
        )
        rprint()

    # --- publicação: HTTP 200 não é prova de sucesso (W-8) -------------------
    pub = view.publication
    if pub.attempted:
        if pub.verified:
            rprint(
                "[bold]Rascunho[/bold]  [green]gravado e conferido[/green] "
                "[grey53](nenhum ambiente recebeu deploy)[/grey53]"
            )
        elif pub.accepted:
            rprint(
                "[bold red]Rascunho[/bold red]  aceito pelo Manager, mas o que "
                "ficou gravado não é o que foi enviado:"
            )
            for d in pub.divergences:
                rprint(f"  [red]•[/red] {_literal(d)}")
        else:
            rprint("[bold red]Rascunho[/bold red]  recusado")
        rprint()
        _render_documentation(view.documentation)
    # Sem `attempted`, o comando já encerrou com "Validação cancelada".

    # --- quality score: informativo aqui; o gate trava em DEV+ ---------------
    comp = view.completeness
    if comp.score is not None:
        # `≥` quebra em console cp1252 (UnicodeEncodeError), e o comando não
        # pode morrer por causa de um glifo decorativo.
        greater_equal = "≥" if _supports_text("≥") else ">="
        gate = (
            f"  [grey53]Quality gate: {greater_equal}{comp.gate_percent:.0f}%[/grey53]"
            if comp.gate_percent is not None
            else ""
        )
        rprint(f"[bold]Quality score[/bold]  {comp.score:.1f}%{gate}")
        if comp.suggestions:
            suggestions = Table.grid(padding=(0, 1))
            suggestions.add_column(justify="right", width=3, no_wrap=True)
            suggestions.add_column(overflow="fold")
            for i, s in enumerate(comp.suggestions, start=1):
                suggestions.add_row(f"[grey53]{i}.[/grey53]", Text(s, style="white"))
            rprint(suggestions)
        rprint()


_STDERR_CONSOLE: Optional[Console] = None


def _stderr_console() -> Console:
    """Console de stderr, para o que é progresso e não resultado."""
    global _STDERR_CONSOLE
    if _STDERR_CONSOLE is None:
        _STDERR_CONSOLE = Console(stderr=True)
    return _STDERR_CONSOLE


class _ValidateProgress:
    """Barra de etapas do `validate`, com pausa para a confirmação.

    O comando faz cinco chamadas de rede em sequência e pode parar no meio para
    perguntar se grava o rascunho. Uma `Live` animando por baixo de um
    `typer.confirm` embaralha o prompt — então a confirmação a suspende e a
    retoma depois.

    Duas salvaguardas para não contaminar saída legível por máquina:

    * em `-o json`/`-o yaml` o progresso **não existe** — nem animação, nem
      linha. O stdout carrega o documento que a esteira vai parsear, e muita
      esteira captura `2>&1`, então stderr também não serve;
    * fora de terminal, cada etapa sai como uma linha só em **stderr**, porque a
      animação viraria uma enxurrada de frames no log — mesmo motivo do `login`.
    """

    def __init__(self, initial_label: str = "Validando", narrate: bool = True):
        self._interactive = narrate and get_console().is_terminal
        self._narrate = narrate
        self._bar = _LoadingBar(f"{initial_label}...")
        self._live = (
            Live(
                Align.center(self._bar),
                console=get_console(),
                refresh_per_second=10,
                transient=True,
            )
            if self._interactive
            else None
        )

    def __enter__(self):
        if self._live is not None:
            self._live.start()
        return self

    def __exit__(self, *_exc):
        if self._live is not None:
            self._live.stop()
        return False

    def step(self, text: str) -> None:
        """Narra em que ponto a espera está — a `Live` relê o rótulo no refresh."""
        self._bar.label = f"{text}..."
        if self._live is None and self._narrate:
            _stderr_console().print(f"[dim]{_literal(text)}...[/dim]")

    @contextmanager
    def paused(self):
        if self._live is None:
            yield
            return
        self._live.stop()
        try:
            yield
        finally:
            self._live.start()


class _OperationCancelled(Exception):
    """Ctrl+C (ou fim da entrada) no prompt: interrompe o comando inteiro."""


# Código de saída convencional de interrupção (128 + SIGINT), para que script ou
# esteira distingam "cancelado" de "recusado" (0) e de falha (1).
EXIT_CANCELLED = 130


def _exit_without_writing(command: str, code: int = 0) -> NoReturn:
    """Sem a cascata completa não há relatório — só o desfecho."""
    rprint(f"[yellow]{command} cancelada.[/yellow] Nada foi gravado.")
    raise typer.Exit(code=code)


def _confirm_publication(
    message: str, progress: Optional["_ValidateProgress"] = None
) -> bool:
    """Guarda 2 do `validate`: confirmação interativa, só fora da esteira.

    Vive na CLI, não no service — o use-case recebe isto como callable e nunca
    lê `stdin`. O texto vem pronto do serviço; o que a borda acrescenta é a
    pergunta de sim/não e a caixa, para que o aviso não se perca numa linha
    solta no meio da saída.

    `n` devolve `False` e o comando encerra sem gravar. Ctrl+C não é resposta:
    interrompe o comando (`_OperationCancelled`).
    """
    def _ask() -> bool:
        rprint()
        rprint(
            Align.center(
                Panel(
                    Text(message, style="white"),
                    title="[bold yellow]Confirmação[/bold yellow]",
                    title_align="left",
                    box=box.ROUNDED if _stdout_supports_rounded_box() else box.ASCII,
                    border_style="yellow",
                    padding=(0, 1),
                    width=_validate_width(),
                )
            )
        )
        try:
            return typer.confirm("Deseja prosseguir?", default=False)
        except typer.Abort as exc:
            # Ctrl+C ou fim da entrada: o Click entrega os dois como `Abort`.
            # Não é um "não" — é interromper. Nada foi gravado até aqui.
            raise _OperationCancelled() from exc

    if progress is None:
        return _ask()
    with progress.paused():
        return _ask()


@sen_app.command("validate")
def validate(
    ctx: typer.Context,
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório da API (default: diretório atual)."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Aumenta o detalhamento da saída."),
):
    """
    Valida o repositório da API realizando a subida no manager na revisão de rascunho.
    """
    try:
        service_factory = (ctx.obj or {}).get("validate_service_factory")
        if not callable(service_factory):
            rprint(
                "[bold red]Erro:[/bold red] Serviço de validação indisponível "
                "no contexto."
            )
            raise typer.Exit(code=1)

        service = cast(Callable[[], Any], service_factory)()
        progress = _ValidateProgress(narrate=output is OutputFormat.TEXT)
        with progress:
            view = service.validate(
                repo_path=repo or Path.cwd(),
                confirm=lambda m: _confirm_publication(m, progress),
                progress=progress.step,
            )

        if not view.publication.attempted:
            _exit_without_writing("Validação")

        display_output(
            view.to_document(),
            output_format=output,
            text_callback=lambda: _render_validate_text(view),
        )

    except typer.Exit:
        raise
    except _OperationCancelled:
        _exit_without_writing("Validação", EXIT_CANCELLED)
    except ValidateError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except Exception as e:
        _exit_on_unexpected(e, command="validate")


def _render_publish_text(view: PublishView) -> None:
    """Renderiza a resposta do `publish` — mesma árvore de `json`/`yaml`."""
    width = _validate_width()

    identity = [("API", f"[bold white]{_literal(view.api.name or '-')}[/bold white]")]
    detail = f"id {view.api.manager_id}"
    if view.api.version:
        detail += f"  ·  v{_literal(view.api.version)}"
    if view.api.base_path:
        detail += f"  ·  {_literal(view.api.base_path)}"
    identity.append(("", f"[grey53]{detail}[/grey53]"))
    identity.append(
        (
            "Revisão",
            f"[white]#{view.revision.revision_number}[/white] "
            f"[grey53](id {view.revision.manager_id})[/grey53]",
        )
    )

    rprint()
    rprint(_validate_panel("Publicação", _field_grid(identity), width=width))
    rprint()

    documentation = view.documentation
    flow_warnings = [
        w for w in view.warnings if w not in documentation.warnings and w != documentation.reason
    ]
    if flow_warnings:
        rprint(
            f"[bold]O que vai mudar no Manager[/bold]  "
            f"[yellow]{len(flow_warnings)} aviso(s)[/yellow]"
        )
        _render_repo_warnings(
            [
                Finding(severity=SEVERITY_WARNING, scope=REPOSITORY_SCOPE, message=a)
                for a in flow_warnings
            ]
        )
        rprint()

    gov = view.governance
    if gov.stage_id is not None:
        rprint(
            f"[bold]Governança[/bold]  [green]liberada[/green] "
            f"[grey53]({len(gov.required)} atributo(s) exigido(s), nenhum "
            "faltando)[/grey53]"
        )
        rprint(
            f"  [grey53]workflow {gov.workflow_id} · stage {gov.stage_id} "
            "(lidos da revisão)[/grey53]"
        )
        rprint()

    # Recusa, divergência e erro encerram antes de chegar aqui: só o
    # sucesso conferido é renderizado.
    number = view.revision.revision_number
    rprint(f"[bold]Revisão {number}[/bold]  [green]gravada[/green]")
    if not view.deployments:
        rprint("  [grey53]não está deployada em nenhum ambiente[/grey53]")
    for d in view.deployments:
        line = "  deployada em "
        if d.environment.name:
            line += f"[white]{_literal(d.environment.name)}[/white] "
        detail = f"(id {d.environment.manager_id})"
        if d.deployed_at:
            detail += f" · deploy em {_literal(d.deployed_at)}"
        rprint(f"{line}[grey53]{detail}[/grey53]")
    rprint()
    _render_documentation(documentation)


@sen_app.command("publish")
def publish(
    ctx: typer.Context,
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório da API (default: diretório atual)."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Aumenta o detalhamento da saída."),
):
    """
    Publica o repositório da API na revisão do ambiente. Roda só na esteira.
    """
    try:
        service_factory = (ctx.obj or {}).get("publish_service_factory")
        if not callable(service_factory):
            rprint(
                "[bold red]Erro:[/bold red] Serviço de publicação indisponível "
                "no contexto."
            )
            raise typer.Exit(code=1)

        service = cast(Callable[[], Any], service_factory)()
        progress = _ValidateProgress(
            initial_label="Publicando", narrate=output is OutputFormat.TEXT
        )
        with progress:
            view = service.publish(repo_path=repo or Path.cwd(), progress=progress.step)

        display_output(
            view.to_document(),
            output_format=output,
            text_callback=lambda: _render_publish_text(view),
        )

    except typer.Exit:
        raise
    except ValidateError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except Exception as e:
        _exit_on_unexpected(e, command="publish")


def _describe_state(state: Optional[DeployState]) -> str:
    if state is None:
        return "[grey53]nenhuma revisão desta API deployada[/grey53]"
    text = f"[white]revisão #{state.revision_number}[/white]"
    detail = f"deploy {state.deployment_id}"
    if state.deployed_at:
        detail += f" · {_literal(state.deployed_at)}"
    return f"{text} [grey53]({detail})[/grey53]"


def _render_deploy_text(view: DeployView) -> None:
    """Renderiza a resposta do `deploy` — mesma árvore de `json`/`yaml`."""
    width = _validate_width()

    identity = [("API", f"[bold white]{_literal(view.api.name or '-')}[/bold white]")]
    detail = f"id {view.api.manager_id}"
    if view.api.version:
        detail += f"  ·  v{_literal(view.api.version)}"
    if view.api.base_path:
        detail += f"  ·  {_literal(view.api.base_path)}"
    identity.append(("", f"[grey53]{detail}[/grey53]"))
    identity.append(
        (
            "Revisão",
            f"[white]#{view.revision.revision_number}[/white] "
            f"[grey53](id {view.revision.manager_id})[/grey53]",
        )
    )
    identity.append(
        (
            "Ambiente",
            f"[white]{_literal(view.environment.name or '-')}[/white] "
            f"[grey53](id {view.environment.manager_id})[/grey53]",
        )
    )

    rprint()
    rprint(_validate_panel("Deploy", _field_grid(identity), width=width))
    rprint()

    if view.warnings:
        rprint(f"[bold]Avisos[/bold]  [yellow]{len(view.warnings)}[/yellow]")
        _render_repo_warnings(
            [
                Finding(severity=SEVERITY_WARNING, scope=REPOSITORY_SCOPE, message=a)
                for a in view.warnings
            ]
        )
        rprint()

    gov = view.governance
    if gov.stage_id is not None:
        criteria = [f"{len(gov.required)} atributo(s) exigido(s)"]
        if gov.completeness_required:
            criteria.append(
                f"completeness {gov.completeness_actual:.1f} de "
                f"{gov.completeness_required:.1f} exigida"
            )
        if gov.deployable_environments:
            criteria.append("ambiente permitido pelo stage")
        rprint(
            f"[bold]Governança[/bold]  [green]liberada[/green] "
            f"[grey53]({', '.join(criteria)})[/grey53]"
        )
        rprint(
            f"  [grey53]workflow {gov.workflow_id} · stage {gov.stage_id} "
            "(lidos da revisão)[/grey53]"
        )
        rprint()

    rprint(f"[bold]Antes[/bold]   {_describe_state(view.previous_state)}")
    rprint(f"[bold]Agora[/bold]   {_describe_state(view.new_state)}")
    rprint()
    rprint(
        f"[bold]Revisão {view.revision.revision_number}[/bold]  "
        f"[green]deployada no ambiente {_literal(view.environment.name or view.environment.manager_id)}"
        "[/green]"
    )
    rprint()


@sen_app.command("deploy")
def deploy(
    ctx: typer.Context,
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório da API (default: diretório atual)."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Aumenta o detalhamento da saída."),
):
    """
    Faz o deploy da revisão da API no ambiente. Roda só na esteira.
    """
    try:
        service_factory = (ctx.obj or {}).get("deploy_service_factory")
        if not callable(service_factory):
            rprint("[bold red]Erro:[/bold red] Serviço de deploy indisponível no contexto.")
            raise typer.Exit(code=1)

        service = cast(Callable[[], Any], service_factory)()
        progress = _ValidateProgress(
            initial_label="Fazendo o deploy", narrate=output is OutputFormat.TEXT
        )
        with progress:
            view = service.deploy(repo_path=repo or Path.cwd(), progress=progress.step)

        display_output(
            view.to_document(),
            output_format=output,
            text_callback=lambda: _render_deploy_text(view),
        )

    except typer.Exit:
        raise
    except DeployFailedError as e:
        if output is OutputFormat.TEXT:
            _print_error(_with_hint(e))
        else:
            display_output(e.view.to_document(), output_format=output)
        raise typer.Exit(code=e.exit_code)
    except DeployError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except Exception as e:
        _exit_on_unexpected(e, command="deploy")


# `interceptors_request`, `interceptors_request[2]` or `interceptors_request[2].content.quota`.
_INTERCEPTOR_FIELD = re.compile(r"^(interceptors_(?:request|response))(?:\[(\d+)\])?(?:\.(.+))?$")
_SAME_STYLE = "grey53"
_CHANGED_STYLE = "yellow"

_Row = Tuple[Text, Text, Text]


def _difference_text(value: Any) -> Text:
    """One side of a difference as the YAML reader sees it."""
    if isinstance(value, str) and value == ABSENT:
        return Text(ABSENT, style=_SAME_STYLE)
    if value is None:
        return Text("null")
    if isinstance(value, bool):
        return Text("true" if value else "false")
    if isinstance(value, str) and value == "":
        return Text('""')
    if isinstance(value, (dict, list)):
        dumped = yaml.safe_dump(value, default_flow_style=False, allow_unicode=True, sort_keys=False)
        return Text(dumped.rstrip())
    return Text(str(value))


def _interceptor_label(item: Any, view: SyncView) -> str:
    """The type of the interceptor; a Custom also shows its id, name and absence from the catalog."""
    if not isinstance(item, dict):
        return _difference_text(item).plain
    kind = str(item.get("type"))
    if kind != CUSTOM_TYPE or item.get("id") is None:
        return kind
    try:
        custom_id = int(item["id"])
    except (TypeError, ValueError):
        return f"{CUSTOM_TYPE} {item['id']}"
    custom = next((c for c in view.custom_interceptors if c.id == custom_id), None)
    notes = [custom.name] if custom is not None and custom.name else []
    if view.in_catalog(custom_id) is False:
        notes.append("fora do catálogo")
    return f"{CUSTOM_TYPE} {custom_id}" + (f" ({', '.join(notes)})" if notes else "")


def _interceptor_list_text(items: Any, other: Any, view: SyncView) -> Text:
    """Numbered list of interceptors; the positions that differ from the other side stand out."""
    if not isinstance(items, list) or not items:
        return _difference_text(items)
    others = other if isinstance(other, list) else []
    text = Text()
    for index, item in enumerate(items):
        same = index < len(others) and equivalent(item, others[index])
        if index:
            text.append("\n")
        text.append(
            f"{index + 1}. {_interceptor_label(item, view)}",
            style=_SAME_STYLE if same else _CHANGED_STYLE,
        )
    return text


def _exclusive_lines(text: str, other: str) -> List[str]:
    """Lines of `text` that `other` does not have, counting repeated lines."""
    remaining = Counter(other.split("\n"))
    lines: List[str] = []
    for line in text.split("\n"):
        if remaining[line] > 0:
            remaining[line] -= 1
        else:
            lines.append(line)
    return lines


def _lines_text(lines: List[str]) -> Text:
    if not lines:
        return Text("-", style=_SAME_STYLE)
    text = Text()
    for index, line in enumerate(lines):
        if index:
            text.append("\n")
        if line:
            text.append(line)
        else:
            text.append("(linha vazia)", style=_SAME_STYLE)
    return text


def _value_cells(repository: Any, manager: Any) -> Tuple[Text, Text, Optional[str]]:
    """Both sides of a field; text with several lines shows only the lines each side has alone."""
    if isinstance(repository, str) and isinstance(manager, str) and (
        "\n" in repository or "\n" in manager
    ):
        only_repository = _exclusive_lines(repository, manager)
        only_manager = _exclusive_lines(manager, repository)
        if not only_repository and not only_manager:
            return _lines_text([]), _lines_text([]), "mesmas linhas, em outra ordem"
        return _lines_text(only_repository), _lines_text(only_manager), "só as linhas que diferem"
    return _difference_text(repository), _difference_text(manager), None


def _field_text(name: str, note: Optional[str]) -> Text:
    text = Text(name)
    if note:
        indent = " " * (len(name) - len(name.lstrip()) + 2)
        text.append(f"\n{indent}({note})", style=_SAME_STYLE)
    return text


def _difference_rows(differences: List[Difference], view: SyncView) -> List[List[_Row]]:
    """Table rows of one file, in groups: a field changed inside an interceptor joins its title row."""
    groups: List[List[_Row]] = []
    open_item: Optional[Tuple[str, str]] = None
    for d in differences:
        match = _INTERCEPTOR_FIELD.match(d.field or "")
        if match and match.group(2) is None:
            groups.append([(
                Text(match.group(1)),
                _interceptor_list_text(d.repository, d.manager, view),
                _interceptor_list_text(d.manager, d.repository, view),
            )])
            open_item = None
        elif match and match.group(3) is None:
            number = int(match.group(2)) + 1

            def side(value: Any) -> Text:
                if isinstance(value, str) and value == ABSENT:
                    return _difference_text(value)
                return Text(f"{number}. {_interceptor_label(value, view)}", style=_CHANGED_STYLE)

            groups.append([(Text(match.group(1)), side(d.repository), side(d.manager))])
            open_item = None
        elif match and d.interceptor is not None:
            item = (match.group(1), match.group(2))
            if item != open_item:
                title = f"{int(match.group(2)) + 1}. {d.interceptor}"
                groups.append([(
                    Text(match.group(1)),
                    Text(title, style=_SAME_STYLE),
                    Text(title, style=_SAME_STYLE),
                )])
                open_item = item
            name = match.group(3)
            if name.startswith("content."):
                name = name[len("content."):]
            repository, manager, note = _value_cells(d.repository, d.manager)
            groups[-1].append((_field_text(f"  {name}", note), repository, manager))
        else:
            repository, manager, note = _value_cells(d.repository, d.manager)
            groups.append([(_field_text(d.field or "", note), repository, manager)])
            open_item = None
    return groups


def _render_differences(view: SyncView, width: int) -> None:
    """One table per file (Campo | Repositório | Manager); a file on one side only is a line."""
    by_file: Dict[str, List[Difference]] = {}
    for d in view.differences:
        by_file.setdefault(d.file, []).append(d)
    for file, items in by_file.items():
        rprint()
        if items[0].field is None:
            where = "só no Manager" if items[0].repository == ABSENT else "só no repositório"
            rprint(Text.assemble((file, "bold white"), "  ", (where, _CHANGED_STYLE)))
            continue
        rprint(Text(file, style="bold white", overflow="fold"))
        table = Table(
            box=_GRADE_BOX,
            header_style="bold cyan",
            border_style="grey53",
            padding=(0, 1),
            expand=True,
        )
        table.add_column("Campo", overflow="fold", max_width=max(12, width * 2 // 5))
        table.add_column("Repositório", overflow="fold", ratio=1)
        table.add_column("Manager", overflow="fold", ratio=1)
        groups = _difference_rows(items, view)
        for group_index, group in enumerate(groups):
            for row_index, row in enumerate(group):
                last = row_index == len(group) - 1 and group_index < len(groups) - 1
                table.add_row(*row, end_section=last)
        get_console().print(table, width=width)


def _render_sync_text(view: SyncView) -> None:
    """Renderiza a resposta do `sync` — mesma árvore de `json`/`yaml`."""
    width = _validate_width()
    identity = [("API", f"[bold white]{_literal(view.api.name or '-')}[/bold white]")]
    detail = f"id {view.api.manager_id}"
    if view.api.version:
        detail += f"  ·  v{_literal(view.api.version)}"
    if view.api.base_path:
        detail += f"  ·  {_literal(view.api.base_path)}"
    identity.append(("", f"[grey53]{detail}[/grey53]"))
    identity.append(
        (
            "Revisão",
            f"[white]#{view.revision.revision_number}[/white] "
            f"[grey53](id {view.revision.manager_id})[/grey53]",
        )
    )
    title = "Verificação" if view.mode == MODE_CHECK else "API Importada"
    rprint()
    rprint(_validate_panel(title, _field_grid(identity), width=width))
    rprint()

    if view.mode == MODE_CHECK:
        if view.in_sync:
            rprint("[bold green]Repositório e Manager iguais.[/bold green]")
        else:
            rprint(f"[bold]Diferenças[/bold]  [red]{len(view.differences)}[/red]")
            _render_differences(view, width)
        rprint()
    else:
        rprint(f"[bold]Pasta[/bold]  {_literal(view.repository or '.')}")
        rprint(
            f"[grey53]{len(view.files)} arquivos · {view.resources} recursos · "
            f"{view.operations} operações[/grey53]"
        )
        rprint()

    if view.warnings:
        rprint(f"[bold]Avisos[/bold]  [yellow]{len(view.warnings)}[/yellow]")
        _render_repo_warnings(
            [
                Finding(severity=SEVERITY_WARNING, scope=REPOSITORY_SCOPE, message=a)
                for a in view.warnings
            ]
        )
        rprint()



@sen_app.command("sync")
def sync(
    ctx: typer.Context,
    api_id: Optional[int] = typer.Option(..., "--id", help="Id da API no Manager."),
    revision: int = typer.Option(..., "--revision", "-r", help="Número da revisão."),
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório local de destino da API (default: diretório atual)."
    ),
    template: Optional[int] = typer.Option(
        None, "--template", help="Id da API template, gravado em spec.template."
    ),
    check: bool = typer.Option(
        False, "--check", help="Só compara o repositório com a revisão; não grava nada."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Aumenta o detalhamento da saída."),
):
    """
    Traz uma API do Manager para o repositório (carga) ou confere se os dois são iguais (--check).
    """
    if check and template is not None:
        raise typer.BadParameter("--template não se aplica ao --check.", param_hint="--template")
    try:
        service_factory = (ctx.obj or {}).get("sync_service_factory")
        if not callable(service_factory):
            rprint("[bold red]Erro:[/bold red] Serviço de sync indisponível no contexto.")
            raise typer.Exit(code=1)

        service = cast(Callable[[], Any], service_factory)()
        progress = _ValidateProgress(
            initial_label="Verificando" if check else "Carregando",
            narrate=output is OutputFormat.TEXT,
        )
        with progress:
            common = dict(repo_path=repo or Path.cwd(), api_id=api_id, revision_number=revision)
            if check:
                view = service.check(**common, progress=progress.step)
            else:
                view = service.sync(**common, template=template, progress=progress.step)

        display_output(
            view.to_document(),
            output_format=output,
            text_callback=lambda: _render_sync_text(view),
        )
        if check and not view.in_sync:
            raise typer.Exit(code=EXIT_DIFFERENCES)

    except typer.Exit:
        raise
    except SyncError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except LoginError as e:
        # Sem sessão ou token expirado: exit 2 da tabela do sync.
        _print_error(_with_hint(e))
        raise typer.Exit(code=2)
    except Exception as e:
        _exit_on_unexpected(e, command="sync")


# ---------------------------------------------------------------------------
# sen diag — subcomandos de diagnóstico, ocultos (D-19)
#
# Servem a teste e investigação, não ao uso diário: expõem as etapas da cascata
# isoladamente. Ficam fora de `sen validate` porque ele é um comando com opções
# próprias, e transformá-lo em grupo mudaria a invocação do comando principal.
# ---------------------------------------------------------------------------

diag_app = typer.Typer(
    name="diag",
    help="Diagnóstico das etapas do validate (uso interno).",
    hidden=True,
    no_args_is_help=True,
)


@diag_app.command("structure")
def diag_structure(
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório da API (default: diretório atual)."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
):
    """Mostra a estrutura que a E1 descobre no repositório, sem tocar a rede."""
    from apiops_orchestrator.adapters.inbound.local_files_importer.local_file_importer_adapter import (
        LocalFileImporterAdapter,
    )
    from apiops_orchestrator.application.services.repo_importer_service import (
        RepoCanonicalReader,
    )

    target = repo or Path.cwd()
    loaded = RepoCanonicalReader(LocalFileImporterAdapter()).load(str(target))

    document = {
        "repo": str(target),
        "completo": loaded.complete,
        "faltando": loaded.missing,
        "ignorados": loaded.ignored,
        "ilegiveis": loaded.unreadable,
        "recursos": [
            {
                "slug": r.slug,
                "nome": r.name,
                "operacoes": [
                    {"metodo": o.method, "path": o.path, "arquivo": o.file}
                    for o in r.operations
                ],
            }
            for r in loaded.resources
        ],
    }

    def _text() -> None:
        badge = "[green]completo[/green]" if loaded.complete else "[red]incompleto[/red]"
        rprint(f"[bold]{_literal(target)}[/bold]  {badge}")
        rprint(
            f"[grey53]{len(loaded.resources)} recurso(s) · "
            f"{loaded.total_operations} operação(ões)[/grey53]\n"
        )
        for r in loaded.resources:
            rprint(
                f"  [bold]{_literal(r.slug)}[/bold]  [grey53]{_literal(r.name or '-')}[/grey53]"
            )
            for o in r.operations:
                rprint(
                    f"     {_literal(o.method):<7} {_literal(o.path or '-')}  "
                    f"[grey53]{_literal(o.file)}[/grey53]"
                )
        for label, items, color in (
            ("faltando", loaded.missing, "red"),
            ("ilegíveis", loaded.unreadable, "red"),
            ("ignorados", loaded.ignored, "yellow"),
        ):
            if items:
                rprint(f"\n[{color}]{label}:[/{color}]")
                for i in items:
                    rprint(f"  [{color}]•[/{color}] {_literal(i)}")

    display_output(document, output_format=output, text_callback=_text)


sen_app.add_typer(diag_app)


@diag_app.command("template")
def diag_template(
    ctx: typer.Context,
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório da API (default: diretório atual)."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
):
    """Mostra a régua resolvida, o fluxo que ela exige e o snapshot."""
    from apiops_orchestrator.adapters.inbound.local_files_importer.local_file_importer_adapter import (
        LocalFileImporterAdapter,
    )
    from apiops_orchestrator.application.services.repo_importer_service import (
        RepoCanonicalReader,
    )

    try:
        factory = (ctx.obj or {}).get("regua_service_factory")
        if not callable(factory):
            rprint(
                "[bold red]Erro:[/bold red] Serviço de API-template "
                "indisponível no contexto."
            )
            raise typer.Exit(code=1)

        target = repo or Path.cwd()
        loaded = RepoCanonicalReader(LocalFileImporterAdapter()).load(str(target))
        ruler = cast(Callable[[], Any], factory)().load(loaded.basic_info)

        document = {
            "ruler": {
                "templateId": ruler.template_id,
                "revisionNumber": ruler.revision_number,
                "flowHash": ruler.flow_hash,
                "interceptorsCount": ruler.total,
            },
            "warnings": ruler.warnings,
            "flow": [
                {
                    "executionPoint": i.get("executionPoint"),
                    "type": i.get("type"),
                    "customInterceptorId": i.get("customInterceptorId"),
                }
                for i in ruler.interceptors
            ],
        }

        def _text() -> None:
            rprint(
                f"[bold]API-template {ruler.template_id}[/bold]  "
                f"[grey53]revisão #{ruler.revision_number} · "
                f"{ruler.total} interceptor(es) · {_literal(ruler.flow_hash)}[/grey53]\n"
            )
            for i in ruler.interceptors:
                cid = i.get("customInterceptorId")
                label = f"{i.get('type')}{'#' + str(cid) if cid else ''}"
                rprint(
                    f"  [grey53]{_literal(i.get('executionPoint')):<7}[/grey53] "
                    f"{_literal(label)}"
                )
            for warning in ruler.warnings:
                rprint(f"\n[yellow]WARNING[/yellow] {_literal(warning)}")

        display_output(document, output_format=output, text_callback=_text)

    except typer.Exit:
        raise
    except ValidateError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except Exception as e:
        _exit_on_unexpected(e, command="diag template")


@diag_app.command("draft")
def diag_draft(
    ctx: typer.Context,
    repo: Optional[Path] = typer.Option(
        None, "--repo", help="Repositório da API (default: diretório atual)."
    ),
    output: OutputFormat = typer.Option(
        OutputFormat.TEXT, "--output", "-o", help="Formato da saída (text, json, yaml)."
    ),
):
    """Mostra o estado da revisão alvo — somente leitura, nada é publicado."""
    from apiops_orchestrator.adapters.inbound.local_files_importer.local_file_importer_adapter import (
        LocalFileImporterAdapter,
    )
    from apiops_orchestrator.application.services.repo_importer_service import (
        RepoCanonicalReader,
    )
    from apiops_orchestrator.application.services.validate_service import (
        read_api,
        target_number,
    )
    from apiops_orchestrator.domain.services.interceptor_flow import partition

    try:
        factory = (ctx.obj or {}).get("manager_api_factory")
        if not callable(factory):
            rprint("[bold red]Erro:[/bold red] Acesso ao Manager indisponível no contexto.")
            raise typer.Exit(code=1)

        target = repo or Path.cwd()
        loaded = RepoCanonicalReader(LocalFileImporterAdapter()).load(str(target))
        spec = (loaded.basic_info or {}).get("spec") or {}

        manager, settings = cast(Callable[[], Any], factory)()
        api = read_api(manager, spec.get("id"))
        if api is None:
            _print_error(API_NOT_FOUND_TEMPLATE.format(api_id=spec.get("id")))
            raise typer.Exit(code=1)
        number = target_number(settings)
        revision = next(
            (r for r in (api.get("revisions") or []) if r.get("revisionNumber") == number),
            None,
        )
        if revision is None:
            rprint(
                f"[bold red]Erro:[/bold red] a API {spec.get('id')} não tem revisão "
                f"de número {number}."
            )
            raise typer.Exit(code=1)

        draft = as_wire(manager.get_revision(revision["id"])) or {}
        governed, preserved = partition(draft.get("interceptors"))

        document = {
            "api": {"managerId": api.get("id"), "name": api.get("name")},
            "revision": {
                "managerId": draft.get("id"),
                "revisionNumber": draft.get("revisionNumber"),
                "workflowId": draft.get("workflowId"),
                "workflowStageId": draft.get("workflowStageId"),
            },
            "root": {"governed": len(governed), "preserved": len(preserved)},
            "resources": [
                {
                    "name": r.get("name"),
                    "interceptors": len(partition(r.get("interceptors"))[0]),
                    "operations": [
                        {"method": o.get("method"), "path": o.get("path")}
                        for o in (r.get("operations") or [])
                    ],
                }
                for r in (draft.get("resources") or [])
            ],
        }

        def _text() -> None:
            rev = document["revision"]
            # Without Adaptive Governance the revision has no workflow to show.
            workflow = (
                f"[grey53]workflow {rev['workflowId']} · stage {rev['workflowStageId']} "
                "— lidos da revisão, reenviados intactos[/grey53]"
                if rev["workflowId"] is not None
                else ""
            )
            rprint(
                f"[bold]{_literal(api.get('name'))}[/bold]  [grey53]API {api.get('id')}[/grey53]\n"
                f"revisão {rev['managerId']} (#{rev['revisionNumber']})  {workflow}\n"
            )
            rprint(
                f"  raiz: {len(governed)} governado(s), "
                f"{len(preserved)} preservado(s)"
            )
            for r in document["resources"]:
                rprint(
                    f"  [bold]{_literal(r['name'])}[/bold]  [grey53]{r['interceptors']} "
                    f"interceptor(es)[/grey53]"
                )
                for o in r["operations"]:
                    rprint(f"     {_literal(o['method']):<7} {_literal(o['path'])}")

        display_output(document, output_format=output, text_callback=_text)

    except typer.Exit:
        raise
    except ValidateError as e:
        _print_error(_with_hint(e))
        raise typer.Exit(code=e.exit_code)
    except Exception as e:
        _exit_on_unexpected(e, command="diag draft")
