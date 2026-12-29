-- Transformação transacional de Chamados: staging.chamados -> dw.fato_chamado e quality.rejeitados.
-- Depende de dw.dim_imovel já populada na mesma transação.
-- Parâmetros via GUCs locais da transação:
--   saneamento.data_carga (DATE em ISO YYYY-MM-DD)
--   saneamento.carga_id   (BIGINT)

CREATE TEMP TABLE tmp_chamados_classificados ON COMMIT DROP AS
WITH normalizado AS (
    SELECT
        c.linha_origem,
        NULLIF(btrim(c.chamado_id), '') AS chamado_id_norm,
        NULLIF(btrim(c.imovel_id), '') AS imovel_id_norm,
        NULLIF(lower(btrim(c.tipo)), '') AS tipo_norm,
        NULLIF(lower(btrim(c.canal)), '') AS canal_norm,
        NULLIF(btrim(c.motivo_contato), '') AS motivo_contato_norm,
        NULLIF(lower(btrim(c.status)), '') AS status_norm,
        NULLIF(btrim(c.data_abertura), '') AS data_abertura_txt,
        NULLIF(btrim(c.data_encerramento), '') AS data_encerramento_txt,
        staging.parse_data_iso(c.data_abertura) AS dt_abertura,
        staging.parse_data_iso(c.data_encerramento) AS dt_encerramento,
        i.imovel_sk,
        current_setting('saneamento.data_carga')::date AS dt_carga
    FROM staging.chamados AS c
    LEFT JOIN dw.dim_imovel AS i
        ON i.imovel_id = NULLIF(btrim(c.imovel_id), '')
),
validado AS (
    SELECT
        *,
        CASE
            WHEN chamado_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório chamado_id ausente']
            WHEN imovel_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório imovel_id ausente']
            WHEN tipo_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório tipo ausente']
            WHEN tipo_norm NOT IN ('solicitação', 'informação', 'reclamação')
                THEN ARRAY['campo_obrigatorio', 'tipo fora do domínio permitido']
            WHEN canal_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório canal ausente']
            WHEN canal_norm NOT IN ('telefone', 'whatsapp', 'app', 'portal', 'presencial')
                THEN ARRAY['campo_obrigatorio', 'canal fora do domínio permitido']
            WHEN motivo_contato_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório motivo_contato ausente']
            WHEN status_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório status ausente']
            WHEN status_norm NOT IN ('aberto', 'encerrado')
                THEN ARRAY['campo_obrigatorio', 'status fora do domínio permitido']
            WHEN data_abertura_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório data_abertura ausente']
            WHEN status_norm = 'encerrado' AND data_encerramento_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Chamado encerrado exige data_encerramento']
            WHEN dt_abertura IS NULL
                THEN ARRAY['data_incoerente', 'data_abertura em formato ou calendário inválido']
            WHEN dt_abertura > dt_carga
                THEN ARRAY['data_incoerente', 'data_abertura posterior à data de carga']
            WHEN data_encerramento_txt IS NOT NULL AND dt_encerramento IS NULL
                THEN ARRAY['data_incoerente', 'data_encerramento em formato ou calendário inválido']
            WHEN dt_encerramento IS NOT NULL AND dt_encerramento < dt_abertura
                THEN ARRAY['data_incoerente', 'data_encerramento anterior à data_abertura']
            WHEN dt_encerramento IS NOT NULL AND dt_encerramento > dt_carga
                THEN ARRAY['data_incoerente', 'data_encerramento posterior à data de carga']
            WHEN status_norm = 'aberto' AND dt_encerramento IS NOT NULL
                THEN ARRAY['data_incoerente', 'Chamado aberto não pode possuir data_encerramento']
            WHEN imovel_sk IS NULL
                THEN ARRAY['chave_inexistente', 'imovel_id não encontrado em dw.dim_imovel']
            ELSE NULL
        END AS erro_base
    FROM normalizado
),
deduplicado AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL THEN
                ROW_NUMBER() OVER (PARTITION BY chamado_id_norm ORDER BY linha_origem)
            ELSE NULL
        END AS rn_chamado
    FROM validado
)
SELECT
    linha_origem,
    chamado_id_norm,
    imovel_sk,
    dt_abertura,
    dt_encerramento,
    tipo_norm AS tipo,
    canal_norm AS canal,
    motivo_contato_norm AS motivo_contato,
    status_norm AS status,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[1]
        WHEN rn_chamado > 1 THEN 'duplicado'
        ELSE NULL
    END AS motivo,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[2]
        WHEN rn_chamado > 1 THEN 'chamado_id duplicado na mesma carga'
        ELSE NULL
    END AS detalhe
FROM deduplicado;

TRUNCATE TABLE dw.fato_chamado RESTART IDENTITY;

SELECT dw.garantir_dim_data(
    (SELECT MIN(dt_abertura) FROM tmp_chamados_classificados WHERE motivo IS NULL),
    (
        SELECT GREATEST(
            MAX(dt_abertura),
            COALESCE(MAX(dt_encerramento), MAX(dt_abertura))
        )
        FROM tmp_chamados_classificados
        WHERE motivo IS NULL
    )
);

INSERT INTO dw.fato_chamado (
    chamado_id,
    imovel_sk,
    data_abertura,
    data_abertura_sk,
    data_encerramento,
    data_encerramento_sk,
    tipo,
    canal,
    motivo_contato,
    status
)
SELECT
    chamado_id_norm,
    imovel_sk,
    dt_abertura,
    TO_CHAR(dt_abertura, 'YYYYMMDD')::integer,
    dt_encerramento,
    CASE
        WHEN dt_encerramento IS NOT NULL THEN TO_CHAR(dt_encerramento, 'YYYYMMDD')::integer
        ELSE NULL
    END,
    tipo,
    canal,
    motivo_contato,
    status
FROM tmp_chamados_classificados
WHERE motivo IS NULL
ORDER BY chamado_id_norm;

INSERT INTO quality.rejeitados (
    carga_id,
    fonte,
    registro_identificador,
    motivo,
    detalhe
)
SELECT
    current_setting('saneamento.carga_id')::bigint,
    'chamados',
    COALESCE(chamado_id_norm, 'linha:' || linha_origem::text),
    motivo,
    detalhe
FROM tmp_chamados_classificados
WHERE motivo IS NOT NULL
ORDER BY linha_origem;
