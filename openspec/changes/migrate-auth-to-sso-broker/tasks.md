## 0. Preparação

- [x] 0.1 Decidir P1 (`profile` nos documentos): sai dos documentos, `whoami` fica no `v1` (18/12)
- [x] 0.4 Decidir P3: opção A, quem filtra é o broker, via change dependente `delegate-api-visibility-to-broker` (18/12)
- [ ] 0.2 Confirmar na MAG: App do canal CLI (`GATEWAY_CLIENT_ID`), provedor `browser` do Entra com `http://127.0.0.1` como redirect, e revisão da 399 com `GET /providers` e `POST /oauth2/token` rev3 no ar em DEV
- [ ] 0.3 Pedir a inclusão de `GET /api-manager/api/v3/custom-interceptors` e `GET /api-governance/api/v3/workflows/{id}/stages` na `apiops_broker_operations`

## 1. Fase 1 — Login SSO (`browser`)

- [x] 1.1 Modelos (camelCase como os demais; wire traduzido no adapter): `AuthProvider` (`name`, `type`, `isDefault`, `brokerUrl`; `issuer`, `clientId`, `scope` no `browser`), `ProviderType`, `IssuedToken` (`expiresAt` ao receber, `idToken` excluído da gravação), `UserIdentity` (`name`, `email`, `groups`), `AuthorizationCodeRequest`/`AuthorizationCodeCallback` (`authorization_code_model.py`), `AuthorizationCodeGrant` (`token_grant_model.py`), `NonBlankStr`/`MaskedReprModel` (`field_types.py`)
- [x] 1.2 `domain/services/authorization_code_flow.py`: PKCE S256, `state`, `nonce`, URL de autorização e leitura do retorno; `domain/services/auth_id_token_validator.py` (`iss`, `aud`/`azp`, `nonce`; sem `exp`)
- [x] 1.3 `OrchestratorAuthPort` novo: `providers(name, default_only)`, `grant_authorization_code`, `grant_refresh_token` (o `grant_client_credentials` entra na fase 4); sinais com `error`/`description`
- [x] 1.4 `OrchestratorAuthAdapter`: `GET /providers` com filtros, grants em form, validação da resposta para os modelos, `build_providers_url` (derivação de `AUTH_LOGIN_PATH` + `AUTH_PROVIDERS_PATH`)
- [x] 1.5 `BrowserAuthorizationPort` e `adapters/outbound/oidc/browser_authorization_adapter.py` (well-known direto no IdP, `issuer` idêntico, servidor de retorno em `127.0.0.1`, primeira resposta só, `Host` e `state` conferidos, 300 s, `on_authorization_url` injetado, abertura no WSL)
- [x] 1.6 `UserIdentityPort` e `adapters/outbound/http/manager_broker/user_identity_adapter.py` (`GET <broker>/me`, Bearer, header `client_id`)
- [x] 1.7 `LoginSession` composta (`provider`, `token`, `identity`, `brokerUrl`; D5) e `SessionStore` aceitando só o formato novo; `SessionStorePort.clear()` e `load(include_expired)`
- [x] 1.8 `LoginService.login(provider_name)`: valores pelo construtor (D15), resolução do nome (D1), tabela por tipo (D2), resolução do broker (D4), `/me`, sessão, `clear()` em falha (D12); tipo desconhecido e `client_credentials` recusados com mensagem
- [x] 1.9 `Settings`: `AUTH_PROVIDERS_PATH`, `GATEWAY_CLIENT_ID`, `MANAGER_PROXY_URL` (sem `SEN_PROVIDER`, descartada em 22/12) (strip de aspas como as demais); `.sen.example` e `test_settings_login_vars.py`
- [x] 1.10 `application/models/session_view.py` (`login_document`, `whoami_document`: `provider`, `broker`, sem `profile`, schemas `v1`); CLI: `sen login --provider/-p`, painéis, URL de login no stderr, `sen whoami` com provedor e broker; a CLI só exibe os documentos (22/12: `--provider`, URL no stderr e a pergunta "Usar o provedor padrão?" quando o nomeado não é oferecido, só em texto interativo)
- [x] 1.11 Composition root: `build_login_service_factory` com os três adapters e o callback da URL
- [x] 1.12 Testes: escolha do provedor (padrão, nome, vazio, repetido, tipo desconhecido), URL de autorização e retorno (puro), `id_token` (iss, aud, azp, nonce, JSON fora do padrão, `exp` ignorado), adapter do navegador com servidor real em porta efêmera e IdP falso (`state` divergente, `error`, `issuer` divergente, tempo esgotado), `/me` (200, 401, 403, 5xx, fora do contrato), resolução e validação do broker (https, mesmo host, `MANAGER_PROXY_URL`), sessão apagada em falha, nenhum segredo em saída ou log, login e whoami nos três formatos
- [ ] 1.13 Teste na MAG: `sen login` com o Entra abre sessão; `sen whoami` mostra provedor e broker; URL colada à mão funciona quando o navegador não abre

## 2. Fase 2 — Comandos pelo broker

- [x] 2.1 `PlatformAccess` e `PlatformAccessResolver.resolve()` (sessão nova, broker da sessão, `GATEWAY_CLIENT_ID`; sem sessão → `SessionMissingError`, categoria `AuthenticationRejectedError`)
- [x] 2.2 `bearer_headers(token, consumer_client_id)`; `ManagerApiAdapter` e `GovernanceApiAdapter` montados com `host=access.baseUrl` e o `client_id`; `_build_platform_adapters` sem `HOST`
- [x] 2.3 `platform_request`: envelope `{error, description}` em `ManagerApiTransportRejectedError.description`, mostrada por `manager_failure_text` nas recusas; `401` do broker → "Sessão inválida ou ausente." + dica da CLI (D17)
- [x] 2.4 Remover `AdminTokenProvider`, `session_access.py`, `session_access_guard.py`, `AccessDeniedError`, `require_access` das factories; `ApiAccessGuard` e `ApiListingService` sem `is_super_admin`
- [x] 2.5 (23/12) Arquivar `enforce-api-visibility`; escrever e aplicar o change `delegate-api-visibility-to-broker`: saem `ApiAccessGuard`, `api_visibility.py`, `api_visibility_model.py`, a filtragem client-side do `sen list` e as checagens de visibilidade em `completeness`, `validate`, `sync`, `publish` e `deploy`; deltas em `api-visibility`, `sen-list`, `sen-completeness`, `sen-validate`
- [x] 2.6 Testes: resolvedor (sessão válida, ausente, vencida), headers com e sem `client_id`, envelope de erro, factories sem guard, listing sem super-admin; remover `test_admin_token_provider`, `test_session_access*`, `test_session_access_wiring` (os de visibilidade saem no change dependente)
- [ ] 2.7 Teste na MAG: `sen list api`, `sen completeness`, `sen validate` na API-lab pelo broker; recusa do broker aparece com a `description`; o que o broker responde para API invisível em lista, `GET /apis/{id}`, completeness e validate, para pessoa e para a esteira

## 3. Fase 3 — Renovação da sessão

- [x] 3.1 `SessionRefresher.refresh_if_needed(now)` (D7), chamado no `resolve()`
- [x] 3.2 Testes: longe de vencer (não renova), na margem, vencida com refresh (renova e regrava mantendo identidade/provedor/broker), rotação do refresh, falha do grant (sessão segue ausente), sessão sem refresh (não toca)
- [ ] 3.3 Teste na MAG: sessão de navegador com `expiresAt` forçado para o passado é renovada por um `sen list api` sem `sen login`

## 4. Fase 4 — Login pela App do gateway (`gateway_app`)

- [x] 4.1 `grant_client_credentials(provider, credential_b64)` no port e no adapter (Basic intacto, form com `provider`)
- [x] 4.2 `LoginService`: fluxo `gateway_app` com `SEN_CREDENTIALS` (ausente → `CredentialNotFoundError`, sem tocar na sessão); sessão sem refresh
- [x] 4.3 Testes: credencial ausente, Basic enviado intacto, corpo em form, `broker_url` da resposta apontando a rota `/app`, identidade da App pelo `/me`
- [ ] 4.4 Teste na MAG: `sen login --provider <app>` + `SEN_CREDENTIALS` da App abrem sessão; `sen list api` roda pela rota `/app`; token vencido pede `sen login`

## 5. Fase 5 — Saída do login antigo

- [ ] 5.1 Remover `validate_access_token`, `AUTH_VALIDATE_PATH`, `build_validate_url`, `extra_info`, `PROFILE_*`, `LOGIN_PROTOCOL_PROFILE_REQUIRED_KEYS`, `adminAccessToken` e todo caminho de super-admin (CLI, store, testes; o modelo já saiu na 1.7)
- [ ] 5.2 Remover `HOST` do `Settings`, do `.env.example` e da documentação (P2, decidido em 18/12)
- [ ] 5.3 `scripts/clients/*.sen` com as chaves novas e sem `AUTH_VALIDATE_PATH`; `.env.example` só com o que ainda vale
- [ ] 5.4 Testes: suíte sem referência a `super-admin`, `extra_info`, `/validation`; sessão antiga tratada como ausente
- [ ] 5.5 Teste na MAG: bateria dos comandos (`list`, `completeness`, `validate`, `publish`, `deploy`, `sync --check`) com sessão de navegador e com sessão da App

## 6. Docs e validação

- [ ] 6.1 ADR `0008-autenticacao-por-provedor-e-broker.md` (supersede 0002 e 0003; correlatos 0001, 0004, 0005, 0006, 0007)
- [ ] 6.2 `docs/auth/*` (status do módulo, divergências fechadas), `docs/features/sen-login.md`, `docs/comandos-cli.md` (`sen login`, `sen whoami`, decisões transversais), `README.md` (login por navegador, redirect no IdP, variáveis), `CHANGELOG.md`
- [ ] 6.3 `docs/padroes-desenvolvimento.md` §4.1: prefixo `GATEWAY_` e `MANAGER_PROXY_URL`; regra dos modelos: camelCase é convenção própria dos modelos (não "espelho do JSON"), adapters traduzem o wire, `WireModel` do Manager é a exceção justificada pelo round-trip
- [ ] 6.4 `openspec validate migrate-auth-to-sso-broker`; arquivar `add-sen-login-output-format` e `add-sen-whoami` antes deste

## 7. Refactors após a autenticação (decididos em 22 e 23/12)

- [ ] 7.1 Mover as views `validate`, `publish`, `completeness`, `deploy` e `sync` de `domain/models` para `application/models` (D13; decisão de 22/12)
- [ ] 7.2 Tirar a dica de comando das exceções dos outros comandos (`sync_exceptions`, `validate_exceptions`, `listing_exceptions`, `completeness_exceptions`, `manager_failure_messages`) e dos services que restarem; a CLI acrescenta a dica por tipo de exceção, como no login (D17; padrões §5)
