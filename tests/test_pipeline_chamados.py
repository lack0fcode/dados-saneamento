import json
from datetime import date
from pathlib import Path

import psycopg
import pytest

from saneamento.config import Settings
from saneamento.crypto import pseudonimizar_cpf
from saneamento.pipeline import executar_carga
from tests.helpers import pearson

LOAD_DATE = date(2026, 12, 29)


def test_executar_carga_chamados_end_to_end(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    chamados = resultado.fontes["chamados"]

    assert resultado.status == "sucesso"
    assert set(resultado.fontes.keys()) == {
        "imoveis",
        "servicos",
        "faturas",
        "chamados",
        "ordens_servico",
        "chuva",
    }
    assert chamados.fonte == "chamados"
    assert chamados.recebidos == chamados.aceitos + chamados.rejeitados
    assert chamados.rejeitados == 14
    assert chamados.aceitos > 1500
    assert chamados.caminho_raw.exists()

    assert resultado.total_recebidos == resultado.total_aceitos + resultado.total_rejeitados
    assert resultado.total_recebidos == sum(f.recebidos for f in resultado.fontes.values())

    with psycopg.connect(db_settings.dsn) as conn:
        dw_count = conn.execute("SELECT COUNT(*)::integer FROM dw.fato_chamado").fetchone()
        assert dw_count == (chamados.aceitos,)

        tipos = {
            str(row[0])
            for row in conn.execute("SELECT DISTINCT tipo FROM dw.fato_chamado").fetchall()
        }
        assert tipos == {"solicitação", "informação", "reclamação"}

        motivos: dict[str, int] = {
            str(motivo): int(str(qtd))
            for motivo, qtd in conn.execute(
                """
                SELECT motivo, COUNT(*)
                FROM quality.rejeitados
                WHERE carga_id = %s AND fonte = 'chamados'
                GROUP BY motivo
                """,
                (resultado.carga_id,),
            ).fetchall()
        }
        assert motivos == {
            "duplicado": 3,
            "campo_obrigatorio": 4,
            "data_incoerente": 4,
            "chave_inexistente": 3,
        }

        erros_por_id = {
            (str(ident), str(motivo))
            for ident, motivo in conn.execute(
                """
                SELECT registro_identificador, motivo
                FROM quality.rejeitados
                WHERE carga_id = %s AND fonte = 'chamados'
                """,
                (resultado.carga_id,),
            ).fetchall()
        }
        assert {
            ("CHM-ERR-OBR-002", "campo_obrigatorio"),
            ("CHM-ERR-OBR-003", "campo_obrigatorio"),
            ("CHM-ERR-OBR-004", "campo_obrigatorio"),
            ("CHM-ERR-DAT-001", "data_incoerente"),
            ("CHM-ERR-DAT-002", "data_incoerente"),
            ("CHM-ERR-DAT-003", "data_incoerente"),
            ("CHM-ERR-DAT-004", "data_incoerente"),
            ("CHM-ERR-FK-001", "chave_inexistente"),
            ("CHM-ERR-FK-002", "chave_inexistente"),
            ("CHM-ERR-FK-003", "chave_inexistente"),
        }.issubset(erros_por_id)

        fonte_row = conn.execute(
            """
            SELECT fonte, hash_raw, recebidos, aceitos, rejeitados
            FROM quality.log_cargas_fontes
            WHERE carga_id = %s AND fonte = 'chamados'
            """,
            (resultado.carga_id,),
        ).fetchone()
        assert fonte_row == (
            "chamados",
            chamados.hash_raw,
            chamados.recebidos,
            chamados.aceitos,
            chamados.rejeitados,
        )


def test_executar_carga_chamados_validates_dim_imovel_first(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        rejeitado_por_fk = conn.execute(
            """
            SELECT registro_identificador, motivo
            FROM quality.rejeitados
            WHERE carga_id = %s
              AND fonte = 'chamados'
              AND registro_identificador = 'CHM-ERR-FK-003'
            """,
            (resultado.carga_id,),
        ).fetchall()

    assert rejeitado_por_fk == [("CHM-ERR-FK-003", "chave_inexistente")]


def test_executar_carga_chamados_shows_rain_correlation_in_dw(db_settings: Settings) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        rows = conn.execute(
            """
            SELECT
                c.precipitacao_mm::double precision,
                COALESCE(COUNT(ch.chamado_sk), 0)::double precision AS qtd_reclamacoes
            FROM dw.fato_chuva AS c
            LEFT JOIN dw.fato_chamado AS ch
                ON ch.data_abertura_sk = c.data_sk
                AND ch.tipo = 'reclamação'
            GROUP BY c.data_sk, c.precipitacao_mm
            ORDER BY c.data_sk
            """
        ).fetchall()

    xs = [float(str(p)) for p, _ in rows]
    ys = [float(str(q)) for _, q in rows]
    dry = [q for p, q in zip(xs, ys, strict=True) if p == 0.0]
    heavy = [q for p, q in zip(xs, ys, strict=True) if p >= 20.0]

    assert len(dry) > 0 and len(heavy) > 0
    assert (sum(heavy) / len(heavy)) >= 3.0 * (sum(dry) / len(dry))
    assert pearson(xs, ys) > 0.65


def test_executar_carga_chamados_enforces_lgpd_and_domain_rules(
    db_settings: Settings,
    tmp_path: Path,
) -> None:
    raw_name = "Carlos Sigiloso Souza"
    raw_cpf = "987.654.321-00"
    custom_json = tmp_path / "chamados_custom.json"
    custom_json.write_text(
        json.dumps(
            [
                {
                    "chamado_id": "CHM-OK-1",
                    "imovel_id": "IMV-00001",
                    "nome_solicitante": raw_name,
                    "cpf_solicitante": raw_cpf,
                    "tipo": "reclamação",
                    "canal": "whatsapp",
                    "motivo_contato": "vazamento_esgoto",
                    "status": "encerrado",
                    "data_abertura": "2026-12-20",
                    "data_encerramento": "2026-12-22",
                },
                {
                    "chamado_id": "CHM-BAD-TIPO",
                    "imovel_id": "IMV-00001",
                    "nome_solicitante": raw_name,
                    "cpf_solicitante": raw_cpf,
                    "tipo": "protocolo",
                    "canal": "telefone",
                    "motivo_contato": "vazamento_esgoto",
                    "status": "aberto",
                    "data_abertura": "2026-12-21",
                    "data_encerramento": "",
                },
                {
                    "chamado_id": "CHM-BAD-ENC",
                    "imovel_id": "IMV-00001",
                    "nome_solicitante": raw_name,
                    "cpf_solicitante": raw_cpf,
                    "tipo": "solicitação",
                    "canal": "app",
                    "motivo_contato": "ligacao_esgoto",
                    "status": "encerrado",
                    "data_abertura": "2026-12-21",
                    "data_encerramento": "",
                },
                {
                    "chamado_id": "CHM-BAD-FK",
                    "imovel_id": "IMV-INEXISTENTE",
                    "nome_solicitante": raw_name,
                    "cpf_solicitante": raw_cpf,
                    "tipo": "informação",
                    "canal": "portal",
                    "motivo_contato": "duvida_tarifa",
                    "status": "aberto",
                    "data_abertura": "2026-12-21",
                    "data_encerramento": "",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    resultado = executar_carga(
        db_settings,
        data_carga=LOAD_DATE,
        input_chamados_json=custom_json,
        seed=42,
    )
    chamados = resultado.fontes["chamados"]
    assert (chamados.recebidos, chamados.aceitos, chamados.rejeitados) == (4, 1, 3)

    expected_hmac = pseudonimizar_cpf(raw_cpf, db_settings.hmac_secret_key)
    with psycopg.connect(db_settings.dsn) as conn:
        staging_cols = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'staging' AND table_name = 'chamados'
                """
            ).fetchall()
        }
        assert "cpf_solicitante" not in staging_cols
        assert "cpf_hmac" in staging_cols

        stored_hmac = conn.execute(
            "SELECT cpf_hmac FROM staging.chamados WHERE chamado_id = 'CHM-OK-1'"
        ).fetchone()
        assert stored_hmac == (expected_hmac,)

        dw_cols = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'dw' AND table_name = 'fato_chamado'
                """
            ).fetchall()
        }
        assert dw_cols.isdisjoint(
            {"nome_solicitante", "cpf_solicitante", "cpf_hmac", "endereco_completo"}
        )

        rej_rows = conn.execute(
            """
            SELECT registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'chamados'
            ORDER BY id
            """,
            (resultado.carga_id,),
        ).fetchall()

    assert [(r[0], r[1]) for r in rej_rows] == [
        ("CHM-BAD-TIPO", "campo_obrigatorio"),
        ("CHM-BAD-ENC", "campo_obrigatorio"),
        ("CHM-BAD-FK", "chave_inexistente"),
    ]
    for rej_row in rej_rows:
        rej_text = " ".join(str(part) for part in rej_row)
        assert raw_name not in rej_text
        assert raw_cpf not in rej_text
        assert "98765432100" not in rej_text
        assert expected_hmac is not None and expected_hmac not in rej_text


def test_executar_carga_chamados_is_idempotent(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_before = first.fontes["chamados"].caminho_raw.stat()

    with psycopg.connect(db_settings.dsn) as conn:
        fato_before = conn.execute(
            """
            SELECT chamado_sk, chamado_id, imovel_sk, data_abertura, data_abertura_sk,
                   data_encerramento, data_encerramento_sk, tipo, canal, motivo_contato, status
            FROM dw.fato_chamado
            ORDER BY chamado_id
            """
        ).fetchall()
        rej_before = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'chamados'
            ORDER BY registro_identificador, motivo, detalhe
            """,
            (first.carga_id,),
        ).fetchall()

    second = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_after = second.fontes["chamados"].caminho_raw.stat()

    assert second.fontes["chamados"].caminho_raw == first.fontes["chamados"].caminho_raw
    assert raw_stat_after.st_ino == raw_stat_before.st_ino
    assert raw_stat_after.st_mtime_ns == raw_stat_before.st_mtime_ns

    partition = db_settings.raw_dir / "chamados" / f"data_carga={LOAD_DATE.isoformat()}"
    assert len(list(partition.glob("*.parquet"))) == 1

    with psycopg.connect(db_settings.dsn) as conn:
        fato_after = conn.execute(
            """
            SELECT chamado_sk, chamado_id, imovel_sk, data_abertura, data_abertura_sk,
                   data_encerramento, data_encerramento_sk, tipo, canal, motivo_contato, status
            FROM dw.fato_chamado
            ORDER BY chamado_id
            """
        ).fetchall()
        rej_after = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE fonte = 'chamados'
              AND carga_id = (
                SELECT carga_id
                FROM quality.log_cargas
                WHERE status = 'sucesso'
                ORDER BY carga_id DESC
                LIMIT 1
            )
            ORDER BY registro_identificador, motivo, detalhe
            """
        ).fetchall()

    assert fato_after == fato_before
    assert rej_after == rej_before


def test_executar_carga_chamados_rolls_back_on_failure(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        fato_before = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_chamado"
        ).fetchone()
        rej_before = conn.execute(
            """
            SELECT carga_id, fonte, registro_identificador, motivo
            FROM quality.rejeitados
            WHERE fonte = 'chamados'
            ORDER BY id
            """
        ).fetchall()
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION quality.falhar_insert_chamados_teste()
            RETURNS trigger AS $$
            BEGIN
                IF NEW.fonte = 'chamados' THEN
                    RAISE EXCEPTION 'falha simulada na carga de chamados';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_insert_chamados_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_insert_chamados_teste();
            """
        )
        conn.commit()

    try:
        with pytest.raises(psycopg.errors.RaiseException, match="falha simulada"):
            executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    finally:
        with psycopg.connect(db_settings.dsn) as conn:
            conn.execute(
                "DROP TRIGGER IF EXISTS trg_falhar_insert_chamados_teste ON quality.rejeitados"
            )
            conn.execute("DROP FUNCTION IF EXISTS quality.falhar_insert_chamados_teste()")
            conn.commit()

    with psycopg.connect(db_settings.dsn) as conn:
        fato_after = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_chamado"
        ).fetchone()
        rej_after = conn.execute(
            """
            SELECT carga_id, fonte, registro_identificador, motivo
            FROM quality.rejeitados
            WHERE fonte = 'chamados'
            ORDER BY id
            """
        ).fetchall()
        logs = conn.execute(
            "SELECT carga_id, status FROM quality.log_cargas ORDER BY carga_id"
        ).fetchall()

    assert fato_after == fato_before
    assert rej_after == rej_before
    assert logs == [(first.carga_id, "sucesso"), (first.carga_id + 1, "falha")]
