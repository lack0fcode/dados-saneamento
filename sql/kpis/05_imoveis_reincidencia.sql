-- História 4 / KPI 4: Listagem de Imóveis com Reincidência.
-- Regra: exclui OS com status = 'cancelada' e usa janela de 30 dias corridos
-- entre datas de abertura do mesmo Imóvel e mesmo Serviço.

WITH ordenadas AS (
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
reincidentes AS (
    SELECT
        imovel_sk,
        servico_sk,
        dt_abertura
    FROM ordenadas
    WHERE dt_abertura_anterior IS NOT NULL
      AND (dt_abertura - dt_abertura_anterior) <= 30
)
SELECT
    i.imovel_id,
    i.bairro,
    i.categoria,
    i.status AS status_imovel,
    s.servico_id,
    s.nome AS servico_nome,
    COUNT(*)::integer AS qtd_reincidencias,
    MIN(r.dt_abertura) AS primeira_reincidencia,
    MAX(r.dt_abertura) AS ultima_reincidencia
FROM reincidentes AS r
JOIN dw.dim_imovel AS i
    ON i.imovel_sk = r.imovel_sk
JOIN dw.dim_servico AS s
    ON s.servico_sk = r.servico_sk
GROUP BY i.imovel_id, i.bairro, i.categoria, i.status, s.servico_id, s.nome
ORDER BY qtd_reincidencias DESC, ultima_reincidencia DESC, i.imovel_id, s.servico_id;
