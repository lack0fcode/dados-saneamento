-- História 5: Comparação diária de Chamados com volume de chuva.
-- Regras (ADR 0004): dw.fato_chuva é medição única da cidade (saneamento.bairro e
-- saneamento.categoria recortam apenas Chamados, preservando a precipitação).
-- dw.fato_chamado não possui servico_sk (saneamento.servico_id é ignorado).
-- Parâmetros opcionais: saneamento.tipo_chamado ('reclamação' | 'solicitação' |
-- 'informação' | 'todos'; padrão 'reclamação'), saneamento.data_inicio,
-- saneamento.data_fim, saneamento.bairro, saneamento.categoria.

WITH parametro AS (
    SELECT
        COALESCE(
            NULLIF(lower(btrim(current_setting('saneamento.tipo_chamado', true))), ''),
            'reclamação'
        ) AS tipo_filtro,
        NULLIF(current_setting('saneamento.data_inicio', true), '')::date AS data_inicio,
        NULLIF(current_setting('saneamento.data_fim', true), '')::date AS data_fim,
        NULLIF(current_setting('saneamento.bairro', true), '') AS bairro,
        NULLIF(current_setting('saneamento.categoria', true), '') AS categoria
),
chamados_por_dia AS (
    SELECT
        c.data_abertura_sk,
        COUNT(*)::integer AS qtd_chamados
    FROM dw.fato_chamado AS c
    JOIN dw.dim_imovel AS i
        ON i.imovel_sk = c.imovel_sk
    CROSS JOIN parametro AS p
    WHERE (p.tipo_filtro = 'todos' OR c.tipo = p.tipo_filtro)
      AND (p.bairro IS NULL OR i.bairro = p.bairro)
      AND (p.categoria IS NULL OR i.categoria = p.categoria)
    GROUP BY c.data_abertura_sk
),
serie_diaria AS (
    SELECT
        COALESCE(ch.data_sk, cpd.data_abertura_sk) AS data_sk,
        ch.precipitacao_mm,
        ch.chuva_mm,
        ch.horas_precipitacao,
        COALESCE(cpd.qtd_chamados, 0)::integer AS qtd_chamados
    FROM dw.fato_chuva AS ch
    FULL OUTER JOIN chamados_por_dia AS cpd
        ON cpd.data_abertura_sk = ch.data_sk
)
SELECT
    d.data,
    d.ano_mes,
    sd.precipitacao_mm,
    sd.chuva_mm,
    sd.horas_precipitacao,
    p.tipo_filtro,
    sd.qtd_chamados
FROM serie_diaria AS sd
JOIN dw.dim_data AS d
    ON d.data_sk = sd.data_sk
CROSS JOIN parametro AS p
WHERE (p.data_inicio IS NULL OR d.data >= p.data_inicio)
  AND (p.data_fim IS NULL OR d.data <= p.data_fim)
ORDER BY d.data;
