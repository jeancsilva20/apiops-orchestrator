## ADDED Requirements

### Requirement: Completeness read after the API lookup

The command SHALL fetch the completeness report of the informed revision exclusively from the Manager endpoint `GET /api-manager/api/v3/revisions/{rid}/completeness`, whose response carries `{completenessScore: number, suggestions: string[]}`. Any revision reachable in the platform SHALL be consultable: historical revisions MUST NOT be refused by the command itself. The command SHALL NOT call Adaptive Governance routes (`search`, `maturity-reports`) nor Connect Catalog routes. The ownership displayed belongs to the API (catalog frame), not to the queried revision.

A consulta de identidade (`ManagerApiPort.list_api_detail`, catálogo api-finder) SHALL acontecer **antes** da leitura de completeness e é obrigatória para toda sessão. Quem decide se a API existe para a sessão é o broker do Manager; o comando MUST NOT aplicar regra de visibilidade própria:

- API que o catálogo não devolve (resposta vazia ou `404`) MUST encerrar com `exit 2` e a mensagem "API X não encontrada ou sem permissão de acesso.", sem chamar `/revisions/{rid}/completeness`;
- revisão que não está em `revisions[]` da API MUST encerrar com `exit 2` e a mesma mensagem de revisão não encontrada do `404`, sem chamar `/revisions/{rid}/completeness`: a leitura é pelo id da revisão, e sem essa conferência o `--id` de uma API ao alcance da sessão abriria a revisão de outra;
- falha da consulta (recusa, rede ou 5xx) MUST encerrar com `exit 2` e a mensagem da família da falha, pela classificação compartilhada do Manager, sem exibir completeness; uma recusa `403` com `description` do broker SHALL mostrar a `description`.

#### Scenario: Historical revision is consultable
- **WHEN** user runs `sen completeness --id 375 --revision 5501` (a non-last revision of API 375, which the catalog returns to the session)
- **THEN** the CLI performs `GET /api-manager/api/v3/revisions/5501/completeness` and renders the returned completeness for that revision (no synthetic refusal, no exit 2 for being an old revision)

#### Scenario: API fora do alcance da sessão
- **WHEN** o usuário roda `sen completeness --id 375 --revision 5501` e o catálogo não devolve a API 375 (inexistente ou fora do que o broker entrega à sessão)
- **THEN** o comando encerra com `exit 2` e "API 375 não encontrada ou sem permissão de acesso.", sem chamar `/revisions/5501/completeness`

#### Scenario: Revisão de outra API
- **WHEN** o usuário roda `sen completeness --id 400 --revision 9175`, o catálogo devolve a API 400 e a revisão 9175 não está em `revisions[]` dela
- **THEN** o comando encerra com `exit 2` e a mensagem de revisão não encontrada, sem chamar `/revisions/9175/completeness`

#### Scenario: Consulta da API falha
- **WHEN** a consulta ao catálogo falha por indisponibilidade
- **THEN** o comando encerra com `exit 2` e a mensagem padrão de Manager indisponível, sem exibir completeness

#### Scenario: Broker recusa a consulta da API
- **WHEN** a consulta ao catálogo responde `403` com `description`
- **THEN** o comando encerra com `exit 2` e a `description` do broker, sem exibir completeness

## REMOVED Requirements

### Requirement: Fetch completeness for any revision from the Manager

**Reason**: a consulta de identidade era obrigatória só para a sessão de dev, pela regra local de visibilidade, e branda para o super admin. Sem perfil na sessão e com a visibilidade no broker, a consulta passa a ser obrigatória para toda sessão; o cenário "Identity lookup degrades softly" não tem equivalente. O requirement "Completeness read after the API lookup" (ADDED) assume o lugar.

**Migration**: nenhuma para o usuário.
