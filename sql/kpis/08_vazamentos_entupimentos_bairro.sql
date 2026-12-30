-- História 3: Vazamentos e entupimentos por bairro.
-- Regra: exclui Ordens de Serviço com status = 'cancelada' e permanece fixo nos
-- Serviços 'Vazamento' e 'Entupimento' (saneamento.servico_id é ignorado).
-- Parâmetros opcionais (ADR 0004): saneamento.data_inicio, saneamento.data_fim
-- (âncora data_abertura da OS), saneamento.bairro, saneamento.categoria.

WITH params AS (
    SELECT
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria
),
bairros AS (
    SELECT DISTINCT i.bairro
    FROM params AS p
    CROSS JOIN dw.dim_imovel AS i
    WHERE (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
),
ocorrencias AS (
    SELECT
        i.bairro,
        COUNT(*) FILTER (WHERE s.nome = 'Vazamento')::integer AS vazamentos,
        COUNT(*) FILTER (WHERE s.nome = 'Entupimento')::integer AS entupimentos
    FROM params AS p
    CROSS JOIN dw.fato_ordem_servico AS os
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = os.imovel_sk
    JOIN dw.dim_servico AS s
        ON s.servico_sk = os.servico_sk
    WHERE os.status <> 'cancelada'
      AND s.nome IN ('Vazamento', 'Entupimento')
      AND (p.data_inicio IS NULL OR os.data_abertura::date >= p.data_inicio)
      AND (p.data_fim IS NULL OR os.data_abertura::date <= p.data_fim)
      AND (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
    GROUP BY i.bairro
)
SELECT
    b.bairro,
    COALESCE(o.vazamentos, 0)::integer AS vazamentos,
    COALESCE(o.entupimentos, 0)::integer AS entupimentos,
    (COALESCE(o.vazamentos, 0) + COALESCE(o.entupimentos, 0))::integer AS total_ocorrencias
FROM bairros AS b
LEFT JOIN ocorrencias AS o
    ON o.bairro = b.bairro
ORDER BY total_ocorrencias DESC, b.bairro;
