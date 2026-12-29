-- Transformação transacional de Faturas: staging.faturas -> dw.fato_fatura e quality.rejeitados.
-- Depende de dw.dim_imovel já populada na mesma transação.
-- Parâmetros via GUCs locais da transação:
--   saneamento.data_carga (DATE em ISO YYYY-MM-DD)
--   saneamento.carga_id   (BIGINT)

CREATE TEMP TABLE tmp_faturas_classificadas ON COMMIT DROP AS
WITH normalizado AS (
    SELECT
        f.linha_origem,
        NULLIF(btrim(f.fatura_id), '') AS fatura_id_norm,
        NULLIF(btrim(f.imovel_id), '') AS imovel_id_norm,
        NULLIF(btrim(f.mes_referencia), '') AS mes_referencia_txt,
        NULLIF(btrim(f.data_emissao), '') AS data_emissao_txt,
        NULLIF(btrim(f.data_vencimento), '') AS data_vencimento_txt,
        NULLIF(btrim(f.data_pagamento), '') AS data_pagamento_txt,
        NULLIF(btrim(f.volume_faturado_m3), '') AS volume_txt,
        NULLIF(btrim(f.valor_fatura), '') AS valor_txt,
        NULLIF(lower(btrim(f.status_pagamento)), '') AS status_norm,
        staging.parse_mes_referencia(f.mes_referencia) AS dt_mes_referencia,
        staging.parse_data_iso(f.data_emissao) AS dt_emissao,
        staging.parse_data_iso(f.data_vencimento) AS dt_vencimento,
        staging.parse_data_iso(f.data_pagamento) AS dt_pagamento,
        staging.parse_numeric(f.volume_faturado_m3) AS volume_num,
        staging.parse_numeric(f.valor_fatura) AS valor_num,
        i.imovel_sk,
        current_setting('saneamento.data_carga')::date AS dt_carga
    FROM staging.faturas AS f
    LEFT JOIN dw.dim_imovel AS i
        ON i.imovel_id = NULLIF(btrim(f.imovel_id), '')
),
validado AS (
    SELECT
        *,
        CASE
            WHEN fatura_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório fatura_id ausente']
            WHEN imovel_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório imovel_id ausente']
            WHEN mes_referencia_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório mes_referencia ausente']
            WHEN data_emissao_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório data_emissao ausente']
            WHEN data_vencimento_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório data_vencimento ausente']
            WHEN volume_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório volume_faturado_m3 ausente']
            WHEN volume_num IS NULL OR volume_num < 0 OR volume_num >= 100000000
                THEN ARRAY['campo_obrigatorio', 'volume_faturado_m3 inválido ou negativo']
            WHEN valor_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório valor_fatura ausente']
            WHEN valor_num IS NULL OR valor_num < 0 OR valor_num >= 10000000000
                THEN ARRAY['campo_obrigatorio', 'valor_fatura inválido ou negativo']
            WHEN status_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório status_pagamento ausente']
            WHEN status_norm NOT IN ('paga', 'em_aberto', 'vencida')
                THEN ARRAY['campo_obrigatorio', 'status_pagamento fora do domínio permitido']
            WHEN status_norm = 'paga' AND data_pagamento_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Fatura paga exige data_pagamento']
            WHEN dt_mes_referencia IS NULL
                THEN ARRAY['data_incoerente', 'mes_referencia em formato ou calendário inválido']
            WHEN dt_mes_referencia > date_trunc('month', dt_carga)::date
                THEN ARRAY['data_incoerente', 'mes_referencia posterior ao mês da carga']
            WHEN dt_emissao IS NULL
                THEN ARRAY['data_incoerente', 'data_emissao em formato ou calendário inválido']
            WHEN dt_emissao > dt_carga
                THEN ARRAY['data_incoerente', 'data_emissao posterior à data de carga']
            WHEN dt_emissao < dt_mes_referencia
                THEN ARRAY['data_incoerente', 'data_emissao anterior ao mes_referencia']
            WHEN dt_vencimento IS NULL
                THEN ARRAY['data_incoerente', 'data_vencimento em formato ou calendário inválido']
            WHEN dt_vencimento < dt_emissao
                THEN ARRAY['data_incoerente', 'data_vencimento anterior à data_emissao']
            WHEN data_pagamento_txt IS NOT NULL AND dt_pagamento IS NULL
                THEN ARRAY['data_incoerente', 'data_pagamento em formato ou calendário inválido']
            WHEN dt_pagamento IS NOT NULL AND dt_pagamento < dt_emissao
                THEN ARRAY['data_incoerente', 'data_pagamento anterior à data_emissao']
            WHEN dt_pagamento IS NOT NULL AND dt_pagamento > dt_carga
                THEN ARRAY['data_incoerente', 'data_pagamento posterior à data de carga']
            WHEN status_norm <> 'paga' AND dt_pagamento IS NOT NULL
                THEN ARRAY['data_incoerente', 'Fatura não paga não pode possuir data_pagamento']
            WHEN imovel_sk IS NULL
                THEN ARRAY['chave_inexistente', 'imovel_id não encontrado em dw.dim_imovel']
            ELSE NULL
        END AS erro_base
    FROM normalizado
),
dedup_id AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL THEN
                ROW_NUMBER() OVER (PARTITION BY fatura_id_norm ORDER BY linha_origem)
            ELSE NULL
        END AS rn_fatura_id
    FROM validado
),
dedup_grao AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL AND rn_fatura_id = 1 THEN
                ROW_NUMBER() OVER (
                    PARTITION BY imovel_sk, dt_mes_referencia
                    ORDER BY linha_origem
                )
            ELSE NULL
        END AS rn_imovel_mes
    FROM dedup_id
)
SELECT
    linha_origem,
    fatura_id_norm,
    imovel_sk,
    dt_mes_referencia,
    dt_emissao,
    dt_vencimento,
    dt_pagamento,
    CASE
        WHEN erro_base IS NULL THEN round(volume_num, 2)::numeric(10, 2)
        ELSE NULL
    END AS volume_faturado_m3,
    CASE
        WHEN erro_base IS NULL THEN round(valor_num, 2)::numeric(12, 2)
        ELSE NULL
    END AS valor_fatura,
    status_norm AS status_pagamento,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[1]
        WHEN rn_fatura_id > 1 THEN 'duplicado'
        WHEN rn_imovel_mes > 1 THEN 'duplicado'
        ELSE NULL
    END AS motivo,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[2]
        WHEN rn_fatura_id > 1 THEN 'fatura_id duplicado na mesma carga'
        WHEN rn_imovel_mes > 1 THEN 'Fatura duplicada para o mesmo imóvel e mês de referência'
        ELSE NULL
    END AS detalhe
FROM dedup_grao;

TRUNCATE TABLE dw.fato_fatura RESTART IDENTITY;

SELECT dw.garantir_dim_data(
    (
        SELECT LEAST(MIN(dt_mes_referencia), MIN(dt_emissao))
        FROM tmp_faturas_classificadas
        WHERE motivo IS NULL
    ),
    (
        SELECT GREATEST(
            MAX(dt_vencimento),
            COALESCE(MAX(dt_pagamento), MAX(dt_vencimento))
        )
        FROM tmp_faturas_classificadas
        WHERE motivo IS NULL
    )
);

INSERT INTO dw.fato_fatura (
    fatura_id,
    imovel_sk,
    mes_referencia,
    mes_referencia_sk,
    data_emissao,
    data_emissao_sk,
    data_vencimento,
    data_vencimento_sk,
    data_pagamento,
    data_pagamento_sk,
    volume_faturado_m3,
    valor_fatura,
    status_pagamento
)
SELECT
    fatura_id_norm,
    imovel_sk,
    dt_mes_referencia,
    TO_CHAR(dt_mes_referencia, 'YYYYMMDD')::integer,
    dt_emissao,
    TO_CHAR(dt_emissao, 'YYYYMMDD')::integer,
    dt_vencimento,
    TO_CHAR(dt_vencimento, 'YYYYMMDD')::integer,
    dt_pagamento,
    CASE
        WHEN dt_pagamento IS NOT NULL THEN TO_CHAR(dt_pagamento, 'YYYYMMDD')::integer
        ELSE NULL
    END,
    volume_faturado_m3,
    valor_fatura,
    status_pagamento
FROM tmp_faturas_classificadas
WHERE motivo IS NULL
ORDER BY fatura_id_norm;

INSERT INTO quality.rejeitados (
    carga_id,
    fonte,
    registro_identificador,
    motivo,
    detalhe
)
SELECT
    current_setting('saneamento.carga_id')::bigint,
    'faturas',
    COALESCE(fatura_id_norm, 'linha:' || linha_origem::text),
    motivo,
    detalhe
FROM tmp_faturas_classificadas
WHERE motivo IS NOT NULL
ORDER BY linha_origem;
