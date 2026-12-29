import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import psycopg
import pytest

from saneamento.config import Settings
from saneamento.pipeline import executar_carga

LOAD_DATE = date(2026, 12, 29)


def test_executar_carga_chuva_offline_end_to_end(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    chuva = resultado.fontes["chuva"]

    assert resultado.status == "sucesso"
    assert set(resultado.fontes.keys()) == {
        "imoveis",
        "servicos",
        "faturas",
        "chamados",
        "ordens_servico",
        "chuva",
    }
    assert chuva.fonte == "chuva"
    assert chuva.recebidos == 372
    assert chuva.aceitos == 365
    assert chuva.rejeitados == 7
    assert chuva.recebidos == chuva.aceitos + chuva.rejeitados
    assert chuva.caminho_raw.exists()

    assert resultado.total_recebidos == resultado.total_aceitos + resultado.total_rejeitados
    assert resultado.total_recebidos == sum(f.recebidos for f in resultado.fontes.values())

    with psycopg.connect(db_settings.dsn) as conn:
        dw_count = conn.execute("SELECT COUNT(*)::integer FROM dw.fato_chuva").fetchone()
        assert dw_count == (365,)

        motivos: dict[str, int] = {
            str(motivo): int(str(qtd))
            for motivo, qtd in conn.execute(
                """
                SELECT motivo, COUNT(*)
                FROM quality.rejeitados
                WHERE carga_id = %s AND fonte = 'chuva'
                GROUP BY motivo
                """,
                (resultado.carga_id,),
            ).fetchall()
        }
        assert motivos == {
            "duplicado": 2,
            "campo_obrigatorio": 3,
            "data_incoerente": 2,
        }

        fontes_log = conn.execute(
            """
            SELECT fonte, recebidos, aceitos, rejeitados
            FROM quality.log_cargas_fontes
            WHERE carga_id = %s
            ORDER BY fonte
            """,
            (resultado.carga_id,),
        ).fetchall()
        assert len(fontes_log) == 6
        for _fonte, recebidos, aceitos, rejeitados in fontes_log:
            assert int(str(recebidos)) == int(str(aceitos)) + int(str(rejeitados))


def test_executar_carga_chuva_is_idempotent(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_before = first.fontes["chuva"].caminho_raw.stat()

    with psycopg.connect(db_settings.dsn) as conn:
        fato_before = conn.execute(
            """
            SELECT data_sk, data, precipitacao_mm, chuva_mm, horas_precipitacao
            FROM dw.fato_chuva
            ORDER BY data
            """
        ).fetchall()
        rej_before = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'chuva'
            ORDER BY registro_identificador, motivo, detalhe
            """,
            (first.carga_id,),
        ).fetchall()

    second = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    raw_stat_after = second.fontes["chuva"].caminho_raw.stat()

    assert second.fontes["chuva"].caminho_raw == first.fontes["chuva"].caminho_raw
    assert raw_stat_after.st_ino == raw_stat_before.st_ino
    assert raw_stat_after.st_mtime_ns == raw_stat_before.st_mtime_ns

    partition = db_settings.raw_dir / "chuva" / f"data_carga={LOAD_DATE.isoformat()}"
    assert len(list(partition.glob("*.parquet"))) == 1

    with psycopg.connect(db_settings.dsn) as conn:
        fato_after = conn.execute(
            """
            SELECT data_sk, data, precipitacao_mm, chuva_mm, horas_precipitacao
            FROM dw.fato_chuva
            ORDER BY data
            """
        ).fetchall()
        rej_after = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE fonte = 'chuva'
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


def test_executar_carga_chuva_with_custom_fixture_rejects_one_row_per_error(
    db_settings: Settings,
    tmp_path: Path,
) -> None:
    custom_fixture = tmp_path / "custom_chuva.json"
    custom_fixture.write_text(
        json.dumps(
            {
                "latitude": -23.5505,
                "longitude": -46.6333,
                "timezone": "America/Sao_Paulo",
                "daily": {
                    "time": ["2026-12-28", "2026-12-28", "2026-12-29", "2026-02-30"],
                    "precipitation_sum": [12.0, 12.0, None, 1.5],
                    "rain_sum": [12.0, 12.0, 0.0, 1.5],
                    "precipitation_hours": [2.0, 2.0, 0.0, 0.5],
                },
            }
        ),
        encoding="utf-8",
    )

    resultado = executar_carga(
        db_settings,
        data_carga=LOAD_DATE,
        chuva_fixture_path=custom_fixture,
        seed=42,
    )
    chuva = resultado.fontes["chuva"]
    assert (chuva.recebidos, chuva.aceitos, chuva.rejeitados) == (4, 1, 3)

    with psycopg.connect(db_settings.dsn) as conn:
        rejeitados = conn.execute(
            """
            SELECT registro_identificador, motivo
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'chuva'
            ORDER BY id
            """,
            (resultado.carga_id,),
        ).fetchall()

    assert rejeitados == [
        ("2026-12-28", "duplicado"),
        ("2026-12-29", "campo_obrigatorio"),
        ("2026-02-30", "data_incoerente"),
    ]


def test_executar_carga_chuva_rejects_non_finite_and_overflow_numeric_values(
    db_settings: Settings,
    tmp_path: Path,
) -> None:
    custom_fixture = tmp_path / "nan_overflow_chuva.json"
    custom_fixture.write_text(
        json.dumps(
            {
                "latitude": -23.5505,
                "longitude": -46.6333,
                "timezone": "America/Sao_Paulo",
                "daily": {
                    "time": ["2026-12-27", "2026-12-28", "2026-12-29"],
                    "precipitation_sum": [10.0, "NaN", "1e12"],
                    "rain_sum": [10.0, 0.0, 0.0],
                    "precipitation_hours": [2.0, 0.0, 0.0],
                },
            }
        ),
        encoding="utf-8",
    )

    resultado = executar_carga(
        db_settings,
        data_carga=LOAD_DATE,
        chuva_fixture_path=custom_fixture,
        seed=42,
    )
    chuva = resultado.fontes["chuva"]
    assert (chuva.recebidos, chuva.aceitos, chuva.rejeitados) == (3, 1, 2)

    with psycopg.connect(db_settings.dsn) as conn:
        rejeitados = conn.execute(
            """
            SELECT registro_identificador, motivo
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'chuva'
            ORDER BY id
            """,
            (resultado.carga_id,),
        ).fetchall()

    assert rejeitados == [
        ("2026-12-28", "campo_obrigatorio"),
        ("2026-12-29", "campo_obrigatorio"),
    ]


def test_executar_carga_chuva_api_mode_end_to_end_with_mock_fetcher(
    db_settings: Settings,
) -> None:
    api_settings = replace(db_settings, chuva_modo="api")

    def fake_fetcher(_url: str) -> bytes:
        return json.dumps(
            {
                "latitude": -23.5505,
                "longitude": -46.6333,
                "generationtime_ms": 0.42,
                "timezone": "America/Sao_Paulo",
                "daily": {
                    "time": ["2026-12-28", "2026-12-29"],
                    "precipitation_sum": [5.5, 0.0],
                    "rain_sum": [5.5, 0.0],
                    "precipitation_hours": [1.0, 0.0],
                },
            }
        ).encode("utf-8")

    resultado = executar_carga(
        api_settings,
        data_carga=LOAD_DATE,
        chuva_fetcher=fake_fetcher,
        seed=42,
    )
    chuva = resultado.fontes["chuva"]
    assert (chuva.recebidos, chuva.aceitos, chuva.rejeitados) == (2, 2, 0)
    assert chuva.caminho_raw.exists()


def test_executar_carga_chuva_rolls_back_and_logs_extraction_failure(
    db_settings: Settings,
) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        fato_before = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_chuva"
        ).fetchone()
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION quality.falhar_insert_chuva_teste()
            RETURNS trigger AS $$
            BEGIN
                IF NEW.fonte = 'chuva' THEN
                    RAISE EXCEPTION 'falha simulada na carga de chuva';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_insert_chuva_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_insert_chuva_teste();
            """
        )
        conn.commit()

    try:
        with pytest.raises(psycopg.errors.RaiseException, match="falha simulada"):
            executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    finally:
        with psycopg.connect(db_settings.dsn) as conn:
            conn.execute(
                "DROP TRIGGER IF EXISTS trg_falhar_insert_chuva_teste ON quality.rejeitados"
            )
            conn.execute("DROP FUNCTION IF EXISTS quality.falhar_insert_chuva_teste()")
            conn.commit()

    # Falha na extração (modo inválido) também deve registrar 'falha' em quality.log_cargas
    invalid_settings = replace(db_settings, chuva_modo="invalido")
    with pytest.raises(ValueError, match="CHUVA_MODO"):
        executar_carga(invalid_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        fato_after = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_chuva"
        ).fetchone()
        logs = conn.execute(
            "SELECT carga_id, status FROM quality.log_cargas ORDER BY carga_id"
        ).fetchall()

    assert fato_after == fato_before
    assert logs == [
        (first.carga_id, "sucesso"),
        (first.carga_id + 1, "falha"),
        (first.carga_id + 2, "falha"),
    ]
