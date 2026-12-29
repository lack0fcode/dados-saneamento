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
ORDER BY d.data;
