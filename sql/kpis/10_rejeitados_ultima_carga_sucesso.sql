-- História 6: Registros rejeitados da última carga com status = 'sucesso' e o motivo.
-- Regra (ADR 0002): falhas posteriores não escondem os rejeitados da última carga bem-sucedida.

WITH ultima_carga_sucesso AS (
    SELECT
        c.carga_id,
        c.data_carga
    FROM quality.log_cargas AS c
    WHERE c.status = 'sucesso'
    ORDER BY c.carga_id DESC
    LIMIT 1
)
SELECT
    u.carga_id,
    u.data_carga,
    r.fonte,
    r.registro_identificador,
    r.motivo,
    r.detalhe,
    r.registrado_em
FROM ultima_carga_sucesso AS u
JOIN quality.rejeitados AS r
    ON r.carga_id = u.carga_id
ORDER BY r.fonte, r.motivo, r.id;
