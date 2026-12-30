-- KPI 2 / História 2: Tempo médio de atendimento (horas corridas) por Serviço.
-- Regra: considera apenas OS com status = 'concluida' (exclui 'cancelada', 'aberta' e 'em_andamento').
-- Parâmetros opcionais (ADR 0004): saneamento.data_inicio, saneamento.data_fim
-- (âncora data_conclusao), saneamento.bairro, saneamento.categoria, saneamento.servico_id
-- e saneamento.incluir_consolidado ('true' adiciona linha final 'consolidado' com a média global
-- exata sem erro de arredondamento).

WITH params AS (
    SELECT
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria,
        NULLIF(current_setting('saneamento.servico_id', true), '') AS servico_id,
        COALESCE(
            NULLIF(current_setting('saneamento.incluir_consolidado', true), ''),
            'false'
        ) = 'true' AS incluir_consolidado
),
os_filtradas AS (
    SELECT
        os.ordem_servico_sk,
        os.servico_sk,
        os.data_abertura,
        os.data_conclusao
    FROM params AS p
    CROSS JOIN dw.fato_ordem_servico AS os
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = os.imovel_sk
    JOIN dw.dim_servico AS s
        ON s.servico_sk = os.servico_sk
    JOIN dw.dim_data AS d
        ON d.data_sk = os.data_conclusao_sk
    WHERE os.status = 'concluida'
      AND (p.data_inicio IS NULL OR d.data >= p.data_inicio)
      AND (p.data_fim IS NULL OR d.data <= p.data_fim)
      AND (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
      AND (p.servico_id IS NULL OR s.servico_id = p.servico_id)
)
SELECT
    servico_id,
    servico_nome,
    prazo_horas,
    os_concluidas,
    tempo_medio_horas
FROM (
    SELECT
        0 AS ordem_grupo,
        s.servico_id,
        s.nome AS servico_nome,
        s.prazo_horas,
        COUNT(os.ordem_servico_sk)::integer AS os_concluidas,
        ROUND(
            AVG(EXTRACT(EPOCH FROM (os.data_conclusao - os.data_abertura)) / 3600.0)::numeric,
            2
        ) AS tempo_medio_horas
    FROM params AS p
    CROSS JOIN dw.dim_servico AS s
    LEFT JOIN os_filtradas AS os
        ON os.servico_sk = s.servico_sk
    WHERE (p.servico_id IS NULL OR s.servico_id = p.servico_id)
    GROUP BY s.servico_sk, s.servico_id, s.nome, s.prazo_horas

    UNION ALL

    SELECT
        1 AS ordem_grupo,
        'consolidado' AS servico_id,
        'Consolidado' AS servico_nome,
        0 AS prazo_horas,
        COUNT(os.ordem_servico_sk)::integer AS os_concluidas,
        ROUND(
            AVG(EXTRACT(EPOCH FROM (os.data_conclusao - os.data_abertura)) / 3600.0)::numeric,
            2
        ) AS tempo_medio_horas
    FROM params AS p
    LEFT JOIN os_filtradas AS os
        ON TRUE
    WHERE p.incluir_consolidado
    GROUP BY p.incluir_consolidado
) AS resultado
ORDER BY ordem_grupo, tempo_medio_horas DESC NULLS LAST, servico_id;
