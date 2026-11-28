# Servidores Executivo Federal - Aplicação Full Stack

Aplicação full stack que consulta uma base de dados de servidores ativos e aposentados do Poder Executivo Federal (dados.gov.br), rodando com Docker Compose.

## Stack

- **db-server**: PostgreSQL (contêiner)
- **backend**: Python + Flask + WSGI Gunicorn (API REST, contêiner)
- **frontend**: HTML/CSS/JS (consumo da API, contêiner)

## Execução

```bash
docker compose up --build
```

### Configuração do PostgreSQL

O backend lê `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASS`, `DB_PORT` e
`DB_SSLMODE` do ambiente ou do arquivo `.env` local. No Compose, os padrões
continuam apontando para o PostgreSQL local (`db`) sem exigir SSL. Para usar o
Neon, configure as variáveis com os dados do projeto e defina `DB_SSLMODE=require`.
No painel do Neon, use **Connect** e selecione o branch, o banco `neondb` e o
usuário para consultar host, usuário, banco e porta; mantenha a senha apenas no
`.env` local ou no painel seguro do serviço de hospedagem.

Não envie `.env` ao Git nem compartilhe a senha ou a URL completa de conexão.

### Deploy no Render

Crie um **Web Service** ligado ao repositório `Ubaldo11/trabalho-sist.-internet-2`
e selecione a branch `deploy/alessandro`. Use o runtime **Docker**, deixe a raiz
do projeto como diretório raiz e informe `backend/Dockerfile` como Dockerfile.
O comando de inicialização já respeita a variável `PORT` do Render; localmente,
o Compose mantém a porta interna `5000`.

No painel do serviço, configure as variáveis de ambiente usando os valores do
Neon, sem colocá-los no Git:

| Variável | Valor |
|---|---|
| `DB_HOST` | Host do banco Neon |
| `DB_NAME` | `neondb` |
| `DB_USER` | Usuário do banco Neon |
| `DB_PASS` | Senha do banco Neon (marcar como secreta) |
| `DB_PORT` | Porta informada pelo Neon |
| `DB_SSLMODE` | `require` |

Use `/` como caminho de health check. Após o primeiro deploy, teste a página
inicial e os endpoints `/api/servidores` e `/api/servidores-aposentados`.
Esses endpoints retornam os campos publicados pelas fontes oficiais, incluindo
o CPF incompleto presente nos dados de origem.

Fontes oficiais: [Carreiras e cargos](https://dados.gov.br/dados/conjuntos-dados/gestao-de-pessoas-executivo-federal---carreiras--cargos)
e [Aposentados](https://dados.gov.br/dados/conjuntos-dados/gestao-de-pessoas-executivo-federal--aposentados).

Serviços:

| Serviço | URL |
|---|---|
| Frontend | http://localhost:8080 |
| Backend (API) | http://localhost:5000 |
| PostgreSQL | localhost:5432 |

## Dados

Os arquivos grandes da pasta `data/` foram disponibilizados separadamente por
Google Drive e nao sao versionados no Git nem incluidos no ZIP:

https://drive.google.com/file/d/1-phQiJv6KdShJOqa7TG_WBu5JFYzv1fK/view?usp=drive_link

Quando necessario, baixar os dados e posiciona-los conforme a documentacao em
`docs/FONTE_DADOS.txt`.

### Importação controlada no Neon

`backend/import_neon_data.py` valida os arquivos sem gravar no banco por padrão.
Os arquivos de entrada devem permanecer fora do clone e são montados somente
para leitura. Para executar, a partir da raiz do projeto:

```bash
docker compose --env-file .env build web
docker compose --env-file .env run --rm --no-deps \
  -v "$PWD/../db:/input:ro" \
  --entrypoint python web backend/import_neon_data.py \
  --active-file /input/CARREIRA_082026.txt \
  --retired-file /input/APOSENTADOS_052026_FULL.csv
```

O comando acima é apenas a pré-validação. A opção `--apply` é necessária para
gravar e só funciona quando as duas tabelas de destino estão vazias. O
importador exige SSL, confere as contagens revisadas, usa uma única transação e
não imprime valores das linhas. Não coloque os arquivos de dados no Git ou na
imagem Docker.

Na carga validada em 28/11/2026, foram inseridos 1.092.160 servidores ativos
com UF válida e nome preenchido, e 398.926 aposentados de largura regular.
Nos aposentados, UF foi armazenada como `NULL`; registros com UF inválida,
nome vazio, largura irregular, aspas malformadas ou texto acima dos limites do
esquema foram excluídos. Um registro regular teve data e valor inválidos
armazenados como `NULL`.

## Equipe

- Alessandro Goldas da Cruz (166600) - Gerente
- Daniel Ubaldo (166688)
- Jadson Henrique (155483)
- Matheus Siqueira (129870)
