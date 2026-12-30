-- KPI 1 / História 1: OS no prazo (%) por mês.
-- Definição: OS concluídas dentro do prazo do Serviço (horas corridas) ÷ OS concluídas.
-- Regra: apenas status = 'concluida' (exclui 'cancelada', 'aberta' e 'em_andamento').
-- Parâmetros opcionais (ADR 0004): saneamento.data_inicio, saneamento.data_fim
-- (âncora data_conclusao), saneamento.bairro, saneamento.categoria, saneamento.servico_id.

WITH params AS (
    SELECT
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria,
        NULLIF(current_setting('saneamento.servico_id', true), '') AS servico_id
),
avaliadas AS (
    SELECT
        d.ano_mes,
        (
            EXTRACT(EPOCH FROM (os.data_conclusao - os.data_abertura))
            <= (s.prazo_horas * 3600)
        ) AS no_prazo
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
    ano_mes,
    COUNT(*)::integer AS os_concluidas,
    COUNT(*) FILTER (WHERE no_prazo)::integer AS os_no_prazo,
    COUNT(*) FILTER (WHERE NOT no_prazo)::integer AS os_fora_prazo,
    ROUND(
        (100.0 * COUNT(*) FILTER (WHERE no_prazo) / NULLIF(COUNT(*), 0))::numeric,
        2
    ) AS pct_no_prazo
FROM avaliadas
GROUP BY ano_mes
ORDER BY ano_mes;
