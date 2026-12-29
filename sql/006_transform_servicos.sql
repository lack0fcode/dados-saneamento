-- Transformação transacional de Serviços: staging.servicos -> dw.dim_servico e quality.rejeitados.
-- Parâmetros via GUCs locais da transação:
--   saneamento.data_carga (DATE em ISO YYYY-MM-DD)
--   saneamento.carga_id   (BIGINT)

CREATE TEMP TABLE tmp_servicos_classificados ON COMMIT DROP AS
WITH normalizado AS (
    SELECT
        linha_origem,
        NULLIF(btrim(servico_id), '') AS servico_id_norm,
        NULLIF(btrim(nome), '') AS nome_norm,
        NULLIF(btrim(prazo_horas), '') AS prazo_horas_txt,
        staging.parse_integer(prazo_horas) AS prazo_horas_int
    FROM staging.servicos
),
validado AS (
    SELECT
        *,
        CASE
            WHEN servico_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório servico_id ausente']
            WHEN nome_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório nome ausente']
            WHEN prazo_horas_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório prazo_horas ausente']
            WHEN prazo_horas_int IS NULL OR prazo_horas_int <= 0
                THEN ARRAY['campo_obrigatorio', 'prazo_horas inválido (esperado inteiro positivo)']
            ELSE NULL
        END AS erro_base
    FROM normalizado
),
dedup_id AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL THEN
                ROW_NUMBER() OVER (PARTITION BY servico_id_norm ORDER BY linha_origem)
            ELSE NULL
        END AS rn_servico_id
    FROM validado
),
dedup_nome AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL AND rn_servico_id = 1 THEN
                ROW_NUMBER() OVER (PARTITION BY lower(nome_norm) ORDER BY linha_origem)
            ELSE NULL
        END AS rn_nome
    FROM dedup_id
)
SELECT
    linha_origem,
    servico_id_norm,
    nome_norm,
    prazo_horas_int,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[1]
        WHEN rn_servico_id > 1 THEN 'duplicado'
        WHEN rn_nome > 1 THEN 'duplicado'
        ELSE NULL
    END AS motivo,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[2]
        WHEN rn_servico_id > 1 THEN 'servico_id duplicado na mesma carga'
        WHEN rn_nome > 1 THEN 'nome de serviço duplicado na mesma carga'
        ELSE NULL
    END AS detalhe
FROM dedup_nome;

TRUNCATE TABLE dw.dim_servico RESTART IDENTITY CASCADE;

INSERT INTO dw.dim_servico (
    servico_id,
    nome,
    prazo_horas
)
SELECT
    servico_id_norm,
    nome_norm,
    prazo_horas_int
FROM tmp_servicos_classificados
WHERE motivo IS NULL
ORDER BY servico_id_norm;

INSERT INTO quality.rejeitados (
    carga_id,
    fonte,
    registro_identificador,
    motivo,
    detalhe
)
SELECT
    current_setting('saneamento.carga_id')::bigint,
    'servicos',
    COALESCE(servico_id_norm, 'linha:' || linha_origem::text),
    motivo,
    detalhe
FROM tmp_servicos_classificados
WHERE motivo IS NOT NULL
ORDER BY linha_origem;
