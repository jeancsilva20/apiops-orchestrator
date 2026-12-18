# migrate-auth-to-sso-broker

Migra a autenticação do `sen` para o modelo da Orchestrator Auth API (399) e do broker do Manager (409), contrato rev3: o `sen login` escolhe um provedor publicado pela Auth API e entra pelo navegador (SSO, OpenID Connect) ou pela App do gateway (Basic); a identidade vem do `GET /me` do broker; todos os comandos falam com o Manager pelo broker, com o token do próprio usuário, e quem autoriza é o gateway.

Saem o login por credencial com `extra_info`, o perfil `super-admin`, a rota `/validation` e o guard local de acesso (time APIOps, scope `write`, "só a esteira publica").

A branch `feat/oidc-login` serve só como referência de código; o desenho deste change segue a arquitetura hexagonal do repositório e não prende nenhum caso de uso à CLI.
