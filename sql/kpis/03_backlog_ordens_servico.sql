-- KPI 3: Backlog de Ordens de Serviço na data de referência.
-- Definição: OS com status 'aberta' ou 'em_andamento' abertas até a data de referência.
-- Regra: exclui 'cancelada' e 'concluida'.
-- Parâmetro opcional: SET LOCAL saneamento.data_referencia = 'YYYY-MM-DD'.
-- Fallback: data_carga da última carga com status = 'sucesso', ou CURRENT_DATE.

WITH parametro AS (
    SELECT COALESCE(
        NULLIF(current_setting('saneamento.data_referencia', true), '')::date,
        (
            SELECT c.data_carga
            FROM quality.log_cargas AS c
            WHERE c.status = 'sucesso'
            ORDER BY c.carga_id DESC
            LIMIT 1
        ),
        CURRENT_DATE
    ) AS data_referencia
)
SELECT
    p.data_referencia,
    COUNT(os.ordem_servico_sk)::integer AS total_backlog,
    COUNT(os.ordem_servico_sk) FILTER (WHERE os.status = 'aberta')::integer AS abertas,
    COUNT(os.ordem_servico_sk) FILTER (WHERE os.status = 'em_andamento')::integer AS em_andamento
FROM parametro AS p
LEFT JOIN dw.fato_ordem_servico AS os
    ON os.status IN ('aberta', 'em_andamento')
   AND os.data_abertura::date <= p.data_referencia
GROUP BY p.data_referencia;
