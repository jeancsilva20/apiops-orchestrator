## ADDED Requirements

### Requirement: Fonte do token das APIs administrativas (sessão pelo broker)

As chamadas da listagem SHALL usar o token da sessão do `sen login` como `Authorization: Bearer` ao broker gravado na sessão (`brokerUrl`), obtido num único ponto central do caso de uso (o resolvedor de acesso à plataforma), pelo qual todo comando que toca o Manager ou o Adaptive Governance SHALL passar. Nenhum caminho SHALL obter, guardar ou enviar token de super admin. Sem sessão válida, o comando SHALL falhar com "Sessão inválida ou ausente." seguida da orientação de fazer `sen login`, `exit 1`, sem valores; nenhum token SHALL ser logado (ADR 0005).

#### Scenario: Sessão válida

- **WHEN** o usuário executou `sen login` (navegador ou App) e `sen list api` roda com sessão não expirada
- **THEN** a listagem é pedida em `{brokerUrl}/api-finder/api/v3/apis` com o token da sessão como Bearer, e nenhuma chamada a outra fonte de token é feita

#### Scenario: Sessão renovada antes da listagem

- **WHEN** a sessão tem `refreshToken` e está a menos de 120 segundos de vencer
- **THEN** o `sen` renova pela Auth API antes de listar e usa o token renovado

#### Scenario: Sem sessão

- **WHEN** não há sessão válida e `sen list api` roda
- **THEN** o comando falha com "Sessão inválida ou ausente." seguida da orientação de fazer `sen login`, `exit 1`, sem chamada ao broker

#### Scenario: Broker recusa

- **WHEN** o broker responde 401 ou 403 à listagem
- **THEN** o comando falha com a mensagem educativa (401) ou com a `description` do envelope (403), `exit 1`, sem corpo cru e sem valores de token

## REMOVED Requirements

### Requirement: Fonte do token das APIs administrativas (via rota validate)

**Reason**: a rota `/validation`, o `adminAccessToken` da sessão de super-admin e a credencial `ADMIN_LOGIN_CREDENTIALS` saem com o change `migrate-auth-to-sso-broker`; o Bearer das APIs administrativas passa a ser o token da própria sessão, enviado ao broker, que o troca pela credencial técnica. O requirement "Fonte do token das APIs administrativas (sessão pelo broker)" assume o lugar.

**Migration**: nenhuma ação do usuário além de refazer o `sen login` na versão nova.
