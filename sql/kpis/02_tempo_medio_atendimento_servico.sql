-- KPI 2 / História 2: Tempo médio de atendimento (horas corridas) por Serviço.
-- Regra: considera apenas OS com status = 'concluida' (exclui 'cancelada', 'aberta' e 'em_andamento').

SELECT
    s.servico_id,
    s.nome AS servico_nome,
    s.prazo_horas,
    COUNT(os.ordem_servico_sk)::integer AS os_concluidas,
    ROUND(
        AVG(EXTRACT(EPOCH FROM (os.data_conclusao - os.data_abertura)) / 3600.0)::numeric,
        2
    ) AS tempo_medio_horas
FROM dw.dim_servico AS s
LEFT JOIN dw.fato_ordem_servico AS os
    ON os.servico_sk = s.servico_sk
   AND os.status = 'concluida'
GROUP BY s.servico_sk, s.servico_id, s.nome, s.prazo_horas
ORDER BY tempo_medio_horas DESC NULLS LAST, s.servico_id;
