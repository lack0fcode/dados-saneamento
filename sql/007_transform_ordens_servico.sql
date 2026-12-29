-- Transformação transacional de Ordens de Serviço:
-- staging.ordens_servico -> dw.fato_ordem_servico e quality.rejeitados.
-- Depende de dw.dim_imovel, dw.dim_servico e dw.fato_chamado já populadas na mesma transação.
-- Parâmetros via GUCs locais da transação:
--   saneamento.data_carga (DATE em ISO YYYY-MM-DD)
--   saneamento.carga_id   (BIGINT)

CREATE TEMP TABLE tmp_ordens_servico_classificadas ON COMMIT DROP AS
WITH normalizado AS (
    SELECT
        o.linha_origem,
        NULLIF(btrim(o.ordem_servico_id), '') AS ordem_servico_id_norm,
        NULLIF(btrim(o.imovel_id), '') AS imovel_id_norm,
        NULLIF(btrim(o.servico_id), '') AS servico_id_norm,
        NULLIF(btrim(o.chamado_id), '') AS chamado_id_norm,
        NULLIF(lower(btrim(o.status)), '') AS status_norm,
        NULLIF(btrim(o.data_abertura), '') AS data_abertura_txt,
        NULLIF(btrim(o.data_conclusao), '') AS data_conclusao_txt,
        staging.parse_timestamp_iso(o.data_abertura) AS ts_abertura,
        staging.parse_timestamp_iso(o.data_conclusao) AS ts_conclusao,
        i.imovel_sk,
        s.servico_sk,
        ch.chamado_sk,
        ch.data_abertura AS dt_abertura_chamado,
        current_setting('saneamento.data_carga')::date AS dt_carga
    FROM staging.ordens_servico AS o
    LEFT JOIN dw.dim_imovel AS i
        ON i.imovel_id = NULLIF(btrim(o.imovel_id), '')
    LEFT JOIN dw.dim_servico AS s
        ON s.servico_id = NULLIF(btrim(o.servico_id), '')
    LEFT JOIN dw.fato_chamado AS ch
        ON ch.chamado_id = NULLIF(btrim(o.chamado_id), '')
),
validado AS (
    SELECT
        *,
        CASE
            WHEN ordem_servico_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório ordem_servico_id ausente']
            WHEN imovel_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório imovel_id ausente']
            WHEN servico_id_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório servico_id ausente']
            WHEN status_norm IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório status ausente']
            WHEN status_norm NOT IN ('aberta', 'em_andamento', 'concluida', 'cancelada')
                THEN ARRAY['campo_obrigatorio', 'status fora do domínio permitido']
            WHEN data_abertura_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Campo obrigatório data_abertura ausente']
            WHEN status_norm = 'concluida' AND data_conclusao_txt IS NULL
                THEN ARRAY['campo_obrigatorio', 'Ordem de Serviço concluída exige data_conclusao']
            WHEN ts_abertura IS NULL
                THEN ARRAY['data_incoerente', 'data_abertura em formato ou calendário inválido']
            WHEN ts_abertura::date > dt_carga
                THEN ARRAY['data_incoerente', 'data_abertura posterior à data de carga']
            WHEN data_conclusao_txt IS NOT NULL AND ts_conclusao IS NULL
                THEN ARRAY['data_incoerente', 'data_conclusao em formato ou calendário inválido']
            WHEN ts_conclusao IS NOT NULL AND ts_conclusao < ts_abertura
                THEN ARRAY['data_incoerente', 'data_conclusao anterior à data_abertura']
            WHEN ts_conclusao IS NOT NULL AND ts_conclusao::date > dt_carga
                THEN ARRAY['data_incoerente', 'data_conclusao posterior à data de carga']
            WHEN status_norm <> 'concluida' AND ts_conclusao IS NOT NULL
                THEN ARRAY[
                    'data_incoerente',
                    'Ordem de Serviço não concluída não pode possuir data_conclusao'
                ]
            WHEN chamado_sk IS NOT NULL AND ts_abertura::date < dt_abertura_chamado
                THEN ARRAY[
                    'data_incoerente',
                    'data_abertura da Ordem de Serviço anterior à data do Chamado'
                ]
            WHEN imovel_sk IS NULL
                THEN ARRAY['chave_inexistente', 'imovel_id não encontrado em dw.dim_imovel']
            WHEN servico_sk IS NULL
                THEN ARRAY['chave_inexistente', 'servico_id não encontrado em dw.dim_servico']
            WHEN chamado_id_norm IS NOT NULL AND chamado_sk IS NULL
                THEN ARRAY['chave_inexistente', 'chamado_id não encontrado em dw.fato_chamado']
            ELSE NULL
        END AS erro_base
    FROM normalizado
),
deduplicado AS (
    SELECT
        *,
        CASE
            WHEN erro_base IS NULL THEN
                ROW_NUMBER() OVER (PARTITION BY ordem_servico_id_norm ORDER BY linha_origem)
            ELSE NULL
        END AS rn_ordem_servico
    FROM validado
)
SELECT
    linha_origem,
    ordem_servico_id_norm,
    imovel_sk,
    servico_sk,
    chamado_sk,
    status_norm AS status,
    ts_abertura,
    ts_conclusao,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[1]
        WHEN rn_ordem_servico > 1 THEN 'duplicado'
        ELSE NULL
    END AS motivo,
    CASE
        WHEN erro_base IS NOT NULL THEN erro_base[2]
        WHEN rn_ordem_servico > 1 THEN 'ordem_servico_id duplicado na mesma carga'
        ELSE NULL
    END AS detalhe
FROM deduplicado;

TRUNCATE TABLE dw.fato_ordem_servico RESTART IDENTITY;

SELECT dw.garantir_dim_data(
    (SELECT MIN(ts_abertura::date) FROM tmp_ordens_servico_classificadas WHERE motivo IS NULL),
    (
        SELECT GREATEST(MAX(ts_abertura::date), MAX(ts_conclusao::date))
        FROM tmp_ordens_servico_classificadas
        WHERE motivo IS NULL
    )
);

INSERT INTO dw.fato_ordem_servico (
    ordem_servico_id,
    imovel_sk,
    servico_sk,
    chamado_sk,
    status,
    data_abertura,
    data_abertura_sk,
    data_conclusao,
    data_conclusao_sk
)
SELECT
    ordem_servico_id_norm,
    imovel_sk,
    servico_sk,
    chamado_sk,
    status,
    ts_abertura,
    TO_CHAR(ts_abertura::date, 'YYYYMMDD')::integer,
    ts_conclusao,
    CASE
        WHEN ts_conclusao IS NOT NULL THEN TO_CHAR(ts_conclusao::date, 'YYYYMMDD')::integer
        ELSE NULL
    END
FROM tmp_ordens_servico_classificadas
WHERE motivo IS NULL
ORDER BY ordem_servico_id_norm;

INSERT INTO quality.rejeitados (
    carga_id,
    fonte,
    registro_identificador,
    motivo,
    detalhe
)
SELECT
    current_setting('saneamento.carga_id')::bigint,
    'ordens_servico',
    COALESCE(ordem_servico_id_norm, 'linha:' || linha_origem::text),
    motivo,
    detalhe
FROM tmp_ordens_servico_classificadas
WHERE motivo IS NOT NULL
ORDER BY linha_origem;
