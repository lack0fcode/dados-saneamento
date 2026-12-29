-- História 7: Histórico e status das cargas (incluindo sucessos e falhas).

SELECT
    c.carga_id,
    c.data_carga,
    c.status,
    c.iniciada_em,
    c.finalizada_em,
    ROUND(EXTRACT(EPOCH FROM (c.finalizada_em - c.iniciada_em))::numeric, 2) AS duracao_segundos,
    COUNT(f.id)::integer AS qtd_fontes,
    COALESCE(SUM(f.recebidos), 0)::integer AS total_recebidos,
    COALESCE(SUM(f.aceitos), 0)::integer AS total_aceitos,
    COALESCE(SUM(f.rejeitados), 0)::integer AS total_rejeitados,
    ROUND(
        (100.0 * SUM(f.rejeitados) / NULLIF(SUM(f.recebidos), 0))::numeric,
        2
    ) AS taxa_rejeicao_pct,
    c.mensagem_erro
FROM quality.log_cargas AS c
LEFT JOIN quality.log_cargas_fontes AS f
    ON f.carga_id = c.carga_id
GROUP BY
    c.carga_id,
    c.data_carga,
    c.status,
    c.iniciada_em,
    c.finalizada_em,
    c.mensagem_erro
ORDER BY c.carga_id DESC;
