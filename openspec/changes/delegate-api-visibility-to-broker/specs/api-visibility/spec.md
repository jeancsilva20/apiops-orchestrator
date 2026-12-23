## REMOVED Requirements

### Requirement: Single visibility rule for the session

**Reason**: quem decide o que a sessão enxerga é o broker do Manager, com o token do próprio usuário (P3 do `migrate-auth-to-sso-broker`). Uma regra no cliente não protege nada e pode divergir do broker.

**Migration**: nenhuma para o usuário; a API fora do alcance da sessão passa a ser o que o broker responder.

### Requirement: Super admin sees every API

**Reason**: a sessão não tem mais perfil de super admin.

**Migration**: nenhuma.

### Requirement: Both platform sources yield the same visibility

**Reason**: o `sen` não lê mais a visibilidade de nenhuma fonte para decidir.

**Migration**: os campos de contexto do catálogo seguem exibidos; `contextUserLogins` sai do modelo.

### Requirement: Invisible API answers like a missing one

**Reason**: a verificação deixa de ser do cliente. O que fica, por comando, está nas specs `sen-list`, `sen-completeness`, `sen-validate` e `sen-sync`: `404` e catálogo vazio respondem "API X não encontrada ou sem permissão de acesso.".

**Migration**: nenhuma.
