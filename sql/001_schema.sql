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
