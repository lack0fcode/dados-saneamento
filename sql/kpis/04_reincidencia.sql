-- KPI 4: Taxa de Reincidência (%).
-- Definição: OS (não canceladas) com outra do mesmo Serviço, no mesmo Imóvel,
-- nos 30 dias corridos anteriores (entre datas de abertura) ÷ total de OS não canceladas.
-- Regra: exclui OS com status = 'cancelada' e classifica a reincidência sobre o histórico
-- completo não cancelado antes de aplicar o filtro de Período (âncora data_abertura).
-- Parâmetros opcionais (ADR 0004): saneamento.data_inicio, saneamento.data_fim,
-- saneamento.bairro, saneamento.categoria, saneamento.servico_id.

WITH params AS (
    SELECT
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria,
        NULLIF(current_setting('saneamento.servico_id', true), '') AS servico_id
),
ordenadas AS (
    SELECT
        os.ordem_servico_id,
        os.imovel_sk,
        os.servico_sk,
        os.data_abertura::date AS dt_abertura,
        LAG(os.data_abertura::date) OVER (
            PARTITION BY os.imovel_sk, os.servico_sk
            ORDER BY os.data_abertura, os.ordem_servico_id
        ) AS dt_abertura_anterior
    FROM dw.fato_ordem_servico AS os
    WHERE os.status <> 'cancelada'
),
classificadas AS (
    SELECT
        (o.dt_abertura_anterior IS NOT NULL AND (o.dt_abertura - o.dt_abertura_anterior) <= 30)
            AS eh_reincidente
    FROM params AS p
    CROSS JOIN ordenadas AS o
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = o.imovel_sk
    JOIN dw.dim_servico AS s
        ON s.servico_sk = o.servico_sk
    WHERE (p.data_inicio IS NULL OR o.dt_abertura >= p.data_inicio)
      AND (p.data_fim IS NULL OR o.dt_abertura <= p.data_fim)
      AND (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
      AND (p.servico_id IS NULL OR s.servico_id = p.servico_id)
)
SELECT
    COUNT(*)::integer AS os_nao_canceladas,
    COUNT(*) FILTER (WHERE eh_reincidente)::integer AS os_reincidentes,
    ROUND(
        (100.0 * COUNT(*) FILTER (WHERE eh_reincidente) / NULLIF(COUNT(*), 0))::numeric,
        2
    ) AS pct_reincidencia
FROM classificadas;
