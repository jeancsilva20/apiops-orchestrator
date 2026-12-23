# Clientes do pacote do `sen`

Cada arquivo `<cliente>.sen` desta pasta guarda os endereços de um cliente. O build recebe o nome do cliente e grava esse bloco no `.sen.example` do pacote, de onde o instalador cria o `.sen`.

```powershell
.\scripts\build-exe.ps1 -Client ecad
wsl bash scripts/build-linux.sh ecad
```

## Novo cliente

Crie `<cliente>.sen` (nome em minúsculas, com letras, números e hífen) no formato do `.sen`:

| Chave | Obrigatória | O que é |
|---|---|---|
| `AUTH_HOST` | Sim | Endereço do gateway que expõe a Orchestrator Auth API |
| `AUTH_LOGIN_PATH` | Sim | Caminho da rota de login nessa API |
| `AUTH_PROVIDERS_PATH` | Não | Caminho da rota de provedores, quando não for o do login com `/oauth2/token` trocado por `/providers` |
| `MANAGER_CLIENT_ID` | Não | `client_id` da App do canal (CLI) no gateway do cliente; vai no header `client_id` e não é segredo |
| `MANAGER_PROXY_URL` | Não | Reserva: broker https do Manager, usado só quando o login não informa um |

O arquivo não leva segredo: o build recusa um que defina `SEN_CREDENTIALS`. A credencial é pedida pelo instalador, na máquina de quem usa. O endereço do Manager não entra: os comandos usam o broker que o `sen login` grava na sessão.
