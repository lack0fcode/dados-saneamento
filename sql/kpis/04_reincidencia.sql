-- KPI 4: Taxa de Reincidência (%).
-- Definição: OS (não canceladas) com outra do mesmo Serviço, no mesmo Imóvel,
-- nos 30 dias corridos anteriores (entre datas de abertura) ÷ total de OS não canceladas.
-- Regra: exclui OS com status = 'cancelada'.

WITH ordenadas AS (
    SELECT
        os.ordem_servico_id,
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
        (dt_abertura_anterior IS NOT NULL AND (dt_abertura - dt_abertura_anterior) <= 30)
            AS eh_reincidente
    FROM ordenadas
)
SELECT
    COUNT(*)::integer AS os_nao_canceladas,
    COUNT(*) FILTER (WHERE eh_reincidente)::integer AS os_reincidentes,
    ROUND(
        (100.0 * COUNT(*) FILTER (WHERE eh_reincidente) / NULLIF(COUNT(*), 0))::numeric,
        2
    ) AS pct_reincidencia
FROM classificadas;
