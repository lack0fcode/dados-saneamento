# Especificação do Dashboard Power BI — Central de Dados de Esgoto e Atendimento

> **Aviso de dados fictícios:** Todos os registros consumidos por este modelo são **fictícios**, gerados de forma determinística para fins de portfólio, sem vínculo com nenhuma concessionária de saneamento.

Este documento contém tudo o que é necessário para montar o arquivo `.pbix` no **Power BI Desktop** (Windows/VM), em modo **Import**, conectado diretamente ao PostgreSQL pelo usuário somente leitura `pbi_reader` e alinhado 1:1 às consultas de conferência em [`sql/kpis/`](../sql/kpis/).

---

## 1. Objetivo, Escopo e Conformidade LGPD

- **Modo de conectividade:** **Import** (carga completa agendada/manual no Power BI Desktop), suficiente para o volume local e mais performático que DirectQuery.
- **Usuário de banco:** `pbi_reader` (somente leitura nos schemas `dw` e `quality`, sem acesso a `staging` nem a `raw/`).
- **Escopo das tabelas fato:**
  - `fato_ordem_servico`, `fato_chamado` e `fato_chuva` alimentam os KPIs e análises das páginas **Gerencial** e **Operacional**.
  - `fato_fatura` permanece no `dw` como evidência técnica de integração do ERP (sem KPI no dashboard; importação opcional).
  - `log_cargas`, `log_cargas_fontes` e `rejeitados` alimentam a página **Qualidade**.

### Checklist de Conformidade LGPD (História 9)

- [ ] Nenhuma coluna de **nome** (`nome_titular`, `nome_solicitante`) existe no `dw` ou é importada para o modelo.
- [ ] Nenhuma coluna de **CPF** (bruto ou pseudonimizado com HMAC) existe no `dw` ou é importada para o modelo.
- [ ] Nenhum **endereço completo** existe no `dw` ou é exibido nos visuais; o endereço é restrito ao `bairro`.
- [ ] O grão analítico de pessoas/unidades no `dw` é o **Imóvel** (`imovel_id`).
- [ ] Os registros em `quality.rejeitados` expõem apenas identificador do registro, fonte, motivo e detalhe técnico, sem dados pessoais.
- [ ] O Power BI conecta exclusivamente com `pbi_reader` (nunca com o usuário administrador `saneamento`).

---

## 2. Conexão no Power BI Desktop (PostgreSQL — Modo Import)

1. No Power BI Desktop, acesse **Obter Dados → Mais... → Banco de dados → Banco de dados PostgreSQL**.
2. Preencha os parâmetros de conexão:
   - **Servidor:** `localhost:5433` (ou o valor de `POSTGRES_PORT` no `.env`).
     - *Acesso a partir de VM Windows:* o [`docker-compose.yml`](../docker-compose.yml) expõe a porta exclusivamente em loopback (`127.0.0.1:${POSTGRES_PORT:-5433}:5432`). Para conectar uma VM Windows ao PostgreSQL do host, configure um **encaminhamento de porta/túnel SSH** (`ssh -L 5433:127.0.0.1:5433 <usuario>@<ip-do-host>` e mantenha `localhost:5433` no Power BI) ou ajuste temporariamente o mapeamento de porta no `docker-compose.yml` apenas em rede local confiável.
   - **Banco de dados:** `saneamento` (ou o valor de `POSTGRES_DB` no `.env`).
   - **Modo de Conectividade de Dados:** **Importar**.
3. Na tela de credenciais, selecione **Banco de dados**:
   - **Nome de usuário:** `pbi_reader` (valor de `PBI_READER_USER` no `.env`).
   - **Senha:** valor de `PBI_READER_PASSWORD` no `.env`.
4. Caso o Power BI solicite certificado SSL no ambiente local de desenvolvimento, vá em **Arquivo → Opções e configurações → Configurações da fonte de dados → Editar permissões** e desmarque **Criptografar conexões**.
5. No **Navegador**, confirme que apenas os schemas `dw` e `quality` aparecem visíveis (`staging` não deve estar acessível). Selecione as tabelas da Seção 3 e clique em **Transformar Dados**.
6. *(Opcional recomendado)* No Power Query, renomeie as consultas removendo o prefixo do schema para manter as fórmulas DAX idênticas a este documento:

| Tabela no PostgreSQL | Nome lógico no modelo Power BI | Importação |
|---|---|---|
| `dw.dim_data` | `dim_data` | Obrigatória |
| `dw.dim_imovel` | `dim_imovel` | Obrigatória |
| `dw.dim_servico` | `dim_servico` | Obrigatória |
| `dw.fato_ordem_servico` | `fato_ordem_servico` | Obrigatória |
| `dw.fato_chamado` | `fato_chamado` | Obrigatória |
| `dw.fato_chuva` | `fato_chuva` | Obrigatória |
| `dw.fato_fatura` | `fato_fatura` | Opcional (evidência técnica ERP) |
| `quality.log_cargas` | `log_cargas` | Obrigatória |
| `quality.log_cargas_fontes` | `log_cargas_fontes` | Obrigatória |
| `quality.rejeitados` | `rejeitados` | Obrigatória |

> **Observação:** Em `log_cargas_fontes`, a coluna `caminho_raw` é apenas um metadado de auditoria do arquivo Parquet no Data Lake simplificado; o Power BI não lê arquivos em `raw/`.

---

## 3. Tabelas do Modelo e Configurações de Colunas

### 3.1 Schema `dw`

#### `dim_data` (Tabela de Calendário)
Colunas: `data_sk`, `data`, `ano`, `mes`, `nome_mes`, `trimestre`, `dia`, `dia_semana`, `nome_dia_semana`, `ano_mes`, `eh_fim_de_semana`.

Configurações obrigatórias no Power BI:
- Marcar como **Tabela de datas** usando a coluna `dim_data[data]` (tipo **Data**).
- **Classificar `nome_mes` por coluna:** `mes` (evita ordenação alfabética).
- **Classificar `nome_dia_semana` por coluna:** `dia_semana`.
- Confirmar `ano_mes` como **Texto** (`YYYY-MM`), garantindo ordenação cronológica correta no eixo X.
- Ocultar `data_sk` da exibição de relatório após criar os relacionamentos.

#### `dim_imovel`
Colunas: `imovel_sk`, `imovel_id`, `bairro`, `categoria`, `status`, `data_cadastro`, `data_cadastro_sk`, `data_inativacao`.

- Valores de `categoria`: `residencial`, `comercial`, `industrial`, `publico`.
- Valores de `status`: `ativo`, `inativo`.
- **Regra de negócio:** Imóveis `inativo` permanecem no modelo para preservar o histórico de **Ordens de Serviço** e **Chamados**, mas ficam fora do denominador de imóveis ativos no KPI 5.
- Ocultar `imovel_sk` e `data_cadastro_sk`.

#### `dim_servico`
Colunas: `servico_sk`, `servico_id`, `nome`, `prazo_horas`.

- `prazo_horas`: número inteiro (horas corridas de prazo padrão do **Serviço**).
- Ocultar `servico_sk`.

#### `fato_ordem_servico`
Colunas: `ordem_servico_sk`, `ordem_servico_id`, `imovel_sk`, `servico_sk`, `chamado_sk`, `status`, `data_abertura`, `data_abertura_sk`, `data_conclusao`, `data_conclusao_sk`.

- Valores de `status`: `aberta`, `em_andamento`, `concluida`, `cancelada`.
- **Tipos obrigatórios:** `data_abertura` e `data_conclusao` como **Data/Hora** (`DATETIME`), preservando precisão de horas, minutos e segundos.
- Ocultar `ordem_servico_sk`, `imovel_sk`, `servico_sk`, `chamado_sk`, `data_abertura_sk`, `data_conclusao_sk`.

#### `fato_chamado`
Colunas: `chamado_sk`, `chamado_id`, `imovel_sk`, `data_abertura`, `data_abertura_sk`, `data_encerramento`, `data_encerramento_sk`, `tipo`, `canal`, `motivo_contato`, `status`.

- Valores de `tipo`: `reclamação`, `solicitação`, `informação`.
- Valores de `canal`: `telefone`, `whatsapp`, `app`, `portal`, `presencial`.
- Valores de `status`: `aberto`, `encerrado`.
- **Tipos obrigatórios:** `data_abertura` e `data_encerramento` como **Data**.
- Ocultar `chamado_sk`, `imovel_sk`, `data_abertura_sk`, `data_encerramento_sk`.

#### `fato_chuva`
Colunas: `chuva_sk`, `data_sk`, `data`, `precipitacao_mm`, `chuva_mm`, `horas_precipitacao`.

- **Tipos obrigatórios:** `data` como **Data**; `precipitacao_mm`, `chuva_mm` e `horas_precipitacao` como **Número decimal**.
- Ocultar `chuva_sk` e `data_sk`.

#### `fato_fatura` *(Opcional — evidência técnica do ERP)*
Colunas: `fatura_sk`, `fatura_id`, `imovel_sk`, `mes_referencia`, `mes_referencia_sk`, `data_emissao`, `data_emissao_sk`, `data_vencimento`, `data_vencimento_sk`, `data_pagamento`, `data_pagamento_sk`, `volume_faturado_m3`, `valor_fatura`, `status_pagamento`.

- Sem KPI no dashboard; se importada, ocultar todas as colunas `*_sk` e configurar `volume_faturado_m3` e `valor_fatura` como **Número decimal**.

### 3.2 Schema `quality`

#### `log_cargas`
Colunas: `carga_id`, `data_carga`, `iniciada_em`, `finalizada_em`, `status`, `mensagem_erro`.

- Valores de `status`: `em_andamento`, `sucesso`, `falha`.
- **Tipos obrigatórios:** `data_carga` como **Data**; `iniciada_em` e `finalizada_em` como **Data/Hora**.

#### `log_cargas_fontes`
Colunas: `id`, `carga_id`, `fonte`, `hash_raw`, `caminho_raw`, `recebidos`, `aceitos`, `rejeitados`.

- Fontes esperadas: `imoveis`, `servicos`, `faturas`, `chamados`, `ordens_servico`, `chuva`.
- **Tipos obrigatórios:** `recebidos`, `aceitos`, `rejeitados` como **Número inteiro**.

#### `rejeitados`
Colunas: `id`, `carga_id`, `fonte`, `registro_identificador`, `motivo`, `detalhe`, `registrado_em`.

- Valores de `motivo`: `duplicado`, `campo_obrigatorio`, `data_incoerente`, `chave_inexistente`.
- **Tipo obrigatório:** `registrado_em` como **Data/Hora**.

### 3.3 Tabela de Medidas (`_Medidas`)

Crie uma tabela vazia via **Página Inicial → Inserir Dados**, nomeie como `_Medidas`, adicione todas as medidas da Seção 6 e exclua a coluna `Coluna1` criada por padrão. Organize as medidas nas seguintes pastas de exibição:

- `00 - Auxiliares`
- `01 - Gerencial`
- `02 - Operacional`
- `03 - Qualidade`

---

## 4. Relacionamentos do Modelo Estrela

```mermaid
flowchart LR
  DD[dim_data] -->|"1:* (ativo) data_abertura_sk"| FOS[fato_ordem_servico]
  DD -.->|"1:* (inativo) data_conclusao_sk"| FOS
  DI[dim_imovel] -->|"1:* (ativo) imovel_sk"| FOS
  DS[dim_servico] -->|"1:* (ativo) servico_sk"| FOS

  DD -->|"1:* (ativo) data_abertura_sk"| FC[fato_chamado]
  DI -->|"1:* (ativo) imovel_sk"| FC

  DD -->|"1:1 (ativo) data_sk"| FCH[fato_chuva]

  LC[log_cargas] -->|"1:* (ativo) carga_id"| LCF[log_cargas_fontes]
  LC -->|"1:* (ativo) carga_id"| REJ[rejeitados]
```

| Tabela origem (1) | Coluna origem | Tabela destino (*) | Coluna destino | Cardinalidade | Direção do filtro | Status |
|---|---|---|---|---|---|---|
| `dim_imovel` | `imovel_sk` | `fato_ordem_servico` | `imovel_sk` | 1 : * | Única | **Ativo** |
| `dim_servico` | `servico_sk` | `fato_ordem_servico` | `servico_sk` | 1 : * | Única | **Ativo** |
| `dim_data` | `data_sk` | `fato_ordem_servico` | `data_abertura_sk` | 1 : * | Única | **Ativo** |
| `dim_data` | `data_sk` | `fato_ordem_servico` | `data_conclusao_sk` | 1 : * | Única | **Inativo** (`USERELATIONSHIP`) |
| `dim_imovel` | `imovel_sk` | `fato_chamado` | `imovel_sk` | 1 : * | Única | **Ativo** |
| `dim_data` | `data_sk` | `fato_chamado` | `data_abertura_sk` | 1 : * | Única | **Ativo** |
| `dim_data` | `data_sk` | `fato_chuva` | `data_sk` | 1 : 1 | Única (`dim_data → fato_chuva`) | **Ativo** |
| `dim_imovel` *(opcional)* | `imovel_sk` | `fato_fatura` | `imovel_sk` | 1 : * | Única | **Ativo** |
| `dim_data` *(opcional)* | `data_sk` | `fato_fatura` | `mes_referencia_sk` | 1 : * | Única | **Ativo** |
| `log_cargas` | `carga_id` | `log_cargas_fontes` | `carga_id` | 1 : * | Única | **Ativo** |
| `log_cargas` | `carga_id` | `rejeitados` | `carga_id` | 1 : * | Única | **Ativo** |

> **Observação sobre `dim_data → fato_chuva`:** Embora a relação física seja 1:1, configure a direção de filtro cruzado como **Única (`dim_data` filtra `fato_chuva`)** para preservar o fluxo estrito dimensão → fato.

### Armadilhas de modelagem a evitar

- **Não criar nem ativar** relacionamento `fato_ordem_servico[chamado_sk] → fato_chamado[chamado_sk]` (cria caminho ambíguo entre `dim_data`/`dim_imovel` e `fato_ordem_servico`).
- **Não criar nem ativar** relacionamento `dim_data[data_sk] → dim_imovel[data_cadastro_sk]` (introduz ambiguidade com os relacionamentos ativos de `dim_data` para as tabelas fato).
- **Manter o schema `quality` desconectado de `dim_data`** para que filtros de período analítico no `dw` nunca ocultem cargas nem zerem a auditoria de rejeições.

---

## 5. Colunas Calculadas

As colunas abaixo são avaliadas na atualização do modo **Import** e mantêm paridade exata com as regras de negócio das consultas SQL.

### 5.1 `fato_ordem_servico[eh_reincidente]` (Booleano)

Espelha a janela de 30 dias corridos entre datas de abertura (excluindo OS `cancelada` e desempatando timestamps idênticos por `ordem_servico_id`), exatamente como em [`sql/kpis/04_reincidencia.sql`](../sql/kpis/04_reincidencia.sql) e [`sql/kpis/05_imoveis_reincidencia.sql`](../sql/kpis/05_imoveis_reincidencia.sql).

```dax
eh_reincidente =
IF (
    fato_ordem_servico[status] = "cancelada",
    FALSE (),
    VAR ImovelAtual = fato_ordem_servico[imovel_sk]
    VAR ServicoAtual = fato_ordem_servico[servico_sk]
    VAR AberturaAtual = fato_ordem_servico[data_abertura]
    VAR IdAtual = fato_ordem_servico[ordem_servico_id]
    VAR AberturaAnterior =
        CALCULATE (
            MAX ( fato_ordem_servico[data_abertura] ),
            FILTER (
                ALL ( fato_ordem_servico ),
                fato_ordem_servico[imovel_sk] = ImovelAtual
                    && fato_ordem_servico[servico_sk] = ServicoAtual
                    && fato_ordem_servico[status] <> "cancelada"
                    && (
                        fato_ordem_servico[data_abertura] < AberturaAtual
                            || (
                                fato_ordem_servico[data_abertura] = AberturaAtual
                                    && fato_ordem_servico[ordem_servico_id] < IdAtual
                            )
                    )
            )
        )
    RETURN
        NOT ISBLANK ( AberturaAnterior )
            && DATEDIFF ( AberturaAnterior, AberturaAtual, DAY ) <= 30
)
```

> **Por que `DATEDIFF(..., DAY)`?** Em DAX, `DATEDIFF(dt_anterior, dt_atual, DAY)` calcula a quantidade de viradas de meia-noite entre as datas, equivalente a `data_abertura::date - dt_abertura_anterior` no PostgreSQL.

### 5.2 `rejeitados[eh_ultima_carga_sucesso]` (Booleano)

Facilita o filtro em nível de visual na tabela detalhada de rejeitados (História 6), garantindo que falhas posteriores não ocultem os registros da última carga bem-sucedida.

```dax
eh_ultima_carga_sucesso =
VAR UltimaCargaSucesso =
    CALCULATE (
        MAX ( log_cargas[carga_id] ),
        ALL ( log_cargas ),
        log_cargas[status] = "sucesso"
    )
RETURN
    rejeitados[carga_id] = UltimaCargaSucesso
```

---

## 6. Medidas DAX Completas

> **Convenção de formato:** Todas as cadeias de formato abaixo usam a sintaxe padrão de formato personalizado do Power BI (`0.00%`, `#,##0.00`, `#,##0`); a exibição final segue a localidade do relatório/sistema (ex.: `0,00%` em `pt-BR`).

### 6.1 Pasta `00 - Auxiliares`

```dax
Última Carga Sucesso ID =
CALCULATE (
    MAX ( log_cargas[carga_id] ),
    ALL ( log_cargas ),
    log_cargas[status] = "sucesso"
)
```
*Formato:* Número inteiro. *Regra:* ignora filtros em `log_cargas` para sempre identificar a última carga com `status = "sucesso"`.

```dax
Data Última Carga Sucesso =
VAR UltimaId = [Última Carga Sucesso ID]
RETURN
    CALCULATE (
        MAX ( log_cargas[data_carga] ),
        ALL ( log_cargas ),
        log_cargas[carga_id] = UltimaId
    )
```
*Formato:* `dd/MM/yyyy`.

```dax
Data de Referência =
IF (
    ISFILTERED ( dim_data ),
    MAX ( dim_data[data] ),
    COALESCE ( [Data Última Carga Sucesso], TODAY () )
)
```
*Formato:* `dd/MM/yyyy`. *Conferência:* espelha o fallback de [`sql/kpis/03_backlog_ordens_servico.sql`](../sql/kpis/03_backlog_ordens_servico.sql).

---

### 6.2 Pasta `01 - Gerencial`

#### KPI 1 — OS no prazo (%)
*Conferência SQL:* [`sql/kpis/01_os_no_prazo_mensal.sql`](../sql/kpis/01_os_no_prazo_mensal.sql).  
*Regra:* considera apenas **Ordens de Serviço** com `status = "concluida"` (exclui `cancelada`, `aberta` e `em_andamento`), agrupadas por `data_conclusao` via `USERELATIONSHIP`.

```dax
OS Concluídas =
CALCULATE (
    COUNTROWS ( fato_ordem_servico ),
    fato_ordem_servico[status] = "concluida",
    USERELATIONSHIP ( dim_data[data_sk], fato_ordem_servico[data_conclusao_sk] )
)
```
*Formato:* `#,##0`.

```dax
OS no Prazo =
CALCULATE (
    SUMX (
        fato_ordem_servico,
        IF (
            NOT ISBLANK ( fato_ordem_servico[data_conclusao] )
                && DATEDIFF (
                    fato_ordem_servico[data_abertura],
                    fato_ordem_servico[data_conclusao],
                    SECOND
                ) <= RELATED ( dim_servico[prazo_horas] ) * 3600,
            1,
            0
        )
    ),
    fato_ordem_servico[status] = "concluida",
    USERELATIONSHIP ( dim_data[data_sk], fato_ordem_servico[data_conclusao_sk] )
)
```
*Formato:* `#,##0`.

```dax
OS Fora do Prazo =
[OS Concluídas] - [OS no Prazo]
```
*Formato:* `#,##0`.

```dax
OS no Prazo (%) =
DIVIDE ( [OS no Prazo], [OS Concluídas] )
```
*Formato:* `0.00%`.

> **Por que `DATEDIFF(..., SECOND)` e `SUMX`?**  
> 1. `DATEDIFF(..., HOUR)` conta fronteiras inteiras de hora e distorce casos na borda do prazo (ex.: 24h01 vs 24h00). Usar segundos reproduz exatamente `EXTRACT(EPOCH FROM (os.data_conclusao - os.data_abertura)) <= (s.prazo_horas * 3600)` do PostgreSQL.  
> 2. `SUMX` retorna `0` quando nenhuma das `N` OS concluídas cumpriu o prazo (gerando `0,00%` em vez de `BLANK()`), enquanto `DIVIDE` continua retornando `BLANK()` quando `OS Concluídas = 0`.

#### KPI 2 — Tempo médio de atendimento (h)
*Conferência SQL:* [`sql/kpis/02_tempo_medio_atendimento_servico.sql`](../sql/kpis/02_tempo_medio_atendimento_servico.sql).  
*Regra:* média de horas corridas entre abertura e conclusão apenas para OS com `status = "concluida"`.

```dax
Tempo Médio de Atendimento (h) =
CALCULATE (
    AVERAGEX (
        fato_ordem_servico,
        DATEDIFF (
            fato_ordem_servico[data_abertura],
            fato_ordem_servico[data_conclusao],
            SECOND
        ) / 3600.0
    ),
    fato_ordem_servico[status] = "concluida",
    NOT ISBLANK ( fato_ordem_servico[data_conclusao] ),
    USERELATIONSHIP ( dim_data[data_sk], fato_ordem_servico[data_conclusao_sk] )
)
```
*Formato:* `#,##0.00`.

#### KPI 3 — Backlog
*Conferência SQL:* [`sql/kpis/03_backlog_ordens_servico.sql`](../sql/kpis/03_backlog_ordens_servico.sql).  
*Regra:* OS com `status` em `("aberta", "em_andamento")` abertas até a **Data de Referência** (exclui `cancelada` e `concluida`).

```dax
Backlog =
VAR DataRef = [Data de Referência]
RETURN
    COALESCE (
        CALCULATE (
            COUNTROWS ( fato_ordem_servico ),
            fato_ordem_servico[status] IN { "aberta", "em_andamento" },
            FILTER ( ALL ( dim_data ), dim_data[data] <= DataRef )
        ),
        0
    )
```
*Formato:* `#,##0`.

```dax
Backlog (Abertas) =
VAR DataRef = [Data de Referência]
RETURN
    COALESCE (
        CALCULATE (
            COUNTROWS ( fato_ordem_servico ),
            fato_ordem_servico[status] = "aberta",
            FILTER ( ALL ( dim_data ), dim_data[data] <= DataRef )
        ),
        0
    )
```
*Formato:* `#,##0`.

```dax
Backlog (Em Andamento) =
VAR DataRef = [Data de Referência]
RETURN
    COALESCE (
        CALCULATE (
            COUNTROWS ( fato_ordem_servico ),
            fato_ordem_servico[status] = "em_andamento",
            FILTER ( ALL ( dim_data ), dim_data[data] <= DataRef )
        ),
        0
    )
```
*Formato:* `#,##0`.

#### KPI 4 — Reincidência (%)
*Conferência SQL:* [`sql/kpis/04_reincidencia.sql`](../sql/kpis/04_reincidencia.sql) e [`sql/kpis/05_imoveis_reincidencia.sql`](../sql/kpis/05_imoveis_reincidencia.sql).  
*Regra:* exclui OS com `status = "cancelada"`.

```dax
OS Não Canceladas =
CALCULATE (
    COUNTROWS ( fato_ordem_servico ),
    fato_ordem_servico[status] <> "cancelada"
)
```
*Formato:* `#,##0`.

```dax
OS Reincidentes =
CALCULATE (
    COUNTROWS ( fato_ordem_servico ),
    fato_ordem_servico[status] <> "cancelada",
    fato_ordem_servico[eh_reincidente] = TRUE ()
)
```
*Formato:* `#,##0`.

```dax
Reincidência (%) =
DIVIDE ( COALESCE ( [OS Reincidentes], 0 ), [OS Não Canceladas] )
```
*Formato:* `0.00%`.

```dax
Primeira Reincidência =
CALCULATE (
    MIN ( fato_ordem_servico[data_abertura] ),
    fato_ordem_servico[status] <> "cancelada",
    fato_ordem_servico[eh_reincidente] = TRUE ()
)
```
*Formato:* `dd/MM/yyyy`.

```dax
Última Reincidência =
CALCULATE (
    MAX ( fato_ordem_servico[data_abertura] ),
    fato_ordem_servico[status] <> "cancelada",
    fato_ordem_servico[eh_reincidente] = TRUE ()
)
```
*Formato:* `dd/MM/yyyy`.

#### KPI 5 — Reclamações por mil imóveis ativos
*Conferência SQL:* [`sql/kpis/06_reclamacoes_por_mil_imoveis.sql`](../sql/kpis/06_reclamacoes_por_mil_imoveis.sql).  
*Regra:* **Reclamações** (`tipo = "reclamação"`) ÷ **Imóveis** ativos × 1.000. Imóveis `inativo` permanecem no `dw`, mas ficam fora do denominador.

```dax
Imóveis Ativos =
CALCULATE (
    COUNTROWS ( dim_imovel ),
    dim_imovel[status] = "ativo"
)
```
*Formato:* `#,##0`.

```dax
Imóveis Totais =
COUNTROWS ( dim_imovel )
```
*Formato:* `#,##0`.

```dax
Reclamações =
CALCULATE (
    COUNTROWS ( fato_chamado ),
    fato_chamado[tipo] = "reclamação"
)
```
*Formato:* `#,##0`. *(Por impor `tipo = "reclamação"` explicitamente, não é afetada por segmentadores de `fato_chamado[tipo]`.)*

```dax
Reclamações por Mil Imóveis =
VAR Ativos = [Imóveis Ativos]
RETURN
    IF (
        ISBLANK ( Ativos ) || Ativos = 0,
        BLANK (),
        DIVIDE ( COALESCE ( [Reclamações], 0 ) * 1000, Ativos )
    )
```
*Formato:* `#,##0.00`.

---

### 6.3 Pasta `02 - Operacional`

#### Vazamentos e Entupimentos por bairro (História 3)
*Conferência SQL:* [`sql/kpis/08_vazamentos_entupimentos_bairro.sql`](../sql/kpis/08_vazamentos_entupimentos_bairro.sql).  
*Regra:* exclui OS com `status = "cancelada"`.

```dax
OS Vazamentos =
COALESCE (
    CALCULATE (
        COUNTROWS ( fato_ordem_servico ),
        fato_ordem_servico[status] <> "cancelada",
        dim_servico[nome] = "Vazamento"
    ),
    0
)
```
*Formato:* `#,##0`.

```dax
OS Entupimentos =
COALESCE (
    CALCULATE (
        COUNTROWS ( fato_ordem_servico ),
        fato_ordem_servico[status] <> "cancelada",
        dim_servico[nome] = "Entupimento"
    ),
    0
)
```
*Formato:* `#,##0`.

```dax
OS Vazamentos e Entupimentos =
[OS Vazamentos] + [OS Entupimentos]
```
*Formato:* `#,##0`. *(Nota: como `OS Vazamentos` e `OS Entupimentos` fixam `dim_servico[nome]` diretamente no `CALCULATE`, o gráfico de **Vazamentos e Entupimentos** sempre exibe ambos os serviços, reproduzindo `08_vazamentos_entupimentos_bairro.sql` sem ser sobrescrito pelo segmentador `Serviço` da página.)*

#### Chamados vs Chuva (História 5)
*Conferência SQL:* [`sql/kpis/09_chamados_vs_chuva.sql`](../sql/kpis/09_chamados_vs_chuva.sql).  
*Regra:* o segmentador de `fato_chamado[tipo]` deve ser salvo com o valor **`reclamação`** selecionado por padrão e com a opção **Selecionar tudo** habilitada (permitindo alternar para `solicitação`, `informação` ou todos).

```dax
Chamados =
COUNTROWS ( fato_chamado )
```
*Formato:* `#,##0`.

```dax
Precipitação (mm) =
SUM ( fato_chuva[precipitacao_mm] )
```
*Formato:* `#,##0.00`.

```dax
Chuva (mm) =
SUM ( fato_chuva[chuva_mm] )
```
*Formato:* `#,##0.00`.

```dax
Horas de Precipitação =
SUM ( fato_chuva[horas_precipitacao] )
```
*Formato:* `#,##0.00`.

```dax
Chamados (Série Diária) =
IF (
    NOT ISBLANK ( [Precipitação (mm)] ) || NOT ISBLANK ( [Chamados] ),
    COALESCE ( [Chamados], 0 )
)
```
*Formato:* `#,##0`. *Motivo:* evita lacunas na linha do gráfico diário em dias com registro de chuva e zero **Chamados**, reproduzindo o `FULL OUTER JOIN` de `09_chamados_vs_chuva.sql`.

---

### 6.4 Pasta `03 - Qualidade`

#### KPI 6 — Taxa de rejeição (última carga com `status = "sucesso"`)
*Conferência SQL:* [`sql/kpis/07_taxa_rejeicao.sql`](../sql/kpis/07_taxa_rejeicao.sql) e [`sql/kpis/10_rejeitados_ultima_carga_sucesso.sql`](../sql/kpis/10_rejeitados_ultima_carga_sucesso.sql).  
*Regra:* filtrada exclusivamente pelo `carga_id` da última carga com `status = "sucesso"`.

```dax
Registros Recebidos (Última Sucesso) =
VAR UltimaId = [Última Carga Sucesso ID]
RETURN
    CALCULATE (
        SUM ( log_cargas_fontes[recebidos] ),
        ALL ( log_cargas ),
        log_cargas[carga_id] = UltimaId
    )
```
*Formato:* `#,##0`.

```dax
Registros Aceitos (Última Sucesso) =
VAR UltimaId = [Última Carga Sucesso ID]
RETURN
    CALCULATE (
        SUM ( log_cargas_fontes[aceitos] ),
        ALL ( log_cargas ),
        log_cargas[carga_id] = UltimaId
    )
```
*Formato:* `#,##0`.

```dax
Registros Rejeitados (Última Sucesso) =
VAR UltimaId = [Última Carga Sucesso ID]
RETURN
    CALCULATE (
        SUM ( log_cargas_fontes[rejeitados] ),
        ALL ( log_cargas ),
        log_cargas[carga_id] = UltimaId
    )
```
*Formato:* `#,##0`.

```dax
Taxa de Rejeição (%) =
DIVIDE (
    [Registros Rejeitados (Última Sucesso)],
    [Registros Recebidos (Última Sucesso)]
)
```
*Formato:* `0.00%`.

```dax
Qtd Rejeitados (Última Sucesso) =
VAR UltimaId = [Última Carga Sucesso ID]
RETURN
    CALCULATE (
        COUNTROWS ( rejeitados ),
        ALL ( log_cargas ),
        log_cargas[carga_id] = UltimaId
    )
```
*Formato:* `#,##0`.

#### Histórico de cargas (História 7)
*Conferência SQL:* [`sql/kpis/11_historico_cargas.sql`](../sql/kpis/11_historico_cargas.sql).  
*Regra:* exibe todas as execuções registradas em `quality.log_cargas`, incluindo `sucesso` e `falha`.

```dax
Status Última Carga =
VAR UltimaCargaGeral =
    CALCULATE ( MAX ( log_cargas[carga_id] ), ALL ( log_cargas ) )
RETURN
    CALCULATE (
        MAX ( log_cargas[status] ),
        ALL ( log_cargas ),
        log_cargas[carga_id] = UltimaCargaGeral
    )
```
*Formato:* Texto. *(Útil para sinalizar visualmente quando a execução mais recente falhou, sem apagar os rejeitados da última carga bem-sucedida.)*

```dax
Duração da Carga (s) =
AVERAGEX (
    FILTER ( log_cargas, NOT ISBLANK ( log_cargas[finalizada_em] ) ),
    ( log_cargas[finalizada_em] - log_cargas[iniciada_em] ) * 86400
)
```
*Formato:* `#,##0.00`.

```dax
Recebidos (Histórico) =
COALESCE ( SUM ( log_cargas_fontes[recebidos] ), 0 )
```
*Formato:* `#,##0`.

```dax
Aceitos (Histórico) =
COALESCE ( SUM ( log_cargas_fontes[aceitos] ), 0 )
```
*Formato:* `#,##0`.

```dax
Rejeitados (Histórico) =
COALESCE ( SUM ( log_cargas_fontes[rejeitados] ), 0 )
```
*Formato:* `#,##0`.

```dax
Qtd Fontes (Histórico) =
COALESCE ( COUNTROWS ( log_cargas_fontes ), 0 )
```
*Formato:* `#,##0`.

```dax
Taxa de Rejeição (Histórico %) =
DIVIDE ( [Rejeitados (Histórico)], [Recebidos (Histórico)] )
```
*Formato:* `0.00%`.

---

## 7. Layout das 3 Páginas

### Página 1 — Gerencial

**Objetivo:** dar visão executiva da qualidade do atendimento, cumprimento de prazos, **Backlog**, **Reincidência** e volume relativo de **Reclamações** por bairro.

- **Barra de filtros (topo):**
  - Período (`dim_data[data]`, estilo *Entre*)
  - Bairro (`dim_imovel[bairro]`)
  - Categoria (`dim_imovel[categoria]`)
  - Serviço (`dim_servico[nome]`)
- **Faixa de cartões KPI:**
  1. `OS no Prazo (%)` (subtítulo/tooltip: `OS no Prazo`, `OS Fora do Prazo`, `OS Concluídas`)
  2. `Tempo Médio de Atendimento (h)`
  3. `Backlog` (subtítulo dinâmico: `Data de Referência`)
  4. `Reincidência (%)` (tooltip: `OS Reincidentes`, `OS Não Canceladas`)
  5. `Reclamações por Mil Imóveis` (tooltip: `Reclamações`, `Imóveis Ativos`, `Imóveis Totais`)
- **Visuais principais:**
  - **Gráfico de linhas e colunas clusterizadas — OS no prazo por mês (História 1):**
    - Eixo X: `dim_data[ano_mes]` (ordenado crescente).
    - Eixo Y coluna: `OS Concluídas` (opcional, cor neutra).
    - Eixo Y linha: `OS no Prazo (%)`.
    - Tooltips: `OS no Prazo`, `OS Fora do Prazo`.
  - **Gráfico de barras clusterizadas — Tempo médio vs prazo por Serviço (História 2):**
    - Eixo Y: `dim_servico[nome]` (ordenado por `Tempo Médio de Atendimento (h)` decrescente).
    - Valores: `Tempo Médio de Atendimento (h)` e `Mín. de dim_servico[prazo_horas]` (como barra/linha de referência).
    - Tooltip: `OS Concluídas`.
  - **Gráfico de barras horizontais — Reclamações por mil imóveis ativos por bairro (KPI 5):**
    - Eixo Y: `dim_imovel[bairro]` (ordenado por `Reclamações por Mil Imóveis` decrescente).
    - Eixo X: `Reclamações por Mil Imóveis`.
    - Tooltips: `Reclamações`, `Imóveis Ativos`, `Imóveis Totais`.
  - **Gráfico de barras empilhadas ou rosca — Composição do Backlog (KPI 3):**
    - Valores: `Backlog (Abertas)` e `Backlog (Em Andamento)`.

---

### Página 2 — Operacional

**Objetivo:** apoiar o coordenador de campo na priorização de bairros, investigação de **Imóveis** com **Reincidência** e preparação para picos em dias chuvosos.

- **Barra de filtros (topo):**
  - Período (`dim_data[data]`)
  - Bairro (`dim_imovel[bairro]`)
  - Serviço (`dim_servico[nome]`)
  - **Tipo de Chamado (`fato_chamado[tipo]`):** seleção múltipla com **Selecionar tudo** habilitado e **padrão salvo em `reclamação`**.
    - *Configuração no Power BI:* selecione apenas `reclamação` antes de salvar/publicar o `.pbix`. Em *Editar Interações*, o segmentador afeta o gráfico **Chamados vs Chuva** e o cartão `Chamados`, sem afetar os visuais exclusivos de **Ordens de Serviço**.
- **Faixa de cartões operacionais:**
  1. `OS Vazamentos e Entupimentos`
  2. `OS Reincidentes`
  3. `Chamados` (reflete o filtro `fato_chamado[tipo]`, padrão `reclamação`)
  4. `Precipitação (mm)`
- **Visuais principais:**
  - **Gráfico de barras empilhadas — Vazamentos e entupimentos por bairro (História 3):**
    - Eixo Y: `dim_imovel[bairro]` (ordenado por `OS Vazamentos e Entupimentos` decrescente).
    - Valores: `OS Vazamentos` e `OS Entupimentos`.
    - Interação: desative a interação do segmentador `Serviço` sobre este visual em *Editar Interações* (as medidas já fixam `Vazamento` e `Entupimento`, espelhando `08_vazamentos_entupimentos_bairro.sql`).
  - **Tabela — Imóveis com Reincidência (História 4):**
    - Colunas: `dim_imovel[imovel_id]`, `dim_imovel[bairro]`, `dim_imovel[categoria]`, `dim_imovel[status]`, `dim_servico[servico_id]`, `dim_servico[nome]`, `OS Reincidentes`, `Primeira Reincidência`, `Última Reincidência`.
    - Filtro em nível de visual: `OS Reincidentes` **é maior que 0**.
    - Ordenação padrão: `OS Reincidentes` decrescente, depois `Última Reincidência` decrescente.
  - **Gráfico de colunas empilhadas e linhas — Chamados vs volume de chuva (História 5):**
    - Eixo X: `dim_data[data]` (contínuo ou categórico diário).
    - Eixo Y coluna: `Precipitação (mm)`.
    - Eixo Y linha: `Chamados (Série Diária)`.
    - Tooltips: `Chuva (mm)`, `Horas de Precipitação`, `Chamados`.

---

### Página 3 — Qualidade

**Objetivo:** permitir que o analista audite os registros rejeitados da última carga bem-sucedida e acompanhe todo o histórico de execuções (incluindo falhas).

- **Barra de filtros (topo):**
  - **Fonte (Resumo por fonte):** `log_cargas_fontes[fonte]` *(filtra a matriz KPI 6 e os cartões da última carga com `status = "sucesso"`)*
  - **Fonte (Detalhe de rejeitados):** `rejeitados[fonte]` *(filtra o gráfico por motivo e a tabela de rejeitados)*
  - **Motivo:** `rejeitados[motivo]` *(filtra apenas os visuais da tabela `rejeitados`)*
  - *Por que dois segmentadores de `Fonte`?* Como `log_cargas_fontes` e `rejeitados` são ambas pontas `*` de `log_cargas` (sem uma tabela `dim_fonte` compartilhada), um único segmentador não filtra as duas simultaneamente. Caso prefira um filtro único, crie uma pequena dimensão `dim_fonte` conectada (1:*) a ambas.
  - *Importante:* **não sincronizar** segmentadores de data do `dw` nesta página.
- **Faixa de cartões:**
  1. `Taxa de Rejeição (%)` *(última carga com `status = "sucesso"`)*
  2. `Registros Recebidos (Última Sucesso)`
  3. `Registros Aceitos (Última Sucesso)`
  4. `Registros Rejeitados (Última Sucesso)`
  5. `Status Última Carga` + `Data Última Carga Sucesso` *(alerta visual: verde para `sucesso`, vermelho para `falha`, âmbar para `em_andamento`)*
- **Visuais principais:**
  - **Matriz — Taxa de rejeição por fonte e consolidado (KPI 6):**
    - Linhas: `log_cargas_fontes[fonte]`.
    - Valores: `Registros Recebidos (Última Sucesso)`, `Registros Aceitos (Última Sucesso)`, `Registros Rejeitados (Última Sucesso)`, `Taxa de Rejeição (%)`.
    - Ativar **Totais de linha** para exibir a linha consolidada e conferir `recebidos = aceitos + rejeitados`.
  - **Gráfico de barras horizontais — Rejeitados por motivo (História 6):**
    - Eixo Y: `rejeitados[motivo]`.
    - Eixo X: `Qtd Rejeitados (Última Sucesso)`.
    - Filtro de visual: `rejeitados[eh_ultima_carga_sucesso]` é `TRUE`.
  - **Tabela — Detalhe dos registros rejeitados da última carga com sucesso (História 6):**
    - Colunas: `rejeitados[carga_id]`, `rejeitados[fonte]`, `rejeitados[registro_identificador]`, `rejeitados[motivo]`, `rejeitados[detalhe]`, `rejeitados[registrado_em]`.
    - Filtro de visual: `rejeitados[eh_ultima_carga_sucesso]` é `TRUE`.
    - Ordenação padrão: `fonte` ascendente, `motivo` ascendente.
  - **Tabela — Histórico de cargas (História 7):**
    - Colunas: `log_cargas[carga_id]`, `log_cargas[data_carga]`, `log_cargas[status]`, `log_cargas[iniciada_em]`, `log_cargas[finalizada_em]`, `Duração da Carga (s)`, `Qtd Fontes (Histórico)`, `Recebidos (Histórico)`, `Aceitos (Histórico)`, `Rejeitados (Histórico)`, `Taxa de Rejeição (Histórico %)`, `log_cargas[mensagem_erro]`.
    - Sem filtro de `status` (deve exibir `sucesso` e `falha`).
    - Ordenação padrão: `carga_id` decrescente.

---

## 8. Matriz de Rastreabilidade (Histórias / KPIs ↔ Power BI ↔ SQL)

| Item | Página | Visual / Cartão | Medida(s) principal(is) | Consulta SQL de conferência |
|---|---|---|---|---|
| KPI 1 / História 1 | Gerencial | Cartão + Gráfico mensal | `OS no Prazo (%)`, `OS Concluídas` | [`01_os_no_prazo_mensal.sql`](../sql/kpis/01_os_no_prazo_mensal.sql) |
| KPI 2 / História 2 | Gerencial | Cartão + Barras por **Serviço** | `Tempo Médio de Atendimento (h)` | [`02_tempo_medio_atendimento_servico.sql`](../sql/kpis/02_tempo_medio_atendimento_servico.sql) |
| KPI 3 | Gerencial | Cartão + Composição | `Backlog`, `Backlog (Abertas)`, `Backlog (Em Andamento)` | [`03_backlog_ordens_servico.sql`](../sql/kpis/03_backlog_ordens_servico.sql) |
| KPI 4 | Gerencial | Cartão | `Reincidência (%)` | [`04_reincidencia.sql`](../sql/kpis/04_reincidencia.sql) |
| História 4 | Operacional | Tabela de **Imóveis** | `OS Reincidentes`, `Primeira/Última Reincidência` | [`05_imoveis_reincidencia.sql`](../sql/kpis/05_imoveis_reincidencia.sql) |
| KPI 5 | Gerencial | Cartão + Barras por bairro | `Reclamações por Mil Imóveis` | [`06_reclamacoes_por_mil_imoveis.sql`](../sql/kpis/06_reclamacoes_por_mil_imoveis.sql) |
| KPI 6 | Qualidade | Cartões + Matriz por fonte | `Taxa de Rejeição (%)` e contagens | [`07_taxa_rejeicao.sql`](../sql/kpis/07_taxa_rejeicao.sql) |
| História 3 | Operacional | Barras empilhadas por bairro | `OS Vazamentos`, `OS Entupimentos` | [`08_vazamentos_entupimentos_bairro.sql`](../sql/kpis/08_vazamentos_entupimentos_bairro.sql) |
| História 5 | Operacional | Gráfico combinado diário | `Chamados (Série Diária)`, `Precipitação (mm)` | [`09_chamados_vs_chuva.sql`](../sql/kpis/09_chamados_vs_chuva.sql) |
| História 6 | Qualidade | Barras por motivo + Tabela | `Qtd Rejeitados (Última Sucesso)` | [`10_rejeitados_ultima_carga_sucesso.sql`](../sql/kpis/10_rejeitados_ultima_carga_sucesso.sql) |
| História 7 | Qualidade | Tabela de histórico | `Status Última Carga`, `Duração da Carga (s)` | [`11_historico_cargas.sql`](../sql/kpis/11_historico_cargas.sql) |
| História 8 | Qualidade / ETL | Idempotência `raw` e reexecução | `log_cargas_fontes[hash_raw]` | [`11_historico_cargas.sql`](../sql/kpis/11_historico_cargas.sql) |
| História 9 | Todo o modelo | Checklist LGPD + `pbi_reader` | Sem nome/CPF/endereço completo | Seção 1 deste documento |

---

## 9. Checklist de Conferência SQL vs Power BI

Com todos os segmentadores limpos (exceto `fato_chamado[tipo]` em `reclamação` na Página 2), execute as consultas de [`sql/kpis/`](../sql/kpis/) conforme descrito no [`README.md`](../README.md) e valide:

- [ ] **KPI 1:** `OS Concluídas`, `OS no Prazo`, `OS Fora do Prazo` e `OS no Prazo (%)` por `ano_mes` batem exatamente com `01_os_no_prazo_mensal.sql`.
- [ ] **KPI 2:** `Tempo Médio de Atendimento (h)` por **Serviço** bate com `02_tempo_medio_atendimento_servico.sql` (com 2 casas decimais).
- [ ] **KPI 3:** `Backlog`, `Backlog (Abertas)` e `Backlog (Em Andamento)` batem com `03_backlog_ordens_servico.sql` para a mesma `Data de Referência`.
- [ ] **KPI 4:** `OS Não Canceladas`, `OS Reincidentes` e `Reincidência (%)` batem com `04_reincidencia.sql`; a soma de `OS Reincidentes` na tabela de **Imóveis** bate com `05_imoveis_reincidencia.sql`.
- [ ] **KPI 5:** `Reclamações`, `Imóveis Ativos`, `Imóveis Totais` e `Reclamações por Mil Imóveis` por bairro batem com `06_reclamacoes_por_mil_imoveis.sql` (confirmar que `Imóveis Ativos < Imóveis Totais` quando há imóveis `inativo`).
- [ ] **KPI 6:** `recebidos = aceitos + rejeitados` em cada fonte e no consolidado, batendo com `07_taxa_rejeicao.sql`.
- [ ] **História 3:** `OS Vazamentos` e `OS Entupimentos` por bairro batem com `08_vazamentos_entupimentos_bairro.sql`.
- [ ] **História 5:** com `tipo = reclamação` (padrão) e com todos os tipos selecionados, os totais diários de `Chamados (Série Diária)` e `Precipitação (mm)` batem com `09_chamados_vs_chuva.sql`.
- [ ] **História 6:** após simular uma carga com falha, a tabela de rejeitados continua exibindo exatamente os registros e motivos da última carga com `status = sucesso`, batendo com `10_rejeitados_ultima_carga_sucesso.sql`.
- [ ] **História 7:** a tabela de histórico exibe todas as execuções (`sucesso` e `falha`), batendo com `11_historico_cargas.sql`.
