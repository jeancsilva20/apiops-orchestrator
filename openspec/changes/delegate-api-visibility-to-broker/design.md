## Context

`enforce-api-visibility` (arquivado em 23/12/2026) pôs a regra de visibilidade em todo comando que recebe o id de uma API. A premissa era o token compartilhado de super admin. O change `migrate-auth-to-sso-broker` (fase 2) troca isso pelo token do usuário via broker; a seção P3 do design dele registra a decisão A: quem filtra é o broker.

## Decisions

### D1 — Nenhuma regra de visibilidade no cliente

O `sen` não lê `contextType`, `owner`, `contextGroupName` nem `visibility` para decidir nada. Esses campos seguem nos modelos só como dado exibido (contexto no `sen completeness`). `contextUserLogins` sai do modelo do catálogo porque só servia à regra. `OwnershipContext` volta para `api_catalog_model.py`, onde morava antes do enforce.

### D2 — O que fica é a existência

"API X não encontrada ou sem permissão de acesso." continua a resposta para `404` (validate, diag draft, sync) e para catálogo vazio (list, completeness): o broker pode mascarar API fora do alcance como inexistente, e o texto cobre os dois casos sem o `sen` saber qual é.

### D3 — Completeness: a API antes da revisão, para toda sessão

A rota `/revisions/{rid}/completeness` recebe só o id da revisão, e não sabemos se o broker resolve revisão → API para filtrar. O `sen` lê a API pelo catálogo (que o broker filtra pelo id da API), confere que a revisão está em `revisions[]` e só então lê o completeness. Sai o modo brando do super admin: não há mais super admin na sessão. Decisão do usuário em 23/12/2026. O campo `revisionNumber|null` do contrato v1 continua: o frame pode trazer a revisão sem número.

### D4 — Serviços sem sessão

`ApiListingService`, `CompletenessService`, `ValidateService` e `SyncService` deixam de receber `LoginSession`; a sessão só é lida pelo `PlatformAccessResolver`. A factory do `diag draft` devolve adapter e settings.

### D5 — Recusas

`403` do broker com `description` → a `description` (D8 do change do SSO). `401` → família "sessão inválida". Nada muda nos comandos.

## Risks

- A medição 2.7 na MAG pode mostrar que o broker responde `403` com `description` para API fora do alcance em vez de `404`; aí a mensagem exibida será a do broker, não "não encontrada". Os cenários cobrem os dois.
