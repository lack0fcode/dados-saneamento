-- KPI 3: Backlog de Ordens de Serviço na data de referência.
-- Definição: OS com status 'aberta' ou 'em_andamento' abertas até a data de referência.
-- Regra: exclui 'cancelada' e 'concluida'; não é recortado por Período (data_inicio/data_fim).
-- Parâmetros opcionais (ADR 0004): saneamento.data_referencia ('YYYY-MM-DD'),
-- saneamento.bairro, saneamento.categoria, saneamento.servico_id.
-- Fallback de data_referencia: data_carga da última carga com status = 'sucesso', ou CURRENT_DATE.

WITH parametro AS (
    SELECT
        COALESCE(
            NULLIF(current_setting('saneamento.data_referencia', true), '')::date,
            (
                SELECT c.data_carga
                FROM quality.log_cargas AS c
                WHERE c.status = 'sucesso'
                ORDER BY c.carga_id DESC
                LIMIT 1
            ),
            CURRENT_DATE
        ) AS data_referencia,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria,
        NULLIF(current_setting('saneamento.servico_id', true), '') AS servico_id
),
os_backlog AS (
    SELECT
        os.ordem_servico_sk,
        os.status
    FROM parametro AS p
    CROSS JOIN dw.fato_ordem_servico AS os
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = os.imovel_sk
    JOIN dw.dim_servico AS s
        ON s.servico_sk = os.servico_sk
    WHERE os.status IN ('aberta', 'em_andamento')
      AND os.data_abertura::date <= p.data_referencia
      AND (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
      AND (p.servico_id IS NULL OR s.servico_id = p.servico_id)
)
SELECT
    p.data_referencia,
    COUNT(os.ordem_servico_sk)::integer AS total_backlog,
    COUNT(os.ordem_servico_sk) FILTER (WHERE os.status = 'aberta')::integer AS abertas,
    COUNT(os.ordem_servico_sk) FILTER (WHERE os.status = 'em_andamento')::integer AS em_andamento
FROM parametro AS p
LEFT JOIN os_backlog AS os
    ON TRUE
GROUP BY p.data_referencia;
