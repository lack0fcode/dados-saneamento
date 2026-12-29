from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
from psycopg import sql

from saneamento.chuva import (
    CHUVA_COLUNAS,
    extrair_registros_chuva,
    obter_payload_chuva,
    serializar_payload_canonico,
)
from saneamento.config import Settings
from saneamento.crypto import pseudonimizar_cpf
from saneamento.generator import (
    CHAMADOS_COLUNAS,
    ORDENS_SERVICO_COLUNAS,
    ORDENS_SERVICO_SHEET,
    SERVICOS_COLUNAS,
    SERVICOS_SHEET,
    gerar_chamados,
    gerar_faturas,
    gerar_imoveis,
    gerar_ordens_servico,
)
from saneamento.raw import (
    gravar_raw_json_parquet,
    gravar_raw_parquet,
    gravar_raw_registros_parquet,
    gravar_raw_xlsx_parquet,
)
from saneamento.security import provisionar_pbi_reader

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = PROJECT_ROOT / "sql"
SCHEMA_SQL_PATH = SQL_DIR / "001_schema.sql"
TRANSFORM_IMOVEIS_SQL_PATH = SQL_DIR / "002_transform_imoveis.sql"
TRANSFORM_FATURAS_SQL_PATH = SQL_DIR / "003_transform_faturas.sql"
TRANSFORM_CHUVA_SQL_PATH = SQL_DIR / "004_transform_chuva.sql"
TRANSFORM_CHAMADOS_SQL_PATH = SQL_DIR / "005_transform_chamados.sql"
TRANSFORM_SERVICOS_SQL_PATH = SQL_DIR / "006_transform_servicos.sql"
TRANSFORM_ORDENS_SERVICO_SQL_PATH = SQL_DIR / "007_transform_ordens_servico.sql"


@dataclass(frozen=True)
class ContagensFonte:
    recebidos: int
    aceitos: int
    rejeitados: int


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
    fontes: dict[str, FonteResumo]

    @property
    def total_recebidos(self) -> int:
        return sum(f.recebidos for f in self.fontes.values())

    @property
    def total_aceitos(self) -> int:
        return sum(f.aceitos for f in self.fontes.values())

    @property
    def total_rejeitados(self) -> int:
        return sum(f.rejeitados for f in self.fontes.values())


def _aplicar_schema(settings: Settings) -> None:
    schema_sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        conn.execute(schema_sql)
    provisionar_pbi_reader(settings)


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
    resumos: list[FonteResumo],
) -> None:
    with log_conn.transaction():
        for resumo in resumos:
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


def _ler_linhas_staging_imoveis(parquet_path: Path, secret_key: str) -> list[tuple[object, ...]]:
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


def _ler_linhas_staging_faturas(parquet_path: Path) -> list[tuple[object, ...]]:
    table = pq.read_table(parquet_path)
    linhas: list[tuple[object, ...]] = []
    for indice, registro in enumerate(table.to_pylist(), start=1):
        linhas.append(
            (
                indice,
                registro.get("fatura_id"),
                registro.get("imovel_id"),
                registro.get("mes_referencia"),
                registro.get("data_emissao"),
                registro.get("data_vencimento"),
                registro.get("data_pagamento"),
                registro.get("volume_faturado_m3"),
                registro.get("valor_fatura"),
                registro.get("status_pagamento"),
            )
        )
    return linhas


def _ler_linhas_staging_chamados(parquet_path: Path, secret_key: str) -> list[tuple[object, ...]]:
    table = pq.read_table(parquet_path)
    linhas: list[tuple[object, ...]] = []
    for indice, registro in enumerate(table.to_pylist(), start=1):
        linhas.append(
            (
                indice,
                registro.get("chamado_id"),
                registro.get("imovel_id"),
                registro.get("nome_solicitante"),
                pseudonimizar_cpf(registro.get("cpf_solicitante"), secret_key),
                registro.get("tipo"),
                registro.get("canal"),
                registro.get("motivo_contato"),
                registro.get("status"),
                registro.get("data_abertura"),
                registro.get("data_encerramento"),
            )
        )
    return linhas


def _ler_linhas_staging_chuva(parquet_path: Path) -> list[tuple[object, ...]]:
    table = pq.read_table(parquet_path)
    linhas: list[tuple[object, ...]] = []
    for indice, registro in enumerate(table.to_pylist(), start=1):
        linhas.append(
            (
                indice,
                registro.get("data_medicao"),
                registro.get("precipitacao_mm"),
                registro.get("chuva_mm"),
                registro.get("horas_precipitacao"),
            )
        )
    return linhas


def _ler_linhas_staging_servicos(parquet_path: Path) -> list[tuple[object, ...]]:
    table = pq.read_table(parquet_path)
    linhas: list[tuple[object, ...]] = []
    for indice, registro in enumerate(table.to_pylist(), start=1):
        linhas.append(
            (
                indice,
                registro.get("servico_id"),
                registro.get("nome"),
                registro.get("prazo_horas"),
            )
        )
    return linhas


def _ler_linhas_staging_ordens_servico(parquet_path: Path) -> list[tuple[object, ...]]:
    table = pq.read_table(parquet_path)
    linhas: list[tuple[object, ...]] = []
    for indice, registro in enumerate(table.to_pylist(), start=1):
        linhas.append(
            (
                indice,
                registro.get("ordem_servico_id"),
                registro.get("imovel_id"),
                registro.get("servico_id"),
                registro.get("chamado_id"),
                registro.get("status"),
                registro.get("data_abertura"),
                registro.get("data_conclusao"),
            )
        )
    return linhas


def _obter_contagens_fonte(
    cur: psycopg.Cursor[tuple[object, ...]],
    carga_id: int,
    fonte: str,
    staging_table: tuple[str, str],
    dw_table: tuple[str, str],
) -> ContagensFonte:
    query = sql.SQL(
        """
        SELECT
            (SELECT COUNT(*)::integer FROM {staging}),
            (SELECT COUNT(*)::integer FROM {dw}),
            (
                SELECT COUNT(*)::integer
                FROM quality.rejeitados
                WHERE carga_id = %s AND fonte = %s
            )
        """
    ).format(
        staging=sql.SQL("{}.{}").format(
            sql.Identifier(staging_table[0]),
            sql.Identifier(staging_table[1]),
        ),
        dw=sql.SQL("{}.{}").format(
            sql.Identifier(dw_table[0]),
            sql.Identifier(dw_table[1]),
        ),
    )
    counts_row = cur.execute(query, (carga_id, fonte)).fetchone()
    if counts_row is None:
        raise RuntimeError(f"Não foi possível obter contagens da fonte {fonte}")
    return ContagensFonte(
        recebidos=int(str(counts_row[0])),
        aceitos=int(str(counts_row[1])),
        rejeitados=int(str(counts_row[2])),
    )


def executar_carga(
    settings: Settings,
    data_carga: date | None = None,
    input_imoveis_csv: Path | None = None,
    input_chamados_json: Path | None = None,
    input_ordens_servico_xlsx: Path | None = None,
    chuva_fixture_path: Path | None = None,
    chuva_fetcher: Callable[[str], bytes] | None = None,
    seed: int = 42,
) -> ResultadoCarga:
    """Executa a carga ponta a ponta (raw -> staging -> dw/quality).

    Conforme ADR 0002:
    - ``raw`` é imutável e endereçado por hash na partição do dia.
    - ``dw`` e ``quality.rejeitados`` são gravados na mesma transação.
    - ``quality.log_cargas`` e ``quality.log_cargas_fontes`` são persistidos em
      conexão separada, fora da transação principal.
    """
    data_execucao = data_carga or date.today()
    _aplicar_schema(settings)
    transform_imoveis_sql = TRANSFORM_IMOVEIS_SQL_PATH.read_text(encoding="utf-8")
    transform_servicos_sql = TRANSFORM_SERVICOS_SQL_PATH.read_text(encoding="utf-8")
    transform_faturas_sql = TRANSFORM_FATURAS_SQL_PATH.read_text(encoding="utf-8")
    transform_chamados_sql = TRANSFORM_CHAMADOS_SQL_PATH.read_text(encoding="utf-8")
    transform_ordens_servico_sql = TRANSFORM_ORDENS_SERVICO_SQL_PATH.read_text(encoding="utf-8")
    transform_chuva_sql = TRANSFORM_CHUVA_SQL_PATH.read_text(encoding="utf-8")

    with psycopg.connect(settings.dsn, autocommit=True) as log_conn:
        carga_id = _iniciar_log_carga(log_conn, data_execucao)
        try:
            imoveis_csv_path = (
                input_imoveis_csv
                if input_imoveis_csv is not None
                else gerar_imoveis(
                    settings.data_input_dir / "imoveis.csv", data_execucao, seed=seed
                )
            )
            faturas_csv_path = gerar_faturas(
                settings.data_input_dir / "faturas.csv",
                imoveis_csv_path,
                data_execucao,
                seed=seed,
            )
            payload_chuva = obter_payload_chuva(
                settings,
                data_execucao,
                fixture_path=chuva_fixture_path,
                fetcher=chuva_fetcher,
            )
            registros_chuva = extrair_registros_chuva(payload_chuva)
            payload_chuva_canonico = serializar_payload_canonico(payload_chuva)
            chamados_json_path = (
                input_chamados_json
                if input_chamados_json is not None
                else gerar_chamados(
                    settings.data_input_dir / "chamados.json",
                    imoveis_csv_path,
                    registros_chuva,
                    data_execucao,
                    seed=seed,
                )
            )
            ordens_servico_xlsx_path = (
                input_ordens_servico_xlsx
                if input_ordens_servico_xlsx is not None
                else gerar_ordens_servico(
                    settings.data_input_dir / "ordens_servico.xlsx",
                    imoveis_csv_path,
                    chamados_json_path,
                    registros_chuva,
                    data_execucao,
                    seed=seed,
                )
            )

            imoveis_artifact = gravar_raw_parquet(
                "imoveis", imoveis_csv_path, settings.raw_dir, data_execucao
            )
            servicos_artifact = gravar_raw_xlsx_parquet(
                "servicos",
                ordens_servico_xlsx_path,
                SERVICOS_SHEET,
                SERVICOS_COLUNAS,
                settings.raw_dir,
                data_execucao,
            )
            faturas_artifact = gravar_raw_parquet(
                "faturas", faturas_csv_path, settings.raw_dir, data_execucao
            )
            chamados_artifact = gravar_raw_json_parquet(
                "chamados",
                chamados_json_path,
                CHAMADOS_COLUNAS,
                settings.raw_dir,
                data_execucao,
            )
            ordens_servico_artifact = gravar_raw_xlsx_parquet(
                "ordens_servico",
                ordens_servico_xlsx_path,
                ORDENS_SERVICO_SHEET,
                ORDENS_SERVICO_COLUNAS,
                settings.raw_dir,
                data_execucao,
            )
            chuva_artifact = gravar_raw_registros_parquet(
                "chuva",
                CHUVA_COLUNAS,
                registros_chuva,
                payload_chuva_canonico,
                settings.raw_dir,
                data_execucao,
            )

            linhas_imoveis = _ler_linhas_staging_imoveis(
                imoveis_artifact.caminho,
                settings.hmac_secret_key,
            )
            linhas_servicos = _ler_linhas_staging_servicos(servicos_artifact.caminho)
            linhas_faturas = _ler_linhas_staging_faturas(faturas_artifact.caminho)
            linhas_chamados = _ler_linhas_staging_chamados(
                chamados_artifact.caminho,
                settings.hmac_secret_key,
            )
            linhas_ordens_servico = _ler_linhas_staging_ordens_servico(
                ordens_servico_artifact.caminho
            )
            linhas_chuva = _ler_linhas_staging_chuva(chuva_artifact.caminho)

            with psycopg.connect(settings.dsn) as main_conn:
                with main_conn.cursor() as cur:
                    cur.execute(
                        "TRUNCATE TABLE staging.imoveis, staging.servicos, staging.faturas,"
                        " staging.chamados, staging.ordens_servico, staging.chuva"
                    )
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
                        linhas_imoveis,
                    )
                    cur.executemany(
                        """
                        INSERT INTO staging.servicos (
                            linha_origem,
                            servico_id,
                            nome,
                            prazo_horas
                        )
                        VALUES (%s, %s, %s, %s)
                        """,
                        linhas_servicos,
                    )
                    cur.executemany(
                        """
                        INSERT INTO staging.faturas (
                            linha_origem,
                            fatura_id,
                            imovel_id,
                            mes_referencia,
                            data_emissao,
                            data_vencimento,
                            data_pagamento,
                            volume_faturado_m3,
                            valor_fatura,
                            status_pagamento
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        linhas_faturas,
                    )
                    cur.executemany(
                        """
                        INSERT INTO staging.chamados (
                            linha_origem,
                            chamado_id,
                            imovel_id,
                            nome_solicitante,
                            cpf_hmac,
                            tipo,
                            canal,
                            motivo_contato,
                            status,
                            data_abertura,
                            data_encerramento
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        linhas_chamados,
                    )
                    cur.executemany(
                        """
                        INSERT INTO staging.ordens_servico (
                            linha_origem,
                            ordem_servico_id,
                            imovel_id,
                            servico_id,
                            chamado_id,
                            status,
                            data_abertura,
                            data_conclusao
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        linhas_ordens_servico,
                    )
                    cur.executemany(
                        """
                        INSERT INTO staging.chuva (
                            linha_origem,
                            data_medicao,
                            precipitacao_mm,
                            chuva_mm,
                            horas_precipitacao
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        linhas_chuva,
                    )
                    cur.execute(
                        "SELECT set_config('saneamento.data_carga', %s, true)",
                        (data_execucao.isoformat(),),
                    )
                    cur.execute(
                        "SELECT set_config('saneamento.carga_id', %s, true)",
                        (str(carga_id),),
                    )
                    cur.execute(transform_imoveis_sql)
                    cur.execute(transform_servicos_sql)
                    cur.execute(transform_faturas_sql)
                    cur.execute(transform_chamados_sql)
                    cur.execute(transform_ordens_servico_sql)
                    cur.execute(transform_chuva_sql)

                    imoveis_counts = _obter_contagens_fonte(
                        cur, carga_id, "imoveis", ("staging", "imoveis"), ("dw", "dim_imovel")
                    )
                    servicos_counts = _obter_contagens_fonte(
                        cur, carga_id, "servicos", ("staging", "servicos"), ("dw", "dim_servico")
                    )
                    faturas_counts = _obter_contagens_fonte(
                        cur, carga_id, "faturas", ("staging", "faturas"), ("dw", "fato_fatura")
                    )
                    chamados_counts = _obter_contagens_fonte(
                        cur, carga_id, "chamados", ("staging", "chamados"), ("dw", "fato_chamado")
                    )
                    ordens_servico_counts = _obter_contagens_fonte(
                        cur,
                        carga_id,
                        "ordens_servico",
                        ("staging", "ordens_servico"),
                        ("dw", "fato_ordem_servico"),
                    )
                    chuva_counts = _obter_contagens_fonte(
                        cur, carga_id, "chuva", ("staging", "chuva"), ("dw", "fato_chuva")
                    )
                main_conn.commit()
        except Exception as exc:
            _registrar_falha(log_conn, carga_id, exc)
            raise

        resumos = [
            FonteResumo(
                fonte=imoveis_artifact.fonte,
                hash_raw=imoveis_artifact.hash_sha256,
                caminho_raw=imoveis_artifact.caminho,
                recebidos=imoveis_counts.recebidos,
                aceitos=imoveis_counts.aceitos,
                rejeitados=imoveis_counts.rejeitados,
            ),
            FonteResumo(
                fonte=servicos_artifact.fonte,
                hash_raw=servicos_artifact.hash_sha256,
                caminho_raw=servicos_artifact.caminho,
                recebidos=servicos_counts.recebidos,
                aceitos=servicos_counts.aceitos,
                rejeitados=servicos_counts.rejeitados,
            ),
            FonteResumo(
                fonte=faturas_artifact.fonte,
                hash_raw=faturas_artifact.hash_sha256,
                caminho_raw=faturas_artifact.caminho,
                recebidos=faturas_counts.recebidos,
                aceitos=faturas_counts.aceitos,
                rejeitados=faturas_counts.rejeitados,
            ),
            FonteResumo(
                fonte=chamados_artifact.fonte,
                hash_raw=chamados_artifact.hash_sha256,
                caminho_raw=chamados_artifact.caminho,
                recebidos=chamados_counts.recebidos,
                aceitos=chamados_counts.aceitos,
                rejeitados=chamados_counts.rejeitados,
            ),
            FonteResumo(
                fonte=ordens_servico_artifact.fonte,
                hash_raw=ordens_servico_artifact.hash_sha256,
                caminho_raw=ordens_servico_artifact.caminho,
                recebidos=ordens_servico_counts.recebidos,
                aceitos=ordens_servico_counts.aceitos,
                rejeitados=ordens_servico_counts.rejeitados,
            ),
            FonteResumo(
                fonte=chuva_artifact.fonte,
                hash_raw=chuva_artifact.hash_sha256,
                caminho_raw=chuva_artifact.caminho,
                recebidos=chuva_counts.recebidos,
                aceitos=chuva_counts.aceitos,
                rejeitados=chuva_counts.rejeitados,
            ),
        ]
        _registrar_sucesso(log_conn, carga_id, resumos)

    return ResultadoCarga(
        carga_id=carga_id,
        data_carga=data_execucao,
        status="sucesso",
        fontes={r.fonte: r for r in resumos},
    )
