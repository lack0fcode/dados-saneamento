from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
import pyarrow.parquet as pq

from saneamento.config import Settings
from saneamento.crypto import pseudonimizar_cpf
from saneamento.generator import gerar_imoveis
from saneamento.raw import gravar_raw_parquet

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = PROJECT_ROOT / "sql"
SCHEMA_SQL_PATH = SQL_DIR / "001_schema.sql"
TRANSFORM_IMOVEIS_SQL_PATH = SQL_DIR / "002_transform_imoveis.sql"


@dataclass(frozen=True)
class FonteResumo:
    fonte: str
    hash_raw: str
    caminho_raw: Path
    recebidos: int
    aceitos: int
    rejeitados: int


@dataclass(frozen=True)
class ResultadoCarga:
    carga_id: int
    data_carga: date
    status: str
    fonte: FonteResumo


def _aplicar_schema(settings: Settings) -> None:
    schema_sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        conn.execute(schema_sql)


def _iniciar_log_carga(log_conn: psycopg.Connection[tuple[object, ...]], data_carga: date) -> int:
    row = log_conn.execute(
        """
        INSERT INTO quality.log_cargas (data_carga, status)
        VALUES (%s, 'em_andamento')
        RETURNING carga_id
        """,
        (data_carga,),
    ).fetchone()
    if row is None:
        raise RuntimeError("Não foi possível criar registro em quality.log_cargas")
    return int(str(row[0]))


def _registrar_sucesso(
    log_conn: psycopg.Connection[tuple[object, ...]],
    carga_id: int,
    resumo: FonteResumo,
) -> None:
    with log_conn.transaction():
        log_conn.execute(
            """
            INSERT INTO quality.log_cargas_fontes (
                carga_id,
                fonte,
                hash_raw,
                caminho_raw,
                recebidos,
                aceitos,
                rejeitados
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                carga_id,
                resumo.fonte,
                resumo.hash_raw,
                str(resumo.caminho_raw),
                resumo.recebidos,
                resumo.aceitos,
                resumo.rejeitados,
            ),
        )
        log_conn.execute(
            """
            UPDATE quality.log_cargas
            SET status = 'sucesso', finalizada_em = NOW()
            WHERE carga_id = %s
            """,
            (carga_id,),
        )


def _registrar_falha(
    log_conn: psycopg.Connection[tuple[object, ...]],
    carga_id: int,
    exc: Exception,
) -> None:
    log_conn.execute(
        """
        UPDATE quality.log_cargas
        SET status = 'falha', finalizada_em = NOW(), mensagem_erro = %s
        WHERE carga_id = %s
        """,
        (str(exc), carga_id),
    )


def _ler_linhas_staging(parquet_path: Path, secret_key: str) -> list[tuple[object, ...]]:
    table = pq.read_table(parquet_path)
    linhas: list[tuple[object, ...]] = []
    for indice, registro in enumerate(table.to_pylist(), start=1):
        linhas.append(
            (
                indice,
                registro.get("imovel_id"),
                registro.get("nome_titular"),
                pseudonimizar_cpf(registro.get("cpf_titular"), secret_key),
                registro.get("endereco_completo"),
                registro.get("bairro"),
                registro.get("categoria"),
                registro.get("status"),
                registro.get("data_cadastro"),
                registro.get("data_inativacao"),
            )
        )
    return linhas


def executar_carga(
    settings: Settings,
    data_carga: date | None = None,
    input_csv: Path | None = None,
    seed: int = 42,
) -> ResultadoCarga:
    """Executa a carga ponta a ponta de Imóveis (raw -> staging -> dw/quality).

    Conforme ADR 0002:
    - ``raw`` é imutável e endereçado por hash na partição do dia.
    - ``dw`` e ``quality.rejeitados`` são gravados na mesma transação.
    - ``quality.log_cargas`` e ``quality.log_cargas_fontes`` são persistidos em
      conexão separada, fora da transação principal.
    """
    data_execucao = data_carga or date.today()
    csv_path = (
        input_csv
        if input_csv is not None
        else gerar_imoveis(settings.data_input_dir / "imoveis.csv", data_execucao, seed=seed)
    )
    artifact = gravar_raw_parquet("imoveis", csv_path, settings.raw_dir, data_execucao)

    _aplicar_schema(settings)
    transform_sql = TRANSFORM_IMOVEIS_SQL_PATH.read_text(encoding="utf-8")

    with psycopg.connect(settings.dsn, autocommit=True) as log_conn:
        carga_id = _iniciar_log_carga(log_conn, data_execucao)
        try:
            linhas_staging = _ler_linhas_staging(artifact.caminho, settings.hmac_secret_key)

            with psycopg.connect(settings.dsn) as main_conn:
                with main_conn.cursor() as cur:
                    cur.execute("TRUNCATE TABLE staging.imoveis")
                    cur.executemany(
                        """
                        INSERT INTO staging.imoveis (
                            linha_origem,
                            imovel_id,
                            nome_titular,
                            cpf_hmac,
                            endereco_completo,
                            bairro,
                            categoria,
                            status,
                            data_cadastro,
                            data_inativacao
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        linhas_staging,
                    )
                    cur.execute(
                        "SELECT set_config('saneamento.data_carga', %s, true)",
                        (data_execucao.isoformat(),),
                    )
                    cur.execute(
                        "SELECT set_config('saneamento.carga_id', %s, true)",
                        (str(carga_id),),
                    )
                    cur.execute(transform_sql)

                    counts_row = cur.execute(
                        """
                        SELECT
                            (SELECT COUNT(*)::integer FROM staging.imoveis),
                            (SELECT COUNT(*)::integer FROM dw.dim_imovel),
                            (
                                SELECT COUNT(*)::integer
                                FROM quality.rejeitados
                                WHERE carga_id = %s AND fonte = 'imoveis'
                            )
                        """,
                        (carga_id,),
                    ).fetchone()
                    if counts_row is None:
                        raise RuntimeError("Não foi possível obter contagens da carga de imóveis")
                    recebidos, aceitos, rejeitados = (
                        int(str(counts_row[0])),
                        int(str(counts_row[1])),
                        int(str(counts_row[2])),
                    )
                main_conn.commit()
        except Exception as exc:
            _registrar_falha(log_conn, carga_id, exc)
            raise

        resumo = FonteResumo(
            fonte=artifact.fonte,
            hash_raw=artifact.hash_sha256,
            caminho_raw=artifact.caminho,
            recebidos=recebidos,
            aceitos=aceitos,
            rejeitados=rejeitados,
        )
        _registrar_sucesso(log_conn, carga_id, resumo)

    return ResultadoCarga(
        carga_id=carga_id,
        data_carga=data_execucao,
        status="sucesso",
        fonte=resumo,
    )
