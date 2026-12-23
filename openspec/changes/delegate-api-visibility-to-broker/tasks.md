## 1. Specs

- [x] 1.1 Arquivar `use-manager-completeness-in-sen-list`, `rename-sen-completeness-flag` e `enforce-api-visibility` (23/12/2026)
- [x] 1.2 Deltas: `api-visibility` (REMOVED), `sen-list`, `sen-completeness`, `sen-validate`, `api-catalog`; spec do `add-sen-sync` ajustada no lugar

## 2. Código

- [x] 2.1 Remover `api_visibility.py`, `api_visibility_model.py`, `api_access_guard.py`, `InsufficientSessionError`; `OwnershipContext` em `api_catalog_model.py`; `contextUserLogins` fora
- [x] 2.2 Listing sem filtro nem sessão; `--offset` direto ao catálogo
- [x] 2.3 Completeness: consulta da API obrigatória para toda sessão, revisão em `revisions[]`
- [x] 2.4 Validate, diag draft e sync: `read_api`, `404` → não encontrada; serviços sem sessão; factories do `main.py`

## 3. Testes e documentação

- [x] 3.1 Testes removidos e ajustados; suíte unitária verde
- [x] 3.2 `docs/comandos-cli.md`, `docs/requisitos-ambiente-manager.md`, `migrate-auth-to-sso-broker` (D8, proposal, 2.5), `add-sen-sync`
- [ ] 3.3 Medir na MAG (tarefa 2.7 do change do SSO) o que o broker responde para API fora do alcance da sessão em cada comando
