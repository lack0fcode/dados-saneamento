-- História 3: Vazamentos e entupimentos por bairro.
-- Regra: exclui Ordens de Serviço com status = 'cancelada'.

WITH bairros AS (
    SELECT DISTINCT bairro
    FROM dw.dim_imovel
),
ocorrencias AS (
    SELECT
        i.bairro,
        COUNT(*) FILTER (WHERE s.nome = 'Vazamento')::integer AS vazamentos,
        COUNT(*) FILTER (WHERE s.nome = 'Entupimento')::integer AS entupimentos
    FROM dw.fato_ordem_servico AS os
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = os.imovel_sk
    JOIN dw.dim_servico AS s
        ON s.servico_sk = os.servico_sk
    WHERE os.status <> 'cancelada'
      AND s.nome IN ('Vazamento', 'Entupimento')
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
