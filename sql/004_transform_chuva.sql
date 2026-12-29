-- Transformação transacional de Chuva: staging.chuva -> dw.fato_chuva e quality.rejeitados.
-- Parâmetros via GUCs locais da transação:
--   saneamento.data_carga (DATE em ISO YYYY-MM-DD)
--   saneamento.carga_id   (BIGINT)

CREATE TEMP TABLE tmp_chuva_classificada ON COMMIT DROP AS
WITH normalizado AS (
    SELECT
        linha_origem,
        NULLIF(btrim(data_medicao), '') AS data_medicao_txt,
        NULLIF(btrim(precipitacao_mm), '') AS precipitacao_txt,
        NULLIF(btrim(chuva_mm), '') AS chuva_txt,
        NULLIF(btrim(horas_precipitacao), '') AS horas_txt,
        staging.parse_data_iso(data_medicao) AS dt_medicao,
        staging.parse_numeric(precipitacao_mm) AS precipitacao_num,
        staging.parse_numeric(chuva_mm) AS chuva_num,
        staging.parse_numeric(horas_precipitacao) AS horas_num,
        current_setting('saneamento.data_carga')::date AS dt_carga
    FROM staging.chuva
),
validado AS (
    SELECT
        *,
        CASE
            WHEN data_medicao_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório data_medicao ausente']
            WHEN precipitacao_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório precipitacao_mm ausente']
            WHEN precipitacao_num IS NULL OR precipitacao_num < 0 OR precipitacao_num >= 1000000
                THEN ARRAY['campo_obrigatorio', 'precipitacao_mm inválido ou negativo']
            WHEN chuva_txt IS NOT NULL AND (chuva_num IS NULL OR chuva_num < 0 OR chuva_num >= 1000000)
                THEN ARRAY['campo_obrigatorio', 'chuva_mm inválido ou negativo']
            WHEN horas_txt IS NOT NULL
                AND (horas_num IS NULL OR horas_num < 0 OR horas_num > 24)
                THEN ARRAY['campo_obrigatorio', 'horas_precipitacao inválido (esperado 0 a 24)']
            WHEN dt_medicao IS NULL
                THEN ARRAY['data_incoerente', 'data_medicao em formato ou calendário inválido']
            WHEN dt_medicao > dt_carga
                THEN ARRAY['data_incoerente', 'data_medicao posterior à data de carga']
            ELSE NULL
        END AS erro_base
    FROM normalizado
),
deduplicado AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL THEN
                ROW_NUMBER() OVER (PARTITION BY dt_medicao ORDER BY linha_origem)
            ELSE NULL
        END AS rn_data
    FROM validado
)
SELECT
    linha_origem,
    data_medicao_txt,
    dt_medicao,
    CASE
        WHEN erro_base IS NULL THEN round(precipitacao_num, 2)::numeric(8, 2)
        ELSE NULL
    END AS precipitacao_mm,
    CASE
        WHEN erro_base IS NULL AND chuva_num IS NOT NULL
            THEN round(chuva_num, 2)::numeric(8, 2)
        ELSE NULL
    END AS chuva_mm,
    CASE
        WHEN erro_base IS NULL AND horas_num IS NOT NULL
            THEN round(horas_num, 2)::numeric(5, 2)
        ELSE NULL
    END AS horas_precipitacao,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[1]
        WHEN rn_data > 1 THEN 'duplicado'
        ELSE NULL
    END AS motivo,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[2]
        WHEN rn_data > 1 THEN 'data_medicao duplicada na mesma carga'
        ELSE NULL
    END AS detalhe
FROM deduplicado;

TRUNCATE TABLE dw.fato_chuva RESTART IDENTITY;

SELECT dw.garantir_dim_data(
    (SELECT MIN(dt_medicao) FROM tmp_chuva_classificada WHERE motivo IS NULL),
    (SELECT MAX(dt_medicao) FROM tmp_chuva_classificada WHERE motivo IS NULL)
);

INSERT INTO dw.fato_chuva (
    data_sk,
    data,
    precipitacao_mm,
    chuva_mm,
    horas_precipitacao
)
SELECT
    TO_CHAR(dt_medicao, 'YYYYMMDD')::integer,
    dt_medicao,
    precipitacao_mm,
    chuva_mm,
    horas_precipitacao
FROM tmp_chuva_classificada
WHERE motivo IS NULL
ORDER BY dt_medicao;

INSERT INTO quality.rejeitados (
    carga_id,
    fonte,
    registro_identificador,
    motivo,
    detalhe
)
SELECT
    current_setting('saneamento.carga_id')::bigint,
    'chuva',
    COALESCE(data_medicao_txt, 'linha:' || linha_origem::text),
    motivo,
    detalhe
FROM tmp_chuva_classificada
WHERE motivo IS NOT NULL
ORDER BY linha_origem;
