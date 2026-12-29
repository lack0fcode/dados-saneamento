import csv
import json
from datetime import date
from pathlib import Path

import psycopg
import pytest

from saneamento.config import Settings
from saneamento.crypto import pseudonimizar_cpf
from saneamento.pipeline import executar_carga

LOAD_DATE = date(2026, 12, 29)

TABELAS_DW = (
    "dim_data",
    "dim_imovel",
    "dim_servico",
    "fato_fatura",
    "fato_chamado",
    "fato_chuva",
    "fato_ordem_servico",
)

TABELAS_QUALITY = (
    "log_cargas",
    "log_cargas_fontes",
    "rejeitados",
)

TABELAS_STAGING = (
    "imoveis",
    "faturas",
    "chamados",
    "chuva",
    "servicos",
    "ordens_servico",
)

COLUNAS_PROIBIDAS_PII = {
    "nome_titular",
    "nome_solicitante",
    "cpf",
    "cpf_titular",
    "cpf_solicitante",
    "cpf_hmac",
    "endereco",
    "endereco_completo",
}


def test_pbi_reader_can_select_dw_and_quality_but_cannot_write_or_access_staging_and_raw(
    db_settings: Settings,
) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn, autocommit=True) as admin_conn:
        admin_conn.execute(
            "CREATE VIEW dw.vw_teste_pbi AS SELECT COUNT(*)::integer AS total FROM dw.dim_imovel"
        )
        admin_conn.execute(
            "CREATE VIEW quality.vw_teste_pbi AS "
            "SELECT COUNT(*)::integer AS total FROM quality.log_cargas"
        )

    with psycopg.connect(db_settings.pbi_reader_dsn) as reader_conn:
        for table in (*TABELAS_DW, "vw_teste_pbi"):
            row = reader_conn.execute(f"SELECT COUNT(*)::integer FROM dw.{table}").fetchone()
            assert row is not None

        for table in (*TABELAS_QUALITY, "vw_teste_pbi"):
            row = reader_conn.execute(f"SELECT COUNT(*)::integer FROM quality.{table}").fetchone()
            assert row is not None

        operacoes_escrita_negadas = [
            "INSERT INTO dw.dim_servico (servico_id, nome, prazo_horas) VALUES ('X', 'X', 1)",
            "UPDATE dw.dim_servico SET prazo_horas = 1",
            "DELETE FROM dw.dim_servico",
            "TRUNCATE TABLE dw.dim_servico",
            "CREATE TABLE dw.tabela_indevida (id INTEGER)",
            "INSERT INTO quality.log_cargas (data_carga, status) VALUES ('2026-12-29', 'falha')",
            "UPDATE quality.log_cargas SET status = 'falha'",
            "DELETE FROM quality.rejeitados",
            "TRUNCATE TABLE quality.rejeitados",
            "CREATE TABLE quality.tabela_indevida (id INTEGER)",
            "SELECT dw.garantir_dim_data('2026-01-01'::date, '2026-01-02'::date)",
        ]
        for stmt in operacoes_escrita_negadas:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader_conn.execute(stmt)
            reader_conn.rollback()

        for table in TABELAS_STAGING:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader_conn.execute(f"SELECT COUNT(*) FROM staging.{table}")
            reader_conn.rollback()

            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader_conn.execute(f"DELETE FROM staging.{table}")
            reader_conn.rollback()

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader_conn.execute("SELECT staging.parse_data_iso('2026-01-01')")
        reader_conn.rollback()

        role_flags = reader_conn.execute(
            """
            SELECT rolsuper, rolcreatedb, rolcreaterole
            FROM pg_roles
            WHERE rolname = current_user
            """
        ).fetchone()
        assert role_flags == (False, False, False)

        has_read_server_files = reader_conn.execute(
            "SELECT pg_has_role(current_user, 'pg_read_server_files', 'MEMBER')"
        ).fetchone()
        assert has_read_server_files == (False,)

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader_conn.execute("SELECT pg_read_file('/etc/hosts')")
        reader_conn.rollback()

        raw_schema = reader_conn.execute(
            "SELECT schema_name FROM information_schema.schemata WHERE schema_name = 'raw'"
        ).fetchone()
        assert raw_schema is None


def test_dw_and_quality_never_expose_pii_in_schema_or_records(
    db_settings: Settings,
    tmp_path: Path,
) -> None:
    cpf_titular_fmt = "111.222.333-44"
    cpf_titular_dig = "11122233344"
    nome_titular = "Mariana Sentinela Titular"
    endereco_titular = "Rua Confidencial da Ponte, 1234 Apto 502"

    cpf_solicitante_fmt = "555.666.777-88"
    cpf_solicitante_dig = "55566677788"
    nome_solicitante = "Carlos Sentinela Solicitante"

    imoveis_csv = tmp_path / "imoveis_pii.csv"
    with imoveis_csv.open("w", encoding="utf-8", newline="") as handle:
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
                "imovel_id": "IMV-00001",
                "nome_titular": nome_titular,
                "cpf_titular": cpf_titular_fmt,
                "endereco_completo": endereco_titular,
                "bairro": "Centro",
                "categoria": "residencial",
                "status": "ativo",
                "data_cadastro": "2025-01-10",
                "data_inativacao": "",
            }
        )
        writer.writerow(
            {
                "imovel_id": "IMV-PII-REJ",
                "nome_titular": nome_titular,
                "cpf_titular": cpf_titular_fmt,
                "endereco_completo": endereco_titular,
                "bairro": "",
                "categoria": "residencial",
                "status": "ativo",
                "data_cadastro": "2025-01-10",
                "data_inativacao": "",
            }
        )

    chamados_json = tmp_path / "chamados_pii.json"
    chamados_json.write_text(
        json.dumps(
            [
                {
                    "chamado_id": "CHM-PII-OK",
                    "imovel_id": "IMV-00001",
                    "nome_solicitante": nome_solicitante,
                    "cpf_solicitante": cpf_solicitante_fmt,
                    "tipo": "reclamação",
                    "canal": "whatsapp",
                    "motivo_contato": "vazamento_esgoto",
                    "status": "aberto",
                    "data_abertura": "2026-12-20",
                    "data_encerramento": "",
                },
                {
                    "chamado_id": "CHM-PII-REJ",
                    "imovel_id": "IMV-INEXISTENTE",
                    "nome_solicitante": nome_solicitante,
                    "cpf_solicitante": cpf_solicitante_fmt,
                    "tipo": "reclamação",
                    "canal": "telefone",
                    "motivo_contato": "entupimento",
                    "status": "aberto",
                    "data_abertura": "2026-12-20",
                    "data_encerramento": "",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    executar_carga(
        db_settings,
        data_carga=LOAD_DATE,
        input_imoveis_csv=imoveis_csv,
        input_chamados_json=chamados_json,
        seed=42,
    )

    hmac_titular = pseudonimizar_cpf(cpf_titular_fmt, db_settings.hmac_secret_key)
    hmac_solicitante = pseudonimizar_cpf(cpf_solicitante_fmt, db_settings.hmac_secret_key)
    assert hmac_titular is not None
    assert hmac_solicitante is not None

    sentinelas = (
        nome_titular,
        cpf_titular_fmt,
        cpf_titular_dig,
        hmac_titular,
        endereco_titular,
        nome_solicitante,
        cpf_solicitante_fmt,
        cpf_solicitante_dig,
        hmac_solicitante,
    )

    with psycopg.connect(db_settings.pbi_reader_dsn) as reader_conn:
        colunas = reader_conn.execute(
            """
            SELECT table_schema, table_name, column_name
            FROM information_schema.columns
            WHERE table_schema IN ('dw', 'quality')
            """
        ).fetchall()
        for schema_name, table_name, col_name in colunas:
            assert str(col_name).lower() not in COLUNAS_PROIBIDAS_PII, (
                f"Coluna proibida encontrada: {schema_name}.{table_name}.{col_name}"
            )

        for table in TABELAS_DW:
            rows = reader_conn.execute(f"SELECT * FROM dw.{table}").fetchall()
            for row in rows:
                texto = " ".join(str(val) for val in row if val is not None)
                for sentinela in sentinelas:
                    assert sentinela not in texto, f"PII encontrada em dw.{table}"

        for table in TABELAS_QUALITY:
            rows = reader_conn.execute(f"SELECT * FROM quality.{table}").fetchall()
            for row in rows:
                texto = " ".join(str(val) for val in row if val is not None)
                for sentinela in sentinelas:
                    assert sentinela not in texto, f"PII encontrada em quality.{table}"

    with psycopg.connect(db_settings.dsn) as admin_conn:
        imv_hmacs = {
            row[0]
            for row in admin_conn.execute("SELECT cpf_hmac FROM staging.imoveis").fetchall()
        }
        assert imv_hmacs == {hmac_titular}
        chm_hmacs = {
            row[0]
            for row in admin_conn.execute("SELECT cpf_hmac FROM staging.chamados").fetchall()
        }
        assert chm_hmacs == {hmac_solicitante}

        for staging_table, cpf_fmt, cpf_dig in (
            ("imoveis", cpf_titular_fmt, cpf_titular_dig),
            ("chamados", cpf_solicitante_fmt, cpf_solicitante_dig),
        ):
            for row in admin_conn.execute(f"SELECT * FROM staging.{staging_table}").fetchall():
                texto = " ".join(str(val) for val in row if val is not None)
                assert cpf_fmt not in texto
                assert cpf_dig not in texto


def _capturar_snapshot(
    conn: psycopg.Connection[tuple[object, ...]],
) -> dict[str, list[tuple[object, ...]]]:
    snapshot: dict[str, list[tuple[object, ...]]] = {}
    for table in TABELAS_DW:
        snapshot[f"dw.{table}"] = conn.execute(f"SELECT * FROM dw.{table} ORDER BY 1").fetchall()
    snapshot["quality.rejeitados"] = conn.execute(
        "SELECT * FROM quality.rejeitados ORDER BY id"
    ).fetchall()
    snapshot["quality.log_cargas_fontes"] = conn.execute(
        "SELECT * FROM quality.log_cargas_fontes ORDER BY id"
    ).fetchall()
    return snapshot


def test_mid_load_failure_rolls_back_all_dw_and_rejeitados_and_preserves_failure_log(
    db_settings: Settings,
) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.pbi_reader_dsn) as reader_conn:
        snapshot_before = _capturar_snapshot(reader_conn)

    with psycopg.connect(db_settings.dsn) as admin_conn:
        admin_conn.execute(
            """
            CREATE OR REPLACE FUNCTION quality.falhar_mid_load_teste()
            RETURNS trigger AS $$
            BEGIN
                IF NEW.fonte = 'chuva' THEN
                    RAISE EXCEPTION 'falha simulada no final da transacao';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_mid_load_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_mid_load_teste();
            """
        )
        admin_conn.commit()

    try:
        with pytest.raises(psycopg.errors.RaiseException, match="falha simulada"):
            executar_carga(db_settings, data_carga=LOAD_DATE, seed=99)
    finally:
        with psycopg.connect(db_settings.dsn) as admin_conn:
            admin_conn.execute(
                "DROP TRIGGER IF EXISTS trg_falhar_mid_load_teste ON quality.rejeitados"
            )
            admin_conn.execute("DROP FUNCTION IF EXISTS quality.falhar_mid_load_teste()")
            admin_conn.commit()

    with psycopg.connect(db_settings.pbi_reader_dsn) as reader_conn:
        snapshot_after = _capturar_snapshot(reader_conn)
        logs = reader_conn.execute(
            """
            SELECT carga_id, status, finalizada_em IS NOT NULL, mensagem_erro
            FROM quality.log_cargas
            ORDER BY carga_id
            """
        ).fetchall()

    assert snapshot_after == snapshot_before
    assert len(logs) == 2
    assert logs[0] == (first.carga_id, "sucesso", True, None)
    assert logs[1][0] == first.carga_id + 1
    assert logs[1][1] == "falha"
    assert logs[1][2] is True
    assert "falha simulada no final da transacao" in str(logs[1][3])
