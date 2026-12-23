# sen-completeness Specification

## Purpose
TBD - created by archiving change add-sen-completeness. Update Purpose after archive.

## Requirements

### Requirement: Grammar of the sen completeness command

The CLI SHALL expose a top-level command `sen completeness`. `--id <id_manager>` MUST be mandatory and `--revision <id_interno>` MUST be mandatory (the `REV ID` shown by the drill-down `sen list api --id X --revisions`). Missing `--revision` (or `--id`) SHALL produce a pre-network validation error with `exit 1`, pointing to `sen list api --id X --revisions`, with zero HTTP calls. The command MUST support `--score-only`, `-o text|json|yaml` (default `text`) and `-v` (verbosity only, never format).

#### Scenario: User runs without --revision
- **WHEN** user runs `sen completeness --id 375` without `--revision`
- **THEN** CLI prints a PT-BR pre-network error guiding `sen list api --id X --revisions` and exits with code 1, without emitting any HTTP call

#### Scenario: User runs without --id
- **WHEN** user runs `sen completeness --revision 5513` without `--id`
- **THEN** CLI prints a PT-BR pre-network error citing the mandatory `--id` flag and exits with code 1, without emitting any HTTP call

#### Scenario: Flags accepted
- **WHEN** user runs `sen completeness --id 375 --revision 5513 --score-only -o json -v`
- **THEN** the parser accepts all flags and proceeds normally

### Requirement: Fetch completeness for any revision from the Manager

The command SHALL fetch the completeness report of the informed revision exclusively from the Manager endpoint `GET /api-manager/api/v3/revisions/{rid}/completeness`, whose response carries `{completenessScore: number, suggestions: string[]}`. Any revision reachable in the platform SHALL be consultable: historical revisions MUST NOT be refused by the command itself. The command SHALL NOT call Adaptive Governance routes (`search`, `maturity-reports`) nor Connect Catalog routes. The ownership displayed belongs to the API (catalog frame), not to the queried revision.

Para sessão que não é de super admin, a consulta de identidade (`ManagerApiPort.list_api_detail`, catálogo api-finder) SHALL acontecer **antes** da leitura de completeness e é obrigatória:

- API inexistente ou invisível pela regra de `api-visibility` MUST encerrar com `exit 2` e a mensagem "API X não encontrada ou sem permissão de acesso.", sem chamar `/revisions/{rid}/completeness`;
- revisão que não está em `revisions[]` da API MUST encerrar com `exit 2` e a mesma mensagem de revisão não encontrada do `404`, sem chamar `/revisions/{rid}/completeness`;
- falha da consulta (recusa, rede ou 5xx) MUST encerrar com `exit 2` e a mensagem da família da falha, pela classificação compartilhada do Manager (`404` conta como API inexistente), sem exibir completeness.

Para sessão de super admin, a consulta de identidade MAY degrade softly: when it fails, the command SHALL still succeed with `exit 0` and the absence itself is the signal — API `name`/`version`/`context` fields render as `-` (no narrator block, no collect-state in any output).

#### Scenario: Historical revision is consultable
- **WHEN** user runs `sen completeness --id 375 --revision 5501` (a non-last revision of API 375, visible to the session)
- **THEN** the CLI performs `GET /api-manager/api/v3/revisions/5501/completeness` and renders the returned completeness for that revision (no synthetic refusal, no exit 2 for being an old revision)

#### Scenario: Identity lookup degrades softly
- **WHEN** the session is super admin, the api-finder lookup fails and the Manager call succeeds
- **THEN** the output renders the raw manager id (e.g. `API: 375`) with name/version/context as `-`, and the process exits with code 0

#### Scenario: Dev consulta API invisível
- **WHEN** a sessão de dev roda `sen completeness --id 375 --revision 5501` e a API 375 é `GROUP` de um grupo que ela não tem
- **THEN** o comando encerra com `exit 2` e "API 375 não encontrada ou sem permissão de acesso.", sem chamar `/revisions/5501/completeness`

#### Scenario: Dev aponta revisão de outra API
- **WHEN** a sessão de dev roda `sen completeness --id 400 --revision 9175`, a API 400 é visível e a revisão 9175 não está em `revisions[]` dela
- **THEN** o comando encerra com `exit 2` e a mensagem de revisão não encontrada, sem chamar `/revisions/9175/completeness`

#### Scenario: Consulta da API falha para dev
- **WHEN** a sessão é de dev e a consulta ao catálogo falha por indisponibilidade
- **THEN** o comando encerra com `exit 2` e a mensagem padrão de Manager indisponível, sem exibir completeness

### Requirement: Text output reflects the Manager payload

In TEXT mode, the command SHALL render: (1) a headline panel with API name/version, manager id, revision id — followed by `(#N)` when the revision NUMBER is resolvable from the identity frame lookup (absent instead of fabricated when the lookup degrades: the raw id is NEVER disguised as a number), ownership context (`type`/`group`/`owner`) when available, and the completeness score as a plain percentage (no classification band, color or bucket: the Manager payload does not classify — probing 25/09 confirmed the wire is `{completenessScore, suggestions[]}` only); (2) a progressive bar of 30 glyphs scaled to the score with a fixed gate marker at 70% and legend `(gate: ≥70%)`, plus `✖ −X.X pts` when below gate (headline-only mode when `--score-only`); (3) a numbered integral list of `suggestions[]` ordered by arrival index, with full-text word-wrap (no abbreviation, no invented columns). The command MUST NOT display severity, impact points, rule ids (SSD-xxx), dot-path `Where`, swagger ranges, derived classification or any collect-state (satellite status/source/note), because none of them exist in the Manager payload.

#### Scenario: Full text rendering
- **WHEN** the Manager returns `completenessScore: 70.5` and 12 suggestions
- **THEN** TEXT output shows the headline with `70.5%` (plain percentage, no Basic/Intermediate/Advanced label), the bar with gate marker, and a numbered list of all 12 suggestions integrally wrapped (no severity/impact/where columns)

#### Scenario: Score-only rendering
- **WHEN** user passes `--score-only`
- **WHEN** the Manager returns the completeness
- **THEN** output shows only the headline + bar + gate line, without the suggestions list

### Requirement: Versioned JSON contract apiops.sen-completeness/v1

The JSON output SHALL conform to the versioned contract `apiops.sen-completeness/v1` containing only proven fields: `schema`, `generatedAt`, `api{managerId, name|null, version|null, context{type, groupName, owner}|null}` (identity echoed for the blind stdout consumer; ownership context optional), `revision{managerId, revisionNumber|null}` (the number is resolved from the identity frame lookup and is `null` when the lookup degrades or the id is unmapped — never the id disguised), `maturity{score}`, `gate{percent:70.0}` and `suggestions[]{index, text}`. There is NO collect-state block: the enrichment lookup SHALL NOT materialize status/source/note in the contract — degraded identity is expressed by the nulls alone. Fields that existed in the retired AG design (`violations`, `rulesLost`, `severity`, `impactPoints`, `range`, `classification`, `agCatalogId`, `agId`, `last`, `deployedEnvironments`) MUST be absent (never emitted as phantom nulls). YAML output SHALL serialize the same tree. No raw wire dumps are allowed in any output. Output MUST never contain tokens, cookies or credential material.

#### Scenario: JSON shape matches contract
- **WHEN** `-o json` is used with a successful Manager response
- **THEN** the parsed JSON conforms to the `apiops.sen-completeness/v1` tree described (contains `suggestions[].index/text`, `revision{managerId, revisionNumber}`, contains no `violations`, no `severity`, no `classification`, no `ruleId`, no `satellite` keys)

#### Scenario: Revision number projects when the frame resolves it
- **WHEN** the identity lookup succeeds and the frame maps the revision id to a revision number
- **THEN** the document carries `revision.revisionNumber` with that number; TEXT shows `REVISÃO: <id> (#N)`
- **WHEN** the lookup degrades (or the id is not mapped in the frame)
- **THEN** `revision.revisionNumber` is `null` (machine channel) and TEXT renders the id alone

#### Scenario: YAML mirrors JSON
- **WHEN** `-o yaml` is used
- **THEN** the YAML tree equals the JSON tree (same keys/values, serialized as YAML)

#### Scenario: Secrets never leak
- **WHEN** any successful or failing output is produced
- **THEN** stdout/stderr contain no token, cookie or credential blob

### Requirement: Exit code matrix

The command SHALL implement: pre-network input errors (`exit 1`); platform refusals on the Manager call (401, 403, 404 revision not found, other 4xx, exhausted 5xx) and unexpected failures with honest PT-BR messages orienting next steps (`exit 2`); real emptiness and satellite failures (`exit 0`). For `404` specifically, the message SHALL orient `sen list api --id X --revisions` to rediscover a valid revision id. Refusals outside 401/403/404 (e.g. `409`, `413`, `422`) and unexpected failures SHALL show the CLI's standard internal-error message, shared with `sen list`: it SHALL NOT orient `sen login` and SHALL NOT echo the HTTP status, the HTTP title, the platform error code or the exception text. Diagnostic data (status, platform error code, platform request id and, for unexpected failures, type and stacktrace) SHALL go to the log only. No stacktrace is ever shown; failures shall never abort mid-render leaving half-visible tables.

#### Scenario: Revision not found
- **WHEN** the Manager responds `404` for the informed revision
- **THEN** the CLI prints a PT-BR message suggesting `sen list api --id X --revisions` and exits with code 2

#### Scenario: Unauthorized
- **WHEN** the Manager responds `401` (session expired)
- **THEN** the CLI prints a PT-BR message orienting `sen login` and exits with code 2

#### Scenario: Refusal unrelated to credentials
- **WHEN** the Manager responds a 4xx outside 401/403/404 (e.g. `413` or `422`)
- **THEN** the CLI prints the standard PT-BR internal-error message, without orienting `sen login` and without showing status, title or platform code, and exits with code 2

#### Scenario: Unexpected failure
- **WHEN** an unforeseen failure happens while the command runs
- **THEN** the CLI prints the standard PT-BR internal-error message without the exception text and exits with code 2, while type and stacktrace go to the log only

#### Scenario: Success
- **WHEN** the Manager responds `200` with a valid payload
- **THEN** the command exits with code 0 regardless of the score value
