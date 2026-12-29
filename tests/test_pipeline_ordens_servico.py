import json
from datetime import date
from pathlib import Path

import openpyxl
import psycopg
import pytest

from saneamento.config import Settings
from saneamento.generator import (
    ORDENS_SERVICO_COLUNAS,
    ORDENS_SERVICO_SHEET,
    SERVICOS_COLUNAS,
    SERVICOS_SHEET,
)
from saneamento.pipeline import executar_carga
from tests.helpers import pearson

LOAD_DATE = date(2026, 12, 29)
ORDEM_FONTES_ESPERADA = [
    "imoveis",
    "servicos",
    "faturas",
    "chamados",
    "ordens_servico",
    "chuva",
]


def test_executar_carga_servicos_e_ordens_servico_end_to_end(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    servicos = resultado.fontes["servicos"]
    ordens = resultado.fontes["ordens_servico"]

    assert resultado.status == "sucesso"
    assert list(resultado.fontes.keys()) == ORDEM_FONTES_ESPERADA

    assert servicos.fonte == "servicos"
    assert (servicos.recebidos, servicos.aceitos, servicos.rejeitados) == (5, 5, 0)
    assert servicos.caminho_raw.exists()

    assert ordens.fonte == "ordens_servico"
    assert ordens.recebidos == ordens.aceitos + ordens.rejeitados
    assert ordens.rejeitados == 16
    assert 2700 <= ordens.aceitos <= 3500
    assert ordens.caminho_raw.exists()

    assert resultado.total_recebidos == resultado.total_aceitos + resultado.total_rejeitados
    assert resultado.total_recebidos == sum(f.recebidos for f in resultado.fontes.values())

    with psycopg.connect(db_settings.dsn) as conn:
        dim_servico_rows = conn.execute(
            "SELECT servico_id, nome, prazo_horas FROM dw.dim_servico ORDER BY servico_id"
        ).fetchall()
        assert dim_servico_rows == [
            ("SRV-001", "Vazamento", 24),
            ("SRV-002", "Entupimento", 24),
            ("SRV-003", "Manutenção de rede", 72),
            ("SRV-004", "Ligação de esgoto", 120),
            ("SRV-005", "Inspeção", 48),
        ]

        dw_count = conn.execute("SELECT COUNT(*)::integer FROM dw.fato_ordem_servico").fetchone()
        assert dw_count == (ordens.aceitos,)

        statuses = {
            str(row[0])
            for row in conn.execute("SELECT DISTINCT status FROM dw.fato_ordem_servico").fetchall()
        }
        assert statuses == {"aberta", "em_andamento", "concluida", "cancelada"}

        backlog = conn.execute(
            """
            SELECT COUNT(*)::integer
            FROM dw.fato_ordem_servico
            WHERE status IN ('aberta', 'em_andamento')
            """
        ).fetchone()
        assert backlog is not None and int(str(backlog[0])) > 0

        canceladas = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_ordem_servico WHERE status = 'cancelada'"
        ).fetchone()
        assert canceladas is not None and int(str(canceladas[0])) > 0

        prazo_stats = conn.execute(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE EXTRACT(EPOCH FROM (f.data_conclusao - f.data_abertura)) / 3600.0
                        <= s.prazo_horas
                )::integer AS no_prazo,
                COUNT(*) FILTER (
                    WHERE EXTRACT(EPOCH FROM (f.data_conclusao - f.data_abertura)) / 3600.0
                        > s.prazo_horas
                )::integer AS fora_prazo
            FROM dw.fato_ordem_servico AS f
            JOIN dw.dim_servico AS s ON s.servico_sk = f.servico_sk
            WHERE f.status = 'concluida'
            """
        ).fetchone()
        assert prazo_stats is not None
        assert int(str(prazo_stats[0])) > 0 and int(str(prazo_stats[1])) > 0

        vinculo_stats = conn.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE chamado_sk IS NOT NULL)::integer AS com_chamado,
                COUNT(*) FILTER (WHERE chamado_sk IS NULL)::integer AS sem_chamado
            FROM dw.fato_ordem_servico
            """
        ).fetchone()
        assert vinculo_stats is not None
        assert int(str(vinculo_stats[0])) > 0 and int(str(vinculo_stats[1])) > 0

        reincidentes = conn.execute(
            """
            WITH ordenadas AS (
                SELECT
                    imovel_sk,
                    servico_sk,
                    data_abertura::date AS dt_abertura,
                    LAG(data_abertura::date) OVER (
                        PARTITION BY imovel_sk, servico_sk
                        ORDER BY data_abertura, ordem_servico_id
                    ) AS dt_anterior
                FROM dw.fato_ordem_servico
                WHERE status <> 'cancelada'
            )
            SELECT COUNT(*)::integer
            FROM ordenadas
            WHERE dt_anterior IS NOT NULL AND (dt_abertura - dt_anterior) <= 30
            """
        ).fetchone()
        assert reincidentes is not None and int(str(reincidentes[0])) > 0

        motivos: dict[str, int] = {
            str(motivo): int(str(qtd))
            for motivo, qtd in conn.execute(
                """
                SELECT motivo, COUNT(*)
                FROM quality.rejeitados
                WHERE carga_id = %s AND fonte = 'ordens_servico'
                GROUP BY motivo
                """,
                (resultado.carga_id,),
            ).fetchall()
        }
        assert motivos == {
            "duplicado": 3,
            "campo_obrigatorio": 4,
            "data_incoerente": 4,
            "chave_inexistente": 5,
        }

        fontes_log = conn.execute(
            """
            SELECT fonte, hash_raw, recebidos, aceitos, rejeitados
            FROM quality.log_cargas_fontes
            WHERE carga_id = %s
            ORDER BY id
            """,
            (resultado.carga_id,),
        ).fetchall()
        assert [str(row[0]) for row in fontes_log] == ORDEM_FONTES_ESPERADA
        for fonte_nome, hash_raw, recebidos, aceitos, rejeitados in fontes_log:
            resumo = resultado.fontes[str(fonte_nome)]
            assert str(hash_raw) == resumo.hash_raw
            assert (int(str(recebidos)), int(str(aceitos)), int(str(rejeitados))) == (
                resumo.recebidos,
                resumo.aceitos,
                resumo.rejeitados,
            )
            assert int(str(recebidos)) == int(str(aceitos)) + int(str(rejeitados))


def test_executar_carga_ordens_servico_respeita_ordem_validacao(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        rejeitados_fk = conn.execute(
            """
            SELECT registro_identificador, motivo
            FROM quality.rejeitados
            WHERE carga_id = %s
              AND fonte = 'ordens_servico'
              AND registro_identificador IN ('OS-ERR-FK-002', 'OS-ERR-FK-003', 'OS-ERR-FK-005')
            ORDER BY registro_identificador
            """,
            (resultado.carga_id,),
        ).fetchall()

    assert rejeitados_fk == [
        ("OS-ERR-FK-002", "chave_inexistente"),
        ("OS-ERR-FK-003", "chave_inexistente"),
        ("OS-ERR-FK-005", "chave_inexistente"),
    ]


def test_executar_carga_ordens_servico_shows_rain_correlation_in_dw(
    db_settings: Settings,
) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        rows = conn.execute(
            """
            SELECT
                c.precipitacao_mm::double precision,
                COALESCE(COUNT(os.ordem_servico_sk), 0)::double precision AS qtd_os
            FROM dw.fato_chuva AS c
            LEFT JOIN (
                SELECT f.ordem_servico_sk, f.data_abertura_sk
                FROM dw.fato_ordem_servico AS f
                JOIN dw.dim_servico AS s ON s.servico_sk = f.servico_sk
                WHERE s.nome IN ('Vazamento', 'Entupimento')
            ) AS os
                ON os.data_abertura_sk = c.data_sk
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


def test_executar_carga_servicos_e_ordens_servico_enforces_domain_and_lgpd_rules(
    db_settings: Settings,
    tmp_path: Path,
) -> None:
    raw_name = "Ana Confidencial Lima"
    raw_cpf = "111.222.333-44"
    custom_chamados = tmp_path / "chamados_custom.json"
    custom_chamados.write_text(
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
                    "status": "aberto",
                    "data_abertura": "2026-12-20",
                    "data_encerramento": "",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    custom_xlsx = tmp_path / "os_custom.xlsx"
    wb = openpyxl.Workbook()
    ws_srv = wb.active
    assert ws_srv is not None
    ws_srv.title = SERVICOS_SHEET
    ws_srv.append(list(SERVICOS_COLUNAS))
    ws_srv.append(["SRV-OK", "Vazamento", 24])
    ws_srv.append([None, "Sem ID", 12])
    ws_srv.append(["SRV-PRAZO-ZERO", "Prazo zero", 0])
    ws_srv.append(["SRV-OK", "Duplicado por ID", 48])
    ws_srv.append(["SRV-DUP-NOME", "vazamento", 36])

    ws_os = wb.create_sheet(title=ORDENS_SERVICO_SHEET)
    ws_os.append(list(ORDENS_SERVICO_COLUNAS))
    ws_os.append(
        [
            "OS-OK-1",
            "IMV-00001",
            "SRV-OK",
            "",
            "concluida",
            "2026-12-21 08:00:00",
            "2026-12-21 20:00:00",
        ]
    )
    ws_os.append(
        [
            "OS-OK-2",
            "IMV-00001",
            "SRV-OK",
            "CHM-OK-1",
            "concluida",
            "2026-12-22 09:00:00",
            "2026-12-24 09:00:00",
        ]
    )
    ws_os.append(
        ["OS-BAD-STATUS", "IMV-00001", "SRV-OK", "", "pendente", "2026-12-21 08:00:00", ""]
    )
    ws_os.append(
        ["OS-BAD-CONC", "IMV-00001", "SRV-OK", "", "concluida", "2026-12-21 08:00:00", ""]
    )
    ws_os.append(
        [
            "OS-BAD-CANC",
            "IMV-00001",
            "SRV-OK",
            "",
            "cancelada",
            "2026-12-21 08:00:00",
            "2026-12-21 12:00:00",
        ]
    )
    ws_os.append(
        ["OS-BAD-ANTES-CHM", "IMV-00001", "SRV-OK", "CHM-OK-1", "aberta", "2026-12-19 08:00:00", ""]
    )
    ws_os.append(
        ["OS-BAD-FK-SRV", "IMV-00001", "SRV-PRAZO-ZERO", "", "aberta", "2026-12-21 08:00:00", ""]
    )
    wb.save(custom_xlsx)

    resultado = executar_carga(
        db_settings,
        data_carga=LOAD_DATE,
        input_chamados_json=custom_chamados,
        input_ordens_servico_xlsx=custom_xlsx,
        seed=42,
    )
    servicos = resultado.fontes["servicos"]
    ordens = resultado.fontes["ordens_servico"]
    assert (servicos.recebidos, servicos.aceitos, servicos.rejeitados) == (5, 1, 4)
    assert (ordens.recebidos, ordens.aceitos, ordens.rejeitados) == (7, 2, 5)

    with psycopg.connect(db_settings.dsn) as conn:
        srv_rej = conn.execute(
            """
            SELECT registro_identificador, motivo
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'servicos'
            ORDER BY id
            """,
            (resultado.carga_id,),
        ).fetchall()
        assert srv_rej == [
            ("linha:2", "campo_obrigatorio"),
            ("SRV-PRAZO-ZERO", "campo_obrigatorio"),
            ("SRV-OK", "duplicado"),
            ("SRV-DUP-NOME", "duplicado"),
        ]

        os_rej = conn.execute(
            """
            SELECT registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte = 'ordens_servico'
            ORDER BY id
            """,
            (resultado.carga_id,),
        ).fetchall()
        assert [(r[0], r[1]) for r in os_rej] == [
            ("OS-BAD-STATUS", "campo_obrigatorio"),
            ("OS-BAD-CONC", "campo_obrigatorio"),
            ("OS-BAD-CANC", "data_incoerente"),
            ("OS-BAD-ANTES-CHM", "data_incoerente"),
            ("OS-BAD-FK-SRV", "chave_inexistente"),
        ]

        for table_name in ("dim_servico", "fato_ordem_servico"):
            dw_cols = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'dw' AND table_name = %s
                    """,
                    (table_name,),
                ).fetchall()
            }
            assert dw_cols.isdisjoint(
                {
                    "nome_titular",
                    "cpf_titular",
                    "cpf_hmac",
                    "endereco_completo",
                    "nome_solicitante",
                    "cpf_solicitante",
                }
            )

        for rej_row in os_rej:
            rej_text = " ".join(str(part) for part in rej_row)
            assert raw_name not in rej_text
            assert raw_cpf not in rej_text
            assert "11122233344" not in rej_text


def test_executar_carga_ordens_servico_is_idempotent(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    srv_stat_before = first.fontes["servicos"].caminho_raw.stat()
    os_stat_before = first.fontes["ordens_servico"].caminho_raw.stat()

    with psycopg.connect(db_settings.dsn) as conn:
        srv_before = conn.execute(
            """
            SELECT servico_sk, servico_id, nome, prazo_horas
            FROM dw.dim_servico
            ORDER BY servico_id
            """
        ).fetchall()
        os_before = conn.execute(
            """
            SELECT ordem_servico_sk, ordem_servico_id, imovel_sk, servico_sk, chamado_sk,
                   status, data_abertura, data_abertura_sk, data_conclusao, data_conclusao_sk
            FROM dw.fato_ordem_servico
            ORDER BY ordem_servico_id
            """
        ).fetchall()
        rej_before = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE carga_id = %s AND fonte IN ('servicos', 'ordens_servico')
            ORDER BY fonte, registro_identificador, motivo, detalhe
            """,
            (first.carga_id,),
        ).fetchall()

    second = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    srv_stat_after = second.fontes["servicos"].caminho_raw.stat()
    os_stat_after = second.fontes["ordens_servico"].caminho_raw.stat()

    assert second.fontes["servicos"].caminho_raw == first.fontes["servicos"].caminho_raw
    assert srv_stat_after.st_ino == srv_stat_before.st_ino
    assert srv_stat_after.st_mtime_ns == srv_stat_before.st_mtime_ns

    assert second.fontes["ordens_servico"].caminho_raw == first.fontes["ordens_servico"].caminho_raw
    assert os_stat_after.st_ino == os_stat_before.st_ino
    assert os_stat_after.st_mtime_ns == os_stat_before.st_mtime_ns

    for fonte in ("servicos", "ordens_servico"):
        partition = db_settings.raw_dir / fonte / f"data_carga={LOAD_DATE.isoformat()}"
        assert len(list(partition.glob("*.parquet"))) == 1

    with psycopg.connect(db_settings.dsn) as conn:
        srv_after = conn.execute(
            """
            SELECT servico_sk, servico_id, nome, prazo_horas
            FROM dw.dim_servico
            ORDER BY servico_id
            """
        ).fetchall()
        os_after = conn.execute(
            """
            SELECT ordem_servico_sk, ordem_servico_id, imovel_sk, servico_sk, chamado_sk,
                   status, data_abertura, data_abertura_sk, data_conclusao, data_conclusao_sk
            FROM dw.fato_ordem_servico
            ORDER BY ordem_servico_id
            """
        ).fetchall()
        rej_after = conn.execute(
            """
            SELECT fonte, registro_identificador, motivo, detalhe
            FROM quality.rejeitados
            WHERE fonte IN ('servicos', 'ordens_servico')
              AND carga_id = (
                SELECT carga_id
                FROM quality.log_cargas
                WHERE status = 'sucesso'
                ORDER BY carga_id DESC
                LIMIT 1
            )
            ORDER BY fonte, registro_identificador, motivo, detalhe
            """
        ).fetchall()

    assert srv_after == srv_before
    assert os_after == os_before
    assert rej_after == rej_before


def test_executar_carga_ordens_servico_rolls_back_on_failure(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.dsn) as conn:
        imv_before = conn.execute("SELECT COUNT(*)::integer FROM dw.dim_imovel").fetchone()
        srv_before = conn.execute("SELECT COUNT(*)::integer FROM dw.dim_servico").fetchone()
        os_before = conn.execute("SELECT COUNT(*)::integer FROM dw.fato_ordem_servico").fetchone()
        rej_before = conn.execute(
            """
            SELECT carga_id, fonte, registro_identificador, motivo
            FROM quality.rejeitados
            ORDER BY id
            """
        ).fetchall()
        conn.execute(
            """
            CREATE OR REPLACE FUNCTION quality.falhar_insert_os_teste()
            RETURNS trigger AS $$
            BEGIN
                IF NEW.fonte = 'ordens_servico' THEN
                    RAISE EXCEPTION 'falha simulada na carga de ordens_servico';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_insert_os_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_insert_os_teste();
            """
        )
        conn.commit()

    try:
        with pytest.raises(psycopg.errors.RaiseException, match="falha simulada"):
            executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    finally:
        with psycopg.connect(db_settings.dsn) as conn:
            conn.execute(
                "DROP TRIGGER IF EXISTS trg_falhar_insert_os_teste ON quality.rejeitados"
            )
            conn.execute("DROP FUNCTION IF EXISTS quality.falhar_insert_os_teste()")
            conn.commit()

    with psycopg.connect(db_settings.dsn) as conn:
        imv_after = conn.execute("SELECT COUNT(*)::integer FROM dw.dim_imovel").fetchone()
        srv_after = conn.execute("SELECT COUNT(*)::integer FROM dw.dim_servico").fetchone()
        os_after = conn.execute("SELECT COUNT(*)::integer FROM dw.fato_ordem_servico").fetchone()
        rej_after = conn.execute(
            """
            SELECT carga_id, fonte, registro_identificador, motivo
            FROM quality.rejeitados
            ORDER BY id
            """
        ).fetchall()
        logs = conn.execute(
            "SELECT carga_id, status FROM quality.log_cargas ORDER BY carga_id"
        ).fetchall()

    assert imv_after == imv_before
    assert srv_after == srv_before
    assert os_after == os_before
    assert rej_after == rej_before
    assert logs == [(first.carga_id, "sucesso"), (first.carga_id + 1, "falha")]
