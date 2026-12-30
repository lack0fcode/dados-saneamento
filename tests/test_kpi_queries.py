from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from saneamento.config import Settings
from saneamento.pipeline import _aplicar_schema, executar_carga
from tests.helpers import falha_injetada_rejeitados

PROJECT_ROOT = Path(__file__).resolve().parents[1]
KPI_SQL_DIR = PROJECT_ROOT / "sql" / "kpis"
LOAD_DATE = date(2026, 12, 29)

CONSULTAS_KPI = (
    "01_os_no_prazo_mensal.sql",
    "02_tempo_medio_atendimento_servico.sql",
    "03_backlog_ordens_servico.sql",
    "04_reincidencia.sql",
    "05_imoveis_reincidencia.sql",
    "06_reclamacoes_por_mil_imoveis.sql",
    "07_taxa_rejeicao.sql",
    "08_vazamentos_entupimentos_bairro.sql",
    "09_chamados_vs_chuva.sql",
    "10_rejeitados_ultima_carga_sucesso.sql",
    "11_historico_cargas.sql",
)


def _executar_kpi_sql(
    conn: psycopg.Connection[tuple[object, ...]],
    nome_arquivo: str,
    params: dict[str, str] | None = None,
) -> tuple[list[str], list[tuple[object, ...]]]:
    query = (KPI_SQL_DIR / nome_arquivo).read_text(encoding="utf-8")
    with conn.transaction():
        for chave, valor in (params or {}).items():
            conn.execute("SELECT set_config(%s, %s, true)", (chave, valor))
        cur = conn.execute(query)
        colunas = [desc.name for desc in (cur.description or ())]
        return colunas, cur.fetchall()


def _popular_cenario_controlado(settings: Settings) -> None:
    _aplicar_schema(settings)
    with psycopg.connect(settings.dsn) as conn:
        conn.execute(
            "SELECT dw.garantir_dim_data(%s::date, %s::date)",
            (date(2026, 1, 1), date(2026, 12, 31)),
        )

        # 3 bairros:
        # - Centro: 2 ativos + 1 inativo
        # - Norte: 1 ativo (sem reclamações)
        # - Sul: 0 ativos + 1 inativo (testa ausência de divisão por zero)
        conn.execute(
            """
            INSERT INTO dw.dim_imovel (
                imovel_id, bairro, categoria, status,
                data_cadastro, data_cadastro_sk, data_inativacao
            )
            VALUES
                ('IMV-A', 'Centro', 'residencial', 'ativo',   '2026-01-01', 20260101, NULL),
                ('IMV-B', 'Centro', 'comercial',   'ativo',   '2026-01-01', 20260101, NULL),
                ('IMV-C', 'Centro', 'residencial', 'inativo', '2026-01-01', 20260101, '2026-03-01'),
                ('IMV-D', 'Norte',  'residencial', 'ativo',   '2026-01-01', 20260101, NULL),
                ('IMV-E', 'Sul',    'residencial', 'inativo', '2026-01-01', 20260101, '2026-02-15')
            """
        )

        conn.execute(
            """
            INSERT INTO dw.dim_servico (servico_id, nome, prazo_horas)
            VALUES
                ('SRV-001', 'Vazamento',   24),
                ('SRV-002', 'Entupimento', 24),
                ('SRV-003', 'Inspeção',    48)
            """
        )

        imv_sk = {
            str(r[0]): int(str(r[1]))
            for r in conn.execute("SELECT imovel_id, imovel_sk FROM dw.dim_imovel").fetchall()
        }
        srv_sk = {
            str(r[0]): int(str(r[1]))
            for r in conn.execute("SELECT servico_id, servico_sk FROM dw.dim_servico").fetchall()
        }

        # Ordens de Serviço cobrindo todas as bordas:
        # OS-01: IMV-A, SRV-001, concluida 24h exatas (no prazo), jan/2026
        # OS-02: IMV-A, SRV-001, concluida 25h (fora do prazo), jan/2026, +10d -> REINCIDENTE
        # OS-03: IMV-A, SRV-001, cancelada em 16/jan (entre OS-02 e OS-04) -> EXCLUÍDA de todos KPIs
        # OS-04: IMV-A, SRV-001, concluida 10h (no prazo), fev/2026, +30d exatos -> REINCIDENTE
        # OS-05: IMV-A, SRV-001, aberta em 13/mar (+31d de OS-04) -> NÃO reincidente; backlog
        # OS-06: IMV-B, SRV-002, cancelada em 01/fev -> EXCLUÍDA
        # OS-07: IMV-B, SRV-002, em_andamento em 05/fev -> NÃO reincidente; backlog
        # OS-08: IMV-B, SRV-002, aberta em 05/fev (0d de OS-07) -> REINCIDENTE; backlog
        # OS-09: IMV-D, SRV-002, aberta em 20/mar (após ref 15/mar) -> só entra no backlog sem corte
        # OS-10: IMV-A, SRV-002, aberta em 12/jan (serviço diferente) -> NÃO reincidente
        ordens = [
            (
                "OS-01",
                imv_sk["IMV-A"],
                srv_sk["SRV-001"],
                "concluida",
                datetime(2026, 1, 1, 8, 0),
                20260101,
                datetime(2026, 1, 2, 8, 0),
                20260102,
            ),
            (
                "OS-02",
                imv_sk["IMV-A"],
                srv_sk["SRV-001"],
                "concluida",
                datetime(2026, 1, 11, 8, 0),
                20260111,
                datetime(2026, 1, 12, 9, 0),
                20260112,
            ),
            (
                "OS-03",
                imv_sk["IMV-A"],
                srv_sk["SRV-001"],
                "cancelada",
                datetime(2026, 1, 16, 8, 0),
                20260116,
                None,
                None,
            ),
            (
                "OS-04",
                imv_sk["IMV-A"],
                srv_sk["SRV-001"],
                "concluida",
                datetime(2026, 2, 10, 8, 0),
                20260210,
                datetime(2026, 2, 10, 18, 0),
                20260210,
            ),
            (
                "OS-05",
                imv_sk["IMV-A"],
                srv_sk["SRV-001"],
                "aberta",
                datetime(2026, 3, 13, 8, 0),
                20260313,
                None,
                None,
            ),
            (
                "OS-06",
                imv_sk["IMV-B"],
                srv_sk["SRV-002"],
                "cancelada",
                datetime(2026, 2, 1, 8, 0),
                20260201,
                None,
                None,
            ),
            (
                "OS-07",
                imv_sk["IMV-B"],
                srv_sk["SRV-002"],
                "em_andamento",
                datetime(2026, 2, 5, 8, 0),
                20260205,
                None,
                None,
            ),
            (
                "OS-08",
                imv_sk["IMV-B"],
                srv_sk["SRV-002"],
                "aberta",
                datetime(2026, 2, 5, 14, 0),
                20260205,
                None,
                None,
            ),
            (
                "OS-09",
                imv_sk["IMV-D"],
                srv_sk["SRV-002"],
                "aberta",
                datetime(2026, 3, 20, 8, 0),
                20260320,
                None,
                None,
            ),
            (
                "OS-10",
                imv_sk["IMV-A"],
                srv_sk["SRV-002"],
                "aberta",
                datetime(2026, 1, 12, 8, 0),
                20260112,
                None,
                None,
            ),
        ]
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO dw.fato_ordem_servico (
                    ordem_servico_id, imovel_sk, servico_sk, chamado_sk, status,
                    data_abertura, data_abertura_sk, data_conclusao, data_conclusao_sk
                )
                VALUES (%s, %s, %s, NULL, %s, %s, %s, %s, %s)
                """,
                ordens,
            )

        # Chamados e chuva:
        # Centro: 3 reclamações (2 em ativos, 1 em inativo) + 1 solicitação + 1 informação
        # Sul: 1 reclamação (em imóvel inativo; bairro sem ativos -> taxa NULL)
        # Norte: 0 reclamações
        # CHM-7 em 2026-01-13 (sem linha em fato_chuva) testa preservação via FULL OUTER JOIN
        chamados = [
            ("CHM-1", imv_sk["IMV-A"], date(2026, 1, 10), 20260110, "reclamação"),
            ("CHM-2", imv_sk["IMV-B"], date(2026, 1, 10), 20260110, "reclamação"),
            ("CHM-3", imv_sk["IMV-C"], date(2026, 1, 11), 20260111, "reclamação"),
            ("CHM-4", imv_sk["IMV-A"], date(2026, 1, 10), 20260110, "solicitação"),
            ("CHM-5", imv_sk["IMV-D"], date(2026, 1, 12), 20260112, "informação"),
            ("CHM-6", imv_sk["IMV-E"], date(2026, 1, 10), 20260110, "reclamação"),
            ("CHM-7", imv_sk["IMV-A"], date(2026, 1, 13), 20260113, "reclamação"),
        ]
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO dw.fato_chamado (
                    chamado_id, imovel_sk, data_abertura, data_abertura_sk,
                    data_encerramento, data_encerramento_sk, tipo, canal, motivo_contato, status
                )
                VALUES (%s, %s, %s, %s, NULL, NULL, %s, 'whatsapp', 'vazamento_esgoto', 'aberto')
                """,
                chamados,
            )

        conn.execute(
            """
            INSERT INTO dw.fato_chuva (data_sk, data, precipitacao_mm, chuva_mm, horas_precipitacao)
            VALUES
                (20260110, '2026-01-10', 35.50, 35.50, 6.00),
                (20260111, '2026-01-11',  0.00,  0.00, 0.00),
                (20260112, '2026-01-12', 10.00, 10.00, 2.00)
            """
        )

        # Cargas em quality: carga 1 sucesso, carga 2 sucesso, carga 3 falha
        conn.execute(
            """
            INSERT INTO quality.log_cargas (
                data_carga, iniciada_em, finalizada_em, status, mensagem_erro
            )
            VALUES
                ('2026-03-10', '2026-03-10 08:00:00+00', '2026-03-10 08:00:10+00', 'sucesso', NULL),
                ('2026-03-15', '2026-03-15 08:00:00+00', '2026-03-15 08:00:12+00', 'sucesso', NULL),
                (
                    '2026-03-20',
                    '2026-03-20 08:00:00+00',
                    '2026-03-20 08:00:05+00',
                    'falha',
                    'erro simulado'
                )
            """
        )
        conn.execute(
            """
            INSERT INTO quality.log_cargas_fontes (
                carga_id, fonte, hash_raw, caminho_raw, recebidos, aceitos, rejeitados
            )
            VALUES
                (1, 'imoveis',        'h1', 'raw/imoveis/1.parquet', 10, 10, 0),
                (2, 'imoveis',        'h2', 'raw/imoveis/2.parquet', 20, 18, 2),
                (2, 'ordens_servico', 'h3', 'raw/os/2.parquet',      80, 72, 8)
            """
        )
        conn.execute(
            """
            INSERT INTO quality.rejeitados (
                carga_id, fonte, registro_identificador, motivo, detalhe
            )
            VALUES
                (1, 'imoveis',        'OLD-1', 'duplicado',         'antigo'),
                (2, 'imoveis',        'IMV-X', 'campo_obrigatorio', 'bairro ausente'),
                (2, 'ordens_servico', 'OS-X',  'chave_inexistente', 'imovel_id inexistente')
            """
        )
        conn.commit()


def test_kpi_queries_match_expected_values_on_controlled_data(db_settings: Settings) -> None:
    _popular_cenario_controlado(db_settings)

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        # KPI 1: OS no prazo (%) por mês
        cols, rows = _executar_kpi_sql(conn, "01_os_no_prazo_mensal.sql")
        assert cols == [
            "ano_mes",
            "os_concluidas",
            "os_no_prazo",
            "os_fora_prazo",
            "pct_no_prazo",
        ]
        assert rows == [
            ("2026-01", 2, 1, 1, Decimal("50.00")),
            ("2026-02", 1, 1, 0, Decimal("100.00")),
        ]

        # KPI 2: Tempo médio de atendimento por Serviço
        cols, rows = _executar_kpi_sql(conn, "02_tempo_medio_atendimento_servico.sql")
        assert cols == [
            "servico_id",
            "servico_nome",
            "prazo_horas",
            "os_concluidas",
            "tempo_medio_horas",
        ]
        # SRV-001: (24 + 25 + 10) / 3 = 19.67
        assert rows == [
            ("SRV-001", "Vazamento", 24, 3, Decimal("19.67")),
            ("SRV-002", "Entupimento", 24, 0, None),
            ("SRV-003", "Inspeção", 48, 0, None),
        ]

        # KPI 3: Backlog na data de referência (default = última carga sucesso = 2026-03-15)
        cols, rows = _executar_kpi_sql(conn, "03_backlog_ordens_servico.sql")
        assert cols == ["data_referencia", "total_backlog", "abertas", "em_andamento"]
        assert rows == [(date(2026, 3, 15), 4, 3, 1)]

        # KPI 3 com data_referencia explícita cobrindo OS-09 (20/mar)
        _, rows_fim = _executar_kpi_sql(
            conn,
            "03_backlog_ordens_servico.sql",
            {"saneamento.data_referencia": "2026-03-25"},
        )
        assert rows_fim == [(date(2026, 3, 25), 5, 4, 1)]

        # KPI 4: Reincidência (%)
        cols, rows = _executar_kpi_sql(conn, "04_reincidencia.sql")
        assert cols == ["os_nao_canceladas", "os_reincidentes", "pct_reincidencia"]
        # 8 OS não canceladas; reincidentes: OS-02, OS-04, OS-08 -> 3/8 = 37.50%
        assert rows == [(8, 3, Decimal("37.50"))]

        # História 4: Imóveis com Reincidência
        cols, rows = _executar_kpi_sql(conn, "05_imoveis_reincidencia.sql")
        assert cols == [
            "imovel_id",
            "bairro",
            "categoria",
            "status_imovel",
            "servico_id",
            "servico_nome",
            "qtd_reincidencias",
            "primeira_reincidencia",
            "ultima_reincidencia",
        ]
        assert rows == [
            (
                "IMV-A",
                "Centro",
                "residencial",
                "ativo",
                "SRV-001",
                "Vazamento",
                2,
                date(2026, 1, 11),
                date(2026, 2, 10),
            ),
            (
                "IMV-B",
                "Centro",
                "comercial",
                "ativo",
                "SRV-002",
                "Entupimento",
                1,
                date(2026, 2, 5),
                date(2026, 2, 5),
            ),
        ]

        # KPI 5: Reclamações por mil imóveis ativos (inativos preservados fora do denominador)
        cols, rows = _executar_kpi_sql(conn, "06_reclamacoes_por_mil_imoveis.sql")
        assert cols == [
            "bairro",
            "reclamacoes",
            "imoveis_ativos",
            "imoveis_totais",
            "reclamacoes_por_mil_imoveis",
        ]
        assert rows == [
            ("Centro", 4, 2, 3, Decimal("2000.00")),
            ("Norte", 0, 1, 1, Decimal("0.00")),
            ("Sul", 1, 0, 1, None),
        ]

        # KPI 6: Taxa de rejeição por fonte e consolidado (última carga sucesso = carga 2)
        cols, rows = _executar_kpi_sql(conn, "07_taxa_rejeicao.sql")
        assert cols == [
            "carga_id",
            "fonte",
            "recebidos",
            "aceitos",
            "rejeitados",
            "taxa_rejeicao_pct",
        ]
        assert rows == [
            (2, "imoveis", 20, 18, 2, Decimal("10.00")),
            (2, "ordens_servico", 80, 72, 8, Decimal("10.00")),
            (2, "consolidado", 100, 90, 10, Decimal("10.00")),
        ]

        # História 3: Vazamentos e entupimentos por bairro (exclui OS canceladas)
        cols, rows = _executar_kpi_sql(conn, "08_vazamentos_entupimentos_bairro.sql")
        assert cols == ["bairro", "vazamentos", "entupimentos", "total_ocorrencias"]
        assert rows == [
            ("Centro", 4, 3, 7),
            ("Norte", 0, 1, 1),
            ("Sul", 0, 0, 0),
        ]

        # História 5: Chamados vs chuva (padrão 'reclamação')
        cols, rows = _executar_kpi_sql(conn, "09_chamados_vs_chuva.sql")
        assert cols == [
            "data",
            "ano_mes",
            "precipitacao_mm",
            "chuva_mm",
            "horas_precipitacao",
            "tipo_filtro",
            "qtd_chamados",
        ]
        assert rows == [
            (
                date(2026, 1, 10),
                "2026-01",
                Decimal("35.50"),
                Decimal("35.50"),
                Decimal("6.00"),
                "reclamação",
                3,
            ),
            (
                date(2026, 1, 11),
                "2026-01",
                Decimal("0.00"),
                Decimal("0.00"),
                Decimal("0.00"),
                "reclamação",
                1,
            ),
            (
                date(2026, 1, 12),
                "2026-01",
                Decimal("10.00"),
                Decimal("10.00"),
                Decimal("2.00"),
                "reclamação",
                0,
            ),
            (
                date(2026, 1, 13),
                "2026-01",
                None,
                None,
                None,
                "reclamação",
                1,
            ),
        ]

        # História 5 filtrada por 'solicitação'
        _, rows_sol = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.tipo_chamado": "solicitação"},
        )
        assert [int(str(r[6])) for r in rows_sol] == [1, 0, 0]

        # História 5 filtrada por 'todos'
        _, rows_todos = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.tipo_chamado": "todos"},
        )
        assert [int(str(r[6])) for r in rows_todos] == [4, 1, 1, 1]

        # História 6: Rejeitados da última carga com sucesso (ignora carga 1 e carga 3 falha)
        cols, rows = _executar_kpi_sql(conn, "10_rejeitados_ultima_carga_sucesso.sql")
        assert cols == [
            "carga_id",
            "data_carga",
            "fonte",
            "registro_identificador",
            "motivo",
            "detalhe",
            "registrado_em",
        ]
        assert [(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows] == [
            (2, date(2026, 3, 15), "imoveis", "IMV-X", "campo_obrigatorio", "bairro ausente"),
            (
                2,
                date(2026, 3, 15),
                "ordens_servico",
                "OS-X",
                "chave_inexistente",
                "imovel_id inexistente",
            ),
        ]

        # História 7: Histórico de cargas (inclui sucessos e falha)
        cols, rows = _executar_kpi_sql(conn, "11_historico_cargas.sql")
        assert cols == [
            "carga_id",
            "data_carga",
            "status",
            "iniciada_em",
            "finalizada_em",
            "duracao_segundos",
            "qtd_fontes",
            "total_recebidos",
            "total_aceitos",
            "total_rejeitados",
            "taxa_rejeicao_pct",
            "mensagem_erro",
        ]
        assert [(r[0], r[1], r[2], r[6], r[7], r[8], r[9], r[10], r[11]) for r in rows] == [
            (3, date(2026, 3, 20), "falha", 0, 0, 0, 0, None, "erro simulado"),
            (2, date(2026, 3, 15), "sucesso", 2, 100, 90, 10, Decimal("10.00"), None),
            (1, date(2026, 3, 10), "sucesso", 1, 10, 10, 0, Decimal("0.00"), None),
        ]


def test_all_kpi_queries_execute_and_reconcile_on_generated_load(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    # Força uma segunda carga com falha para garantir que as consultas de qualidade
    # continuam refletindo a última carga com sucesso enquanto o histórico mostra a falha.
    with (
        falha_injetada_rejeitados(db_settings, "chuva", "falha simulada kpi"),
        pytest.raises(psycopg.errors.RaiseException, match="falha simulada kpi"),
    ):
        executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        for arquivo in CONSULTAS_KPI:
            cols, _ = _executar_kpi_sql(conn, arquivo)
            assert len(cols) > 0

        # 01: OS no prazo mensal reconcilia com OS concluídas do dw
        _, r_prazo = _executar_kpi_sql(conn, "01_os_no_prazo_mensal.sql")
        assert len(r_prazo) >= 12
        total_concluidas_kpi = 0
        for _, concluidas, no_prazo, fora_prazo, pct in r_prazo:
            c_int = int(str(concluidas))
            np_int = int(str(no_prazo))
            fp_int = int(str(fora_prazo))
            assert np_int + fp_int == c_int
            assert Decimal("0") <= Decimal(str(pct)) <= Decimal("100")
            total_concluidas_kpi += c_int
        dw_concluidas = conn.execute(
            "SELECT COUNT(*)::integer FROM dw.fato_ordem_servico WHERE status = 'concluida'"
        ).fetchone()
        assert dw_concluidas == (total_concluidas_kpi,)

        # 02: Tempo médio por serviço
        _, r_tma = _executar_kpi_sql(conn, "02_tempo_medio_atendimento_servico.sql")
        assert len(r_tma) == 5
        assert all(Decimal(str(row[4])) > 0 for row in r_tma)

        # 03: Backlog
        _, r_backlog = _executar_kpi_sql(conn, "03_backlog_ordens_servico.sql")
        assert len(r_backlog) == 1
        _, total_b, abertas_b, em_and_b = r_backlog[0]
        assert int(str(total_b)) == int(str(abertas_b)) + int(str(em_and_b)) > 0

        # 04 e 05: Reincidência e listagem reconciliam entre si
        _, r_reinc = _executar_kpi_sql(conn, "04_reincidencia.sql")
        _, r_imv_reinc = _executar_kpi_sql(conn, "05_imoveis_reincidencia.sql")
        _, os_reincidentes, pct_reinc = r_reinc[0]
        assert int(str(os_reincidentes)) > 0
        assert Decimal("0") < Decimal(str(pct_reinc)) < Decimal("100")
        assert sum(int(str(row[6])) for row in r_imv_reinc) == int(str(os_reincidentes))

        # 06: Reclamações por mil imóveis (inativos preservados fora do denominador)
        _, r_rec = _executar_kpi_sql(conn, "06_reclamacoes_por_mil_imoveis.sql")
        assert len(r_rec) == 12
        assert sum(int(str(row[2])) for row in r_rec) < sum(int(str(row[3])) for row in r_rec)
        assert all(Decimal(str(row[4])) > 0 for row in r_rec)

        # 07: Taxa de rejeição (6 fontes + consolidado da carga com sucesso)
        _, r_rej_taxa = _executar_kpi_sql(conn, "07_taxa_rejeicao.sql")
        assert [str(row[1]) for row in r_rej_taxa] == [
            "imoveis",
            "servicos",
            "faturas",
            "chamados",
            "ordens_servico",
            "chuva",
            "consolidado",
        ]
        consolidado = r_rej_taxa[-1]
        assert consolidado[0] == resultado.carga_id
        assert (consolidado[2], consolidado[3], consolidado[4]) == (
            resultado.total_recebidos,
            resultado.total_aceitos,
            resultado.total_rejeitados,
        )

        # 08: Vazamentos e entupimentos por bairro
        _, r_ve = _executar_kpi_sql(conn, "08_vazamentos_entupimentos_bairro.sql")
        assert len(r_ve) == 12
        assert all(
            int(str(row[3])) == int(str(row[1])) + int(str(row[2])) for row in r_ve
        )
        assert sum(int(str(row[3])) for row in r_ve) > 0

        # 09: Chamados vs chuva
        _, r_chuva_rec = _executar_kpi_sql(conn, "09_chamados_vs_chuva.sql")
        _, r_chuva_todos = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.tipo_chamado": "todos"},
        )
        assert len(r_chuva_rec) >= 365
        assert all(str(row[5]) == "reclamação" for row in r_chuva_rec)
        assert sum(int(str(row[6])) for row in r_chuva_todos) > sum(
            int(str(row[6])) for row in r_chuva_rec
        )

        # 10: Rejeitados da última carga com sucesso (ignora carga falha)
        _, r_rej_list = _executar_kpi_sql(conn, "10_rejeitados_ultima_carga_sucesso.sql")
        assert len(r_rej_list) == resultado.total_rejeitados
        assert all(row[0] == resultado.carga_id for row in r_rej_list)

        # 11: Histórico exibe sucesso e falha
        _, r_hist = _executar_kpi_sql(conn, "11_historico_cargas.sql")
        assert [(row[0], row[2]) for row in r_hist] == [
            (resultado.carga_id + 1, "falha"),
            (resultado.carga_id, "sucesso"),
        ]


def test_kpi_queries_gerencial_filters_and_business_rules(db_settings: Settings) -> None:
    _popular_cenario_controlado(db_settings)

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        # 01: âncora data_conclusao, bairro/categoria e servico_id
        _, r01_periodo = _executar_kpi_sql(
            conn,
            "01_os_no_prazo_mensal.sql",
            {"saneamento.data_inicio": "2026-02-01", "saneamento.data_fim": "2026-02-28"},
        )
        assert r01_periodo == [("2026-02", 1, 1, 0, Decimal("100.00"))]

        _, r01_cat = _executar_kpi_sql(
            conn,
            "01_os_no_prazo_mensal.sql",
            {"saneamento.bairro": "Centro", "saneamento.categoria": "comercial"},
        )
        assert r01_cat == []

        _, r01_srv = _executar_kpi_sql(
            conn,
            "01_os_no_prazo_mensal.sql",
            {"saneamento.servico_id": "SRV-002"},
        )
        assert r01_srv == []

        # 02: âncora data_conclusao preserva LEFT JOIN; servico_id filtra dim_servico
        _, r02_periodo = _executar_kpi_sql(
            conn,
            "02_tempo_medio_atendimento_servico.sql",
            {"saneamento.data_inicio": "2026-01-01", "saneamento.data_fim": "2026-01-31"},
        )
        assert r02_periodo == [
            ("SRV-001", "Vazamento", 24, 2, Decimal("24.50")),
            ("SRV-002", "Entupimento", 24, 0, None),
            ("SRV-003", "Inspeção", 48, 0, None),
        ]

        _, r02_srv = _executar_kpi_sql(
            conn,
            "02_tempo_medio_atendimento_servico.sql",
            {"saneamento.servico_id": "SRV-001"},
        )
        assert r02_srv == [("SRV-001", "Vazamento", 24, 3, Decimal("19.67"))]

        _, r02_norte = _executar_kpi_sql(
            conn,
            "02_tempo_medio_atendimento_servico.sql",
            {"saneamento.bairro": "Norte"},
        )
        assert r02_norte == [
            ("SRV-001", "Vazamento", 24, 0, None),
            ("SRV-002", "Entupimento", 24, 0, None),
            ("SRV-003", "Inspeção", 48, 0, None),
        ]

        _, r02_cons = _executar_kpi_sql(
            conn,
            "02_tempo_medio_atendimento_servico.sql",
            {"saneamento.incluir_consolidado": "true"},
        )
        assert r02_cons[-1] == ("consolidado", "Consolidado", 0, 3, Decimal("19.67"))

        _, r02_cons_vazio = _executar_kpi_sql(
            conn,
            "02_tempo_medio_atendimento_servico.sql",
            {"saneamento.incluir_consolidado": "true", "saneamento.bairro": "Norte"},
        )
        assert r02_cons_vazio[-1] == ("consolidado", "Consolidado", 0, 0, None)

        # 03: Backlog imune a Período; filtra por bairro, categoria e servico_id
        _, r03_periodo = _executar_kpi_sql(
            conn,
            "03_backlog_ordens_servico.sql",
            {"saneamento.data_inicio": "2026-01-01", "saneamento.data_fim": "2026-01-15"},
        )
        assert r03_periodo == [(date(2026, 3, 15), 4, 3, 1)]

        _, r03_filtrado = _executar_kpi_sql(
            conn,
            "03_backlog_ordens_servico.sql",
            {
                "saneamento.bairro": "Centro",
                "saneamento.categoria": "comercial",
                "saneamento.servico_id": "SRV-002",
            },
        )
        assert r03_filtrado == [(date(2026, 3, 15), 2, 1, 1)]

        _, r03_vazio = _executar_kpi_sql(
            conn,
            "03_backlog_ordens_servico.sql",
            {"saneamento.servico_id": "SRV-003"},
        )
        assert r03_vazio == [(date(2026, 3, 15), 0, 0, 0)]

        # 04: Reincidência calculada antes do filtro de Período (borda temporal)
        _, r04_borda = _executar_kpi_sql(
            conn,
            "04_reincidencia.sql",
            {
                "saneamento.data_inicio": "2026-02-01",
                "saneamento.data_fim": "2026-02-28",
                "saneamento.servico_id": "SRV-001",
            },
        )
        assert r04_borda == [(1, 1, Decimal("100.00"))]

        _, r04_comercial = _executar_kpi_sql(
            conn,
            "04_reincidencia.sql",
            {"saneamento.categoria": "comercial"},
        )
        assert r04_comercial == [(2, 1, Decimal("50.00"))]

        _, r04_sul = _executar_kpi_sql(
            conn,
            "04_reincidencia.sql",
            {"saneamento.bairro": "Sul"},
        )
        assert r04_sul == [(0, 0, None)]

        # 06: Categoria filtra numerador e denominador; Serviço não altera KPI 5
        _, r06_base = _executar_kpi_sql(conn, "06_reclamacoes_por_mil_imoveis.sql")

        _, r06_comercial = _executar_kpi_sql(
            conn,
            "06_reclamacoes_por_mil_imoveis.sql",
            {"saneamento.categoria": "comercial"},
        )
        assert r06_comercial == [("Centro", 1, 1, 1, Decimal("1000.00"))]

        _, r06_sul = _executar_kpi_sql(
            conn,
            "06_reclamacoes_por_mil_imoveis.sql",
            {"saneamento.bairro": "Sul", "saneamento.categoria": "residencial"},
        )
        assert r06_sul == [("Sul", 1, 0, 1, None)]

        _, r06_periodo = _executar_kpi_sql(
            conn,
            "06_reclamacoes_por_mil_imoveis.sql",
            {"saneamento.data_inicio": "2026-01-11", "saneamento.data_fim": "2026-01-13"},
        )
        assert r06_periodo == [
            ("Centro", 2, 2, 3, Decimal("1000.00")),
            ("Norte", 0, 1, 1, Decimal("0.00")),
            ("Sul", 0, 0, 1, None),
        ]

        _, r06_servico = _executar_kpi_sql(
            conn,
            "06_reclamacoes_por_mil_imoveis.sql",
            {"saneamento.servico_id": "SRV-001"},
        )
        assert r06_servico == r06_base


def test_kpi_queries_operacional_filters_and_business_rules(db_settings: Settings) -> None:
    _popular_cenario_controlado(db_settings)

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        # 05: borda temporal de Reincidência (OS-04 em 2026-02-10 continua reincidente
        # mesmo com OS-02 em 2026-01-11 fora do Período)
        _, r05_borda = _executar_kpi_sql(
            conn,
            "05_imoveis_reincidencia.sql",
            {"saneamento.data_inicio": "2026-02-01", "saneamento.data_fim": "2026-02-28"},
        )
        assert r05_borda == [
            (
                "IMV-A",
                "Centro",
                "residencial",
                "ativo",
                "SRV-001",
                "Vazamento",
                1,
                date(2026, 2, 10),
                date(2026, 2, 10),
            ),
            (
                "IMV-B",
                "Centro",
                "comercial",
                "ativo",
                "SRV-002",
                "Entupimento",
                1,
                date(2026, 2, 5),
                date(2026, 2, 5),
            ),
        ]

        _, r05_srv = _executar_kpi_sql(
            conn,
            "05_imoveis_reincidencia.sql",
            {"saneamento.servico_id": "SRV-002"},
        )
        assert r05_srv == [
            (
                "IMV-B",
                "Centro",
                "comercial",
                "ativo",
                "SRV-002",
                "Entupimento",
                1,
                date(2026, 2, 5),
                date(2026, 2, 5),
            ),
        ]

        _, r05_bairro_vazio = _executar_kpi_sql(
            conn,
            "05_imoveis_reincidencia.sql",
            {"saneamento.bairro": "Norte"},
        )
        assert r05_bairro_vazio == []

        _, r05_cat = _executar_kpi_sql(
            conn,
            "05_imoveis_reincidencia.sql",
            {"saneamento.categoria": "residencial"},
        )
        assert r05_cat == [
            (
                "IMV-A",
                "Centro",
                "residencial",
                "ativo",
                "SRV-001",
                "Vazamento",
                2,
                date(2026, 1, 11),
                date(2026, 2, 10),
            ),
        ]

        # 08: Período por data_abertura, bairro e ignorar saneamento.servico_id
        _, r08_base = _executar_kpi_sql(conn, "08_vazamentos_entupimentos_bairro.sql")
        _, r08_srv = _executar_kpi_sql(
            conn,
            "08_vazamentos_entupimentos_bairro.sql",
            {"saneamento.servico_id": "SRV-003"},
        )
        assert r08_srv == r08_base

        _, r08_periodo = _executar_kpi_sql(
            conn,
            "08_vazamentos_entupimentos_bairro.sql",
            {"saneamento.data_inicio": "2026-02-01", "saneamento.data_fim": "2026-02-28"},
        )
        # Fev não canceladas: OS-04 (Centro, Vazamento), OS-07 e OS-08 (Centro, Entupimento)
        assert r08_periodo == [
            ("Centro", 1, 2, 3),
            ("Norte", 0, 0, 0),
            ("Sul", 0, 0, 0),
        ]

        _, r08_bairro = _executar_kpi_sql(
            conn,
            "08_vazamentos_entupimentos_bairro.sql",
            {"saneamento.bairro": "Norte"},
        )
        assert r08_bairro == [("Norte", 0, 1, 1)]

        # 09: Período preserva dias com chuva e zero Chamados; bairro recorta só Chamados;
        # serviço é ignorado; tipo_chamado alterna reclamação/solicitação/informação/todos.
        _, r09_base = _executar_kpi_sql(conn, "09_chamados_vs_chuva.sql")
        _, r09_srv = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.servico_id": "SRV-001"},
        )
        assert r09_srv == r09_base

        _, r09_norte = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.bairro": "Norte"},
        )
        assert [(r[0], r[2], r[5], r[6]) for r in r09_norte] == [
            (date(2026, 1, 10), Decimal("35.50"), "reclamação", 0),
            (date(2026, 1, 11), Decimal("0.00"), "reclamação", 0),
            (date(2026, 1, 12), Decimal("10.00"), "reclamação", 0),
        ]

        _, r09_centro = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.bairro": "Centro"},
        )
        assert [(r[0], r[2], r[6]) for r in r09_centro] == [
            (date(2026, 1, 10), Decimal("35.50"), 2),
            (date(2026, 1, 11), Decimal("0.00"), 1),
            (date(2026, 1, 12), Decimal("10.00"), 0),
            (date(2026, 1, 13), None, 1),
        ]

        _, r09_periodo = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.data_inicio": "2026-01-11", "saneamento.data_fim": "2026-01-12"},
        )
        assert [(r[0], r[2], r[6]) for r in r09_periodo] == [
            (date(2026, 1, 11), Decimal("0.00"), 1),
            (date(2026, 1, 12), Decimal("10.00"), 0),
        ]

        _, r09_info = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.tipo_chamado": "informação"},
        )
        assert [(r[0], r[2], r[5], r[6]) for r in r09_info] == [
            (date(2026, 1, 10), Decimal("35.50"), "informação", 0),
            (date(2026, 1, 11), Decimal("0.00"), "informação", 0),
            (date(2026, 1, 12), Decimal("10.00"), "informação", 1),
        ]


def test_kpi_queries_qualidade_filters_and_business_rules(db_settings: Settings) -> None:
    _popular_cenario_controlado(db_settings)

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        # 07: fonte filtra matriz e consolidado; motivo não se aplica
        _, r07_base = _executar_kpi_sql(conn, "07_taxa_rejeicao.sql")
        _, r07_motivo = _executar_kpi_sql(
            conn,
            "07_taxa_rejeicao.sql",
            {"saneamento.motivo": "duplicado"},
        )
        assert r07_motivo == r07_base

        _, r07_imv = _executar_kpi_sql(
            conn,
            "07_taxa_rejeicao.sql",
            {"saneamento.fonte": "imoveis"},
        )
        assert r07_imv == [
            (2, "imoveis", 20, 18, 2, Decimal("10.00")),
            (2, "consolidado", 20, 18, 2, Decimal("10.00")),
        ]

        _, r07_inexistente = _executar_kpi_sql(
            conn,
            "07_taxa_rejeicao.sql",
            {"saneamento.fonte": "inexistente"},
        )
        assert r07_inexistente == []

        # 10: fonte e motivo filtram quality.rejeitados da última carga sucesso (ignora carga 3)
        _, r10_fonte = _executar_kpi_sql(
            conn,
            "10_rejeitados_ultima_carga_sucesso.sql",
            {"saneamento.fonte": "imoveis"},
        )
        assert [(r[0], r[2], r[3], r[4]) for r in r10_fonte] == [
            (2, "imoveis", "IMV-X", "campo_obrigatorio"),
        ]

        _, r10_motivo = _executar_kpi_sql(
            conn,
            "10_rejeitados_ultima_carga_sucesso.sql",
            {"saneamento.motivo": "chave_inexistente"},
        )
        assert [(r[0], r[2], r[3], r[4]) for r in r10_motivo] == [
            (2, "ordens_servico", "OS-X", "chave_inexistente"),
        ]

        _, r10_comb = _executar_kpi_sql(
            conn,
            "10_rejeitados_ultima_carga_sucesso.sql",
            {"saneamento.fonte": "imoveis", "saneamento.motivo": "duplicado"},
        )
        assert r10_comb == []

        # 11: fonte mantém carga com falha no histórico e filtra totais das cargas com sucesso
        _, r11_imv = _executar_kpi_sql(
            conn,
            "11_historico_cargas.sql",
            {"saneamento.fonte": "imoveis"},
        )
        assert [(r[0], r[2], r[6], r[7], r[8], r[9], r[10], r[11]) for r in r11_imv] == [
            (3, "falha", 0, 0, 0, 0, None, "erro simulado"),
            (2, "sucesso", 1, 20, 18, 2, Decimal("10.00"), None),
            (1, "sucesso", 1, 10, 10, 0, Decimal("0.00"), None),
        ]
