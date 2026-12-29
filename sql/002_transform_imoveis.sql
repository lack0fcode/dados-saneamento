-- Transformação transacional de Imóveis: staging.imoveis -> dw.dim_data, dw.dim_imovel e quality.rejeitados.
-- Parâmetros via GUCs locais da transação:
--   saneamento.data_carga (DATE em ISO YYYY-MM-DD)
--   saneamento.carga_id   (BIGINT)

CREATE TEMP TABLE tmp_imoveis_classificados ON COMMIT DROP AS
WITH normalizado AS (
    SELECT
        linha_origem,
        NULLIF(btrim(imovel_id), '') AS imovel_id_norm,
        NULLIF(btrim(bairro), '') AS bairro_norm,
        NULLIF(lower(btrim(categoria)), '') AS categoria_norm,
        NULLIF(lower(btrim(status)), '') AS status_norm,
        NULLIF(btrim(data_cadastro), '') AS data_cadastro_txt,
        NULLIF(btrim(data_inativacao), '') AS data_inativacao_txt,
        staging.parse_data_iso(data_cadastro) AS dt_cadastro,
        staging.parse_data_iso(data_inativacao) AS dt_inativacao,
        current_setting('saneamento.data_carga')::date AS dt_carga
    FROM staging.imoveis
),
validado AS (
    SELECT
        *,
        CASE
            WHEN imovel_id_norm IS NULL THEN 'campo_obrigatorio'
            WHEN bairro_norm IS NULL THEN 'campo_obrigatorio'
            WHEN categoria_norm IS NULL
                 OR categoria_norm NOT IN ('residencial', 'comercial', 'industrial', 'publico')
                THEN 'campo_obrigatorio'
            WHEN status_norm IS NULL
                 OR status_norm NOT IN ('ativo', 'inativo')
                THEN 'campo_obrigatorio'
            WHEN data_cadastro_txt IS NULL THEN 'campo_obrigatorio'
            WHEN dt_cadastro IS NULL THEN 'data_incoerente'
            WHEN dt_cadastro > dt_carga THEN 'data_incoerente'
            WHEN data_inativacao_txt IS NOT NULL AND dt_inativacao IS NULL THEN 'data_incoerente'
            WHEN dt_inativacao IS NOT NULL AND dt_inativacao < dt_cadastro THEN 'data_incoerente'
            WHEN dt_inativacao IS NOT NULL AND dt_inativacao > dt_carga THEN 'data_incoerente'
            WHEN status_norm = 'ativo' AND dt_inativacao IS NOT NULL THEN 'data_incoerente'
            ELSE NULL
        END AS motivo_base,
        CASE
            WHEN imovel_id_norm IS NULL THEN 'Campo obrigatório imovel_id ausente'
            WHEN bairro_norm IS NULL THEN 'Campo obrigatório bairro ausente'
            WHEN categoria_norm IS NULL THEN 'Campo obrigatório categoria ausente'
            WHEN categoria_norm NOT IN ('residencial', 'comercial', 'industrial', 'publico')
                THEN 'Categoria inválida fora do domínio permitido'
            WHEN status_norm IS NULL THEN 'Campo obrigatório status ausente'
            WHEN status_norm NOT IN ('ativo', 'inativo')
                THEN 'Status inválido fora do domínio permitido'
            WHEN data_cadastro_txt IS NULL THEN 'Campo obrigatório data_cadastro ausente'
            WHEN dt_cadastro IS NULL THEN 'data_cadastro em formato ou calendário inválido'
            WHEN dt_cadastro > dt_carga THEN 'data_cadastro posterior à data de carga'
            WHEN data_inativacao_txt IS NOT NULL AND dt_inativacao IS NULL
                THEN 'data_inativacao em formato ou calendário inválido'
            WHEN dt_inativacao IS NOT NULL AND dt_inativacao < dt_cadastro
                THEN 'data_inativacao anterior à data_cadastro'
            WHEN dt_inativacao IS NOT NULL AND dt_inativacao > dt_carga
                THEN 'data_inativacao posterior à data de carga'
            WHEN status_norm = 'ativo' AND dt_inativacao IS NOT NULL
                THEN 'Imóvel ativo não pode possuir data_inativacao'
            ELSE NULL
        END AS detalhe_base
    FROM normalizado
),
deduplicado AS (
    SELECT
        *,
        CASE
            WHEN motivo_base IS NULL THEN
                ROW_NUMBER() OVER (PARTITION BY imovel_id_norm ORDER BY linha_origem)
            ELSE NULL
        END AS rn_imovel
    FROM validado
)
SELECT
    linha_origem,
    imovel_id_norm,
    bairro_norm,
    categoria_norm,
    status_norm,
    dt_cadastro,
    dt_inativacao,
    dt_carga,
    CASE
        WHEN motivo_base IS NOT NULL THEN motivo_base
        WHEN rn_imovel > 1 THEN 'duplicado'
        ELSE NULL
    END AS motivo,
    CASE
        WHEN motivo_base IS NOT NULL THEN detalhe_base
        WHEN rn_imovel > 1 THEN 'imovel_id duplicado na mesma carga'
        ELSE NULL
    END AS detalhe
FROM deduplicado;

TRUNCATE TABLE dw.dim_imovel, dw.dim_data RESTART IDENTITY CASCADE;

INSERT INTO dw.dim_data (
    data_sk,
    data,
    ano,
    mes,
    nome_mes,
    trimestre,
    dia,
    dia_semana,
    nome_dia_semana,
    ano_mes,
    eh_fim_de_semana
)
SELECT
    TO_CHAR(d, 'YYYYMMDD')::integer AS data_sk,
    d::date AS data,
    EXTRACT(YEAR FROM d)::smallint AS ano,
    EXTRACT(MONTH FROM d)::smallint AS mes,
    (ARRAY[
        'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
        'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'
    ])[EXTRACT(MONTH FROM d)::integer] AS nome_mes,
    EXTRACT(QUARTER FROM d)::smallint AS trimestre,
    EXTRACT(DAY FROM d)::smallint AS dia,
    EXTRACT(DOW FROM d)::smallint AS dia_semana,
    (ARRAY[
        'Domingo', 'Segunda-feira', 'Terça-feira', 'Quarta-feira',
        'Quinta-feira', 'Sexta-feira', 'Sábado'
    ])[EXTRACT(DOW FROM d)::integer + 1] AS nome_dia_semana,
    TO_CHAR(d, 'YYYY-MM') AS ano_mes,
    EXTRACT(DOW FROM d) IN (0, 6) AS eh_fim_de_semana
FROM (
    SELECT
        generate_series(
            LEAST(
                COALESCE(
                    (SELECT MIN(dt_cadastro) FROM tmp_imoveis_classificados WHERE motivo IS NULL),
                    current_setting('saneamento.data_carga')::date
                ),
                current_setting('saneamento.data_carga')::date - 365
            ),
            current_setting('saneamento.data_carga')::date,
            INTERVAL '1 day'
        )::date AS d
) AS calendario;

INSERT INTO dw.dim_imovel (
    imovel_id,
    bairro,
    categoria,
    status,
    data_cadastro,
    data_cadastro_sk,
    data_inativacao
)
SELECT
    imovel_id_norm,
    bairro_norm,
    categoria_norm,
    status_norm,
    dt_cadastro,
    TO_CHAR(dt_cadastro, 'YYYYMMDD')::integer,
    dt_inativacao
FROM tmp_imoveis_classificados
WHERE motivo IS NULL
ORDER BY imovel_id_norm;

INSERT INTO quality.rejeitados (
    carga_id,
    fonte,
    registro_identificador,
    motivo,
    detalhe
)
SELECT
    current_setting('saneamento.carga_id')::bigint,
    'imoveis',
    COALESCE(imovel_id_norm, 'linha:' || linha_origem::text),
    motivo,
    detalhe
FROM tmp_imoveis_classificados
WHERE motivo IS NOT NULL
ORDER BY linha_origem;
