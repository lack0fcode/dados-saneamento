-- KPI 6: Taxa de rejeição por fonte e no consolidado (última carga com status = 'sucesso').
-- Definição: registros rejeitados ÷ registros recebidos × 100.
-- Parâmetro opcional (ADR 0004): saneamento.fonte. saneamento.motivo não se aplica
-- (quality.log_cargas_fontes agrega por Fonte sem quebra por motivo).

WITH params AS (
    SELECT NULLIF(current_setting('saneamento.fonte', true), '') AS fonte
),
ultima_carga_sucesso AS (
    SELECT c.carga_id
    FROM quality.log_cargas AS c
    WHERE c.status = 'sucesso'
    ORDER BY c.carga_id DESC
    LIMIT 1
)
SELECT
    u.carga_id,
    COALESCE(f.fonte, 'consolidado') AS fonte,
    SUM(f.recebidos)::integer AS recebidos,
    SUM(f.aceitos)::integer AS aceitos,
    SUM(f.rejeitados)::integer AS rejeitados,
    ROUND(
        (100.0 * SUM(f.rejeitados) / NULLIF(SUM(f.recebidos), 0))::numeric,
        2
    ) AS taxa_rejeicao_pct
FROM params AS p
CROSS JOIN ultima_carga_sucesso AS u
JOIN quality.log_cargas_fontes AS f
    ON f.carga_id = u.carga_id
WHERE (p.fonte IS NULL OR f.fonte = p.fonte)
GROUP BY u.carga_id, GROUPING SETS ((f.fonte), ())
HAVING COUNT(f.id) > 0
ORDER BY GROUPING(f.fonte), MIN(f.id);
