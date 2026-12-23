# delegate-api-visibility-to-broker

Retira a regra local de visibilidade de API (capability `api-visibility` e seus requisitos em `sen-list`, `sen-completeness`, `sen-validate` e `sen-sync`): com os comandos passando pelo broker do Manager, quem filtra o que a sessão enxerga é o gateway. Change dependente de `migrate-auth-to-sso-broker` (decisão P3, opção A, 18/12/2026), aplicado na fase 2 daquele change em 23/12/2026, depois de arquivar `enforce-api-visibility`.
