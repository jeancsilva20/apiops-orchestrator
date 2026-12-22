## Why

Hoje o `sen` autentica com uma credencial local (`SEN_CREDENTIALS`) na Orchestrator Auth API e depende do que ela devolve no `extra_info`: o desenvolvedor recebe o perfil `developer` e, a cada comando, troca o próprio token por um token de super admin na rota `/validation`; a esteira recebe o token de super admin direto e o guarda no `.sen_session`. Três problemas:

- o token de super admin chega à máquina de quem roda o comando: na esteira ele fica gravado (revisão do ADR 0002) e, para o dev, a rota `/validation` o entrega a cada comando;
- a decisão de acesso é copiada localmente (time APIOps, scope `write`, "só a esteira publica") e pode divergir do servidor;
- não há SSO: cada pessoa precisa de usuário local na Sensedia.

O lado do Manager mudou. O contrato rev3 da Auth API (399) e do broker (409), fechado em 16–18/12/2026, define: a Auth API publica os provedores de login (`GET /providers`) e emite tokens por grant OAuth (`POST /oauth2/token`, em form); o broker valida o token do usuário, resolve a identidade (`GET /me`), decide a política (operação, permissões, visibilidade, regras de escrita) e troca o token pela credencial técnica, que só ele guarda. O `sen` precisa acompanhar esse contrato.

## What Changes

- **`sen login` por provedor.** A lista vem da Auth API: `sen login` pede `GET /providers?default=true`; `sen login --provider X` (ou `SEN_PROVIDER`) pede `?name=X`. O `type` do provedor escolhe o fluxo:
  - `browser`: login no navegador (authorization code + PKCE S256, `state` e `nonce`, retorno em `http://127.0.0.1:<porta livre>`); o código é trocado pela Auth API; o `id_token`, quando vem, é conferido;
  - `gateway_app`: `SEN_CREDENTIALS` (Basic da App do gateway) vai intacta à Auth API, em form com `provider`;
  - qualquer outro `type`: recusado com mensagem clara.
- **Identidade pelo broker.** `GET <broker>/me` com o token devolve `user_name`, `user_email` e `user_groups`. O broker vem do `broker_url` da resposta do token ou da entrada do provedor (só https e no mesmo host do `AUTH_HOST`); `MANAGER_PROXY_URL` fica como reserva local.
- **Sessão nova.** Guarda token, validade, identidade, provedor (nome e tipo), broker e refresh token. Sem `profile` e sem `adminAccessToken`. Sessão gravada antes deste change é tratada como ausente.
- **Comandos pelo broker.** Manager e Adaptive Governance passam a ser chamados em `<broker>` com o token da sessão; `HOST` deixa de ser consultado. Com `GATEWAY_CLIENT_ID`, o header `client_id` vai para a Auth API e para o broker, nunca para o IdP.
- **Renovação.** Sessão de navegador é renovada pela Auth API (`grant_type=refresh_token`) antes de vencer, no início de cada comando. Sessão da App não tem renovação: ao vencer, o comando pede `sen login`.
- **Autorização no gateway.** Sai o guard local (time APIOps, scope `write`, "só super-admin publica"). O `require_pipeline` (`EXECUTION_MODE`) continua: ele escolhe a régua e desliga a confirmação, não autoriza ninguém. Recusas da Auth API e do broker chegam como `{error, description}`; o `sen` mostra a `description`. A visibilidade local de API (`api-visibility`) também sai, pelo change dependente `delegate-api-visibility-to-broker`, aplicado na fase 2 (D8 e P3 do design).
- **Login malsucedido** apaga a sessão anterior (pendência de 13/11).
- **`sen login` e `sen whoami`** mostram o provedor e o broker. Os documentos `apiops.sen-login/v1` e `apiops.sen-whoami/v1` perdem `profile`, ganham `provider` e `broker` e passam a ser montados no domínio, como os dos outros comandos.
- **Configuração nos serviços novos** chega por valores no construtor; `Settings` fica no composition root.
- **Configuração.** Entram `AUTH_PROVIDERS_PATH`, `SEN_PROVIDER`, `GATEWAY_CLIENT_ID` e `MANAGER_PROXY_URL`, todas opcionais. Sai `AUTH_VALIDATE_PATH`. `SEN_CREDENTIALS` passa a ser exigida só no fluxo `gateway_app`.
- **BREAKING:** saem o login por credencial com `extra_info`, o perfil `super-admin`, a rota `/validation` e o guard local. Ambiente cuja Auth API não publica `/providers` (hoje o ECAD) não faz login nesta versão; ele continua com a versão já instalada até a Auth API dele acompanhar o contrato.

## Capabilities

### New Capabilities

- (nenhuma)

### Modified Capabilities

- `cli-auth`:
  - **ADDED** — "Escolha do provedor de login", "Login pelo navegador (OpenID Connect)", "Login pela App do gateway", "Identidade e broker da sessão", "Comandos pelo broker do Manager", "Renovação automática da sessão", "Identificação do canal no gateway", "Autorização decidida pelo gateway", "Login malsucedido não preserva a sessão anterior", "Casos de uso de autenticação independentes da interface", "Sessão persistida em arquivo, com provedor e broker".
  - **MODIFIED** — "Comando `sen login`", "Credencial Basic como única fonte" (vira a credencial do fluxo `gateway_app`), "Endpoint de autenticação parametrizável", "Logs e saídas no padrão existente, sem segredos", "Arquivo `.sen` como configuração da CLI", "Comando `sen whoami`".
  - **REMOVED** — "Sessão persistida em arquivo e legível por execuções posteriores" (substituída pela versão com provedor e broker; os cenários de super-admin não têm equivalente), "Validação por perfil do payload de login".
- `sen-list`:
  - **ADDED** — "Fonte do token das APIs administrativas (sessão pelo broker)".
  - **REMOVED** — "Fonte do token das APIs administrativas (via rota validate)".

Ordem de arquivamento: os changes `add-sen-login-output-format` e `add-sen-whoami` definem a versão atual dos requirements "Comando `sen login`" e "Comando `sen whoami`" que este change modifica; eles precisam ser arquivados antes deste.

Change dependente: `delegate-api-visibility-to-broker` (a escrever na fase 2, depois de arquivar `enforce-api-visibility`) retira a capability `api-visibility` e os requisitos de visibilidade local de `sen-list` ("Filtragem de visibilidade client-side", o offset de super admin em "Comando `sen list api`", a checagem do drill-down), `sen-completeness`, `sen-validate` e `sen-sync`.

## Impact

### Código

| Ação | Onde |
|---|---|
| Novo | `domain/models/auth_provider_model.py`, `issued_token_model.py`, `user_identity_model.py`, `authorization_code_model.py`, `token_grant_model.py`, `field_types.py`, `platform_access_model.py`; `application/models/session_view.py` (documentos do login e do whoami) |
| Novo | `domain/services/authorization_code_flow.py` (PKCE, `state`, `nonce`, URL de autorização e leitura do retorno: puro), `domain/services/auth_id_token_validator.py` |
| Novo | `domain/ports/browser_authorization_port.py`, `domain/ports/user_identity_port.py` |
| Novo | `application/services/session_refresher.py`, `application/services/platform_access_resolver.py` |
| Novo | `adapters/outbound/oidc/browser_authorization_adapter.py`, `adapters/outbound/http/manager_broker/user_identity_adapter.py` |
| Reescrito | `domain/ports/orchestrator_auth_port.py`, `adapters/outbound/http/orchestrator_auth_api/orchestrator_auth_adapter.py`, `application/services/login_service.py`, `domain/models/login_session_model.py` |
| Alterado | `domain/ports/session_store_port.py` e `infrastructure/secure_storage/session_store.py` (`load(include_expired)`, `clear()`), `config/settings.py`, `main.py` (composition root), `adapters/inbound/cli/cli_adapter.py` (`--provider`, painéis; os documentos vêm do domínio), `adapters/outbound/http/common/platform_request.py` (envelope `{error, description}` e header `client_id`), `ManagerApiAdapter`/`GovernanceApiAdapter` (host do broker e `client_id`), `ApiAccessGuard` e `ApiListingService` (sem super-admin; a guarda de visibilidade sai no change dependente) |
| Removido | `application/services/admin_token_provider.py`, `application/services/session_access_guard.py`, `domain/services/session_access.py`, `application/exceptions/access_exceptions.py`, `AUTH_VALIDATE_PATH` |

### Testes

Novos: provedores e escolha do fluxo, login no navegador (adapter com servidor de retorno real em porta efêmera e IdP falso), conferência do `id_token`, `/me`, resolução do broker, renovação, login da App, acesso à plataforma pelo broker, envelope de erro, `client_id`, sessão apagada no login malsucedido. Removidos: `test_admin_token_provider`, `test_session_access*`, `test_session_access_wiring`. Ajustados: login, whoami, modelo e store da sessão, listing, visibility guard, settings (`REQUIRED_VARS`/`OPTIONAL_VARS`).

### Documentação

ADR novo (`0008-autenticacao-por-provedor-e-broker.md`) supersedendo os ADRs 0002 e 0003; `docs/auth/*` com o status novo; `docs/features/sen-login.md`; `docs/comandos-cli.md` (`sen login`, `sen whoami`, decisões transversais); `src/apiops_orchestrator/.sen.example`; `scripts/clients/*.sen`; `README.md`; `CHANGELOG.md`.

### Fora do `sen` (lado do Manager, pré-requisitos do teste na MAG)

- `apiops_broker_operations` precisa de `GET /api-manager/api/v3/custom-interceptors` (lista, usada pelo `sen sync`) e `GET /api-governance/api/v3/workflows/{id}/stages` (gates de governança).
- Uma App do gateway para o canal CLI (valor de `GATEWAY_CLIENT_ID`) e, para a esteira, a App cujo Basic vai em `SEN_CREDENTIALS`.
- Rota `/app` da 409 com o token da App entregue como Bearer (decisão pendente entre o 277/278 da PoC e a `/app` reescrita).
