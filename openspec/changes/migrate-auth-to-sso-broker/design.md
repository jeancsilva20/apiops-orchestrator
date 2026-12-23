## Context

O que o `sen` tem hoje e o que o contrato rev3 da Auth API (399) e do broker (409) oferece:

| Hoje no `sen` | Contrato rev3 | Consequência |
|---|---|---|
| `POST /oauth2/token` em JSON com Basic; resposta com `extra_info` (perfil, identidade, `admin_access_token`) | `GET /providers` (`?name=`, `?default=true`) e `POST /oauth2/token` em form (RFC 6749) com `provider`; resposta `{access_token, token_type, expires_in, provider, refresh_token?, id_token?, scope?, broker_url?}` | o login deixa de ser "uma credencial, uma rota" e passa a ser "um provedor, um fluxo" |
| identidade vem no `extra_info` | identidade vem do `GET <broker>/me` (`user_name`, `user_email`, `user_groups`, `roles?`, `operations`) | o `sen` passa a conhecer o broker desde o login |
| `AdminTokenProvider` troca o token do dev por um super admin na `/validation`; a esteira guarda o super admin | o broker recebe o token do usuário, confere a política e troca pela credencial técnica que só ele guarda | o `sen` nunca mais vê um token privilegiado |
| guard local: time APIOps, scope `write`, "só super-admin publica" | Operation, Platform Access, Permissions, Resource Rules e Visibility Filter no broker; `/me` devolve as operações permitidas | a autorização sai do `sen` |
| erro da plataforma em `{"errors":[{"message": ...}]}` | Auth API e broker respondem `{error, description}` com códigos OAuth | `platform_request` precisa ler o envelope novo |

Peças que já existem e ficam: `SessionStore` (arquivo oculto, escrita atômica, `PACKAGE_ROOT`), `HttpClient`, `platform_request`, `ApiAccessGuard` (visibilidade por grupos), hierarquia `LoginError` com `exit_code`, `require_pipeline`, factories preguiçosas em `main.py`.

A branch `feat/oidc-login` (Erick) tem o mesmo desenho geral e é a referência de código para o adapter do navegador, a conferência do `id_token` e a renovação. Ela diverge do contrato rev3 em três pontos que este change corrige: espera `default` e `broker_url` no topo do `/providers`; falha a lista inteira quando um provedor não é `browser`; manda o login por credencial em JSON.

## Goals / Non-Goals

**Goals**

- `sen login` pelos dois fluxos do contrato: navegador (SSO) e App do gateway (Basic).
- Nenhum token privilegiado na máquina de quem roda o comando; o `sen` só carrega o token do próprio usuário.
- Autorização decidida pelo gateway; o `sen` só traduz as recusas.
- Casos de uso de autenticação sem nenhuma dependência da CLI: ports para rede, navegador e sessão; callbacks para interação; erros categorizados; a CLI só apresenta.
- Entrega em fases, cada uma testada na MAG antes da seguinte, com a branch sempre num estado em que algum login funciona.

**Non-Goals**

- Provedor `client_credentials` (cenário 3, usuário local pelo CA): o tipo é recusado com mensagem; entra quando o cenário for decidido.
- Comandos de navegação do PR #12 (`sen get`, `sen export`, calls, analytics): fora deste change e da allowlist do broker.
- Usar `operations` do `/me` para esconder comandos ou antecipar recusas: fica para depois do primeiro ciclo na MAG.
- Logout (`sen logout`) e revogação do refresh token no IdP.
- Entrada REST (backlog 002): este change só garante que os casos de uso a comportam.

## Decisions

### D1 — O provedor é escolhido na Auth API, não no `sen`

O `sen` nunca recebe a lista inteira nem filtra localmente. `sen login` pede `GET /providers?default=true`; `sen login --provider X` pede `?name=X`. A resposta `{"providers": [...]}` tem de trazer exatamente um item:

| Resposta | Resultado |
|---|---|
| um item de tipo suportado | segue para o fluxo daquele tipo |
| lista vazia com `default=true` | "A Auth API não tem provedor padrão; escolha um com `sen login --provider <nome>`." |
| lista vazia com `name=X` | "Provedor 'X' não oferecido pela Auth API." |
| mais de um item | erro de protocolo (a Auth API deveria ter filtrado) |
| item de tipo desconhecido | "Esta versão do `sen` não suporta o provedor 'X' (tipo 'Y')." |

Nome do provedor: parâmetro do caso de uso (`LoginService.login(provider_name=None)`) > padrão da Auth API. A CLI passa o `--provider`; a esteira também, na linha de comando. Não há variável de ambiente para o provedor (`SEN_PROVIDER` foi descartada em 22/12): o provedor vem sempre do `/providers`.

Provedor nomeado e não oferecido (decidido em 22/12): o serviço devolve o erro tipado e só a CLI, em modo texto com terminal interativo, pergunta "Usar o provedor padrão? [s/N]" e, com sim, chama o caso de uso de novo sem nome. Em `-o json`/`-o yaml` ou sem terminal (esteira) é erro com código de saída: um `--provider` errado na esteira não pode cair em outro provedor sem ninguém ver.

**Alternativa descartada:** baixar a lista inteira e escolher localmente, como a `feat/oidc-login`. Duplica no cliente uma regra que a API já tem, e um item não-`browser` na lista derrubava o login inteiro.

### D2 — O `type` do provedor escolhe o fluxo; a credencial não

`browser` abre o navegador; `gateway_app` usa a credencial (`credential_b64`, que o composition root lê de `SEN_CREDENTIALS`). A presença da credencial não escolhe nada: com provedor `browser` ela é ignorada; com `gateway_app` e credencial ausente, erro de credencial não encontrada antes de qualquer rede além do `/providers`. Isso torna o comportamento determinístico para a esteira (`sen login --provider <app>` + `SEN_CREDENTIALS`) e para o dev (`sen login` e pronto).

No código o fluxo é uma tabela `ProviderType → método` dentro do `LoginService`; cada método devolve um `IssuedToken`. Dois métodos privados bastam; classes de estratégia entram só se aparecer um terceiro tipo.

### D3 — O port da Auth API tem um método por grant e devolve modelos

```
OrchestratorAuthPort
  providers(name=None, default_only=False) -> list[AuthProvider]
  grant_authorization_code(provider, grant: AuthorizationCodeGrant) -> IssuedToken
  grant_client_credentials(provider, credential_b64) -> IssuedToken
  grant_refresh_token(provider, refresh_token) -> IssuedToken
```

O wire (form `application/x-www-form-urlencoded`, `Authorization: Basic` intacto no `client_credentials`, header `client_id`) é assunto do adapter. A application não monta dicionários de formulário. O adapter também valida a resposta e devolve o modelo (`token_type` Bearer, `expires_in` > 0, `access_token` presente; provedor com `name`, `type`, `default`, `broker_url` e, no `browser`, `issuer` https, `client_id` e `scope` com `openid`); resposta fora do contrato vira `AuthUnexpectedResponseError`, como o `ManagerApiAdapter` faz com `Api`/`Revision`.

Sinais do port: `AuthEndpointNotConfiguredError` (antes da rede), `AuthTransportRejectedError` (4xx, carregando `error` e `description` quando o corpo é o envelope OAuth), `AuthTransportUnavailableError` (5xx/rede), `AuthUnexpectedResponseError` (2xx fora do contrato). Nenhuma exceção de `requests`/`HttpClient` atravessa.

### D4 — O broker é resolvido no login e gravado na sessão

Ordem: `broker_url` da resposta do token → `broker_url` da entrada do provedor → `MANAGER_PROXY_URL` → erro "a Auth API não informou o broker e `MANAGER_PROXY_URL` não está definido". Os dois primeiros vêm da rede e só valem se forem https e estiverem no mesmo host do `AUTH_HOST` (recusa com erro de protocolo caso contrário); `MANAGER_PROXY_URL` é configuração local e só precisa ser https. No serviço os dois valores chegam pelo construtor (`fallback_broker_url`, `auth_host`).

Os comandos usam o broker gravado na sessão e nunca o resolvem de novo: a sessão diz onde foi aberta. `MANAGER_PROXY_URL` fica neste change a pedido do usuário; pelo contrato rev3 todo provedor traz `broker_url`, então na prática a variável é reserva e a documentação a descreve assim.

### D5 — Identidade pelo `/me`, sessão composta e sem perfil

`UserIdentityPort.whoami(broker_url, access_token) -> UserIdentity` (`name`, `email`, `groups`; o adapter traduz `user_name`, `user_email`, `user_groups`). A sessão não copia campos: ela é composta pelo que o login produziu.

| Campo da sessão | O que é |
|---|---|
| `provider: AuthProvider` | a entrada escolhida do `/providers` (`name`, `type`, `isDefault`, `brokerUrl`; `issuer`, `clientId`, `scope` no `browser`) |
| `token: IssuedToken` | a resposta do `/oauth2/token` (`accessToken`, `tokenType`, `expiresIn`, `expiresAt` calculado ao receber; `scope`, `refreshToken`, `brokerUrl` quando vierem; `idToken` conferido no login e excluído da gravação) |
| `identity: UserIdentity` | a resposta do `/me` |
| `brokerUrl` | o broker resolvido (D4); o único que os comandos leem |

Os modelos seguem a convenção dos modelos do repo (camelCase, como `revisionNumber` e `accessToken` desde a `main`); o wire snake_case da Auth API e do broker é traduzido no adapter, nunca copiado para o domínio. `is_expired` da sessão delega ao token; o `scope` exibido nos documentos é `token.scope`, senão `provider.scope`. Saem `profile` e `adminAccessToken`. Arquivo gravado antes deste change falha a validação do modelo e é tratado como ausente, como já acontece com formatos antigos. `identity.groups` pode ser vazio: quem decide acesso é o broker (ver P3).

O `/me` é chamado no login, não a cada comando: a sessão é o retrato do login, e o broker refaz a política a cada chamada de qualquer forma.

### D6 — Acesso à plataforma: um resolvedor, um valor, adapters montados a partir dele

```
PlatformAccessResolver(session_store, auth_port, consumer_client_id).resolve() -> PlatformAccess(base_url, access_token, consumer_client_id)
```

Substitui o `AdminTokenProvider`. Carrega a sessão (renovando antes, D7), e devolve o broker da sessão, o token do usuário e o `consumer_client_id` recebido no construtor (o composition root passa `settings.MANAGER_CLIENT_ID`). Sem sessão válida levanta `SessionMissingError` (categoria `AuthenticationRejectedError`, texto "Sessão inválida ou ausente."; a dica do `sen login` é da CLI, D17). O composition root monta `ManagerApiAdapter` e `GovernanceApiAdapter` com `host=access.baseUrl`; `HOST` não entra na composição (ver P2).

**Alternativa descartada:** `settings.model_copy(update={"HOST": broker})`, como a `feat/oidc-login`. Esconde a troca de destino dentro de um objeto de configuração e deixa a application sabendo de `Settings`.

### D7 — Renovação best effort, só para sessões com refresh token

`SessionRefresher.refresh_if_needed(now)`: carrega a sessão incluindo expirada (`load(include_expired=True)`); se `token.refreshToken` existe e falta menos de 120 s para `token.expiresAt` (ou já venceu), pede `grant_refresh_token` ao port e regrava a sessão trocando só o `token` (refresh rotacionado quando vier; o antigo continua quando não vier): identidade, provedor e broker ficam por construção. Qualquer falha só é logada: a sessão vencida segue como ausente e o comando pede `sen login`. Roda no início do `resolve()` de D6. Sessão `gateway_app` não tem refresh: ao vencer, `sen login` de novo.

### D8 — O guard local sai; o gateway autoriza

Saem `session_access.py`, `session_access_guard.py`, `Access`, `require_access`, `AccessDeniedError` e o teste de wiring. Nenhum comando confere time, scope ou perfil localmente. O que fica:

- `require_pipeline` (`EXECUTION_MODE`) em `publish` e `deploy`: régua e confirmação, não autorização;
- a visibilidade local de API (`ApiAccessGuard`, `api_visibility.py`, filtragem client-side do `sen list`, checagens em `completeness`, `validate`, `sync`, `publish` e `deploy`) **também sai**, pela decisão P3 (opção A): quem filtra é o broker. A regra está em quatro specs (`api-visibility`, `sen-list`, `sen-completeness`, `sen-validate`) escritas pelo change `enforce-api-visibility`, ainda não arquivado, e o requirement "Filtragem de visibilidade client-side" se justifica pela premissa que o broker derruba ("o token é de super admin e compartilhado, então só o cliente conhece o usuário"). Por isso a retirada é um change dependente, `delegate-api-visibility-to-broker`, escrito e aplicado dentro da fase 2, depois de arquivar o `enforce-api-visibility` (feito em 23/12/2026).

Recusas do broker: `401` → a família "sessão inválida ou expirada" do tradutor de falhas do Manager (a dica do comando é da CLI desde a fase 7, D17); `403` e `4xx` com envelope → a `description` do broker, com a orientação do comando ("Nada foi publicado."). O `platform_request` passa a reconhecer `{error, description}` ao lado do envelope `errors[].message` do Manager: `ManagerApiTransportRejectedError` ganha o campo `description` (só do envelope do broker; `messages` segue com as do Manager) e `manager_failure_text(exc)` a mostra nas recusas `403` e nas falhas internas, então os comandos não mudam.

### D9 — `client_id` do canal só para o gateway

`MANAGER_CLIENT_ID` é o `client_id` da App do canal (CLI, esteira), não é segredo. Vai no header `client_id` em toda chamada à Auth API e ao broker (identidade e Manager/AG). Não vai para o IdP: o adapter do navegador não recebe o valor. O helper `bearer_headers(token, consumer_client_id=None)` de `platform_request` ganha o header; os adapters recebem o valor pelo construtor (`PlatformAccess.consumer_client_id`), nunca leem `Settings` para isso.

### D10 — Login no navegador: lógica pura no domínio, I/O no adapter

`domain/services/authorization_code_flow.py` (puro): gera `code_verifier`/`code_challenge` S256, `state` e `nonce`; monta a URL de autorização a partir do `authorization_endpoint`, `client_id`, `scope`, `redirect_uri`; interpreta a query do retorno (`code`/`error`, `state` conferido) e devolve o motivo da recusa como `CallbackProblem`. Os modelos do fluxo ficam em `domain/models/authorization_code_model.py` (`AuthorizationCodeRequest`, `AuthorizationCodeCallback`); o grant entregue à troca de token fica em `domain/models/token_grant_model.py` (`AuthorizationCodeGrant`), separado porque a troca de token é comum a todos os tipos de provedor e outros grants entram ali. O fluxo é do authorization code, não da CLI: qualquer adapter de entrada que abra um navegador e receba o retorno o usa.

`domain/services/auth_id_token_validator.py` (puro), só quando o `id_token` vier: `iss` igual ao `issuer` do provedor, `aud`/`azp` com o `client_id` e `nonce` igual; devolve as falhas como `IdTokenProblem`. O payload precisa ser JSON padrão (RFC 8259): `NaN`, `Infinity` e números que estouram viram `format`. Sem assinatura: o `id_token` chega por TLS da Auth API, o `sen` não o usa para acesso nem para identidade (a identidade vem do `/me`) e quem valida o access token, com assinatura, em toda chamada, é o broker. Sem `exp`: ele depende do relógio da máquina do usuário (o do WSL2 desvia depois que o Windows hiberna) e recusaria login legítimo; o `nonce` já garante que o token é desta tentativa, que dura no máximo 300 s. Também não se exige `sub` nem `iat`, que o `sen` não usa. O que se confere é só o que liga o token a esta tentativa e não falha com um IdP bem configurado.

Os modelos repetiam a regra de texto obrigatório e o mascaramento de segredos no `repr`; os dois ficam em `domain/models/field_types.py` (`NonBlankStr`, `MaskedReprModel`). Mensagens de validação dos modelos ficam em inglês e sem valores: vão só para o log; ao usuário chega a mensagem da application.

`adapters/outbound/oidc/browser_authorization_adapter.py` implementa `BrowserAuthorizationPort.authorize(provider) -> AuthorizationCodeGrant(code, code_verifier, redirect_uri, nonce)`: lê o well-known **direto no IdP** e recusa se o `issuer` não for idêntico ao do provedor; sobe o servidor de retorno em `127.0.0.1` numa porta efêmera; abre o navegador (no WSL sem `xdg-open`, pelo PowerShell do Windows); aceita só a primeira resposta com `code` ou `error`, confere `Host` e `state`, responde uma página curta e fecha; tempo limite de 300 s. Recebe pelo construtor um `on_authorization_url: Callable[[str], None]`, que o composition root liga à CLI (URL no stderr, para colar se o navegador não abrir). Nada de código, verifier, nonce ou URL de autorização nos logs.

Sinais: `AuthorizationRejectedError` com `reason` em `AuthorizationRefusal` (IdP devolveu `error`, `state` divergente, retorno sem `code` nem `error`, `issuer` divergente) e `AuthorizationUnavailableError` com `reason` em `AuthorizationUnavailability` (`discovery`: well-known inalcançável ou fora do formato; `port`: porta local indisponível; `timeout`: tempo esgotado; `provider`: provedor que não usa navegador), para o `LoginService` dizer à pessoa o que aconteceu sem repetir texto do adapter (decidido em 22/12).

### D11 — Login da App: Basic intacto, form, resposta igual à de qualquer provedor

`grant_client_credentials(provider, credential_b64)`: o adapter manda `Authorization: Basic <SEN_CREDENTIALS>` sem decodificar (ADR 0001) e corpo form `grant_type=client_credentials&provider=<nome>`. A resposta é o mesmo `IssuedToken`; o `broker_url` da resposta aponta a rota `/app` do broker quando o provedor assim definir. O `/me` daquela rota identifica a App (dono ou esteira). Para o `sen` é tudo igual: token Bearer, identidade, broker.

### D12 — Qualquer falha do `sen login` apaga a sessão anterior

`SessionStorePort.clear()` novo. Depois que o provedor foi escolhido, qualquer falha (recusa do IdP, da Auth API ou do broker, protocolo, indisponibilidade) chama `clear()` antes de levantar o erro. Falha de configuração antes da rede (`AUTH_HOST` ausente, `SEN_CREDENTIALS` ausente no `gateway_app`) não toca na sessão, porque nada foi tentado. Motivo: `sen login` é o pedido de trocar a sessão; manter a antiga depois de uma recusa é o que a pendência de 13/11 apontou.

### D13 — Documentos e painéis

`apiops.sen-login/v1` ganha `provider: {name, type}` e `broker`; continua sem grupos e sem token. `apiops.sen-whoami/v1` perde `profile` e ganha `provider: {name, type}` e `broker`, mantendo a versão (decidido em 18/12: com um só tipo de sessão o campo não diz nada, e os consumidores do documento ainda são internos). O painel do `sen login` mostra usuário, provedor e validade. O `sen whoami` mostra usuário, grupos, provedor, broker, escopo (quando houver) e validade.

Os dois documentos passam a ser montados na aplicação (`application/models/session_view.py`: `login_document(session)` e `whoami_document(session)`), como saída do caso de uso (decidido em 22/12): o documento é a promessa feita a quem chama (nome e versão do contrato, `authenticated`, datas em ISO UTC, omissão do token), não regra de negócio, e tem de ser um só para toda entrada; hoje nascem em `cli_adapter.py` (`_login_document`, `_whoami_document`), o que obrigaria outra entrada a reimplementar o contrato. A lógica fica no modelo: `LoginSession.scope` é o escopo do token, senão o do provedor; a view só mapeia campos; a CLI só exibe. As views anteriores (`validate`, `publish`, `completeness`, `deploy`, `sync`) foram movidas de `domain/models/` para `application/models/` na fase 7 (7.1, 23/12/2026), com as mesmas classes; só `deploy_model.py` passou a se chamar `deploy_view.py`, como as outras. Nenhum serviço do domínio as importava, então o domínio continua sem dependência da application. Os painéis Rich ficam na CLI.

### D14 — Nomes de configuração iguais aos da `feat/oidc-login`

`AUTH_PROVIDERS_PATH`, `MANAGER_PROXY_URL` e `MANAGER_CLIENT_ID`: o README daquela branch já circulou com a MAG com o nome `GATEWAY_CLIENT_ID`; em 23/12 ela virou `MANAGER_CLIENT_ID`, para as variáveis do Manager terem um só prefixo. Os nomes seguem §4.1 dos padrões (`AUTH_` para a API de auth, `SEN_` para a credencial, `MANAGER_` para o Manager do cliente). `SEN_PROVIDER` daquela branch não entra (22/12): o provedor é sempre o padrão do `/providers` ou o `--provider` da linha de comando. Sem `AUTH_PROVIDERS_PATH`, o path do `/providers` é o `AUTH_LOGIN_PATH` sem o sufixo `/oauth2/token` mais `/providers`; se o `AUTH_LOGIN_PATH` não terminar em `/oauth2/token`, o override é obrigatório e a ausência é erro antes da rede. `AUTH_VALIDATE_PATH` sai do `Settings`, do `.sen.example` e dos testes de contrato.

### D15 — O que mantém os casos de uso longe da CLI

| Regra | Como aparece neste change |
|---|---|
| Nenhum `print`, `rprint`, `typer`, `stdin` fora de `adapters/inbound/cli` | `LoginService`, `SessionRefresher`, `PlatformAccessResolver` só recebem ports e valores |
| `Settings` só no composition root | os três serviços novos recebem valores pelo construtor (`credential_b64`, `default_provider`, `fallback_broker_url`, `auth_host`, `consumer_client_id`); `main.py` lê o `Settings` uma vez e passa. O `Settings` continua existindo e os serviços antigos (`validate`, `publish`, `deploy`) continuam recebendo-o como hoje |
| Interação é callback injetado | `on_authorization_url` no adapter do navegador, ligado pelo composition root |
| Entrada do caso de uso é parâmetro | `login(provider_name)`; a CLI passa o `--provider`, outra entrada passaria o que quiser |
| Sessão atrás de port | `SessionStorePort` (arquivo na CLI; por requisição numa entrada REST) |
| Erros categorizados com `exit_code` | a CLI mapeia; uma entrada REST mapearia para status |
| Fluxo do navegador é opcional | `LoginService` recebe `browser_authorization: Optional[BrowserAuthorizationPort]`; sem ele, provedor `browser` responde "login por navegador indisponível nesta instalação"; uma entrada sem navegador só oferece `gateway_app` |
| Nada de `Settings` abaixo da application | adapters recebem `host`, `token`, `consumer_client_id`, paths pelo construtor |

### D16 — Fases e critério de passagem

| Fase | Entrega | Passa quando |
|---|---|---|
| 1 | provedores, navegador, `/me`, sessão nova, `sen login --provider`, painel e documento | `sen login` na MAG com o Entra abre sessão; `sen whoami` mostra |
| 2 | `PlatformAccessResolver`, adapters pelo broker, `client_id`, envelope de erro, saída do guard; change dependente `delegate-api-visibility-to-broker` | `sen list api`, `completeness`, `validate` passam pelo broker na MAG |
| 3 | renovação | sessão de navegador vencida é renovada sem `sen login` |
| 4 | login da App | `sen login --provider <app>` + `SEN_CREDENTIALS` da App abrem sessão e os comandos rodam |
| 5 | saída do login antigo, `.sen` dos clientes, docs, ADR | suíte sem referência a `super-admin`, `extra_info`, `/validation` |

Na fase 1 o `LoginSession` é trocado no lugar, sem preservar o formato antigo (decidido em 21/12): o login antigo sai junto com ele, e quem ainda lê perfil, escopo ou `adminAccessToken` da sessão (`AdminTokenProvider`, guard local, documentos do login e do whoami, `ApiAccessGuard`, `ApiListingService`) é adaptado ou removido ao longo das fases 1 e 2. Entre as fases 1 e 2 a branch tem um login e os comandos pela plataforma só voltam com o `PlatformAccessResolver`.

### D17 — Texto da falha na exceção, dica de comando no ponto de entrada

Cada falha do login é uma subclasse em `application/exceptions/login_exceptions.py` que monta o próprio texto PT-BR a partir de argumentos semânticos (`ProviderNotOfferedError(name)`, `UnsupportedProviderError(name, type)`, `BrowserAuthorizationUnavailableError(reason)`, `LoginRefusedError(description)`); as categorias (`AuthenticationRejectedError`, `AuthenticationUnavailableError`, `LoginProtocolError`, `SessionPersistenceError`) seguem como superclasses com o `exit_code`. O `LoginService` só escolhe a exceção: não tem constante de texto. O texto diz o fato e não cita comando nem componente interno, porque a mesma application serve a CLI e uma interface REST; a dica do que rodar ("Tente `sen login` novamente.", "Escolha um com `sen login --provider <nome>`.", "Rode `sen login` sem `--provider` para usar o provedor padrão.") é da CLI, que a acrescenta por tipo de exceção ao imprimir. A mensagem de `AuthEndpointNotConfiguredError` no adapter passa a ser interna (inglês); a application monta o texto a partir de `missing_keys`. Decidido em 23/12 a partir do precedente de `manager_failure_messages.py`.

Fase 7 (7.2, 23/12/2026): as exceções dos outros comandos seguiram a regra. Deixaram de citar comando os textos de `manager_failure_messages` (`401`, `403`), do completeness (revisão não encontrada), do sync (id ausente, repositório inválido, revisões esperadas, swagger fora do OpenAPI 3), do validate (régua com `403`) e da publicação fora da esteira (`PublishOutsidePipelineError`). Como a mesma família de falha do Manager chega à CLI por exceções de comandos diferentes, as exceções passaram a carregar a família em `failure_kind` (preenchida por quem traduz o sinal do port) e a CLI tem duas tabelas: `COMMAND_HINTS`, por tipo, e `FAMILY_HINTS`, por família (`401` → refazer o login; `403` → refazer o login e, se persistir, o time de acesso). Avisos que só embutem o texto da família (contrato não gravado, deploy não confirmado) ficam sem dica.

## Pontos decididos em 18/12

- **P1 — `profile` nos documentos.** Sai dos dois documentos; `apiops.sen-whoami` fica no `v1` com `provider` e `broker` no lugar (ver D13).
- **P2 — `HOST`.** Sai do `Settings`, do `.env.example` e da documentação na fase 5; a esteira que ainda injetar a variável não quebra (`extra="ignore"`).

- **P3 — visibilidade local depois que a esteira deixa de ser super-admin.** Opção A: quem filtra é o broker; executada pelo change dependente `delegate-api-visibility-to-broker` na fase 2 (ver D8 e a seção "P3" ao fim).
- **Configuração nos serviços novos.** `LoginService`, `SessionRefresher` e `PlatformAccessResolver` recebem valores pelo construtor, não `Settings` (ver D15).
- **Documentos do login e do whoami** montados na aplicação, em `application/models/` (ver D13).

## Riscos

- **Allowlist do broker incompleta:** `sen sync` (lista de custom interceptors) e os gates de governança (`workflows/{id}/stages`) hoje não estão na `apiops_broker_operations`; sem eles a fase 2 falha nesses comandos com `403`. Pré-requisito listado na proposta.
- **Redirect no IdP:** o Entra precisa ter `http://127.0.0.1` registrado como redirect de cliente público; sem isso o navegador para na tela do IdP. Documentar no README e no `.sen.example`.
- **Rota `/app` do broker:** a fase 4 depende da decisão entre o token embrulhado da PoC (277/278) e a `/app` reescrita.
- **ECAD:** sem `/providers`, a versão nova não faz login lá. Comunicar antes de distribuir.

## Fora do escopo

Ver Non-Goals. Além deles: `sen logout`, uso de `operations` do `/me`, comandos de navegação do PR #12, entrada REST.

## P3 — visibilidade local depois que a esteira deixa de ser super-admin

A regra local (`domain/services/api_visibility.py`) diz quem enxerga uma API pelo `visibility` que o Manager devolve: `organization` → todos; `me` → o dono ou os `users` listados, comparados com o `userName` da sessão; `group` → o grupo da API precisa estar nos `userGroups` da sessão; super-admin → tudo. Ela roda em `list`, `completeness`, `validate`, `sync` e na factory do `publish`/`deploy` (`ApiAccessGuard`), e o `ApiListingService` recusa a listagem quando a sessão não é super-admin e não tem grupo.

**Grupos vazios não acontecem.** O broker só deixa passar usuário ativo e no grupo (Platform Access), e o `/me` devolve os grupos desse usuário. O risco apontado na primeira versão deste documento está retirado.

**O que muda de fato é a esteira.** Hoje ela é super-admin e a regra local não a alcança. Com este change a sessão da esteira é o usuário técnico devolvido pelo `/me` (nome e grupos) e a regra passa a valer para ele como para uma pessoa: uma API com visibilidade `me` de outro dono, ou `group` de um time em que o usuário técnico não está, fica invisível para a esteira, e `publish`/`deploy` respondem "API não encontrada". O broker, para a esteira, não restringe por visibilidade (Resource Rules só com regras de escrita; Visibility Filter não se aplica), e o usuário técnico é super admin no Manager, o que o `sen` não tem como saber pela sessão. Resultado: a regra local recusaria o que o gateway permite.

Opções:

| Opção | O que é | Custo | Avaliação |
|---|---|---|---|
| A | Tirar a regra local e deixar a visibilidade com o broker: `ApiAccessGuard`, a filtragem client-side do `sen list` (requirement "Filtragem de visibilidade client-side" da spec `sen-list`) e as checagens de `completeness`, `validate`, `sync`, `publish` e `deploy` saem; API invisível passa a ser o que o broker responder (hoje o `sen` já trata `404` como "API não encontrada") | entra na fase 2; delta a mais na `sen-list`; medir na MAG o que o broker responde para API invisível em lista, `GET /apis/{id}`, completeness e validate | coerente com "quem autoriza é o gateway"; para pessoas o broker já filtra lista e API |
| B | Manter a regra local e exigir que o usuário técnico da esteira seja dono ou membro do grupo de toda API que ela publica | nenhum no código | requisito operacional escondido; quebra na primeira API de time |
| C | Manter a regra para pessoas e ignorá-la quando `EXECUTION_MODE=pipeline` | pequeno | autorização por configuração, já descartada no projeto |

**Decisão (18/12): A.** Executada pelo change dependente `delegate-api-visibility-to-broker`, na fase 2, depois de arquivar o `enforce-api-visibility` (ver D8). A medição 2.7 passa a ser "o que o broker responde para API invisível em cada comando, para pessoa e para a esteira".
