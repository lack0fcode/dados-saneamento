-- KPI 1 / História 1: OS no prazo (%) por mês.
-- Definição: OS concluídas dentro do prazo do Serviço (horas corridas) ÷ OS concluídas.
-- Regra: apenas status = 'concluida' (exclui 'cancelada', 'aberta' e 'em_andamento').

WITH avaliadas AS (
    SELECT
        d.ano_mes,
        (
            EXTRACT(EPOCH FROM (os.data_conclusao - os.data_abertura))
            <= (s.prazo_horas * 3600)
        ) AS no_prazo
    FROM dw.fato_ordem_servico AS os
    JOIN dw.dim_servico AS s
        ON s.servico_sk = os.servico_sk
    JOIN dw.dim_data AS d
        ON d.data_sk = os.data_conclusao_sk
    WHERE os.status = 'concluida'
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
