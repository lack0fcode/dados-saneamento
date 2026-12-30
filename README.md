# Central de Dados de Esgoto e Atendimento

> **Aviso importante:** Este é um projeto de portfólio construído exclusivamente com **dados fictícios**, gerados de forma determinística (semente fixa), **sem vínculo com nenhuma concessionária** de saneamento.  
> A camada local `raw/` em arquivos Parquet representa um **Data Lake simplificado**, adotado para permitir execução local reproduzível sem custo de nuvem.

Central de dados ponta a ponta que integra cadastro de **Imóveis** e **Faturas** (ERP), **Chamados** (CRM), catálogo de **Serviços** e **Ordens de Serviço** (planilha Excel) e precipitação diária (**Open-Meteo**), com camada `raw` imutável em Parquet, transformação e validação em PostgreSQL (schemas `staging`, `dw` e `quality`), controle de acesso LGPD (`pbi_reader`), 11 consultas SQL de conferência dos KPIs, especificação completa para montagem do dashboard no Power BI e **app web local complementar** (`make web`) conectado em modo somente leitura via `pbi_reader`.

> Vocabulário de domínio em [`GLOSSARY.md`](./GLOSSARY.md) e decisões de arquitetura em [`docs/adr/`](./docs/adr/).

---

## Arquitetura

```mermaid
flowchart LR
  ERP["ERP (CSV: imóveis, faturas)"] --> RAW
  CRM["CRM (JSON: chamados)"] --> RAW
  OS["Planilha Excel (serviços, OS)"] --> RAW
  CHUVA["Open-Meteo (JSON / fixture)"] --> RAW
  RAW["raw/: Parquet (Data Lake simplificado)"] --> STG["staging: PostgreSQL"]
  STG --> DW["dw: modelo estrela"]
  STG --> REJ["quality: rejeitados e logs"]
  DW --> PBI["Power BI (Import via pbi_reader)"]
  REJ --> PBI
  DW --> WEB["App web local (FastAPI via pbi_reader)"]
  REJ --> WEB
```

### Principais decisões técnicas

- **Arquitetura em camadas ([ADR 0001](./docs/adr/0001-arquitetura.md)) e fontes reproduzíveis (`seed = 42`):** gera 12 meses de dados com ~800 **Imóveis** em 12 bairros e ~3.000 **Ordens de Serviço**, com correlação entre chuva, **Reclamações**, vazamentos e entupimentos, além de erros propositais das 4 classes tratadas: `duplicado`, `campo_obrigatorio`, `data_incoerente` e `chave_inexistente`.
- **Ordem de validação:** `dim_imovel → dim_servico → fato_fatura → fato_chamado → fato_ordem_servico → fato_chuva`. Cada registro inválido gera 1 linha em `quality.rejeitados`, mantendo `recebidos = aceitos + rejeitados` por **Fonte** e no consolidado.
- **Idempotência da camada `raw` e fronteira transacional ([ADR 0002](./docs/adr/0002-idempotencia-raw-e-transacoes.md)):** cada extração é salva em `raw/<fonte>/data_carga=YYYY-MM-DD/<hash>.parquet` (hash SHA-256 do conteúdo). Reexecuções com o mesmo conteúdo reaproveitam o arquivo sem duplicar; conteúdos novos no mesmo dia criam um novo arquivo sem sobrescrever o anterior. A **Carga** completa de `dw` e a gravação de `quality.rejeitados` ocorrem na **mesma transação**, enquanto `quality.log_cargas` e `quality.log_cargas_fontes` são persistidos em conexão separada para que um rollback registre a falha sem apagar os dados da última **Carga** com `status = sucesso`.
- **App web local complementar ([ADR 0003](./docs/adr/0003-app-web-complementar.md)):** interface `FastAPI` + `uvicorn` servida em loopback (`127.0.0.1:8000`), 100% Python/`uv` (sem Node.js) e 100% offline (`Chart.js` empacotado localmente), conectada exclusivamente em modo somente leitura via `pbi_reader` (`WebSettings`, sem credencial administrativa, `HMAC_SECRET_KEY` ou acesso a `raw/`/`staging`).
- **Consultas parametrizadas como fonte única de verdade ([ADR 0004](./docs/adr/0004-consultas-parametrizadas-como-fonte-unica.md)):** o app web executa diretamente os mesmos 11 arquivos de [`sql/kpis/`](./sql/kpis/) validados pelos testes e exibidos na aba **Verificação & Governança**, passando filtros opcionais via `set_config` / `current_setting` dentro da transação somente leitura.
- **Privacidade e LGPD:**
  - CPF bruto fica restrito à origem e ao `raw/`.
  - Na entrada do `staging`, o CPF é **pseudonimizado com HMAC-SHA256** usando a chave externa `HMAC_SECRET_KEY` (fora do repositório, via `.env`). Pseudonimização **não** é anonimização.
  - Nome, CPF (bruto ou pseudonimizado) e endereço completo **não** chegam ao `dw`; o endereço no `dw` é restrito ao `bairro`.
  - O usuário `pbi_reader` possui acesso **somente leitura** restrito aos schemas `dw` e `quality` (sem acesso a `staging`, `public` ou `raw/`).

### Regras de negócio dos KPIs

- **Ordens de Serviço** com status `cancelada` ficam fora dos KPIs operacionais (OS no prazo, tempo médio de atendimento, **Backlog** e **Reincidência**).
- **Imóveis** com status `inativo` permanecem no `dw` para preservar o histórico, mas ficam fora do denominador de imóveis ativos no KPI de **Reclamações** por mil imóveis.
- `dw.fato_fatura` é mantida como evidência técnica de integração do ERP (sem KPI no dashboard).
- `quality.rejeitados` é sempre consultada pelo `carga_id` da **última carga com `status = sucesso`**.

---

## Pré-requisitos

- **Docker** e **Docker Compose** (`docker compose`)
- **Python 3.11+** e **[`uv`](https://docs.astral.sh/uv/)**
- **`make`** *(opcional; os comandos equivalentes sem `make` também estão listados abaixo)*

A reprodução local completa — incluindo o app web — exige apenas Docker e `uv`: **não há necessidade de Node.js** nem etapa de build JavaScript, e a interface opera **100% offline** com `Chart.js` empacotado localmente em `src/saneamento/web/static/vendor/chart.umd.min.js`.

---

## Configuração do ambiente (`.env`)

1. Clone o repositório e crie o arquivo `.env` a partir de [`.env.example`](./.env.example):

```bash
git clone <url-do-repositorio>
cd dados-saneamento
cp .env.example .env
```

2. Gere uma chave HMAC própria (fora do repositório) e ajuste as senhas no `.env`:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Cole o valor gerado em `HMAC_SECRET_KEY` e defina senhas próprias em `POSTGRES_PASSWORD` e `PBI_READER_PASSWORD`. O arquivo `.env` está no `.gitignore` e nunca deve ser versionado.

3. Instale as dependências Python (opcional antes do primeiro comando, pois `uv run` sincroniza automaticamente):

```bash
uv sync
```

### Variáveis de ambiente (`.env.example`)

| Variável | Padrão | Descrição |
|---|---|---|
| `POSTGRES_HOST` | `localhost` | Host do PostgreSQL |
| `POSTGRES_PORT` | `5433` | Porta exposta localmente (mapeada para `5432` no container) |
| `POSTGRES_DB` | `saneamento` | Nome do banco de dados |
| `POSTGRES_USER` | `saneamento` | Usuário administrador usado pelo pipeline ETL |
| `POSTGRES_PASSWORD` | `saneamento_dev` | Senha do usuário administrador (troque no `.env`) |
| `PBI_READER_USER` | `pbi_reader` | Usuário somente leitura de BI (`dw` e `quality`) |
| `PBI_READER_PASSWORD` | `pbi_reader_dev` | Senha do usuário `pbi_reader` (troque no `.env`) |
| `HMAC_SECRET_KEY` | — *(placeholder no `.env.example`, sem default no código)* | **Obrigatória.** Chave secreta HMAC-SHA256 para pseudonimização do CPF no `staging` |
| `DATA_INPUT_DIR` | `data/input` | Diretório onde o gerador grava CSV/JSON/XLSX fictícios |
| `RAW_DIR` | `raw` | Diretório da camada `raw` (Parquet endereçado por hash) |
| `CHUVA_MODO` | `offline` | `offline` lê a fixture local; `api` consulta a API Open-Meteo |
| `CHUVA_FIXTURE_PATH` | `data/fixtures/open_meteo_chuva.json` | Fixture JSON local usada no modo `offline` |
| `OPEN_METEO_BASE_URL` | `https://archive-api.open-meteo.com/v1/archive` | Endpoint Archive da API Open-Meteo (`CHUVA_MODO=api`) |
| `OPEN_METEO_LATITUDE` | `-23.5505` | Latitude usada no modo `api` |
| `OPEN_METEO_LONGITUDE` | `-46.6333` | Longitude usada no modo `api` |
| `OPEN_METEO_TIMEZONE` | `America/Sao_Paulo` | Fuso horário usado no modo `api` |
| `WEB_HOST` | `127.0.0.1` | Endereço de bind do app web local (loopback por padrão) |
| `WEB_PORT` | `8000` | Porta HTTP do app web local (`http://127.0.0.1:8000`) |

---

## Execução do pipeline (`make run`)

Execute o pipeline completo com um único comando:

```bash
make run
```

*Equivalente sem `make` (ex.: Windows/PowerShell ou ambientes sem GNU Make):*

```bash
docker compose --env-file .env up -d --wait postgres
uv run python -m saneamento
```

O que acontece ao rodar `make run`:
1. Sobe o container PostgreSQL 16 (porta `127.0.0.1:5433` → `5432`) e aguarda ficar saudável.
2. Aplica [`sql/001_schema.sql`](./sql/001_schema.sql) e provisiona/atualiza o usuário `pbi_reader`.
3. Gera os arquivos fictícios reproduzíveis em `data/input/` (`imoveis.csv`, `faturas.csv`, `chamados.json`, `ordens_servico.xlsx`) e obtém os dados de chuva (fixture local em [`data/fixtures/open_meteo_chuva.json`](./data/fixtures/open_meteo_chuva.json) no modo padrão `offline`).
4. Grava os arquivos Parquet imutáveis em `raw/<fonte>/data_carga=YYYY-MM-DD/<hash>.parquet`.
5. Carrega `staging`, executa as transformações SQL na ordem correta para `dw` e `quality.rejeitados` (na mesma transação) e registra o resultado em `quality.log_cargas` e `quality.log_cargas_fontes`.
6. Imprime no terminal o resumo da carga com o `hash_raw` e as contagens `recebidos`, `aceitos` e `rejeitados` de cada fonte e no total.

Para testar a idempotência, basta executar `make run` uma segunda vez: os arquivos em `raw/` são reaproveitados pelo hash sem duplicação e o estado do `dw` e dos rejeitados permanece idêntico.

### Gerenciamento do banco local

```bash
make db-down              # para o container preservando o volume do banco
docker compose down -v    # para o container e remove os dados locais do banco
```

---

## App web local complementar (`make web`)

O app web local é um recurso **complementar** à especificação do Power BI em [`powerbi/especificacao_dashboard.md`](./powerbi/especificacao_dashboard.md) — **não** a substitui. Ele permite que qualquer pessoa em macOS, Linux ou Windows explore os KPIs, inspecione a qualidade das **Cargas** e verifique a conformidade LGPD diretamente contra o PostgreSQL, sem precisar montar o `.pbix`.

```bash
make web
```

*Equivalente sem `make` (ex.: Windows/PowerShell ou ambientes sem GNU Make):*

```bash
docker compose --env-file .env up -d --wait postgres
uv run python -m saneamento.web
```

Acesse **`http://127.0.0.1:8000`** no navegador (configurável por `WEB_HOST` e `WEB_PORT` no `.env`).

### Arquitetura, segurança e operação offline

- **Stack enxuta e offline ([ADR 0003](./docs/adr/0003-app-web-complementar.md)):** backend `FastAPI` servido por `uvicorn` com HTML, CSS e JavaScript nativos (sem Node.js e sem CDN externa). Os gráficos usam `Chart.js` empacotado localmente em `src/saneamento/web/static/vendor/chart.umd.min.js`.
- **Fronteira somente leitura (`pbi_reader`):** a aplicação usa `WebSettings` (sem `POSTGRES_USER`, `POSTGRES_PASSWORD`, `HMAC_SECRET_KEY` ou `RAW_DIR`) e abre todas as conexões com `pbi_reader` em transações `read_only = True`, acessando apenas os schemas `dw` e `quality`.
- **Fonte única de verdade SQL ([ADR 0004](./docs/adr/0004-consultas-parametrizadas-como-fonte-unica.md)):** cada visão executa exatamente os mesmos arquivos de [`sql/kpis/`](./sql/kpis/), passando filtros opcionais via `set_config` / `current_setting` sem interpolação de strings SQL.
- **Resiliência a banco vazio ou não inicializado:** se o PostgreSQL estiver indisponível, sem schemas ou sem nenhuma **Carga** com `status = sucesso`, as rotas respondem com HTTP 200 e estado estruturado (`banco_indisponivel`, `nao_inicializado` ou `sem_carga`), exibindo um banner amigável que orienta a executar `make run`, sem vazar credenciais.
- **Carregamento sob demanda e atualização:** apenas a aba ativa busca seus dados na API (ao abrir a página, só `/api/status`, `/api/filtros` e `/api/gerencial` são consultadas). O botão **"Atualizar dados"** invalida o cache das abas e recarrega o status, os metadados de filtro e a visão ativa após uma nova **Carga**.

### As 4 visões do app web

1. **Gerencial:** KPIs executivos (**OS** no prazo %, tempo médio de atendimento, **Backlog**, **Reincidência** % e **Reclamações** por mil **Imóveis** ativos), gráficos interativos (clique em barras de **Serviço** ou bairro para filtrar) e filtros de **Período**, bairro, categoria e **Serviço**. Respeita as regras de grão do modelo estrela (o **Backlog** não é recortado por **Período** e **Reclamações** não são filtradas por **Serviço**).
2. **Operacional:** vazamentos e entupimentos por bairro, listagem paginada e pesquisável de **Imóveis** com **Reincidência**, e série diária de **Chamados** (padrão em `reclamação`) vs. precipitação (mm). Compartilha **Período**, bairro e **Serviço** de forma bidirecional com **Gerencial** via URL (mantendo `categoria` exclusiva da **Gerencial** e `tipo_chamado` fora da URL).
3. **Qualidade:** totalmente **isolada** dos filtros analíticos do `dw` (**Período**, bairro, categoria e **Serviço** não ocultam **Cargas** nem zeram **Registros Rejeitados**). Exibe a taxa de rejeição por **Fonte** e consolidada (com conferência de `recebidos = aceitos + rejeitados`), gráfico por motivo e tabela paginada/pesquisável de **Registros Rejeitados** da última **Carga** com `status = sucesso` (filtráveis por **Fonte** e motivo), alerta de falha pós-sucesso ([ADR 0002](./docs/adr/0002-idempotencia-raw-e-transacoes.md)) e histórico completo de **Cargas**.
4. **Verificação & Governança:** auditoria LGPD ao vivo executada via catálogo do PostgreSQL como `pbi_reader`, saúde do modelo estrela e das invariantes por **Fonte**, evidência técnica de **Faturas** (`dw.fato_fatura`, mantida fora dos KPIs gerenciais do PRD) e visualizador com cópia das 11 consultas oficiais em `sql/kpis/`.

---

## Agendamento da carga (`cron` e `launchd` no macOS)

Para execuções periódicas sem depender de shell interativo, o repositório inclui um ponto de entrada único ([`scripts/run_scheduled.sh`](./scripts/run_scheduled.sh)) que resolve a raiz do repositório, completa o `PATH` com diretórios padrão (`docker`, `uv`, `make`), fecha a entrada padrão (`</dev/null`), reaproveita `make run`, grava um log próprio por execução em `logs/carga_YYYYMMDD_HHMMSS_<pid>.log` (diretório ignorado pelo `.gitignore` e configurável via `SANEAMENTO_LOG_DIR`) e propaga o código de saída.

### macOS (`launchd` — recomendado no macOS)

1. Copie o modelo [`scripts/com.dados-saneamento.carga.plist`](./scripts/com.dados-saneamento.carga.plist) para `~/Library/LaunchAgents/`, crie o diretório `logs/` e substitua `/caminho/para/dados-saneamento` pelo caminho absoluto do repositório:

```bash
mkdir -p logs ~/Library/LaunchAgents
cp scripts/com.dados-saneamento.carga.plist ~/Library/LaunchAgents/com.dados-saneamento.carga.plist
```

2. Valide a sintaxe do `.plist` com `plutil`:

```bash
plutil -lint ~/Library/LaunchAgents/com.dados-saneamento.carga.plist
```

3. Carregue, execute sob demanda, inspecione e remova o agente com `launchctl`:

```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.dados-saneamento.carga.plist
launchctl kickstart -k "gui/$(id -u)/com.dados-saneamento.carga"
launchctl print "gui/$(id -u)/com.dados-saneamento.carga"
launchctl bootout "gui/$(id -u)" ~/Library/LaunchAgents/com.dados-saneamento.carga.plist
```

> **Observações:** garanta que o arquivo `.env` esteja configurado na raiz do repositório (incluindo `HMAC_SECRET_KEY`) e que o Docker Desktop esteja em execução no horário agendado (`06:00`).

### macOS / Linux (`cron`)

1. Teste a execução manual do ponto de entrada e confira o log gerado:

```bash
./scripts/run_scheduled.sh
ls -lt logs/carga_*.log | head -n 1
```

2. Use o exemplo pronto em [`scripts/crontab.example`](./scripts/crontab.example) (carga diária às `06:00`), substituindo `/caminho/para/dados-saneamento` pelo caminho absoluto do repositório:

```cron
SHELL=/bin/bash
PATH=/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin

0 6 * * * "/caminho/para/dados-saneamento/scripts/run_scheduled.sh"
```

3. Instale com `crontab -e`, salve e confirme com `crontab -l`.

> **Observações:** garanta que o arquivo `.env` esteja configurado na raiz do repositório (incluindo `HMAC_SECRET_KEY`) e que o daemon do Docker esteja em execução no horário agendado.

### Logs e recuperação segura após falha

- Cada execução gera um arquivo único `logs/carga_YYYYMMDD_HHMMSS_<pid>.log` contendo `[INICIO]`, toda a saída (`stdout` e `stderr`) e `[FIM] <timestamp> status=sucesso|falha exit_code=<n>`. Execuções seguintes nunca sobrescrevem logs anteriores.
- No `launchd`, eventuais saídas do próprio agente (antes ou fora do script) são registradas em `logs/launchd_stdout.log` e `logs/launchd_stderr.log`.
- Em caso de falha no meio da carga, a transação de `dw` + `quality.rejeitados` sofre rollback e a falha é preservada em `quality.log_cargas` (consultável em [`sql/kpis/11_historico_cargas.sql`](./sql/kpis/11_historico_cargas.sql)).
- Ao reexecutar o script (manualmente ou no próximo agendamento) com as mesmas entradas no mesmo dia, os arquivos já gravados em `raw/<fonte>/data_carga=YYYY-MM-DD/` são reaproveitados pelo hash SHA-256; em um novo dia, uma nova partição diária é criada sem sobrescrever as anteriores. Em ambos os casos, o `dw` e os rejeitados da última carga com `status = sucesso` são restaurados sem duplicação.

---

## Testes e verificação de código (`make test` e `make check`)

```bash
make test
```

*Equivalente sem `make`:*

```bash
docker compose --env-file .env up -d --wait postgres
uv run pytest
```

A suíte de testes usa um banco isolado (`<POSTGRES_DB>_test`, ou `saneamento_test` com o padrão) e **não altera** os dados carregados em `saneamento`. Os testes validam:
- determinismo e regras do gerador de dados;
- imutabilidade e endereçamento por hash da camada `raw/`;
- pseudonimização HMAC-SHA256;
- tratamento das 4 classes de erro (`duplicado`, `campo_obrigatorio`, `data_incoerente`, `chave_inexistente`) e invariante `recebidos = aceitos + rejeitados`;
- rollback transacional em falha preservando `dw`, `quality.rejeitados` e o registro da falha em `quality.log_cargas`;
- isolamento LGPD do usuário `pbi_reader` (sem acesso a `staging`, `public` ou escrita em `dw`/`quality`);
- todas as 11 consultas SQL de conferência dos KPIs em [`sql/kpis/`](./sql/kpis/);
- app web complementar: resiliência a banco vazio/não inicializado, fronteira `pbi_reader`, paridade 1:1 com `sql/kpis/`, sincronização **Gerencial** ↔ **Operacional**, isolamento de **Qualidade** e validação integrada de todas as rotas e abas *(os harnesses JS opcionais de frontend são ignorados automaticamente caso `node` não esteja instalado)*.

Para rodar lint e checagem estática de tipos (`ruff` + `mypy`):

```bash
make check
```

---

## Conferência dos KPIs via SQL (`sql/kpis/`)

Todas as consultas abaixo são a **fonte única de verdade** tanto para conferência manual quanto para o app web ([ADR 0004](./docs/adr/0004-consultas-parametrizadas-como-fonte-unica.md)). Sem parâmetros definidos, retornam exatamente o resultado canônico; podem ser executadas diretamente pelo usuário somente leitura `pbi_reader`, sem precisar ter `psql` instalado na máquina host.

| Arquivo | KPI / História | Regra principal | Parâmetros opcionais (`current_setting`) |
|---|---|---|---|
| [`01_os_no_prazo_mensal.sql`](./sql/kpis/01_os_no_prazo_mensal.sql) | KPI 1 / História 1 | **OS** concluídas no prazo (horas corridas) ÷ **OS** concluídas por mês | `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria`, `saneamento.servico_id` |
| [`02_tempo_medio_atendimento_servico.sql`](./sql/kpis/02_tempo_medio_atendimento_servico.sql) | KPI 2 / História 2 | Média de horas corridas entre abertura e conclusão por **Serviço** | `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria`, `saneamento.servico_id`, `saneamento.incluir_consolidado` |
| [`03_backlog_ordens_servico.sql`](./sql/kpis/03_backlog_ordens_servico.sql) | KPI 3 | **OS** `aberta` ou `em_andamento` até a **Data de Referência** | `saneamento.data_referencia` (`'YYYY-MM-DD'`; padrão: `data_carga` da última **Carga** `sucesso` ou `CURRENT_DATE`), `saneamento.bairro`, `saneamento.categoria`, `saneamento.servico_id` |
| [`04_reincidencia.sql`](./sql/kpis/04_reincidencia.sql) | KPI 4 | **OS** não canceladas com outra do mesmo **Serviço** e **Imóvel** nos 30 dias anteriores | `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria`, `saneamento.servico_id` |
| [`05_imoveis_reincidencia.sql`](./sql/kpis/05_imoveis_reincidencia.sql) | História 4 | Listagem de **Imóveis** com **Reincidência** (exclui `cancelada`) | `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria`, `saneamento.servico_id` |
| [`06_reclamacoes_por_mil_imoveis.sql`](./sql/kpis/06_reclamacoes_por_mil_imoveis.sql) | KPI 5 | **Reclamações** ÷ **Imóveis** ativos × 1.000 por bairro | `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria` |
| [`07_taxa_rejeicao.sql`](./sql/kpis/07_taxa_rejeicao.sql) | KPI 6 | **Registros Rejeitados** ÷ recebidos por **Fonte** e no consolidado (última **Carga** `sucesso`) | `saneamento.fonte` |
| [`08_vazamentos_entupimentos_bairro.sql`](./sql/kpis/08_vazamentos_entupimentos_bairro.sql) | História 3 | Vazamentos e entupimentos por bairro (exclui `cancelada`) | `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria` |
| [`09_chamados_vs_chuva.sql`](./sql/kpis/09_chamados_vs_chuva.sql) | História 5 | Série diária de **Chamados** vs precipitação (mm) | `saneamento.tipo_chamado` (`'reclamação'`, `'solicitação'`, `'informação'` ou `'todos'`; padrão `'reclamação'`), `saneamento.data_inicio`, `saneamento.data_fim`, `saneamento.bairro`, `saneamento.categoria` |
| [`10_rejeitados_ultima_carga_sucesso.sql`](./sql/kpis/10_rejeitados_ultima_carga_sucesso.sql) | História 6 | **Registros Rejeitados** e motivos da última **Carga** com `status = sucesso` | `saneamento.fonte`, `saneamento.motivo` |
| [`11_historico_cargas.sql`](./sql/kpis/11_historico_cargas.sql) | História 7 | Histórico completo de **Cargas** (incluindo sucessos e falhas) | `saneamento.fonte` |

### Executar uma consulta específica como `pbi_reader`

*Bash / Zsh (em `sh` estrito, substitua `source .env` por `. ./.env`):*

```bash
set -a && source .env && set +a
docker compose --env-file .env exec -T -e PGPASSWORD="${PBI_READER_PASSWORD:-pbi_reader_dev}" postgres \
  psql -U "${PBI_READER_USER:-pbi_reader}" -d "${POSTGRES_DB:-saneamento}" -f - < sql/kpis/01_os_no_prazo_mensal.sql
```

*PowerShell (Windows):*

```powershell
Get-Content .env | Where-Object { $_ -match '=' -and $_ -notmatch '^\s*#' } | ForEach-Object {
  $k, $v = $_ -split '=', 2; Set-Item -Path "Env:$k" -Value $v
}
$pbiUser = if ($env:PBI_READER_USER) { $env:PBI_READER_USER } else { 'pbi_reader' }
$pbiPass = if ($env:PBI_READER_PASSWORD) { $env:PBI_READER_PASSWORD } else { 'pbi_reader_dev' }
$pgDb    = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { 'saneamento' }
Get-Content sql/kpis/01_os_no_prazo_mensal.sql -Raw |
  docker compose --env-file .env exec -T -e PGPASSWORD=$pbiPass postgres psql -U $pbiUser -d $pgDb -f -
```

### Executar todas as 11 consultas em sequência

```bash
set -a && source .env && set +a
for f in sql/kpis/*.sql; do
  echo "=== $f ==="
  docker compose --env-file .env exec -T -e PGPASSWORD="${PBI_READER_PASSWORD:-pbi_reader_dev}" postgres \
    psql -U "${PBI_READER_USER:-pbi_reader}" -d "${POSTGRES_DB:-saneamento}" -f - < "$f"
done
```

### Exemplos com parâmetros opcionais

Filtrar a data de referência do **Backlog** em `03_backlog_ordens_servico.sql`:

```bash
set -a && source .env && set +a
{ printf "SET saneamento.data_referencia = '2026-06-30';\n"; cat sql/kpis/03_backlog_ordens_servico.sql; } | \
  docker compose --env-file .env exec -T -e PGPASSWORD="${PBI_READER_PASSWORD:-pbi_reader_dev}" postgres \
    psql -U "${PBI_READER_USER:-pbi_reader}" -d "${POSTGRES_DB:-saneamento}" -f -
```

Alterar o filtro de tipo de **Chamado** em `09_chamados_vs_chuva.sql` (padrão é `'reclamação'`):

```bash
set -a && source .env && set +a
{ printf "SET saneamento.tipo_chamado = 'todos';\n"; cat sql/kpis/09_chamados_vs_chuva.sql; } | \
  docker compose --env-file .env exec -T -e PGPASSWORD="${PBI_READER_PASSWORD:-pbi_reader_dev}" postgres \
    psql -U "${PBI_READER_USER:-pbi_reader}" -d "${POSTGRES_DB:-saneamento}" -f -
```

---

## Dashboard Power BI (conexão via `pbi_reader`)

O projeto entrega a especificação completa para montagem do arquivo `.pbix` em Windows/VM no documento [`powerbi/especificacao_dashboard.md`](./powerbi/especificacao_dashboard.md):

- **Conexão:** PostgreSQL em modo **Import**, servidor `localhost:5433`, banco `saneamento`, usuário `pbi_reader` e senha `PBI_READER_PASSWORD` do `.env`. Como o [`docker-compose.yml`](./docker-compose.yml) expõe a porta apenas em loopback (`127.0.0.1:5433`), ao rodar o Power BI em uma VM Windows utilize encaminhamento de porta/túnel SSH (`ssh -L 5433:127.0.0.1:5433 <usuario>@<ip-do-host>`).
- **Schemas acessíveis:** `dw` (modelo estrela) e `quality` (rejeitados e logs).
- **3 páginas especificadas:**
  1. **Gerencial:** **OS** no prazo mensal, tempo médio por **Serviço**, **Backlog**, **Reincidência** e **Reclamações** por mil **Imóveis** ativos.
  2. **Operacional:** vazamentos e entupimentos por bairro, listagem de **Imóveis** com **Reincidência** e série diária de **Chamados** (padrão em `reclamação`) vs volume de chuva.
  3. **Qualidade:** taxa de rejeição por fonte e consolidado, rejeitados da última carga com `status = sucesso` e histórico completo de cargas (sucessos e falhas).

---

## Estrutura do repositório

```text
dados-saneamento/
├── .env.example                 # Template de variáveis de ambiente
├── GLOSSARY.md                  # Vocabulário canônico do domínio
├── Makefile                     # Atalhos: db-up, db-down, run, web, test, check
├── docker-compose.yml           # PostgreSQL 16 local (porta 5433)
├── pyproject.toml               # Dependências e configuração ruff/mypy/pytest
├── data/
│   └── fixtures/
│       └── open_meteo_chuva.json # Fixture offline da API Open-Meteo
├── docs/
│   └── adr/                     # Decisões arquiteturais (ADR 0001..0004)
├── powerbi/
│   └── especificacao_dashboard.md # Modelo estrela, DAX e layout das 3 páginas
├── scripts/
│   ├── com.dados-saneamento.carga.plist # LaunchAgent diário do launchd (macOS)
│   ├── crontab.example          # Exemplo de agendamento diário no cron (macOS/Linux)
│   └── run_scheduled.sh         # Ponto de entrada não-interativo (macOS/Linux)
├── sql/
│   ├── 001_schema.sql           # Schemas staging, dw e quality
│   ├── 002..007_transform_*.sql # Transformações SQL por entidade
│   └── kpis/
│       └── 01..11_*.sql         # Consultas SQL parametrizadas (fonte única)
├── src/saneamento/
│   ├── __main__.py              # Ponto de entrada (python -m saneamento)
│   ├── chuva.py                 # Cliente Open-Meteo e leitura de fixture offline
│   ├── config.py                # Carregamento tipado do .env (Settings e WebSettings)
│   ├── crypto.py                # Pseudonimização HMAC-SHA256 de CPF
│   ├── generator.py             # Gerador determinístico de dados fictícios
│   ├── pipeline.py              # Orquestração raw -> staging -> dw/quality
│   ├── raw.py                   # Escrita Parquet imutável endereçada por hash
│   ├── security.py              # Provisionamento LGPD do usuário pbi_reader
│   └── web/                     # App web complementar (FastAPI, pbi_reader)
│       ├── __main__.py          # Ponto de entrada (python -m saneamento.web)
│       ├── app.py               # Rotas FastAPI e arquivos estáticos
│       ├── db.py                # Conexão somente leitura e metadados de filtros
│       ├── kpi_runner.py        # Execução parametrizada de sql/kpis/ via set_config
│       ├── gerencial.py         # Serviço da visão Gerencial
│       ├── operacional.py       # Serviço da visão Operacional
│       ├── qualidade.py         # Serviço da visão Qualidade
│       ├── governanca.py        # Serviço da visão Verificação & Governança
│       ├── schemas.py           # Contratos Pydantic das respostas da API
│       └── static/              # HTML, CSS, módulos JS e vendor/chart.umd.min.js offline
└── tests/                       # Suíte de testes automatizados (pytest)
```
