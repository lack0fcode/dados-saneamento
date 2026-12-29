import csv
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from saneamento.config import Settings, load_settings
from saneamento.crypto import pseudonimizar_cpf
from saneamento.pipeline import executar_carga

LOAD_DATE = date(2026, 12, 29)
TEST_HMAC_SECRET = "chave-secreta-somente-teste-integracao"


@pytest.fixture(scope="session")
def test_database_name() -> str:
    base = load_settings()
    test_db = f"{base.postgres_db}_test"
    with psycopg.connect(base.dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (test_db,),
        ).fetchone()
        if exists is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(test_db)))
    return test_db


@pytest.fixture
def settings(tmp_path: Path, test_database_name: str) -> Settings:
    base = load_settings()
    return Settings(
        postgres_host=base.postgres_host,
        postgres_port=base.postgres_port,
        postgres_db=test_database_name,
        postgres_user=base.postgres_user,
        postgres_password=base.postgres_password,
        hmac_secret_key=TEST_HMAC_SECRET,
        data_input_dir=tmp_path / "input",
        raw_dir=tmp_path / "raw",
    )


@pytest.fixture(autouse=True)
def reset_database(settings: Settings) -> Iterator[None]:
    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        for schema in ("dw", "quality", "staging"):
            conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    yield


def test_executar_carga_imoveis_end_to_end(settings: Settings) -> None:
    resultado = executar_carga(settings, data_carga=LOAD_DATE, seed=42)

    assert resultado.status == "sucesso"
    assert resultado.fonte.fonte == "imoveis"
    assert resultado.fonte.recebidos == 811
    assert resultado.fonte.aceitos == 800
    assert resultado.fonte.rejeitados == 11
    assert resultado.fonte.recebidos == resultado.fonte.aceitos + resultado.fonte.rejeitados
    assert resultado.fonte.caminho_raw.exists()

    with psycopg.connect(settings.dsn) as conn:
        dw_count = conn.execute("SELECT COUNT(*) FROM dw.dim_imovel").fetchone()
        assert dw_count == (800,)

        inativos = conn.execute(
            "SELECT COUNT(*) FROM dw.dim_imovel WHERE status = 'inativo'"
        ).fetchone()
        assert inativos is not None and isinstance(inativos[0], int) and inativos[0] > 0

        dim_data_count = conn.execute("SELECT COUNT(*) FROM dw.dim_data").fetchone()
        assert (
            dim_data_count is not None
            and isinstance(dim_data_count[0], int)
            and dim_data_count[0] > 365
        )

        motivos: dict[str, int] = {
            str(motivo): int(str(qtd))
            for motivo, qtd in conn.execute(
                """
                SELECT motivo, COUNT(*)
                FROM quality.rejeitados
                WHERE carga_id = %s
                GROUP BY motivo
                """,
                (resultado.carga_id,),
            ).fetchall()
        }
        assert motivos == {
            "duplicado": 3,
            "campo_obrigatorio": 4,
            "data_incoerente": 4,
        }

        log_row = conn.execute(
            """
            SELECT status, finalizada_em IS NOT NULL, mensagem_erro
            FROM quality.log_cargas
            WHERE carga_id = %s
            """,
            (resultado.carga_id,),
        ).fetchone()
        assert log_row == ("sucesso", True, None)

        fonte_row = conn.execute(
            """
            SELECT fonte, hash_raw, recebidos, aceitos, rejeitados
            FROM quality.log_cargas_fontes
            WHERE carga_id = %s
            """,
            (resultado.carga_id,),
        ).fetchone()
        assert fonte_row == ("imoveis", resultado.fonte.hash_raw, 811, 800, 11)


def test_executar_carga_is_idempotent_across_two_runs(settings: Settings) -> None:
    first = executar_carga(settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_before = first.fonte.caminho_raw.stat()

    with psycopg.connect(settings.dsn) as conn:
        dim_imovel_before = conn.execute(
            """
            SELECT imovel_id, bairro, categoria, status, data_cadastro, data_inativacao
            FROM dw.dim_imovel
            ORDER BY imovel_id
            """
        ).fetchall()
        dim_data_before = conn.execute(
            "SELECT data_sk, data FROM dw.dim_data ORDER BY data_sk"
        ).fetchall()
        rejeitados_before = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s
            ORDER BY fonte, registro_identificador, motivo, detalhe
            """,
            (first.carga_id,),
        ).fetchall()

    second = executar_carga(settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_after = second.fonte.caminho_raw.stat()

    assert second.fonte.caminho_raw == first.fonte.caminho_raw
    assert raw_stat_after.st_ino == raw_stat_before.st_ino
    assert raw_stat_after.st_mtime_ns == raw_stat_before.st_mtime_ns

    partition = settings.raw_dir / "imoveis" / f"data_carga={LOAD_DATE.isoformat()}"
    assert len(list(partition.glob("*.parquet"))) == 1

    with psycopg.connect(settings.dsn) as conn:
        dim_imovel_after = conn.execute(
            """
            SELECT imovel_id, bairro, categoria, status, data_cadastro, data_inativacao
            FROM dw.dim_imovel
            ORDER BY imovel_id
            """
        ).fetchall()
        dim_data_after = conn.execute(
            "SELECT data_sk, data FROM dw.dim_data ORDER BY data_sk"
        ).fetchall()
        rejeitados_after = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = (
                SELECT carga_id
                FROM quality.log_cargas
                WHERE status = 'sucesso'
                ORDER BY carga_id DESC
                LIMIT 1
            )
            ORDER BY fonte, registro_identificador, motivo, detalhe
            """
        ).fetchall()

    assert dim_imovel_after == dim_imovel_before
    assert dim_data_after == dim_data_before
    assert rejeitados_after == rejeitados_before


def test_executar_carga_enforces_lgpd_in_staging_dw_and_quality(
    settings: Settings,
    tmp_path: Path,
) -> None:
    sample_csv = tmp_path / "sample.csv"
    raw_cpf = "123.456.789-01"
    raw_name = "Maria Confidencial Silva"
    raw_address = "Rua Secreta das Flores, 999 - Centro"
    with sample_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "imovel_id",
                "nome_titular",
                "cpf_titular",
                "endereco_completo",
                "bairro",
                "categoria",
                "status",
                "data_cadastro",
                "data_inativacao",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "imovel_id": "IMV-OK-1",
                "nome_titular": raw_name,
                "cpf_titular": raw_cpf,
                "endereco_completo": raw_address,
                "bairro": "Centro",
                "categoria": "residencial",
                "status": "ativo",
                "data_cadastro": "2025-01-10",
                "data_inativacao": "",
            }
        )
        # Rejeitado (campo_obrigatorio): não pode vazar nome/CPF/endereço
        writer.writerow(
            {
                "imovel_id": "IMV-REJ-1",
                "nome_titular": raw_name,
                "cpf_titular": raw_cpf,
                "endereco_completo": raw_address,
                "bairro": "",
                "categoria": "residencial",
                "status": "ativo",
                "data_cadastro": "2025-01-10",
                "data_inativacao": "",
            }
        )

    resultado = executar_carga(settings, data_carga=LOAD_DATE, input_csv=sample_csv)
    expected_hmac = pseudonimizar_cpf(raw_cpf, TEST_HMAC_SECRET)

    with psycopg.connect(settings.dsn) as conn:
        staging_cols = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'staging' AND table_name = 'imoveis'
                """
            ).fetchall()
        }
        assert "cpf_titular" not in staging_cols
        assert "cpf_hmac" in staging_cols

        stored_hmac = conn.execute(
            "SELECT cpf_hmac FROM staging.imoveis WHERE imovel_id = 'IMV-OK-1'"
        ).fetchone()
        assert stored_hmac == (expected_hmac,)

        dw_cols = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'dw' AND table_name = 'dim_imovel'
                """
            ).fetchall()
        }
        assert dw_cols == {
            "imovel_sk",
            "imovel_id",
            "bairro",
            "categoria",
            "status",
            "data_cadastro",
            "data_cadastro_sk",
            "data_inativacao",
        }

        rej_row = conn.execute(
            """
            SELECT registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s
            """,
            (resultado.carga_id,),
        ).fetchone()
        assert rej_row is not None
        rej_text = " ".join(str(part) for part in rej_row)
        assert raw_name not in rej_text
        assert raw_cpf not in rej_text
        assert "12345678901" not in rej_text
        assert expected_hmac is not None and expected_hmac not in rej_text
        assert raw_address not in rej_text


def test_executar_carga_rolls_back_dw_and_rejeitados_but_keeps_failure_log(
    settings: Settings,
) -> None:
    first = executar_carga(settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(settings.dsn) as conn:
        dim_imovel_before = conn.execute(
            "SELECT imovel_id, status FROM dw.dim_imovel ORDER BY imovel_id"
        ).fetchall()
        rejeitados_before = conn.execute(
            """
            SELECT carga_id, fonte, registro_identificador, motivo
            FROM quality.rejeitados
            ORDER BY id
            """
        ).fetchall()
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION quality.falhar_insert_teste()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'falha simulada na gravacao de rejeitados';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_insert_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_insert_teste();
            """
        )
        conn.commit()

    try:
        with pytest.raises(psycopg.errors.RaiseException, match="falha simulada"):
            executar_carga(settings, data_carga=LOAD_DATE, seed=42)
    finally:
        with psycopg.connect(settings.dsn) as conn:
            conn.execute("DROP TRIGGER IF EXISTS trg_falhar_insert_teste ON quality.rejeitados")
            conn.execute("DROP FUNCTION IF EXISTS quality.falhar_insert_teste()")
            conn.commit()

    with psycopg.connect(settings.dsn) as conn:
        dim_imovel_after = conn.execute(
            "SELECT imovel_id, status FROM dw.dim_imovel ORDER BY imovel_id"
        ).fetchall()
        rejeitados_after = conn.execute(
            """
            SELECT carga_id, fonte, registro_identificador, motivo
            FROM quality.rejeitados
            ORDER BY id
            """
        ).fetchall()
        logs = conn.execute(
            "SELECT carga_id, status, mensagem_erro FROM quality.log_cargas ORDER BY carga_id"
        ).fetchall()

    assert dim_imovel_after == dim_imovel_before
    assert rejeitados_after == rejeitados_before
    assert len(logs) == 2
    assert logs[0][0] == first.carga_id and logs[0][1] == "sucesso"
    assert logs[1][1] == "falha"
    assert "falha simulada" in str(logs[1][2])
