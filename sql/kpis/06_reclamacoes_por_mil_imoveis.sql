-- KPI 5: Reclamações por mil imóveis ativos, por bairro.
-- Definição: Reclamações (tipo = 'reclamação') ÷ Imóveis ativos do bairro × 1.000.
-- Regra: Imóveis com status 'inativo' permanecem no dw (exibidos em imoveis_totais),
-- mas ficam fora do denominador imoveis_ativos. dw.fato_chamado não possui servico_sk:
-- saneamento.servico_id é ignorado.
-- Parâmetros opcionais (ADR 0004): saneamento.data_inicio, saneamento.data_fim
-- (âncora data_abertura do Chamado), saneamento.bairro, saneamento.categoria
-- (filtra numerador e denominador).

WITH params AS (
    SELECT
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria
),
imoveis_por_bairro AS (
    SELECT
        i.bairro,
        COUNT(*) FILTER (WHERE i.status = 'ativo')::integer AS imoveis_ativos,
        COUNT(*)::integer AS imoveis_totais
    FROM params AS p
    CROSS JOIN dw.dim_imovel AS i
    WHERE (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
    GROUP BY i.bairro
),
reclamacoes_por_bairro AS (
    SELECT
        i.bairro,
        COUNT(*)::integer AS reclamacoes
    FROM params AS p
    CROSS JOIN dw.fato_chamado AS c
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = c.imovel_sk
    WHERE c.tipo = 'reclamação'
      AND (p.data_inicio IS NULL OR c.data_abertura >= p.data_inicio)
      AND (p.data_fim IS NULL OR c.data_abertura <= p.data_fim)
      AND (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
    GROUP BY i.bairro
)
SELECT
    ib.bairro,
    COALESCE(r.reclamacoes, 0)::integer AS reclamacoes,
    ib.imoveis_ativos,
    ib.imoveis_totais,
    ROUND(
        (COALESCE(r.reclamacoes, 0) * 1000.0 / NULLIF(ib.imoveis_ativos, 0))::numeric,
        2
    ) AS reclamacoes_por_mil_imoveis
FROM imoveis_por_bairro AS ib
LEFT JOIN reclamacoes_por_bairro AS r
    ON r.bairro = ib.bairro
ORDER BY reclamacoes_por_mil_imoveis DESC NULLS LAST, ib.bairro;
