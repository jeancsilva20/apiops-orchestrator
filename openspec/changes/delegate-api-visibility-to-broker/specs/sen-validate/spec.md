## ADDED Requirements

### Requirement: Missing target API answers before any write

O `GET /apis/{spec.id}` da E2 SHALL ser a primeira chamada sobre a API, e quem decide se ela existe para a sessão é o broker do Manager: o comando MUST NOT aplicar regra de visibilidade própria. `404` nesse `GET` MUST encerrar com `exit 1` e a mensagem "API X não encontrada ou sem permissão de acesso. Nada foi publicado.", antes da guarda de identidade, do `GET /revisions/{id}`, da leitura da API-template e de qualquer `PUT`. Outras recusas desse `GET` mantêm o tratamento atual; `403` com `description` do broker SHALL mostrar a `description`.

#### Scenario: API inexistente ou fora do alcance da sessão
- **WHEN** o `GET /apis/{spec.id}` responde `404`
- **THEN** o comando encerra com `exit 1` e a mensagem de API não encontrada, sem ler a template e sem `PUT`

#### Scenario: Outra recusa do GET da API
- **WHEN** o `GET /apis/{spec.id}` responde `403`
- **THEN** o comando não trata como API inexistente: a recusa segue o tratamento padrão das recusas do Manager

## REMOVED Requirements

### Requirement: Target API must be visible to the session

**Reason**: a regra de `api-visibility` sai do cliente; o broker decide. O que fica (`404` antes de qualquer escrita) está em "Missing target API answers before any write" (ADDED).

**Migration**: nenhuma.
