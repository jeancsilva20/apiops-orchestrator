## ADDED Requirements

### Requirement: Comando `sen list api` (catálogo entregue pelo broker)

A CLI SHALL disponibilizar `sen list api` (substantivo no singular). O comando SHALL ler o catálogo do API Manager **em páginas de no máximo 25 APIs** e SHALL **parar de ler assim que a janela solicitada estiver preenchida** ou quando o catálogo terminar. A leitura NUNCA SHALL pedir o catálogo inteiro numa única requisição. Sem flags de janela (`caso desnudo`), o comando SHALL executar com `--limit 10 --offset 0` e exibir rodapé anunciando os padrões usados, nunca aplicando janela silenciosamente.

Quando a plataforma recusar uma página por tamanho de resposta (`413`), o comando SHALL repetir a mesma página com metade do tamanho (25 → 12 → 6 → 3 → 1) e SHALL manter o tamanho reduzido até o fim da leitura. Uma página de tamanho 1 ainda recusada SHALL encerrar o comando com a mensagem padrão de erro interno.

Uma API já recebida SHALL ser descartada se reaparecer em página posterior (deduplicação por id). Uma página não vazia sem nenhuma API nova SHALL interromper a leitura com a mensagem padrão de erro interno, em vez de seguir lendo indefinidamente.

O universo listado é o que o catálogo entrega à sessão: quem decide o que ela enxerga é o broker do Manager, e o comando MUST NOT filtrar APIs no cliente. O `--offset` solicitado SHALL ser aplicado diretamente na leitura do catálogo, sem ler as APIs anteriores a ele.

`sen list api --all` SHALL listar todas as APIs do catálogo, lendo o catálogo até o fim em páginas. `--all` SHALL ser mutuamente exclusiva com `--limit`, `--offset` e `--id`: a combinação SHALL falhar imediatamente com erro amigável, sem requisição, e `exit 1`.

#### Scenario: Listagem padrão (desnudo)

- **WHEN** o usuário executa `sen list api` sem flags, com configuração válida
- **THEN** o catálogo é lido em páginas de até 25 APIs só até reunir 10 APIs (ou o catálogo acabar), a grade exibe até 10 itens ordenados por `id` crescente começando do primeiro, o rodapé `usando padrões: --limit 10 --offset 0 · detalhes: sen list api --help` é exibido, e o exit code é `0`

#### Scenario: Leitura para ao preencher a janela

- **WHEN** o usuário executa `sen list api --limit 5` e a primeira página já contém 5 ou mais APIs
- **THEN** apenas uma requisição de listagem é feita

#### Scenario: Janela explícita

- **WHEN** o usuário executa `sen list api --offset 90 --limit 5`
- **THEN** a grade exibe a janela exata indicada sobre o catálogo entregue à sessão (ordenação `id` asc), com rodapé informativo da janela efetiva, e o exit code é `0`

#### Scenario: Offset além do total

- **WHEN** `--offset` supera a quantidade total de APIs do catálogo
- **THEN** o comando exibe grade vazia e encerra com exit code `0`

#### Scenario: Catálogo maior que o limite de resposta da plataforma

- **WHEN** o catálogo tem APIs suficientes para que a resposta única ultrapasse o limite de tamanho do gateway
- **THEN** a listagem conclui normalmente, porque nenhuma requisição pede mais que uma página

#### Scenario: Página recusada por tamanho

- **WHEN** a plataforma responde `413` para uma página de 25 APIs
- **THEN** o comando repete a mesma posição com 12 APIs, segue com 12 nas páginas seguintes e conclui normalmente se a plataforma aceitar

#### Scenario: Página de 1 ainda recusada por tamanho

- **WHEN** a plataforma responde `413` mesmo para uma página de 1 API
- **THEN** o comando exibe a mensagem padrão de erro interno e encerra com `exit 1`, sem omitir a API silenciosamente

#### Scenario: Plataforma ignora o deslocamento

- **WHEN** uma página não vazia devolve apenas APIs já recebidas em páginas anteriores
- **THEN** a leitura é interrompida e o comando exibe a mensagem padrão de erro interno com `exit 1`

#### Scenario: Offset enviado ao servidor

- **WHEN** o usuário executa `sen list api --offset 50 --limit 10`
- **THEN** a leitura começa na posição 50 do catálogo, sem ler as 50 APIs anteriores

#### Scenario: Listar tudo

- **WHEN** o usuário executa `sen list api --all`
- **THEN** o catálogo é lido em páginas até o fim e a grade exibe todas as APIs que o catálogo entrega à sessão, ordenadas por `id` crescente, com exit code `0`

#### Scenario: `--all` combinado com janela ou drill-down

- **WHEN** o usuário executa `sen list api --all` junto com `--limit`, `--offset` ou `--id`
- **THEN** o comando falha imediatamente com erro amigável sobre a exclusividade, sem realizar requisição, e exit code `1`

#### Scenario: Limit inválido

- **WHEN** `--limit` recebe valor igual ou inferior a zero
- **THEN** o comando falha com erro amigável (sem stacktrace) e exit code `1`, sem realizar requisição

#### Scenario: Offset inválido

- **WHEN** `--offset` recebe valor negativo
- **THEN** o comando falha com erro amigável (sem stacktrace) e exit code `1`, sem realizar requisição — simétrico ao `--limit ≤ 0`; `--offset 0` permanece válido (início da página)

#### Scenario: Plataforma não retorna APIs

- **WHEN** o endpoint de listagem responde com coleção vazia
- **THEN** o comando informa ausência de APIs (mensagem padrão "No APIs found.") e encerra com `exit code 0`

## MODIFIED Requirements

### Requirement: Busca `--query` delegada ao Manager

`sen list api --query <texto>` SHALL delegar a busca ao Manager, restringindo o catálogo lido às APIs cujo **nome ou descrição** casam com o texto. O casamento de caixa e acentuação segue o comportamento da plataforma. A busca e a visibilidade são decididas no servidor; o comando MUST NOT filtrar no cliente. A flag SHALL ser **mutuamente exclusiva** com `--id` (erro imediato sem requisição). A janela `--limit`/`--offset` SHALL aplicar-se **após** a busca. Quando a busca não produz resultados, SHALL exibir dica útil e encerrar `0`.

#### Scenario: Busca por termo do nome

- **WHEN** o usuário executa `sen list api --query pagamentos` e o catálogo entrega à sessão uma API cujo nome ou descrição contém `pagamentos`
- **THEN** a API aparece na grade respeitando a janela aplicada

#### Scenario: Busca com acentuação invertida

- **WHEN** o usuário executa `sen list api --query autenticacao` e existe API cujo nome/descrição contém `Autenticação`
- **THEN** a CLI não aplica casamento próprio de acento ou caixa sobre o resultado: a API aparece se, e somente se, a plataforma a devolver para o termo informado

#### Scenario: Busca combinada com `--id`

- **WHEN** o usuário executa `sen list api --query auth --id 400`
- **THEN** o comando falha imediatamente com erro amigável sobre a exclusividade, sem realizar requisição, e exit code `1`

#### Scenario: Busca sem resultados

- **WHEN** o texto de `--query` não casa com nenhuma API
- **THEN** o comando informa que não encontrou resultados com dica (revisar o termo), sem erro e sem stacktrace

### Requirement: Drill-down por `--id` com revisões opcionais (fonte = catálogo)

`sen list api --id <api_id>` SHALL exibir cabeçalho de 1 linha da API; com `--revisions` (atalho `-r`), SHALL compor a grade de revisões (**REV # · REV ID · STAGE · ENVS · COMPLETE**). As revisões, os ambientes e o vínculo de workflow vêm do **catálogo (api-finder) via `customSearch=(apiId:{id})`**, 1 chamada para todo o drill-down: o frame traz inline `revisions[]` (id, revisionNumber), `environments[]` ({name, apiRevision}) e `wokflow[]`. Quem decide se a API existe para a sessão é o broker do Manager: o comando MUST NOT aplicar regra de visibilidade própria. A célula COMPLETE SHALL vir de `GET /api-manager/api/v3/revisions/{id}/completeness` (`completenessScore`), uma chamada por revisão exibida, com no máximo 8 chamadas simultâneas; o bloco `completeness[]` do frame do catálogo MUST NOT ser usado (está defasado em relação ao Manager — sondagem de 21/10/2026). A coluna LAST REV (do cabeçalho e da listagem) SHALL exibir o **número** da revisão, traduzido pelo próprio `revisions[]` local (o `lastRevision` do frame é o ID); **sem número resolvível, SHALL renderizar `-`** (nunca o ID). O nome do STAGE resolve via catálogo de workflows de governance **cacheado por execução** (uma chamada por workflow distinto, nunca por linha). Quando o nome do stage não puder ser resolvido, SHALL exibir o id do workflow como degradação. Quando a leitura de completeness de uma revisão falhar (recusa ou indisponibilidade do Manager), a célula SHALL renderizar `-`, as demais linhas SHALL seguir normalmente e o comando SHALL encerrar com exit `0`; no formato texto, a grade SHALL terminar com uma nota indicando quantas revisões ficaram sem completeness e apontando `sen completeness --id X --revision <REV ID>`; em `json`/`yaml`, o campo `completeness_score` SHALL vir `null` e nenhuma nota é impressa. Enquanto as leituras de completeness estiverem em curso, o formato texto SHALL exibir feedback de espera (indicador transitório em terminal; uma linha única fora de terminal); `json`/`yaml` MUST NOT imprimir feedback. A coluna LIFE CYCLE está **aposentada da listagem** (fonte entrega `null` — retorno do detail a mantém dormante, reativa quando a plataforma expor `apiLifeCycle`).

Células CREATED/LAST DEPLOY **não existem no frame do catálogo** (sondas r9: `revisions[]` sem creationDate nem histórico de deploys) e por isso NÃO integram a grade — evolução aguarda a plataforma expor esses dados na mesma fonte.

`-r` sem `--id` SHALL falhar imediatamente (erro educativo, pré-rede, exit 1).

#### Scenario: Drill-down com revisões

- **WHEN** o usuário executa `sen list api --id 400 --revisions` para API com revisões válidas
- **THEN** a grade exibe REV # · REV ID · STAGE (nome) · ENVS · COMPLETE (percentual), com 1 chamada ao catálogo + no máximo 1 chamada por workflow distinto (cache válido dentro da mesma execução) + 1 chamada a `/revisions/{id}/completeness` por revisão exibida

#### Scenario: COMPLETE igual ao sen completeness

- **WHEN** o catálogo informa `completeness[]` com `{score: 66.8, apiRevision: 28541}` e `GET /revisions/28541/completeness` responde `completenessScore: 75.8`
- **THEN** a célula COMPLETE da revisão 28541 exibe `76%`, o mesmo valor que `sen completeness --id 68 --revision 28541` exibe

#### Scenario: Falha no completeness de uma revisão

- **WHEN** `GET /revisions/{id}/completeness` falha (4xx ou indisponibilidade) para uma das revisões e responde para as demais
- **THEN** a célula COMPLETE dessa revisão exibe `-`, as demais exibem o percentual, a grade termina com a nota de revisões sem completeness e o exit code é `0`

#### Scenario: Falha no completeness em saída estruturada

- **WHEN** a mesma falha ocorre com `-o json`
- **THEN** a linha da revisão traz `completeness_score: null` e o stdout contém apenas o documento JSON

#### Scenario: API inexistente ou inacessível

- **WHEN** o catálogo não devolve a API do `--id` (inexistente ou fora do que o broker entrega à sessão)
- **THEN** o comando falha com mensagem humana "API X não encontrada ou sem permissão de acesso." (sem corpo cru JSON) e exit code `1`, sem chamar o catálogo de workflows nem a rota de completeness

#### Scenario: Revisões sem `--id`

- **WHEN** `--revisions/-r` é usado sem `--id`
- **THEN** o comando falha com erro educativo apontando o vínculo com `--id` e o sub-help, sem realizar requisição, e exit code `1`

## REMOVED Requirements

### Requirement: Comando `sen list api`

**Reason**: o cenário "Super admin com offset" não tem equivalente: a sessão não tem perfil, e o `--offset` vai direto ao catálogo para toda sessão. O requirement "Comando `sen list api` (catálogo entregue pelo broker)" (ADDED) assume o lugar com os demais cenários, o offset para todos e o cenário "Plataforma não retorna APIs", vindo de "Filtragem de visibilidade client-side".

**Migration**: nenhuma para o usuário.

### Requirement: Filtragem de visibilidade client-side

**Reason**: a premissa ("o token das chamadas administrativas é de super admin e compartilhado, então só o cliente conhece o perfil do usuário logado") deixou de valer: o token é do usuário e o broker do Manager decide a visibilidade. Sai também o bloqueio de sessão sem grupos: o que a sessão enxerga é o que o broker entrega. O cenário "Plataforma não retorna APIs" passa para "Comando `sen list api`".

**Migration**: nenhuma para o usuário; a janela `--limit`/`--offset` passa a incidir diretamente sobre o catálogo.
