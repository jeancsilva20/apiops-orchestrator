"""Erros de negócio do `sen validate`.

Contrato de borda, igual ao de `completeness_exceptions`: cada erro carrega
`message` (PT-BR, acionável) e `exit_code`. A CLI apenas **traduz** — não decide
severidade nem reescreve texto.

Os códigos de saída separam dois canais que a esteira precisa distinguir sem ler
texto humano:

    0  sucesso — inclui achados INFO/WARNING de régua e completeness abaixo do gate
    1  falha técnica ou de gramática
    3  bloqueio do Adaptive Governance

O `2` NÃO é usado: é o código que o Typer/Click reserva para erro de uso da
linha de comando, e o `sen completeness` já o ocupa com outra semântica.
"""

from typing import Any, Dict, List, Optional

from apiops_orchestrator.application.enums.manager_failure_kind_enum import (
    ManagerFailureKind,
)
from apiops_orchestrator.application.exceptions.manager_failure_messages import (
    API_NOT_FOUND_TEMPLATE,
    UNAVAILABLE_MESSAGE,
)
from apiops_orchestrator.application.services.governance_precheck_service import (
    ATTRIBUTE_WITHOUT_CATALOG_TAGS,
    MISSING_TAG,
    UNKNOWN_ATTRIBUTE,
)


class ValidateError(Exception):
    """Base dos erros de negócio do `sen validate`.

    `failure_kind` is the Manager family, when the failure came from one.
    """

    exit_code = 1
    failure_kind: Optional[ManagerFailureKind] = None

    def __init__(self, message: str, failure_kind: Optional[ManagerFailureKind] = None):
        self.message = message
        if failure_kind is not None:
            self.failure_kind = failure_kind
        super().__init__(self.message)


# 401 and 403 of the template ruler: the family carries the login hint to the entry point.
_SESSION_FAMILIES = {401: ManagerFailureKind.UNAUTHORIZED, 403: ManagerFailureKind.FORBIDDEN}


class ApiInaccessibleError(ValidateError):
    """The Manager answered 404 for the repository API.

    Missing and out of the session's reach read the same: the broker decides.
    """

    def __init__(self, api_id: Any):
        super().__init__(
            f"{API_NOT_FOUND_TEMPLATE.format(api_id=api_id)}\n\nNada foi publicado."
        )
        self.api_id = api_id


class IdentityMismatchError(ValidateError):
    """`version` ou `basePath` do repositório divergem do Manager (D-11).

    Os dois definem a identidade funcional da API: divergência significa que o
    repositório pode estar apontado para outra API, e a operação aborta **antes**
    de qualquer escrita.
    """

    def __init__(self, field_name: str, no_repo: str, no_manager: str, api_id: int):
        super().__init__(
            "Este repositório parece apontar para outra API. O "
            f"`{field_name}` declarado aqui é {no_repo!r}, mas a API {api_id} no Manager "
            f"tem {no_manager!r} — e esse campo não muda depois que a API é criada.\n\n"
            "Confira o `id` em `api-basic-info.yaml`. Se o id estiver certo, só um "
            "administrador do Manager pode acertar o valor divergente.\n\n"
            "Nada foi publicado."
        )
        self.field_name = field_name
        self.no_repo = no_repo
        self.no_manager = no_manager
        self.api_id = api_id


class MissingTemplateError(ValidateError):
    """`spec.template` vazio (D-12).

    A D-12 revogou o "vazio permitido" da V-11 §1: sem template não há régua, e
    sem régua não há validação.
    """

    def __init__(self):
        super().__init__(
            "Esta API ainda não tem uma API-template vinculada, e é a template que "
            "define o padrão contra o qual o `validate` compara.\n\n"
            "Preencha `spec.template` em `api-basic-info.yaml` com o id da template. "
            "Se não souber qual é, peça ao administrador do Manager."
        )


class InvalidLayoutError(ValidateError):
    """Arquivo base ausente ou estrutura não reconhecida (V-18 §2.3).

    `all.yaml` e `resource.yaml` são obrigatórios **pelo nome exato**. A ausência
    aborta na E1, antes de rede: a raiz não herda de nenhum escopo, então publicar
    sem ela não preserva nada — apaga o fluxo da revision inteira.
    """

    def __init__(self, expected_path: str, detail: Optional[str] = None):
        details = f" {detail}" if detail else ""
        super().__init__(
            f"Não encontrei o arquivo `{expected_path}`, que é "
            f"obrigatório.{details}\n\n"
            "O nome precisa ser exatamente esse, inclusive maiúsculas e minúsculas. "
            "O comando parou antes de acessar o Manager."
        )
        self.expected_path = expected_path


class TemplateNotConfiguredError(ValidateError):
    """Na esteira, `TEMPLATE_API_ID` não está definida.

    É falha de configuração, não de rede: a esteira não deixa o repositório
    escolher a régua, então sem a variável não há contra o que comparar. É
    detectada antes de qualquer chamada ao Manager.
    """

    def __init__(self):
        super().__init__(
            "TEMPLATE_API_ID não está definida. Na esteira ela é obrigatória para o "
            "validate: é o id da API-template usada como padrão de comparação.\n\n"
            "Defina a variável na configuração da esteira e rode o comando "
            "novamente.\n\nNada foi publicado."
        )


class UnreadableFileError(ValidateError):
    """Um arquivo do repositório existe, mas não pôde ser lido.

    Diferente do arquivo ausente: o dev precisa saber o que corrigir dentro dele
    — linha e coluna do erro de sintaxe —, não que ele "não foi encontrado".
    """

    def __init__(self, file_path: str, reason: str):
        super().__init__(
            f"O arquivo `{file_path}` não pôde ser lido: {reason}.\n\n"
            "Corrija o arquivo e rode o comando novamente. O comando parou antes de "
            "acessar o Manager."
        )
        self.file_path = file_path
        self.reason = reason


class DuplicateRouteError(ValidateError):
    """Duas operações do repositório declaram a mesma rota (I-6).

    A rota `(método, path)` é a identidade da operação, e é por ela que cada
    pasta é ligada ao seu recurso no Manager (V-12a). Repetida, a ligação fica
    ambígua — por isso aborta na E1, antes de rede.
    """

    def __init__(self, repeated: Dict[str, List[str]]):
        lines: List[str] = []
        for route, files in repeated.items():
            lines.append(f"`{route}`, declarada em:")
            lines.extend(f"  - {file}" for file in files)
        opening = (
            "A rota abaixo está declarada em mais de um arquivo:"
            if len(repeated) == 1
            else "As rotas abaixo estão declaradas em mais de um arquivo:"
        )
        super().__init__(
            opening
            + "\n\n"
            + "\n".join(lines)
            + "\n\nCada rota pertence a um único recurso. Mantenha um só arquivo para "
            "cada rota. O comando parou antes de acessar o Manager."
        )
        self.repeated = repeated


class NoResourceError(ValidateError):
    """The repository has no resource under `resources/` (I-2)."""

    def __init__(self, unread: List[str]):
        listing = "".join(f"  - {line}\n" for line in unread)
        super().__init__(
            "O repositório não tem nenhum recurso em `resources/`.\n\n"
            + (listing + "\n" if listing else "")
            + "Cada recurso é uma pasta em `resources/`, com o `resource.yaml` e ao "
            "menos um arquivo `<método>_<path>.yaml`. Uma API sem operação não pode "
            "ser gravada no Manager. O comando parou antes de acessar o Manager."
        )
        self.unread = unread


class EmptyResourceError(ValidateError):
    """A resource folder has no operation file (I-4)."""

    def __init__(self, empty: Dict[str, List[str]]):
        lines: List[str] = []
        for folder, unread in empty.items():
            lines.append(f"`{folder}`")
            lines.extend(f"  - {line}" for line in unread)
        opening = (
            "A pasta abaixo não tem nenhuma operação:"
            if len(empty) == 1
            else "As pastas abaixo não têm nenhuma operação:"
        )
        super().__init__(
            opening
            + "\n\n"
            + "\n".join(lines)
            + "\n\nTodo recurso precisa de ao menos um arquivo `<método>_<path>.yaml`. "
            "O comando parou antes de acessar o Manager."
        )
        self.empty = empty


class CustomNotFoundError(ValidateError):
    """O repositório referencia um `Custom` que não existe no tenant (W-2).

    O catálogo é autoridade sobre existência: `404` significa ausente. O conteúdo
    **não** é reposto a partir de revisões antigas — isso ressuscitaria uma
    referência que um administrador apagou de propósito.
    """

    def __init__(self, custom_id: int, scope: str):
        super().__init__(
            f"O interceptor Custom de id {custom_id}, declarado em {scope}, não "
            "existe neste ambiente.\n\n"
            "Confira o id na lista de interceptors customizados do Manager.\n\n"
            "Nada foi publicado."
        )
        self.custom_id = custom_id
        self.scope = scope


class RulerUnreachableError(ValidateError):
    """O `GET` da API-régua falhou (P-2).

    Aborta nos dois modos de execução: é falha técnica, não divergência de padrão.
    Como a plataforma devolve **403** tanto para sessão expirada quanto para id de
    outro tenant — e **não** devolve 401 —, a mensagem nomeia as duas causas em vez
    de escolher uma.
    """

    def __init__(
        self,
        template_id: Any,
        status_code: Optional[int] = None,
        default_message: Optional[str] = None,
    ):
        """`default_message` é o texto da família da falha (classificação
        compartilhada do Manager); sem ele, a causa assume Manager indisponível.
        """
        if status_code == 404:
            cause = (
                "Essa API não existe neste Manager. Confira o id em "
                "`spec.template`, no `api-basic-info.yaml`."
            )
        elif status_code == 403:
            # Sessão expirada vem primeiro de propósito: é de longe a causa mais
            # comum e a única que o dev resolve sozinho. A plataforma devolve 403
            # para os dois casos, então a ordem é a única ajuda que podemos dar;
            # a dica de refazer o login é da CLI, pela família carregada abaixo.
            cause = (
                "O acesso foi negado. Normalmente é sessão expirada; se persistir, "
                "a template pode pertencer a outro ambiente."
            )
        else:
            cause = default_message or UNAVAILABLE_MESSAGE
        super().__init__(
            f"Não consegui ler a API-template {template_id}, e sem ela não há "
            f"padrão para comparar. {cause}\n\n"
            "Nada foi publicado.",
            _SESSION_FAMILIES.get(status_code or 0),
        )
        self.template_id = template_id
        self.status_code = status_code


class InvalidContractError(ValidateError):
    """The OpenAPI contract declared in the repository fails the Swagger validate."""

    def __init__(self, errors: List[str]):
        listed = "\n".join(f"  - {error}" for error in errors)
        super().__init__(
            "O contrato OpenAPI declarado no repositório tem problemas:\n\n"
            f"{listed}\n\n"
            "Corrija os arquivos e rode o comando de novo. O comando parou antes de "
            "acessar o Manager."
        )
        self.errors = list(errors)


class PublicationDivergenceError(ValidateError):
    """A plataforma aceitou (200) mas o estado publicado não corresponde ao enviado (W-8).

    HTTP 200 não é prova de sucesso: foram observadas três perdas silenciosas
    distintas sob 200. A conferência pós-publicação é obrigatória, e divergência
    é falha.
    """

    def __init__(self, divergences: List[str]):
        # Lista em linhas, não `; `: com três ou mais divergências a frase única
        # vira um parágrafo corrido em que nada se distingue.
        listed = (
            "\n".join(f"  - {d}" for d in divergences)
            if divergences
            else "  - diferença não detalhada"
        )
        super().__init__(
            "O Manager aceitou a publicação, mas o que ficou gravado não é o que "
            f"foi enviado:\n\n{listed}\n\n"
            "Parte da alteração se perdeu no caminho. Confira o estado atual da "
            "revisão no Manager antes de publicar de novo."
        )
        self.divergences = list(divergences)


class GovernanceBlockedError(ValidateError):
    """Bloqueio do Adaptive Governance (V-23).

    Canal e código de saída próprios, para a esteira ramificar sem ler texto. O
    atributo faltante é **calculado** — `required(mustHave) − present` —, nunca
    extraído de `messages[]`, que é texto livre.

    Quando o bloqueio só aparece no `PUT` (o workflow que valida não é o gravado
    na revisão — V-23 §3), o faltante não é calculável e a saída degrada para o
    repasse dos `reasons` da plataforma, literais: evidência, nunca fonte
    (V-23 §5, item 3 — "nunca engole o erro").
    """

    exit_code = 3

    def __init__(
        self,
        workflow_id: Optional[int],
        stage_id: Optional[int],
        missing: List[Dict[str, Any]],
        raw: Optional[Dict[str, Any]] = None,
        reasons: Optional[List[str]] = None,
    ):
        names = [str(m.get("name") or m.get("attributeId")) for m in missing]
        reasons = [m for m in (reasons or []) if m]
        # Cada item na sua linha: numa lista separada por vírgula, o nome
        # quebra no meio quando o terminal é estreito ("My \nnew") e fica
        # ilegível — justamente o dado que o dev precisa copiar.
        if names or not reasons:
            missing_names = (
                "\n".join(f"  - {name}" for name in names)
                if names
                else "  - atributo não identificado"
            )
            body = (
                "A governança do Manager não liberou a publicação. A API precisa ter "
                f"estes atributos antes de subir:\n\n{missing_names}\n\n"
                "Adicione em `apiTags`, no `api-basic-info.yaml`, e rode o comando "
                "novamente."
            )
        else:
            # O motivo é texto livre e não é só atributo faltante (completude,
            # por exemplo): não presumir o que o dev deve ajustar.
            listed = "\n".join(f"  - {reason}" for reason in reasons)
            body = (
                "A governança do Manager não liberou a publicação. Motivo informado "
                f"pela plataforma:\n\n{listed}\n\n"
                "Corrija conforme o motivo acima e rode o comando novamente."
            )
        where = f"workflow {workflow_id}" + (
            f", stage {stage_id}" if stage_id is not None else ""
        )
        super().__init__(f"{body}\n\nNada foi publicado. ({where})")
        self.workflow_id = workflow_id
        self.stage_id = stage_id
        self.missing = list(missing)
        self.raw = raw or {}
        self.reasons = reasons


class InvalidApiTagsError(ValidateError):
    """`apiTags` entries that do not match the attribute catalog (pre-check)."""

    def __init__(self, problems: List[Any]):
        listed = "\n".join(f"  - {_describe_api_tag_problem(p)}" for p in problems)
        super().__init__(
            "O campo `apiTags` do arquivo `api-basic-info.yaml` possui problemas:\n\n"
            f"{listed}\n\n"
            "Corrija o `api-basic-info.yaml` e rode o comando novamente.\n\n"
            "Nada foi publicado."
        )
        self.problems = list(problems)


def _describe_api_tag_problem(problem: Any) -> str:
    """User-facing line for one `apiTags` problem."""
    name = problem.attribute_name
    valid = ", ".join(problem.valid)
    if problem.kind == UNKNOWN_ATTRIBUTE:
        text = f"o atributo `{name}` não existe no Manager."
        if problem.suggestions:
            options = " ou ".join(f"`{s}`" for s in problem.suggestions)
            text += f" Você quis dizer {options}?"
        return text
    if problem.kind == ATTRIBUTE_WITHOUT_CATALOG_TAGS:
        return (
            f"o atributo `{name}` não tem tags cadastradas no Manager. Cadastre as "
            "tags no Adaptive Governance antes de usar o atributo."
        )
    if problem.kind == MISSING_TAG:
        return f"o atributo `{name}` foi declarado sem tag (tags possíveis: {valid})."
    return (
        f"a tag `{problem.tag}` não existe no atributo `{name}` "
        f"(tags possíveis: {valid})."
    )


class PublicationRejectedError(ValidateError):
    """O Manager recusou a gravação do rascunho (`PUT` da revisão), fora da governança.

    É erro de subida: o motivo que a plataforma deu é o que o dev precisa para
    corrigir o repositório, então é exibido quando existe. Sem motivo, vale a
    mensagem padrão da família da falha (sessão, acesso, erro interno).
    """

    def __init__(
        self,
        default_message: str,
        reasons: Optional[List[str]] = None,
        target: str = "do rascunho",
        failure_kind: Optional[ManagerFailureKind] = None,
    ):
        # `target` nomeia o que foi gravado: o `validate` grava o rascunho; o
        # `publish`, a revisão de um ambiente.
        reasons = [m for m in (reasons or []) if m]
        if reasons:
            listed = "\n".join(f"  - {reason}" for reason in reasons)
            body = (
                f"O Manager recusou a gravação {target}:\n\n{listed}\n\n"
                "Corrija o repositório conforme o motivo acima e rode o comando de novo."
            )
        else:
            body = default_message
        super().__init__(f"{body}\n\nNada foi publicado.", failure_kind)
        self.reasons = reasons


class PublishOutsidePipelineError(ValidateError):
    """The publication was asked for outside the pipeline: nothing is written from a workstation."""

    def __init__(self) -> None:
        super().__init__(
            "A publicação é feita só pela esteira: o comando não roda na sua máquina. "
            "A subida do repositório para o rascunho é feita pela validação.\n\n"
            "Nada foi publicado."
        )
