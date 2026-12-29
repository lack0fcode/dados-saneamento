-- História 5: Comparação diária de Chamados com volume de chuva.
-- Parâmetro opcional: SET LOCAL saneamento.tipo_chamado = 'reclamação' | 'solicitação' | 'informação' | 'todos'.
-- Padrão: 'reclamação'.

WITH parametro AS (
    SELECT COALESCE(
        NULLIF(lower(btrim(current_setting('saneamento.tipo_chamado', true))), ''),
        'reclamação'
    ) AS tipo_filtro
),
chamados_por_dia AS (
    SELECT
        c.data_abertura_sk,
        COUNT(*)::integer AS qtd_chamados
    FROM dw.fato_chamado AS c
    CROSS JOIN parametro AS p
    WHERE p.tipo_filtro = 'todos'
       OR c.tipo = p.tipo_filtro
    GROUP BY c.data_abertura_sk
)
SELECT
    ch.data,
    d.ano_mes,
    ch.precipitacao_mm,
    ch.chuva_mm,
    ch.horas_precipitacao,
    p.tipo_filtro,
    COALESCE(cpd.qtd_chamados, 0)::integer AS qtd_chamados
FROM dw.fato_chuva AS ch
JOIN dw.dim_data AS d
    ON d.data_sk = ch.data_sk
CROSS JOIN parametro AS p
LEFT JOIN chamados_por_dia AS cpd
    ON cpd.data_abertura_sk = ch.data_sk
ORDER BY ch.data;
