from datetime import date

import psycopg
import pytest

from saneamento.config import Settings
from saneamento.pipeline import executar_carga

LOAD_DATE = date(2026, 12, 29)


def test_executar_carga_faturas_end_to_end(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    faturas = resultado.fontes["faturas"]

    assert resultado.status == "sucesso"
    assert faturas.fonte == "faturas"
    assert faturas.recebidos == faturas.aceitos + faturas.rejeitados
    assert faturas.rejeitados == 14
    assert 7000 <= faturas.aceitos <= 9600
    assert faturas.caminho_raw.exists()

    assert resultado.total_recebidos == resultado.total_aceitos + resultado.total_rejeitados
    assert resultado.total_recebidos == sum(f.recebidos for f in resultado.fontes.values())

    with psycopg.connect(db_settings.dsn) as conn:
        dw_count = conn.execute("SELECT COUNT(*)::integer FROM dw.fato_fatura").fetchone()
        assert dw_count == (faturas.aceitos,)

        meses_count = conn.execute(
            "SELECT COUNT(DISTINCT mes_referencia)::integer FROM dw.fato_fatura"
        ).fetchone()
        assert meses_count == (12,)

        motivos: dict[str, int] = {
            str(motivo): int(str(qtd))
            for motivo, qtd in conn.execute(
                """
                SELECT motivo, COUNT(*)
                FROM quality.rejeitados
                WHERE carga_id = %s AND fonte = 'faturas'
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

        fonte_row = conn.execute(
            """
            SELECT fonte, hash_raw, recebidos, aceitos, rejeitados
            FROM quality.log_cargas_fontes
            WHERE carga_id = %s AND fonte = 'faturas'
            """,
            (resultado.carga_id,),
        ).fetchone()
        assert fonte_row == (
            "faturas",
            faturas.hash_raw,
            faturas.recebidos,
            faturas.aceitos,
            faturas.rejeitados,
        )


def test_executar_carga_faturas_validates_dim_imovel_first(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        rejeitado_por_fk = conn.execute(
            """
            SELECT registro_identificador, motivo
            FROM quality.rejeitados
            WHERE carga_id = %s
              AND fonte = 'faturas'
              AND registro_identificador = 'FAT-ERR-FK-003'
            """,
            (resultado.carga_id,),
        ).fetchall()

    assert rejeitado_por_fk == [("FAT-ERR-FK-003", "chave_inexistente")]


def test_executar_carga_faturas_is_idempotent(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_before = first.fontes["faturas"].caminho_raw.stat()

    with psycopg.connect(db_settings.dsn) as conn:
        fato_before = conn.execute(
            """
            SELECT fatura_id, imovel_sk, mes_referencia, data_emissao, data_vencimento,
                   data_pagamento, volume_faturado_m3, valor_fatura, status_pagamento
            FROM dw.fato_fatura
            ORDER BY fatura_id
            """
        ).fetchall()
        rej_before = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'faturas'
            ORDER BY registro_identificador, motivo, detalhe
            """,
            (first.carga_id,),
        ).fetchall()

    second = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_after = second.fontes["faturas"].caminho_raw.stat()

    assert second.fontes["faturas"].caminho_raw == first.fontes["faturas"].caminho_raw
    assert raw_stat_after.st_ino == raw_stat_before.st_ino
    assert raw_stat_after.st_mtime_ns == raw_stat_before.st_mtime_ns

    partition = db_settings.raw_dir / "faturas" / f"data_carga={LOAD_DATE.isoformat()}"
    assert len(list(partition.glob("*.parquet"))) == 1

    with psycopg.connect(db_settings.dsn) as conn:
        fato_after = conn.execute(
            """
            SELECT fatura_id, imovel_sk, mes_referencia, data_emissao, data_vencimento,
                   data_pagamento, volume_faturado_m3, valor_fatura, status_pagamento
            FROM dw.fato_fatura
            ORDER BY fatura_id
            """
        ).fetchall()
        rej_after = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE fonte = 'faturas'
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


def test_executar_carga_faturas_rolls_back_on_failure(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        fato_before = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_fatura"
        ).fetchone()
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION quality.falhar_insert_faturas_teste()
            RETURNS trigger AS $$
            BEGIN
                IF NEW.fonte = 'faturas' THEN
                    RAISE EXCEPTION 'falha simulada na carga de faturas';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_insert_faturas_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_insert_faturas_teste();
            """
        )
        conn.commit()

    try:
        with pytest.raises(psycopg.errors.RaiseException, match="falha simulada"):
            executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    finally:
        with psycopg.connect(db_settings.dsn) as conn:
            conn.execute(
                "DROP TRIGGER IF EXISTS trg_falhar_insert_faturas_teste ON quality.rejeitados"
            )
            conn.execute("DROP FUNCTION IF EXISTS quality.falhar_insert_faturas_teste()")
            conn.commit()

    with psycopg.connect(db_settings.dsn) as conn:
        fato_after = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_fatura"
        ).fetchone()
        logs = conn.execute(
            "SELECT carga_id, status FROM quality.log_cargas ORDER BY carga_id"
        ).fetchall()

    assert fato_after == fato_before
    assert logs == [(first.carga_id, "sucesso"), (first.carga_id + 1, "falha")]
