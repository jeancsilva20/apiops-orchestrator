## ADDED Requirements

### Requirement: Escolha do provedor de login

O caso de uso de login SHALL obter o provedor na Orchestrator Auth API (`GET {base}/providers`), sem provedor embutido no código e sem filtrar a lista localmente: sem nome, `?default=true`; com nome, `?name=<nome>`. A precedência do nome SHALL ser: parâmetro do caso de uso (a CLI passa `--provider`) > `SEN_PROVIDER` > padrão da Auth API. A resposta MUST trazer exatamente um provedor, de tipo `browser` ou `gateway_app`.

#### Scenario: Provedor padrão

- **WHEN** o usuário executa `sen login` sem `--provider` e sem `SEN_PROVIDER`
- **THEN** o `sen` consulta `GET {base}/providers?default=true` e segue com o único provedor devolvido, pelo fluxo do seu `type`

#### Scenario: Provedor pelo nome

- **WHEN** o usuário executa `sen login --provider corp`, ou `SEN_PROVIDER=corp` está definido
- **THEN** o `sen` consulta `GET {base}/providers?name=corp` e segue com o provedor devolvido

#### Scenario: Sem provedor padrão

- **WHEN** a consulta com `default=true` devolve lista vazia
- **THEN** o login falha com erro categorizado orientando a escolher um provedor com `sen login --provider <nome>`, sem escrever sessão

#### Scenario: Provedor inexistente

- **WHEN** a consulta com `name=X` devolve lista vazia
- **THEN** o login falha com erro categorizado informando que o provedor `X` não é oferecido pela Auth API, sem escrever sessão

#### Scenario: Tipo não suportado

- **WHEN** o provedor devolvido tem `type` diferente de `browser` e `gateway_app` (ex.: `client_credentials`)
- **THEN** o login falha com erro categorizado informando que esta versão do `sen` não suporta aquele provedor e tipo, sem escrever sessão

#### Scenario: Resposta fora do contrato

- **WHEN** a Auth API devolve mais de um provedor para a consulta filtrada, um provedor sem `name`, `type` ou `broker_url`, ou um provedor `browser` sem `issuer` https, `client_id` ou `scope` com `openid`
- **THEN** o login falha com erro de protocolo e mensagem genérica, a causa fica só no log interno (nomes de campos, nunca valores) e nenhuma sessão é escrita

### Requirement: Login pelo navegador (OpenID Connect)

Para provedor `browser`, o `sen` SHALL autenticar por authorization code com PKCE S256, `state` e `nonce`, retorno em `http://127.0.0.1:<porta efêmera>`, e trocar o código pela Auth API (form com `provider`, `code`, `code_verifier` e `redirect_uri`), nunca no IdP. O well-known SHALL ser lido direto no IdP e seu `issuer` MUST ser idêntico ao da Auth API. O `id_token`, quando vier, SHALL ser conferido em `iss`, `aud`/`azp` e `nonce`; o `exp` não é conferido. O navegador SHALL ficar atrás de um port, com a URL entregue a um callback injetado.

#### Scenario: Login concluído no navegador

- **WHEN** o provedor é `browser`, o navegador abre, a pessoa autentica no IdP e o retorno chega com `code` e o `state` esperado
- **THEN** o `sen` troca o código pela Auth API, confere o `id_token` quando presente, segue para a identidade pelo broker e grava a sessão com o provedor escolhido (`provider.type: browser`), o token e a identidade, com `token.refreshToken` quando devolvido

#### Scenario: Navegador não abre

- **WHEN** o `sen` não consegue abrir o navegador
- **THEN** a URL de autorização já foi entregue ao callback (na CLI, escrita no stderr) e o login continua esperando o retorno até o tempo limite

#### Scenario: Emissor divergente

- **WHEN** o `issuer` do documento de descoberta é diferente do `issuer` informado pela Auth API
- **THEN** o login é recusado antes de abrir o navegador, com erro categorizado, sem escrever sessão

#### Scenario: Retorno com `state` divergente ou com erro do IdP

- **WHEN** o retorno em `127.0.0.1` traz `state` diferente do enviado, ou traz `error` em vez de `code`
- **THEN** o login falha com erro categorizado de recusa, o servidor de retorno é encerrado e nenhuma sessão é escrita

#### Scenario: `id_token` que não confere

- **WHEN** a resposta da troca traz `id_token` com `iss`, `aud`, `azp` ou `nonce` que não conferem
- **THEN** o login é recusado com erro categorizado que nomeia o claim, nunca o valor, e nenhuma sessão é escrita

#### Scenario: Tempo esgotado

- **WHEN** nenhum retorno chega em 300 segundos
- **THEN** o login falha com erro categorizado de indisponibilidade, o servidor de retorno é encerrado e nenhuma sessão é escrita

#### Scenario: Instalação sem navegador

- **WHEN** o composition root não fornece a implementação do port do navegador e o provedor escolhido é `browser`
- **THEN** o login falha com erro categorizado informando que o login por navegador não está disponível nesta instalação, antes de qualquer chamada ao IdP

### Requirement: Login pela App do gateway

Para provedor de tipo `gateway_app`, o `sen` SHALL enviar `SEN_CREDENTIALS` intacta no cabeçalho `Authorization: Basic` a `POST {AUTH_LOGIN_PATH}`, com corpo form `grant_type=client_credentials` e `provider=<nome>`. `SEN_CREDENTIALS` SHALL ser lida apenas neste fluxo; a sua presença MUST NOT escolher o fluxo. A resposta SHALL ser tratada como a de qualquer provedor (token Bearer, identidade pelo broker, sessão sem `token.refreshToken` quando a resposta não o trouxer).

#### Scenario: Login da App

- **WHEN** o provedor é `gateway_app` e `SEN_CREDENTIALS` tem valor
- **THEN** o `sen` envia o Basic intacto e o form com `provider`, recebe o token, obtém a identidade no broker indicado (a rota `/app`, quando o provedor assim definir) e grava a sessão com `provider.type: gateway_app`

#### Scenario: Credencial ausente

- **WHEN** o provedor é `gateway_app` e `SEN_CREDENTIALS` está ausente ou vazia
- **THEN** o login falha com erro de credencial não encontrada, sem chamada à Auth API além da consulta de provedores e sem tocar na sessão existente

#### Scenario: Credencial recusada

- **WHEN** a Auth API responde 4xx com `{error, description}`
- **THEN** o login falha com erro categorizado de recusa que mostra a `description`, nunca o corpo cru, e a sessão anterior é apagada

### Requirement: Identidade e broker da sessão

Depois do token, o `sen` SHALL resolver o broker nesta ordem: `broker_url` da resposta do token, `broker_url` do provedor, `MANAGER_PROXY_URL`; os dois primeiros MUST ser https e no host do `AUTH_HOST`, o terceiro MUST ser https. A identidade SHALL vir de `GET {broker}/me` com o token como Bearer, traduzida para `identity` (`name`, `email`, `groups`). A sessão SHALL ser composta por `provider`, `token`, `identity` e `brokerUrl`; os comandos SHALL usar o broker da sessão sem resolvê-lo de novo.

#### Scenario: Broker informado pela Auth API

- **WHEN** a resposta do token (ou, na falta dela, a entrada do provedor) traz `broker_url` https no host do `AUTH_HOST`
- **THEN** esse endereço é usado no `/me` e gravado em `brokerUrl`, ainda que `MANAGER_PROXY_URL` esteja definido

#### Scenario: Broker fora do host

- **WHEN** o `broker_url` informado pela Auth API não é https ou está em outro host
- **THEN** o login é recusado com erro de protocolo, sem chamada ao broker e sem escrever sessão

#### Scenario: Broker só por configuração

- **WHEN** nem a resposta do token nem o provedor trazem `broker_url` e `MANAGER_PROXY_URL` está definido
- **THEN** o `sen` usa `MANAGER_PROXY_URL` como broker

#### Scenario: Nenhum broker

- **WHEN** nem a Auth API nem `MANAGER_PROXY_URL` informam o broker
- **THEN** o login falha com erro categorizado que nomeia a variável, sem escrever sessão

#### Scenario: Broker não reconhece o usuário

- **WHEN** o `GET {broker}/me` responde 401 ou 403
- **THEN** o login falha com erro categorizado de recusa (mostrando a `description` quando houver), a sessão anterior é apagada e nenhuma sessão nova é escrita

#### Scenario: Identidade incompleta

- **WHEN** o `/me` responde 200 sem `user_name` ou `user_email`
- **THEN** o login falha com erro de protocolo e mensagem genérica, sem escrever sessão

### Requirement: Comandos pelo broker do Manager

Todo comando que fala com o Manager ou com o Adaptive Governance SHALL obter o acesso à plataforma de um único ponto do caso de uso: o `brokerUrl` da sessão como endereço base, o token da sessão e o `client_id` do canal. `HOST` MUST NOT ser consultado para esses comandos. O `sen` MUST NOT obter, guardar ou enviar nenhum token além do da própria sessão. Sem sessão válida, o comando SHALL falhar orientando `sen login` antes de qualquer chamada à plataforma.

#### Scenario: Comando com sessão válida

- **WHEN** o usuário executa `sen list api` com sessão válida
- **THEN** a listagem é pedida em `{brokerUrl}/api-finder/api/v3/apis` com `Authorization: Bearer <token da sessão>` e nenhuma chamada à Auth API é feita (além da renovação, quando couber)

#### Scenario: Sem sessão

- **WHEN** o usuário executa um comando de rede sem sessão válida
- **THEN** o comando falha com "Sessão inválida ou ausente: faça `sen login`" e exit code diferente de `0`, sem chamada à plataforma

#### Scenario: Broker recusa a chamada

- **WHEN** o broker responde 401 a uma chamada do comando
- **THEN** o comando falha orientando `sen login`, sem expor o corpo cru

#### Scenario: Governance pelo broker

- **WHEN** um comando consulta o Adaptive Governance (atributos, workflows, stages)
- **THEN** a chamada vai para `{brokerUrl}/api-governance/api/v3/...` com o mesmo token e os mesmos headers do Manager

### Requirement: Renovação automática da sessão

Antes de cada comando que usa a plataforma, o `sen` SHALL renovar pela Auth API (`POST {AUTH_LOGIN_PATH}` em form com `grant_type=refresh_token`, `provider` e `refresh_token`) a sessão que tem `token.refreshToken` e vence em menos de 120 segundos ou já venceu, regravando só o `token` e mantendo `identity`, `provider` e `brokerUrl`. A renovação SHALL ser best effort: falha só é registrada em log e a sessão vencida segue tratada como ausente. Sessão sem `token.refreshToken` MUST NOT ser tocada.

#### Scenario: Sessão prestes a vencer

- **WHEN** a sessão tem `token.refreshToken` e faltam menos de 120 segundos para `token.expiresAt`
- **THEN** o `sen` renova antes do comando, grava o token novo (e o refresh novo, quando devolvido) e o comando usa o token renovado

#### Scenario: Sessão vencida com refresh

- **WHEN** a sessão tem `token.refreshToken` e já venceu
- **THEN** o `sen` tenta renovar; com sucesso o comando segue; sem sucesso o comando pede `sen login`

#### Scenario: Sessão da App vencida

- **WHEN** a sessão não tem `token.refreshToken` e já venceu
- **THEN** nenhuma chamada de renovação é feita e o comando pede `sen login`

### Requirement: Identificação do canal no gateway

Quando `GATEWAY_CLIENT_ID` estiver definido, o `sen` SHALL enviar o header `client_id` com esse valor em toda chamada à Auth API e ao broker (identidade, Manager e Governance). O header MUST NOT ser enviado ao provedor de identidade. O valor SHALL chegar aos adapters pelo construtor, nunca por leitura direta de configuração dentro deles. Sem a variável, o header não vai.

#### Scenario: Canal configurado

- **WHEN** `GATEWAY_CLIENT_ID` tem valor e o `sen` chama a Auth API ou o broker
- **THEN** a requisição leva `client_id: <valor>` ao lado do `Authorization`

#### Scenario: IdP sem o header

- **WHEN** o adapter do navegador lê o documento de descoberta ou abre a URL de autorização
- **THEN** nenhum `client_id` de canal é enviado ao IdP

#### Scenario: Canal não configurado

- **WHEN** `GATEWAY_CLIENT_ID` está ausente
- **THEN** nenhuma requisição leva o header `client_id`

### Requirement: Autorização decidida pelo gateway

O `sen` MUST NOT conferir localmente time, scope, perfil ou "credencial da esteira" para autorizar um comando: a decisão é do broker. O `sen` SHALL traduzir as recusas: `401` orienta `sen login`; `403` e demais `4xx` com envelope `{error, description}` mostram a `description` seguida da orientação do comando (ex.: "Nada foi publicado."). A escolha da régua e a ausência de confirmação na esteira (`EXECUTION_MODE=pipeline`) continuam como estão: não são autorização.

#### Scenario: Escrita recusada pelo broker

- **WHEN** o broker responde 403 `{ "error": "access_denied", "description": "<motivo>" }` a um `PUT` do `sen validate`
- **THEN** o comando mostra o motivo e "Nada foi publicado." e encerra com exit code diferente de `0`, sem corpo cru

#### Scenario: Nenhuma checagem local

- **WHEN** a sessão não tem o grupo APIOps, ou o seu `scope` não é `write`
- **THEN** o `sen validate` chama o broker normalmente; quem responde é o broker

#### Scenario: Esteira continua escolhendo a régua

- **WHEN** `EXECUTION_MODE=pipeline` e o usuário executa `sen publish`
- **THEN** a régua vem de `TEMPLATE_API_ID` e não há confirmação, como antes; a permissão de publicar é decidida pelo broker

### Requirement: Login malsucedido não preserva a sessão anterior

Depois de escolhido o provedor, qualquer falha do `sen login` (recusa do IdP, da Auth API ou do broker, protocolo, indisponibilidade) SHALL apagar a sessão anterior antes de relatar o erro. Falha de configuração detectada antes de qualquer tentativa (endpoint não configurado, credencial ausente no fluxo `gateway_app`) MUST NOT tocar na sessão.

#### Scenario: Credencial recusada com sessão anterior

- **WHEN** existe sessão válida de um login anterior e um novo `sen login` é recusado pela Auth API
- **THEN** o arquivo de sessão é removido e o comando falha com o erro categorizado

#### Scenario: Configuração ausente com sessão anterior

- **WHEN** existe sessão válida e `sen login` falha por `AUTH_HOST` ausente
- **THEN** a sessão anterior é mantida

### Requirement: Casos de uso de autenticação independentes da interface

Os casos de uso de login, renovação e acesso à plataforma SHALL depender apenas de ports (`OrchestratorAuthPort`, `BrowserAuthorizationPort`, `UserIdentityPort`, `SessionStorePort`) e de valores de configuração recebidos pelo construtor; MUST NOT receber `Settings` nem usar `typer`, `rich`, `print`, `stdin` ou módulos de `adapters/inbound`. Interação SHALL ser callback injetado pelo composition root; falha SHALL ser exceção `LoginError` com `exit_code`, que a interface traduz.

#### Scenario: Login executado sem a CLI

- **WHEN** `LoginService.login("corp")` roda com implementações falsas dos quatro ports
- **THEN** o login conclui e grava a sessão sem escrever nada em stdout/stderr e sem depender de nenhum módulo de `adapters/inbound`

#### Scenario: Serviço montado sem `Settings`

- **WHEN** `LoginService` é construído com `credential_b64`, `default_provider`, `fallback_broker_url` e `auth_host` literais num teste
- **THEN** o serviço roda sem instanciar `Settings` e sem ler variável de ambiente, `.sen` ou `.env`

#### Scenario: Interface alternativa sem navegador

- **WHEN** um composition root monta `LoginService` sem o port do navegador
- **THEN** provedores `gateway_app` funcionam e provedores `browser` respondem com erro categorizado, sem exceção de infraestrutura

### Requirement: Sessão persistida em arquivo, com provedor e broker

A sessão SHALL ser persistida em arquivo oculto no diretório do pacote (`PACKAGE_ROOT`), com escrita atômica, permissões restritas ao usuário corrente e exclusão do versionamento (`.sen_session*`). O arquivo SHALL conter `provider`, `token` (sem `idToken`), `identity` e o `brokerUrl` resolvido; MUST NOT conter `profile` nem `adminAccessToken`. A persistência SHALL oferecer `clear()` e `load(include_expired=True)`.

#### Scenario: Escrita segura com conteúdo completo

- **WHEN** o login é concluído com sucesso
- **THEN** o arquivo de sessão é criado no diretório do pacote via escrita atômica, com nome iniciado por ponto, permissões restritas ao usuário corrente e os blocos `provider` (`name`, `type`, `isDefault`, `brokerUrl` e os campos do `browser`), `token` (`accessToken`, `tokenType`, `expiresIn`, `expiresAt` e, quando houver, `scope` e `refreshToken`, nunca `idToken`), `identity` (`name`, `email`, `groups`, lista possivelmente vazia) e `brokerUrl`, sem `profile` nem `adminAccessToken`

#### Scenario: Local independente do diretório corrente

- **WHEN** o usuário executa `sen login` a partir de qualquer subdiretório do projeto ou de fora dele
- **THEN** a sessão é gravada no diretório do pacote (`PACKAGE_ROOT`), e não no diretório corrente

#### Scenario: Convivência com o `.sen` no mesmo diretório

- **WHEN** o login é concluído e o diretório do pacote já contém um arquivo `.sen`
- **THEN** ambos convivem no mesmo diretório (`.sen` de configuração, `.sen_session` de sessão), sem interferência de um sobre o outro

#### Scenario: Leitura por execução posterior

- **WHEN** a aplicação inicia uma execução subsequente e existe arquivo de sessão com `token.expiresAt` maior que o instante atual
- **THEN** a sessão é carregável com todos os campos gravados, inclusive `brokerUrl`, `provider.name`, `provider.type` e `token.refreshToken`

#### Scenario: Sessão expirada tratada como ausente

- **WHEN** uma execução subsequente lê o arquivo e `token.expiresAt` é menor ou igual ao instante atual
- **THEN** `load()` devolve ausente; `load(include_expired=True)` devolve a sessão só para a renovação

#### Scenario: Sessão de formato anterior tratada como ausente

- **WHEN** o arquivo de sessão foi gravado antes deste change (com `profile`, com `adminAccessToken`, ou sem os blocos `provider`, `token`, `identity` ou o `brokerUrl`)
- **THEN** a sessão é tratada como ausente e o próximo comando orienta `sen login`

#### Scenario: Substituição de sessão anterior

- **WHEN** já existe arquivo de sessão de um login anterior e um novo `sen login` é concluído com sucesso
- **THEN** o arquivo existente é substituído pela nova sessão sem resíduos de arquivos provisórios

#### Scenario: Remoção da sessão

- **WHEN** `clear()` é chamado e o arquivo existe
- **THEN** o arquivo é removido sem deixar provisórios; sem arquivo, `clear()` não falha

#### Scenario: Falha de escrita

- **WHEN** ocorre erro de I/O ao persistir (diretório inexistente, sem permissão, disco cheio)
- **THEN** o comando falha com erro categorizado indicando o problema de persistência, sem expor o conteúdo da sessão, e encerra com exit code diferente de `0`

## MODIFIED Requirements

### Requirement: Comando `sen login`

A CLI SHALL disponibilizar o comando `sen login`, que autentica pelo provedor escolhido na Orchestrator Auth API (requirement "Escolha do provedor de login"), pelo fluxo do tipo do provedor (navegador ou App do gateway), obtém a identidade no broker, persiste a sessão em arquivo local e encerra com exit code `0` em caso de sucesso. Falhas SHALL resultar em erro categorizado com exit code diferente de `0`. O comando SHALL aceitar `--provider` / `-p <nome>` e `--output` / `-o` com `text` (padrão), `json` e `yaml`. Em `json`/`yaml` a saída MUST conter só o documento `apiops.sen-login/v1`, sem logo, animação ou painel, e MUST NOT conter valor de token ou segredo.

#### Scenario: Login bem-sucedido

- **WHEN** o usuário executa `sen login` e o fluxo do provedor conclui
- **THEN** a CLI exibe usuário (nome e e-mail), provedor e prazo de expiração, sem grupos e sem qualquer token, grava a sessão em arquivo local e encerra com exit code `0`

#### Scenario: Login em modo estruturado

- **WHEN** o usuário executa `sen login -o json` e o fluxo conclui
- **THEN** a saída é só o documento com `schema: apiops.sen-login/v1`, `authenticated: true`, `user.name`, `user.email`, `provider.name`, `provider.type`, `broker` e `expiresAt` em ISO-8601 UTC, sem grupos, sem token e sem elementos visuais, e o comando encerra com exit code `0`

#### Scenario: URL de login na saída de erro

- **WHEN** o provedor é `browser` e o comando roda em modo `text` ou estruturado
- **THEN** a URL de autorização é escrita no stderr (nunca no stdout), para ser colada no navegador se ele não abrir, e o stdout do modo estruturado continua só com o documento

#### Scenario: Credencial não encontrada

- **WHEN** o provedor escolhido é `gateway_app` e `SEN_CREDENTIALS` está ausente ou vazia
- **THEN** o login falha com erro categorizado informando que a credencial não foi encontrada, antes de qualquer requisição de token, e encerra com exit code diferente de `0`

#### Scenario: Falha na chamada de autenticação

- **WHEN** a Auth API, o IdP ou o broker respondem com erro ou a conexão falha
- **THEN** o comando falha com erro categorizado pelo tipo de falha (recusa vs. indisponibilidade), mostrando no máximo a `description` do envelope `{error, description}`, nunca o corpo cru, encerra com exit code diferente de `0` e não deixa sessão anterior gravada

### Requirement: Credencial Basic como única fonte

A credencial do fluxo `gateway_app` SHALL ter como fontes permitidas a variável de ambiente **`SEN_CREDENTIALS`** ou a entrada equivalente no **arquivo `.sen`** (blob `Base64(client_id:secret)` da App do gateway), enviado **intacto** no cabeçalho `Authorization: Basic` da requisição de token (decodificação server-side, conforme ADR 0001). Nenhum fallback — inclusive o par legado `OAUTH_CLIENT_ID`/`OAUTH_CLIENT_SECRET` — SHALL ser utilizado. A credencial SHALL ser lida somente quando o provedor escolhido for `gateway_app`; no fluxo `browser` ela é ignorada. Quando a mesma chave for provista por mais de uma fonte, valem as regras de precedência da requirement "Arquivo `.sen` como configuração da CLI".

#### Scenario: `SEN_CREDENTIALS` definida

- **WHEN** o provedor é `gateway_app` e `SEN_CREDENTIALS` possui valor não vazio (via processo ou arquivo `.sen`)
- **THEN** seu valor é enviado intacto no cabeçalho `Authorization: Basic` da requisição de token

#### Scenario: `SEN_CREDENTIALS` proveniente apenas do arquivo `.sen`

- **WHEN** a variável não existe no processo, mas o arquivo `.sen` do pacote declara `SEN_CREDENTIALS` com valor não vazio
- **THEN** o valor do arquivo é adotado como credencial e enviado intacto

#### Scenario: Ausência de `SEN_CREDENTIALS` com par legado presente

- **WHEN** o provedor é `gateway_app`, `SEN_CREDENTIALS` está ausente ou vazia (processo e `.sen`), mesmo que `OAUTH_CLIENT_ID`/`OAUTH_CLIENT_SECRET` estejam definidos
- **THEN** o login falha com erro de credencial não encontrada; o par legado não é consultado nem montado

#### Scenario: Nenhum valor sensível utilizado além da credencial

- **WHEN** o `sen` monta a requisição de token do fluxo `gateway_app`
- **THEN** a única origem de dado sensível é `SEN_CREDENTIALS` (mais o endpoint configurável); nenhuma credencial é materializada a partir de outra variável ou armazenamento

#### Scenario: Credencial ignorada no navegador

- **WHEN** o provedor é `browser` e `SEN_CREDENTIALS` está definida
- **THEN** a credencial não é lida nem enviada a lugar nenhum

### Requirement: Endpoint de autenticação parametrizável

As URLs da Auth API SHALL ser construídas exclusivamente a partir de `AUTH_HOST` e `AUTH_LOGIN_PATH`, **ambas obrigatórias, sem fallback para o host geral e sem default de path em código**. A requisição de token (todos os grants) SHALL ir para `{AUTH_HOST}/{AUTH_LOGIN_PATH}`. A consulta de provedores SHALL ir para `{AUTH_HOST}/{AUTH_PROVIDERS_PATH}` quando `AUTH_PROVIDERS_PATH` estiver definida; sem ela, para `{AUTH_HOST}/{base}/providers`, onde `{base}` é o `AUTH_LOGIN_PATH` sem o sufixo `/oauth2/token`. Se o `AUTH_LOGIN_PATH` não terminar em `/oauth2/token` e `AUTH_PROVIDERS_PATH` estiver ausente, o comando SHALL falhar antes de qualquer chamada de rede, nomeando a variável. `AUTH_VALIDATE_PATH` deixa de existir.

#### Scenario: Configuração completa

- **WHEN** `AUTH_HOST=https://api.exemplo.com` e `AUTH_LOGIN_PATH=/orq-auth/v1/oauth2/token`
- **THEN** os grants vão para `https://api.exemplo.com/orq-auth/v1/oauth2/token` e os provedores para `https://api.exemplo.com/orq-auth/v1/providers`

#### Scenario: Override por ambiente

- **WHEN** `AUTH_HOST` e/ou `AUTH_LOGIN_PATH` apontam para outro ambiente (QA, HMG)
- **THEN** as requisições de token e de provedores usam exatamente esses valores, sem nenhum fallback implícito

#### Scenario: Override do path de provedores

- **WHEN** `AUTH_PROVIDERS_PATH=/outro/providers` está definida
- **THEN** a consulta de provedores vai para `{AUTH_HOST}/outro/providers`, independentemente do `AUTH_LOGIN_PATH`

#### Scenario: Path de token fora do padrão sem override

- **WHEN** `AUTH_LOGIN_PATH=/token` e `AUTH_PROVIDERS_PATH` está ausente
- **THEN** o login falha antes de qualquer chamada de rede, nomeando `AUTH_PROVIDERS_PATH`

#### Scenario: Variável de endpoint não configurada

- **WHEN** `AUTH_HOST` (ou `AUTH_LOGIN_PATH`) está ausente ou vazio/em branco
- **THEN** o comando falha com erro antes de qualquer chamada de rede e exit code diferente de `0`

### Requirement: Logs e saídas no padrão existente, sem segredos

O `sen login` SHALL seguir os padrões atuais da aplicação: tratamento de requisições via infraestrutura HTTP compartilhada (retries, envelopes de erro), logs no padrão de observabilidade existente e saída Rich. Em todas as fases (escolha do provedor, navegador, troca do código, identidade, persistência, renovação, relato final e erros), nenhum fragmento de credencial, token de acesso, refresh token, `id_token`, código de autorização, `code_verifier`, `nonce` ou URL de autorização SHALL aparecer na saída padrão, saída de erro ou logs — inclusive em modo `--verbose`. A única exceção é a URL de autorização entregue ao callback do navegador, que vai para o stderr por desenho.

#### Scenario: Sucesso sem vazamento

- **WHEN** o login é executado com `--verbose` habilitado
- **THEN** nenhuma linha de saída ou de log contém credencial, token, refresh token, `id_token`, código, verifier ou nonce; os logs seguem o padrão de eventos nomeados de autenticação

#### Scenario: Erro sem vazamento

- **WHEN** o login falha em qualquer etapa (IdP, Auth API, broker, protocolo, persistência)
- **THEN** as mensagens de erro identificam a categoria e, no máximo, metadados seguros (status HTTP, etapa, nome do claim ou do campo, `description` do envelope), nunca valores de token ou de credencial

### Requirement: Arquivo `.sen` como configuração da CLI

A aplicação SHALL reconhecer um arquivo **`.sen`** na sintaxe dotenv, localizado no **diretório do pacote** (`PACKAGE_ROOT`), como arquivo de configuração do executável. O bloco de autenticação SHALL ser composto por `AUTH_HOST` e `AUTH_LOGIN_PATH` (obrigatórias, sem default ou fallback em código) e pelas opcionais `SEN_CREDENTIALS` (exigida só no fluxo `gateway_app`), `SEN_PROVIDER`, `AUTH_PROVIDERS_PATH`, `GATEWAY_CLIENT_ID` e `MANAGER_PROXY_URL`. Chaves desconhecidas SHALL ser ignoradas. A precedência SHALL ser: **variáveis de processo > `.sen` > `.env` da raiz do projeto**. A aplicação SHALL fornecer gabarito versionado `.sen.example` com comentários de uso e nenhum valor real; o `.sen` em si SHALL estar excluído do versionamento.

#### Scenario: Carga apenas com `.sen`

- **WHEN** o diretório do pacote contém `.sen` com `AUTH_HOST` e `AUTH_LOGIN_PATH` e não existe `.env` (nem variáveis de processo)
- **THEN** a CLI carrega as configurações a partir do `.sen` e o `sen login` conclui pelo provedor padrão

#### Scenario: Dev com SSO

- **WHEN** o `.sen` declara só `AUTH_HOST`, `AUTH_LOGIN_PATH` e `GATEWAY_CLIENT_ID`
- **THEN** `sen login` conclui pelo provedor padrão `browser`, sem exigir `SEN_CREDENTIALS`

#### Scenario: Esteira com App

- **WHEN** o processo tem `AUTH_HOST`, `AUTH_LOGIN_PATH`, `SEN_PROVIDER` (um provedor `gateway_app`) e `SEN_CREDENTIALS`, sem `.sen`
- **THEN** `sen login` conclui pela App, sem navegador

#### Scenario: Bloco de credenciais incompleto no `.sen`

- **WHEN** o arquivo `.sen` não declara `AUTH_HOST` ou `AUTH_LOGIN_PATH` e a chave também não existe como variável de processo ou no `.env`
- **THEN** o login falha com erro categorizado **antes de qualquer chamada de rede**, sem aplicar default ou fallback em código para a chave faltante

#### Scenario: Precedência sobre o `.env`

- **WHEN** `.env` e `.sen` definem a mesma chave com valores diferentes
- **THEN** o valor do `.sen` prevalece sobre o do `.env`

#### Scenario: Precedência do processo

- **WHEN** uma chave existe como variável de processo e também em `.sen`/`.env`
- **THEN** a variável de processo vence (allowlist de operadores de esteira intacto)

#### Scenario: Esteira sem `.sen` não quebra

- **WHEN** o processo de esteira roda apenas com variáveis de ambiente (sem `.sen`)
- **THEN** a ausência do `.sen` não gera erro nem warning fatal

#### Scenario: Chaves extras ignoradas

- **WHEN** o `.sen` contém chaves além das reconhecidas pelas `Settings` (inclusive `AUTH_VALIDATE_PATH`, que deixou de existir)
- **THEN** elas são ignoradas silenciosamente (`extra="ignore"`) e a aplicação inicia normalmente

#### Scenario: Gabarito sem segredo e trackeado

- **WHEN** o repositório é clonado
- **THEN** existe `.sen.example` versionado documentando as sete chaves com comentários e placeholders, e nenhum valor real em arquivo versionado

#### Scenario: `.sen` nunca entra no Git

- **WHEN** o dev cria um `.sen` com credencial real no diretório do pacote e executa `git status`
- **THEN** o arquivo não aparece (não rastreado nem modificado), inclusive em operações de add globais

### Requirement: Comando `sen whoami`

A CLI SHALL disponibilizar o comando `sen whoami`, que lê a sessão persistida pelo `sen login` e exibe os dados dela. O comando MUST NOT fazer chamada de rede e MUST NOT exigir o arquivo `.sen` nem as variáveis do bloco de autenticação. Ele SHALL ler a sessão na mesma pasta usada pelos demais comandos e aceitar `--output` / `-o` com `text` (padrão), `json` e `yaml`. Nenhuma saída MUST conter valor de token, refresh token, `tokenType` ou `expiresIn`. O documento estruturado SHALL ter `schema: apiops.sen-whoami/v1`, `authenticated`, `user.name`, `user.email`, `groups`, `provider.name`, `provider.type`, `broker`, `scope` (quando houver) e `expiresAt` em ISO-8601 UTC, sem `profile`.

#### Scenario: Sessão válida

- **WHEN** o usuário executa `sen whoami` com sessão válida
- **THEN** a CLI exibe usuário (nome e e-mail), grupos, provedor, broker, escopo (quando houver) e validade em UTC, e encerra com exit code `0`

#### Scenario: Modo estruturado

- **WHEN** o usuário executa `sen whoami -o json` com sessão válida
- **THEN** a saída é só o documento com os campos listados, nessa ordem, sem token e sem elementos visuais

#### Scenario: Sem sessão válida

- **WHEN** a sessão não existe, expirou ou não pode ser lida (inclusive formato anterior a este change)
- **THEN** a CLI informa "Nenhuma sessão válida: faça `sen login`." no modo `text`, ou emite `{schema, authenticated: false}` no modo estruturado, e encerra com exit code `1`

#### Scenario: Configuração ausente

- **WHEN** o usuário executa `sen whoami` sem `.sen` e sem as variáveis `AUTH_HOST` e `AUTH_LOGIN_PATH`
- **THEN** o comando lê a sessão normalmente, sem erro de configuração

## REMOVED Requirements

### Requirement: Sessão persistida em arquivo e legível por execuções posteriores

**Reason**: a sessão deixa de ter perfil e `adminAccessToken`; os cenários de super-admin e de sessão legada de super-admin não têm equivalente. O requirement "Sessão persistida em arquivo, com provedor e broker" (ADDED) assume o lugar, com os cenários que continuam valendo (local, convivência com o `.sen`, substituição, expiração, falha de escrita) e os novos campos.

**Migration**: arquivo gravado no formato anterior é tratado como ausente; o usuário refaz o `sen login`.

### Requirement: Validação por perfil do payload de login

**Reason**: a Auth API deixa de devolver `extra_info` com perfil, identidade e `admin_access_token`; a resposta do token segue a RFC 6749 e a identidade vem do broker (requirements "Escolha do provedor de login", "Login pelo navegador (OpenID Connect)", "Login pela App do gateway" e "Identidade e broker da sessão").

**Migration**: sessões gravadas com `profile` são tratadas como ausentes; o usuário refaz o `sen login`. Ambientes cuja Auth API ainda responde com `extra_info` continuam na versão anterior do `sen` até acompanharem o contrato rev3.
