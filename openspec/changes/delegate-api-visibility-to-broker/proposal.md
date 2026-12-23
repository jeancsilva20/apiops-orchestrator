## Why

A regra local de visibilidade de API nasceu de uma premissa que o login pelo broker derrubou: o token das chamadas administrativas era de super admin e compartilhado, então só o cliente conhecia o usuário. Com o change `migrate-auth-to-sso-broker`, o `sen` chama o Manager pelo broker com o token do próprio usuário, e o broker decide operação, permissões e visibilidade (contrato rev3; decisão P3 de 18/12/2026, opção A). Mantida, a regra local:

- não protege nada: quem tem a sessão alcança a API no broker sem o `sen`;
- pode esconder API que o broker entrega, quando o nome ou os grupos do `/me` não batem com o `owner` e o grupo gravados no Manager;
- bloqueia a esteira da fase 4 (`gateway_app`), cuja sessão não tem grupos, porque o `sen list` recusa sessão sem grupos.

## What Changes

- A capability `api-visibility` sai inteira (regra única, super admin, duas fontes, invisível responde como inexistente).
- `sen list api`: saem a filtragem client-side e o bloqueio de sessão sem grupos; o `--offset` vai direto ao catálogo para toda sessão; o drill-down não aplica regra própria. API que o catálogo não devolve segue respondendo "API X não encontrada ou sem permissão de acesso.", `exit 1`.
- `sen completeness`: a consulta da API no catálogo é obrigatória para toda sessão e vem antes do completeness; a revisão precisa estar em `revisions[]` da API. Sai o modo brando do super admin. Se a API existe para a sessão, quem decide é o broker.
- `sen validate` e `sen diag draft`: sai a verificação de visibilidade; `404` no `GET /apis/{id}` segue com a mesma mensagem e `exit 1`, antes de qualquer escrita.
- `sen sync` (spec no change `add-sen-sync`, não arquivado, ajustada no lugar): API e template conferidos só por existência (`404` → `exit 3`).
- Recusa `403` do broker em qualquer comando mostra a `description` dele (D8 do change do SSO).

## Capabilities

### Modified Capabilities

- `api-visibility`: removida.
- `sen-list`: "Comando `sen list api`", "Busca `--query` delegada ao Manager" e "Drill-down por `--id`" sem visibilidade no cliente; "Filtragem de visibilidade client-side" removido.
- `sen-completeness`: "Fetch completeness for any revision from the Manager" dá lugar a "Completeness read after the API lookup", obrigatório para toda sessão.
- `sen-validate`: "Target API must be visible to the session" dá lugar a "Missing target API answers before any write".
- `api-catalog`: a visibilidade client-side sai de "Server-authoritative query and ordering".

## Impact

### Código

- Removidos: `domain/services/api_visibility.py`, `domain/models/api_visibility_model.py`, `application/services/api_access_guard.py`, `InsufficientSessionError`.
- Alterados: `domain/models/api_catalog_model.py` (`OwnershipContext` volta para cá; saem `contextUserLogins` e `visibility()`), `adapters/outbound/http/manager_api/manager_api_adapter.py`, `application/services/api_listing_service.py`, `completeness_service.py`, `validate_service.py` (`api_visible` → `read_api`), `sync_service.py`, `adapters/inbound/cli/cli_adapter.py` (`diag draft`), `main.py` (serviços sem sessão; `manager_api_factory` sem guarda), docstrings de `ApiInaccessibleError` e `ApiNotFoundError`.

### Testes

- Removidos: `test_api_visibility.py`, `test_api_access_guard.py`.
- Ajustados: listing, completeness, validate, sync, `test_validate_command.py` (diag draft), `test_catalog_translator.py`, `test_main_gate.py`.

### Documentação

- `docs/comandos-cli.md` (decisão transversal e `sen sync`), `docs/requisitos-ambiente-manager.md` (§3.2).
- `migrate-auth-to-sso-broker`: D8, proposal e tarefa 2.5.
- `add-sen-sync`: spec, design e proposal (regra de visibilidade).

### Pendente de medição

- Tarefa 2.7 do change do SSO: o que o broker responde para API fora do alcance da sessão em lista, `GET /apis/{id}`, completeness e validate (`404`, `403` com `description` ou lista sem a API). Os cenários falam em "o catálogo não devolve" e "`404`" por isso.
