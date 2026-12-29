-- KPI 5: Reclamações por mil imóveis ativos, por bairro.
-- Definição: Reclamações (tipo = 'reclamação') ÷ Imóveis ativos do bairro × 1.000.
-- Regra: Imóveis com status 'inativo' permanecem no dw (exibidos em imoveis_totais),
-- mas ficam fora do denominador imoveis_ativos.

WITH imoveis_por_bairro AS (
    SELECT
        i.bairro,
        COUNT(*) FILTER (WHERE i.status = 'ativo')::integer AS imoveis_ativos,
        COUNT(*)::integer AS imoveis_totais
    FROM dw.dim_imovel AS i
    GROUP BY i.bairro
),
reclamacoes_por_bairro AS (
    SELECT
        i.bairro,
        COUNT(*)::integer AS reclamacoes
    FROM dw.fato_chamado AS c
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = c.imovel_sk
    WHERE c.tipo = 'reclamação'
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
