-- História 4 / KPI 4: Listagem de Imóveis com Reincidência.
-- Regra: exclui OS com status = 'cancelada' e usa janela de 30 dias corridos
-- entre datas de abertura do mesmo Imóvel e mesmo Serviço sobre o histórico completo
-- não cancelado antes de aplicar o filtro de Período (âncora data_abertura).
-- Parâmetros opcionais (ADR 0004): saneamento.data_inicio, saneamento.data_fim,
-- saneamento.bairro, saneamento.categoria, saneamento.servico_id.

WITH params AS (
    SELECT
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria,
        NULLIF(current_setting('saneamento.servico_id', true), '') AS servico_id
),
ordenadas AS (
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
FROM params AS p
CROSS JOIN reincidentes AS r
JOIN dw.dim_imovel AS i
    ON i.imovel_sk = r.imovel_sk
JOIN dw.dim_servico AS s
    ON s.servico_sk = r.servico_sk
WHERE (p.data_inicio IS NULL OR r.dt_abertura >= p.data_inicio)
  AND (p.data_fim IS NULL OR r.dt_abertura <= p.data_fim)
  AND (p.bairro IS NULL OR i.bairro = p.bairro)
  AND (p.categoria IS NULL OR i.categoria = p.categoria)
  AND (p.servico_id IS NULL OR s.servico_id = p.servico_id)
GROUP BY i.imovel_id, i.bairro, i.categoria, i.status, s.servico_id, s.nome
ORDER BY qtd_reincidencias DESC, ultima_reincidencia DESC, i.imovel_id, s.servico_id;
