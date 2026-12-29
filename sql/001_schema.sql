CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS dw;
CREATE SCHEMA IF NOT EXISTS quality;

CREATE OR REPLACE FUNCTION staging.parse_data_iso(valor TEXT)
RETURNS DATE
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    limpo TEXT := btrim(valor);
BEGIN
    IF limpo IS NULL OR limpo = '' THEN
        RETURN NULL;
    END IF;
    IF limpo !~ '^\d{4}-\d{2}-\d{2}$' THEN
        RETURN NULL;
    END IF;
    RETURN limpo::date;
EXCEPTION
    WHEN others THEN
        RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION staging.parse_mes_referencia(valor TEXT)
RETURNS DATE
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    limpo TEXT := btrim(valor);
BEGIN
    IF limpo IS NULL OR limpo = '' THEN
        RETURN NULL;
    END IF;
    IF limpo !~ '^\d{4}-\d{2}$' THEN
        RETURN NULL;
    END IF;
    RETURN staging.parse_data_iso(limpo || '-01');
END;
$$;

CREATE OR REPLACE FUNCTION staging.parse_numeric(valor TEXT)
RETURNS NUMERIC
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    limpo TEXT := btrim(valor);
    resultado NUMERIC;
BEGIN
    IF limpo IS NULL OR limpo = '' THEN
        RETURN NULL;
    END IF;
    IF lower(limpo) IN ('nan', 'infinity', '+infinity', '-infinity', 'inf', '+inf', '-inf') THEN
        RETURN NULL;
    END IF;
    resultado := limpo::numeric;
    RETURN resultado;
EXCEPTION
    WHEN others THEN
        RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION staging.parse_timestamp_iso(valor TEXT)
RETURNS TIMESTAMP
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    limpo TEXT := btrim(valor);
BEGIN
    IF limpo IS NULL OR limpo = '' THEN
        RETURN NULL;
    END IF;
    IF limpo !~ '^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?$' THEN
        RETURN NULL;
    END IF;
    RETURN limpo::timestamp;
EXCEPTION
    WHEN others THEN
        RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION staging.parse_integer(valor TEXT)
RETURNS INTEGER
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    limpo TEXT := btrim(valor);
BEGIN
    IF limpo IS NULL OR limpo = '' THEN
        RETURN NULL;
    END IF;
    IF limpo !~ '^-?\d+$' THEN
        RETURN NULL;
    END IF;
    RETURN limpo::integer;
EXCEPTION
    WHEN others THEN
        RETURN NULL;
END;
$$;

CREATE TABLE IF NOT EXISTS staging.imoveis (
    linha_origem INTEGER NOT NULL,
    imovel_id TEXT,
    nome_titular TEXT,
    cpf_hmac TEXT,
    endereco_completo TEXT,
    bairro TEXT,
    categoria TEXT,
    status TEXT,
    data_cadastro TEXT,
    data_inativacao TEXT
);

CREATE TABLE IF NOT EXISTS staging.faturas (
    linha_origem INTEGER NOT NULL,
    fatura_id TEXT,
    imovel_id TEXT,
    mes_referencia TEXT,
    data_emissao TEXT,
    data_vencimento TEXT,
    data_pagamento TEXT,
    volume_faturado_m3 TEXT,
    valor_fatura TEXT,
    status_pagamento TEXT
);

CREATE TABLE IF NOT EXISTS staging.chamados (
    linha_origem INTEGER NOT NULL,
    chamado_id TEXT,
    imovel_id TEXT,
    nome_solicitante TEXT,
    cpf_hmac TEXT,
    tipo TEXT,
    canal TEXT,
    motivo_contato TEXT,
    status TEXT,
    data_abertura TEXT,
    data_encerramento TEXT
);

CREATE TABLE IF NOT EXISTS staging.chuva (
    linha_origem INTEGER NOT NULL,
    data_medicao TEXT,
    precipitacao_mm TEXT,
    chuva_mm TEXT,
    horas_precipitacao TEXT
);

CREATE TABLE IF NOT EXISTS staging.servicos (
    linha_origem INTEGER NOT NULL,
    servico_id TEXT,
    nome TEXT,
    prazo_horas TEXT
);

CREATE TABLE IF NOT EXISTS staging.ordens_servico (
    linha_origem INTEGER NOT NULL,
    ordem_servico_id TEXT,
    imovel_id TEXT,
    servico_id TEXT,
    chamado_id TEXT,
    status TEXT,
    data_abertura TEXT,
    data_conclusao TEXT
);

CREATE TABLE IF NOT EXISTS dw.dim_data (
    data_sk INTEGER PRIMARY KEY,
    data DATE NOT NULL UNIQUE,
    ano SMALLINT NOT NULL,
    mes SMALLINT NOT NULL,
    nome_mes TEXT NOT NULL,
    trimestre SMALLINT NOT NULL,
    dia SMALLINT NOT NULL,
    dia_semana SMALLINT NOT NULL,
    nome_dia_semana TEXT NOT NULL,
    ano_mes CHAR(7) NOT NULL,
    eh_fim_de_semana BOOLEAN NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.dim_imovel (
    imovel_sk INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    imovel_id TEXT NOT NULL UNIQUE,
    bairro TEXT NOT NULL,
    categoria TEXT NOT NULL CHECK (categoria IN ('residencial', 'comercial', 'industrial', 'publico')),
    status TEXT NOT NULL CHECK (status IN ('ativo', 'inativo')),
    data_cadastro DATE NOT NULL,
    data_cadastro_sk INTEGER NOT NULL REFERENCES dw.dim_data(data_sk),
    data_inativacao DATE
);

CREATE OR REPLACE FUNCTION dw.garantir_dim_data(p_inicio DATE, p_fim DATE)
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
    IF p_inicio IS NULL OR p_fim IS NULL OR p_inicio > p_fim THEN
        RETURN;
    END IF;

    INSERT INTO dw.dim_data (
        data_sk,
        data,
        ano,
        mes,
        nome_mes,
        trimestre,
        dia,
        dia_semana,
        nome_dia_semana,
        ano_mes,
        eh_fim_de_semana
    )
    SELECT
        TO_CHAR(d, 'YYYYMMDD')::integer AS data_sk,
        d::date AS data,
        EXTRACT(YEAR FROM d)::smallint AS ano,
        EXTRACT(MONTH FROM d)::smallint AS mes,
        (ARRAY[
            'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
            'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'
        ])[EXTRACT(MONTH FROM d)::integer] AS nome_mes,
        EXTRACT(QUARTER FROM d)::smallint AS trimestre,
        EXTRACT(DAY FROM d)::smallint AS dia,
        EXTRACT(DOW FROM d)::smallint AS dia_semana,
        (ARRAY[
            'Domingo', 'Segunda-feira', 'Terça-feira', 'Quarta-feira',
            'Quinta-feira', 'Sexta-feira', 'Sábado'
        ])[EXTRACT(DOW FROM d)::integer + 1] AS nome_dia_semana,
        TO_CHAR(d, 'YYYY-MM') AS ano_mes,
        EXTRACT(DOW FROM d) IN (0, 6) AS eh_fim_de_semana
    FROM generate_series(p_inicio, p_fim, INTERVAL '1 day') AS d
    ON CONFLICT (data_sk) DO NOTHING;
END;
$$;

CREATE TABLE IF NOT EXISTS dw.fato_fatura (
    fatura_sk BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fatura_id TEXT NOT NULL UNIQUE,
    imovel_sk INTEGER NOT NULL REFERENCES dw.dim_imovel(imovel_sk),
    mes_referencia DATE NOT NULL,
    mes_referencia_sk INTEGER NOT NULL REFERENCES dw.dim_data(data_sk),
    data_emissao DATE NOT NULL,
    data_emissao_sk INTEGER NOT NULL REFERENCES dw.dim_data(data_sk),
    data_vencimento DATE NOT NULL,
    data_vencimento_sk INTEGER NOT NULL REFERENCES dw.dim_data(data_sk),
    data_pagamento DATE,
    data_pagamento_sk INTEGER REFERENCES dw.dim_data(data_sk),
    volume_faturado_m3 NUMERIC(10, 2) NOT NULL CHECK (volume_faturado_m3 >= 0),
    valor_fatura NUMERIC(12, 2) NOT NULL CHECK (valor_fatura >= 0),
    status_pagamento TEXT NOT NULL CHECK (status_pagamento IN ('paga', 'em_aberto', 'vencida')),
    CONSTRAINT uq_fato_fatura_imovel_mes UNIQUE (imovel_sk, mes_referencia)
);

CREATE TABLE IF NOT EXISTS dw.fato_chamado (
    chamado_sk BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chamado_id TEXT NOT NULL UNIQUE,
    imovel_sk INTEGER NOT NULL REFERENCES dw.dim_imovel(imovel_sk),
    data_abertura DATE NOT NULL,
    data_abertura_sk INTEGER NOT NULL REFERENCES dw.dim_data(data_sk),
    data_encerramento DATE,
    data_encerramento_sk INTEGER REFERENCES dw.dim_data(data_sk),
    tipo TEXT NOT NULL CHECK (tipo IN ('solicitação', 'informação', 'reclamação')),
    canal TEXT NOT NULL CHECK (canal IN ('telefone', 'whatsapp', 'app', 'portal', 'presencial')),
    motivo_contato TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('aberto', 'encerrado'))
);

CREATE TABLE IF NOT EXISTS dw.fato_chuva (
    chuva_sk INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    data_sk INTEGER NOT NULL UNIQUE REFERENCES dw.dim_data(data_sk),
    data DATE NOT NULL UNIQUE,
    precipitacao_mm NUMERIC(8, 2) NOT NULL CHECK (precipitacao_mm >= 0),
    chuva_mm NUMERIC(8, 2) CHECK (chuva_mm >= 0),
    horas_precipitacao NUMERIC(5, 2) CHECK (horas_precipitacao >= 0 AND horas_precipitacao <= 24)
);

CREATE TABLE IF NOT EXISTS dw.dim_servico (
    servico_sk INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    servico_id TEXT NOT NULL UNIQUE,
    nome TEXT NOT NULL UNIQUE,
    prazo_horas INTEGER NOT NULL CHECK (prazo_horas > 0)
);

CREATE TABLE IF NOT EXISTS dw.fato_ordem_servico (
    ordem_servico_sk BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ordem_servico_id TEXT NOT NULL UNIQUE,
    imovel_sk INTEGER NOT NULL REFERENCES dw.dim_imovel(imovel_sk),
    servico_sk INTEGER NOT NULL REFERENCES dw.dim_servico(servico_sk),
    chamado_sk BIGINT REFERENCES dw.fato_chamado(chamado_sk),
    status TEXT NOT NULL CHECK (status IN ('aberta', 'em_andamento', 'concluida', 'cancelada')),
    data_abertura TIMESTAMP NOT NULL,
    data_abertura_sk INTEGER NOT NULL REFERENCES dw.dim_data(data_sk),
    data_conclusao TIMESTAMP,
    data_conclusao_sk INTEGER REFERENCES dw.dim_data(data_sk)
);

CREATE TABLE IF NOT EXISTS quality.log_cargas (
    carga_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    data_carga DATE NOT NULL,
    iniciada_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finalizada_em TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('em_andamento', 'sucesso', 'falha')),
    mensagem_erro TEXT
);

CREATE TABLE IF NOT EXISTS quality.log_cargas_fontes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    carga_id BIGINT NOT NULL REFERENCES quality.log_cargas(carga_id),
    fonte TEXT NOT NULL,
    hash_raw TEXT NOT NULL,
    caminho_raw TEXT NOT NULL,
    recebidos INTEGER NOT NULL CHECK (recebidos >= 0),
    aceitos INTEGER NOT NULL CHECK (aceitos >= 0),
    rejeitados INTEGER NOT NULL CHECK (rejeitados >= 0),
    CONSTRAINT chk_log_cargas_fontes_soma CHECK (recebidos = aceitos + rejeitados),
    CONSTRAINT uq_log_cargas_fontes_carga_fonte UNIQUE (carga_id, fonte)
);

CREATE TABLE IF NOT EXISTS quality.rejeitados (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    carga_id BIGINT NOT NULL REFERENCES quality.log_cargas(carga_id),
    fonte TEXT NOT NULL,
    registro_identificador TEXT NOT NULL,
    motivo TEXT NOT NULL CHECK (
        motivo IN ('duplicado', 'campo_obrigatorio', 'data_incoerente', 'chave_inexistente')
    ),
    detalhe TEXT NOT NULL,
    registrado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rejeitados_carga_fonte
    ON quality.rejeitados (carga_id, fonte);
