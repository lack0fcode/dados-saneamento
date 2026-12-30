import json
import re
import shutil
import subprocess
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from saneamento.config import Settings, WebSettings
from saneamento.pipeline import _aplicar_schema, executar_carga
from saneamento.security import provisionar_pbi_reader
from saneamento.web import create_app
from tests.test_kpi_queries import _executar_kpi_sql, _popular_cenario_controlado

LOAD_DATE = date(2026, 12, 29)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_STATIC_DIR = PROJECT_ROOT / "src" / "saneamento" / "web" / "static"


def _inicializar_schema_vazio(db_settings: Settings) -> None:
    _aplicar_schema(db_settings)
    provisionar_pbi_reader(db_settings)


def _popular_cenario_arredondamento_tempo_medio(settings: Settings) -> None:
    """Cria cenário em que média das médias arredondadas diverge da média exata."""
    _aplicar_schema(settings)
    provisionar_pbi_reader(settings)
    with psycopg.connect(settings.dsn) as conn:
        conn.execute(
            "SELECT dw.garantir_dim_data(%s::date, %s::date)",
            (date(2026, 1, 1), date(2026, 1, 31)),
        )
        conn.execute(
            """
            INSERT INTO dw.dim_imovel (
                imovel_id, bairro, categoria, status,
                data_cadastro, data_cadastro_sk, data_inativacao
            )
            VALUES ('IMV-1', 'Centro', 'residencial', 'ativo', '2026-01-01', 20260101, NULL)
            """
        )
        conn.execute(
            """
            INSERT INTO dw.dim_servico (servico_id, nome, prazo_horas)
            VALUES
                ('SRV-1', 'Servico 1', 24),
                ('SRV-2', 'Servico 2', 24),
                ('SRV-3', 'Servico 3', 24),
                ('SRV-4', 'Servico 4', 24)
            """
        )
        imv_sk_row = conn.execute(
            "SELECT imovel_sk FROM dw.dim_imovel WHERE imovel_id = 'IMV-1'"
        ).fetchone()
        assert imv_sk_row is not None
        imv_sk = int(str(imv_sk_row[0]))
        srv_sk = {
            str(r[0]): int(str(r[1]))
            for r in conn.execute("SELECT servico_id, servico_sk FROM dw.dim_servico").fetchall()
        }

        # SRV-1, SRV-2, SRV-3: 3 OS de 20 min cada (média por serviço = 0.3333... -> 0.33)
        # SRV-4: 1 OS de 3 min (0.05 h)
        # Exata: (3.00 + 0.05) / 10 = 0.305 -> 0.31
        # Ponderada sobre arredondados: (3 * 0.33 * 3 + 0.05) / 10 = 0.302 -> 0.30
        ordens: list[tuple[str, int, int, str, datetime, int, datetime, int]] = []
        seq = 1
        for srv_id in ("SRV-1", "SRV-2", "SRV-3"):
            for _ in range(3):
                ordens.append(
                    (
                        f"OS-{seq:02d}",
                        imv_sk,
                        srv_sk[srv_id],
                        "concluida",
                        datetime(2026, 1, 10, 8, 0),
                        20260110,
                        datetime(2026, 1, 10, 8, 20),
                        20260110,
                    )
                )
                seq += 1

        ordens.append(
            (
                f"OS-{seq:02d}",
                imv_sk,
                srv_sk["SRV-4"],
                "concluida",
                datetime(2026, 1, 10, 8, 0),
                20260110,
                datetime(2026, 1, 10, 8, 3),
                20260110,
            )
        )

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

        conn.execute(
            """
            INSERT INTO quality.log_cargas (
                data_carga, iniciada_em, finalizada_em, status, mensagem_erro
            )
            VALUES (
                '2026-01-31',
                '2026-01-31 08:00:00+00',
                '2026-01-31 08:00:10+00',
                'sucesso',
                NULL
            )
            """
        )
        conn.commit()


def test_api_gerencial_handles_empty_and_unreachable_databases(db_settings: Settings) -> None:
    empty_client = TestClient(create_app(db_settings.to_web_settings()))
    resp_uninit = empty_client.get("/api/gerencial")
    assert resp_uninit.status_code == 200
    data_uninit = resp_uninit.json()
    assert data_uninit["pronto"] is False
    assert data_uninit["estado"] == "nao_inicializado"
    assert data_uninit["comando_sugerido"] == "make run"
    assert data_uninit["kpis"] is None

    _inicializar_schema_vazio(db_settings)
    resp_no_load = empty_client.get("/api/gerencial")
    assert resp_no_load.status_code == 200
    data_no_load = resp_no_load.json()
    assert data_no_load["pronto"] is False
    assert data_no_load["estado"] == "sem_carga"
    assert data_no_load["kpis"] is None

    segredo = "senha-secreta-gerencial"
    bad_settings = WebSettings(
        postgres_host="127.0.0.1",
        postgres_port=1,
        postgres_db="saneamento_inexistente",
        pbi_reader_user="pbi_reader",
        pbi_reader_password=segredo,
    )
    bad_client = TestClient(create_app(bad_settings))
    resp_down = bad_client.get("/api/gerencial")
    assert resp_down.status_code == 200
    data_down = resp_down.json()
    assert data_down["pronto"] is False
    assert data_down["estado"] == "banco_indisponivel"
    assert segredo not in resp_down.text


def test_api_gerencial_validates_date_parameters(db_settings: Settings) -> None:
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp_invertido = client.get("/api/gerencial?data_inicio=2026-03-01&data_fim=2026-02-01")
    assert resp_invertido.status_code == 422

    resp_invalida = client.get("/api/gerencial?data_inicio=invalida")
    assert resp_invalida.status_code == 422


def test_api_gerencial_unfiltered_matches_official_sql_kpis_1_to_1(db_settings: Settings) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp = client.get("/api/gerencial")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pronto"] is True
    assert payload["estado"] == "pronto"
    assert payload["data_referencia_padrao"] == LOAD_DATE.isoformat()

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        _, rows_01 = _executar_kpi_sql(conn, "01_os_no_prazo_mensal.sql")
        _, rows_02 = _executar_kpi_sql(conn, "02_tempo_medio_atendimento_servico.sql")
        _, rows_03 = _executar_kpi_sql(conn, "03_backlog_ordens_servico.sql")
        _, rows_04 = _executar_kpi_sql(conn, "04_reincidencia.sql")
        _, rows_06 = _executar_kpi_sql(conn, "06_reclamacoes_por_mil_imoveis.sql")
        tma_global_row = conn.execute(
            """
            SELECT
                COUNT(*)::integer,
                ROUND(
                    AVG(EXTRACT(EPOCH FROM (data_conclusao - data_abertura)) / 3600.0)::numeric,
                    2
                )
            FROM dw.fato_ordem_servico
            WHERE status = 'concluida'
            """
        ).fetchone()

    assert tma_global_row is not None

    # Séries 1:1
    assert payload["series"]["os_no_prazo_mensal"] == [
        {
            "ano_mes": str(r[0]),
            "os_concluidas": int(str(r[1])),
            "os_no_prazo": int(str(r[2])),
            "os_fora_prazo": int(str(r[3])),
            "pct_no_prazo": None if r[4] is None else float(Decimal(str(r[4]))),
        }
        for r in rows_01
    ]
    assert payload["series"]["tempo_medio_por_servico"] == [
        {
            "servico_id": str(r[0]),
            "servico_nome": str(r[1]),
            "prazo_horas": int(str(r[2])),
            "os_concluidas": int(str(r[3])),
            "tempo_medio_horas": None if r[4] is None else float(Decimal(str(r[4]))),
        }
        for r in rows_02
    ]
    assert payload["series"]["reclamacoes_por_bairro"] == [
        {
            "bairro": str(r[0]),
            "reclamacoes": int(str(r[1])),
            "imoveis_ativos": int(str(r[2])),
            "imoveis_totais": int(str(r[3])),
            "reclamacoes_por_mil_imoveis": None if r[4] is None else float(Decimal(str(r[4]))),
        }
        for r in rows_06
    ]

    # KPI 1 ponderado exato
    total_concl = sum(int(str(r[1])) for r in rows_01)
    total_prazo = sum(int(str(r[2])) for r in rows_01)
    total_fora = sum(int(str(r[3])) for r in rows_01)
    assert payload["kpis"]["os_no_prazo"] == {
        "os_concluidas": total_concl,
        "os_no_prazo": total_prazo,
        "os_fora_prazo": total_fora,
        "pct_no_prazo": float(
            (Decimal(total_prazo) * Decimal(100) / Decimal(total_concl)).quantize(Decimal("0.01"))
        ),
    }

    # KPI 2 exato
    assert payload["kpis"]["tempo_medio_atendimento"] == {
        "os_concluidas": int(str(tma_global_row[0])),
        "tempo_medio_horas": float(Decimal(str(tma_global_row[1]))),
    }

    # KPI 3 e composição do backlog 1:1
    b_data, b_total, b_abertas, b_andamento = rows_03[0]
    backlog_esperado = {
        "data_referencia": str(b_data),
        "total_backlog": int(str(b_total)),
        "abertas": int(str(b_abertas)),
        "em_andamento": int(str(b_andamento)),
    }
    assert payload["kpis"]["backlog"] == backlog_esperado
    assert payload["series"]["backlog_composicao"] == backlog_esperado

    # KPI 4 1:1
    r_nao_canc, r_reinc, r_pct = rows_04[0]
    assert payload["kpis"]["reincidencia"] == {
        "os_nao_canceladas": int(str(r_nao_canc)),
        "os_reincidentes": int(str(r_reinc)),
        "pct_reincidencia": float(Decimal(str(r_pct))),
    }

    # KPI 5 ponderado exato
    tot_rec = sum(int(str(r[1])) for r in rows_06)
    tot_ativos = sum(int(str(r[2])) for r in rows_06)
    tot_imoveis = sum(int(str(r[3])) for r in rows_06)
    assert payload["kpis"]["reclamacoes_por_mil_imoveis"] == {
        "reclamacoes": tot_rec,
        "imoveis_ativos": tot_ativos,
        "imoveis_totais": tot_imoveis,
        "reclamacoes_por_mil_imoveis": float(
            (Decimal(tot_rec) * Decimal(1000) / Decimal(tot_ativos)).quantize(Decimal("0.01"))
        ),
    }

    # Parâmetro data_referencia não é aceito pelo endpoint para mudar a posição fixa do backlog
    resp_ref = client.get("/api/gerencial?data_referencia=2026-01-01")
    assert resp_ref.status_code == 200
    assert resp_ref.json()["kpis"]["backlog"]["data_referencia"] == LOAD_DATE.isoformat()


def test_api_gerencial_tempo_medio_global_avoids_rounding_drift(db_settings: Settings) -> None:
    _popular_cenario_arredondamento_tempo_medio(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp = client.get("/api/gerencial")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pronto"] is True
    assert data["kpis"]["tempo_medio_atendimento"] == {
        "os_concluidas": 10,
        "tempo_medio_horas": 0.31,
    }


def test_api_gerencial_enforces_business_rules_with_filters(db_settings: Settings) -> None:
    _popular_cenario_controlado(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    base = client.get("/api/gerencial").json()

    # Borda temporal de Reincidência: OS-04 continua reincidente mesmo com OS-02 fora do Período
    r_borda = client.get(
        "/api/gerencial?data_inicio=2026-02-01&data_fim=2026-02-28&servico_id=SRV-001"
    ).json()
    assert r_borda["kpis"]["reincidencia"] == {
        "os_nao_canceladas": 1,
        "os_reincidentes": 1,
        "pct_reincidencia": 100.0,
    }

    # Backlog imune ao filtro de Período
    r_periodo = client.get("/api/gerencial?data_inicio=2026-01-01&data_fim=2026-01-15").json()
    assert r_periodo["kpis"]["backlog"] == {
        "data_referencia": "2026-03-15",
        "total_backlog": 4,
        "abertas": 3,
        "em_andamento": 1,
    }

    # Categoria filtra numerador e denominador do KPI 5 (e NULL sem divisão por zero)
    r_comercial = client.get("/api/gerencial?categoria=comercial").json()
    assert r_comercial["kpis"]["reclamacoes_por_mil_imoveis"] == {
        "reclamacoes": 1,
        "imoveis_ativos": 1,
        "imoveis_totais": 1,
        "reclamacoes_por_mil_imoveis": 1000.0,
    }

    r_sul_res = client.get("/api/gerencial?bairro=Sul&categoria=residencial").json()
    assert r_sul_res["kpis"]["reclamacoes_por_mil_imoveis"] == {
        "reclamacoes": 1,
        "imoveis_ativos": 0,
        "imoveis_totais": 1,
        "reclamacoes_por_mil_imoveis": None,
    }

    r_ind = client.get("/api/gerencial?categoria=industrial").json()
    assert r_ind["kpis"]["reclamacoes_por_mil_imoveis"] == {
        "reclamacoes": 0,
        "imoveis_ativos": 0,
        "imoveis_totais": 0,
        "reclamacoes_por_mil_imoveis": None,
    }

    # Serviço não altera KPI 5
    r_srv = client.get("/api/gerencial?servico_id=SRV-001").json()
    assert (
        r_srv["kpis"]["reclamacoes_por_mil_imoveis"]
        == base["kpis"]["reclamacoes_por_mil_imoveis"]
    )
    assert r_srv["series"]["reclamacoes_por_bairro"] == base["series"]["reclamacoes_por_bairro"]

    # OS canceladas (OS-03, OS-06) excluídas e Imóveis inativos fora do denominador
    assert base["kpis"]["reincidencia"]["os_nao_canceladas"] == 8
    assert base["kpis"]["backlog"]["total_backlog"] == 4
    assert base["kpis"]["reclamacoes_por_mil_imoveis"]["imoveis_ativos"] == 3
    assert base["kpis"]["reclamacoes_por_mil_imoveis"]["imoveis_totais"] == 5


def _executar_modulo_gerencial(
    status_payload: dict[str, object],
    filtros_payload: dict[str, object],
    gerencial_respostas: dict[str, dict[str, object]],
    initial_search: str = "",
) -> dict[str, object]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node não instalado no ambiente")

    html = (WEB_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    js_path = WEB_STATIC_DIR / "js" / "app.js"
    ids = re.findall(r'\bid="([^"]+)"', html)

    harness = """
import { pathToFileURL } from "node:url";

const [jsPath, idsJson, statusJson, filtrosJson, gerencialMapJson, initialSearch] =
  process.argv.slice(1);
const ids = JSON.parse(idsJson);
const statusData = JSON.parse(statusJson);
const filtrosData = JSON.parse(filtrosJson);
const gerencialMap = JSON.parse(gerencialMapJson);

function makeElement(id = "", tagName = "DIV") {
  const listeners = new Map();
  return {
    id,
    tagName,
    dataset: {},
    textContent: "",
    innerHTML: "",
    value: "",
    min: "",
    max: "",
    hidden: false,
    disabled: false,
    tabIndex: 0,
    children: [],
    appendChild(child) { this.children.push(child); return child; },
    replaceChildren(...items) { this.children = items; },
    setAttribute(k, v) {
      this[k] = String(v);
      if (k === "hidden") this.hidden = true;
    },
    removeAttribute(k) {
      delete this[k];
      if (k === "hidden") this.hidden = false;
    },
    addEventListener(ev, fn) {
      const arr = listeners.get(ev) || [];
      arr.push(fn);
      listeners.set(ev, arr);
    },
    async dispatch(ev, eventObj = {}) {
      const arr = listeners.get(ev) || [];
      for (const fn of arr) {
        await fn({ preventDefault() {}, ...eventObj });
      }
    },
    scrollIntoView() {},
    focus() {},
    getContext() { return { canvas: this }; },
  };
}

const elements = {};
for (const id of ids) {
  elements[id] = makeElement(id);
}
const tabs = ["tab-gerencial", "tab-operacional", "tab-qualidade", "tab-governanca"]
  .map((id) => elements[id])
  .filter(Boolean);
if (elements["tab-gerencial"]) elements["tab-gerencial"].dataset.tab = "gerencial";
if (elements["tab-operacional"]) elements["tab-operacional"].dataset.tab = "operacional";
if (elements["tab-qualidade"]) elements["tab-qualidade"].dataset.tab = "qualidade";
if (elements["tab-governanca"]) elements["tab-governanca"].dataset.tab = "governanca";

let domReady = null;
const consoleErrors = [];
const fetchUrls = [];
const charts = [];
const replaceStateCalls = [];

function FakeChart(canvas, config) {
  this.canvas = canvas;
  this.config = config;
  this.destroyed = false;
  this.destroy = () => { this.destroyed = true; };
  charts.push({ id: canvas.id, config, ref: this });
}
FakeChart.version = "4.4.7";

const windowObj = {
  Chart: FakeChart,
  location: { pathname: "/", search: initialSearch || "", hash: "" },
  history: {
    replaceState(_state, _title, url) {
      replaceStateCalls.push(url);
      const qIdx = String(url).indexOf("?");
      windowObj.location.search = qIdx >= 0 ? String(url).slice(qIdx) : "";
    },
  },
};

globalThis.window = windowObj;
globalThis.history = windowObj.history;
globalThis.console = {
  ...console,
  error: (...args) => consoleErrors.push(args.map(String).join(" ")),
};
globalThis.document = {
  title: "",
  getElementById: (id) => elements[id] || null,
  querySelectorAll: (sel) => (sel === '[role="tab"]' ? tabs : []),
  createElement: (tag) => makeElement("", tag.toUpperCase()),
  addEventListener: (ev, fn) => { if (ev === "DOMContentLoaded") domReady = fn; },
};

globalThis.fetch = async (url) => {
  fetchUrls.push(String(url));
  if (url.includes("/api/status")) {
    return { ok: true, status: 200, json: async () => statusData };
  }
  if (url.includes("/api/filtros")) {
    return { ok: true, status: 200, json: async () => filtrosData };
  }
  if (url.includes("/api/gerencial")) {
    const u = new URL(url, "http://127.0.0.1:8000");
    const key = u.searchParams.toString();
    const payload = gerencialMap[key] || gerencialMap["default"];
    return { ok: true, status: 200, json: async () => payload };
  }
  if (url.includes("/api/operacional")) {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        pronto: false,
        estado: "sem_carga",
        kpis: null,
        series: {
          vazamentos_entupimentos_bairro: [],
          chamados_vs_chuva: [],
          imoveis_reincidencia: {
            itens: [],
            total_itens: 0,
            total_sem_busca: 0,
            pagina: 1,
            tamanho_pagina: 20,
            total_paginas: 0,
          },
        },
      }),
    };
  }
  return { ok: false, status: 404, json: async () => ({}) };
};

const flush = () => new Promise((r) => setTimeout(r, 25));

await import(pathToFileURL(jsPath).href);
await Promise.resolve(domReady());
await flush();

const inicial = {
  gerencialFetches: fetchUrls.filter((u) => u.includes("/api/gerencial")).length,
  urlAtual: windowObj.location.search,
  erroFiltrosHidden: elements["gerencial-erro-filtros"]?.hidden ?? true,
  conteudoHidden: elements["gerencial-conteudo"]?.hidden ?? null,
  kpiPrazo: elements["kpi-os-prazo-valor"]?.textContent ?? "",
  kpiTma: elements["kpi-tma-valor"]?.textContent ?? "",
  kpiBacklog: elements["kpi-backlog-valor"]?.textContent ?? "",
  kpiBacklogRef: elements["kpi-backlog-ref"]?.textContent ?? "",
  kpiReinc: elements["kpi-reincidencia-valor"]?.textContent ?? "",
  kpiRec: elements["kpi-reclamacoes-valor"]?.textContent ?? "",
  chartsIds: charts.filter((c) => !c.ref.destroyed).map((c) => c.id),
  notaBacklogAtiva: elements["nota-backlog-periodo"]?.dataset.avisoAtivo ?? "",
  notaRecAtiva: elements["nota-reclamacoes-servico"]?.dataset.avisoAtivo ?? "",
};

// Simula filtros pela barra (somente se pronto e sem search inicial)
let aposFiltro = null;
let aposFiltroSulZero = null;
let aposCliqueBarra = null;
let aposRecarga = null;

if (statusData.pronto && !initialSearch && elements["form-filtros-gerencial"]) {
  elements["filtro-gerencial-inicio"].value = "2026-01-01";
  elements["filtro-gerencial-fim"].value = "2026-03-31";
  elements["filtro-gerencial-bairro"].value = "Centro";
  elements["filtro-gerencial-categoria"].value = "residencial";
  elements["filtro-gerencial-servico"].value = "SRV-001";
  await elements["form-filtros-gerencial"].dispatch("submit");
  await flush();

  aposFiltro = {
    urlAtual: windowObj.location.search,
    kpiRec: elements["kpi-reclamacoes-valor"]?.textContent ?? "",
    notaBacklogAtiva: elements["nota-backlog-periodo"]?.dataset.avisoAtivo ?? "",
    notaRecAtiva: elements["nota-reclamacoes-servico"]?.dataset.avisoAtivo ?? "",
    ultimoFetchGerencial: fetchUrls.filter((u) => u.includes("/api/gerencial")).at(-1) || "",
  };

  // Clique em barra de Serviço (alterna/preenche filtro via barra)
  const chartServico = charts
    .filter((c) => !c.ref.destroyed && c.id === "chart-gerencial-tempo-servico")
    .at(-1);
  if (chartServico && typeof chartServico.config.options?.onClick === "function") {
    chartServico.config.options.onClick({}, [{ index: 0 }]);
    await flush();
  }
  const chartBairro = charts
    .filter((c) => !c.ref.destroyed && c.id === "chart-gerencial-reclamacoes-bairro")
    .at(-1);
  if (chartBairro && typeof chartBairro.config.options?.onClick === "function") {
    chartBairro.config.options.onClick({}, [{ index: 0 }]);
    await flush();
  }
  aposCliqueBarra = {
    servicoSelecionado: elements["filtro-gerencial-servico"]?.value ?? "",
    bairroSelecionado: elements["filtro-gerencial-bairro"]?.value ?? "",
  };

  // Filtro explícito para bairro Sul (imoveis_ativos = 0 -> '—')
  elements["filtro-gerencial-inicio"].value = "";
  elements["filtro-gerencial-fim"].value = "";
  elements["filtro-gerencial-bairro"].value = "Sul";
  elements["filtro-gerencial-categoria"].value = "residencial";
  elements["filtro-gerencial-servico"].value = "";
  await elements["form-filtros-gerencial"].dispatch("submit");
  await flush();
  aposFiltroSulZero = {
    kpiRec: elements["kpi-reclamacoes-valor"]?.textContent ?? "",
  };

  // Troca de aba e retorno não refaz fetch de /api/gerencial
  const fetchesAntesTroca = fetchUrls.filter((u) => u.includes("/api/gerencial")).length;
  await elements["tab-operacional"].dispatch("click");
  await elements["tab-gerencial"].dispatch("click");
  await flush();
  const fetchesAposTroca = fetchUrls.filter((u) => u.includes("/api/gerencial")).length;

  // Botão Atualizar dados invalida cache e refaz fetch
  await elements["btn-atualizar"].dispatch("click");
  await flush();
  const fetchesAposAtualizar = fetchUrls.filter((u) => u.includes("/api/gerencial")).length;

  aposRecarga = {
    fetchesAntesTroca,
    fetchesAposTroca,
    fetchesAposAtualizar,
  };
}

process.stdout.write(JSON.stringify({
  consoleErrors,
  replaceStateCalls,
  inicial,
  aposFiltro,
  aposFiltroSulZero,
  aposCliqueBarra,
  aposRecarga,
}));
"""
    proc = subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            harness,
            str(js_path),
            json.dumps(ids),
            json.dumps(status_payload),
            json.dumps(filtros_payload),
            json.dumps(gerencial_respostas),
            initial_search,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node falhou: {proc.stderr}"
    resultado: dict[str, object] = json.loads(proc.stdout)
    return resultado


def test_frontend_gerencial_module_renders_real_payloads_and_syncs_url(
    db_settings: Settings,
) -> None:
    html = (WEB_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert "data_referencia" not in html.split("panel-operacional")[0]

    # 1) Base vazia / não inicializada
    empty_client = TestClient(create_app(db_settings.to_web_settings()))
    empty_res = _executar_modulo_gerencial(
        empty_client.get("/api/status").json(),
        empty_client.get("/api/filtros").json(),
        {"default": empty_client.get("/api/gerencial").json()},
    )
    assert empty_res["consoleErrors"] == []
    inicial_vazio = empty_res["inicial"]
    assert isinstance(inicial_vazio, dict)
    assert inicial_vazio["gerencialFetches"] == 0
    assert inicial_vazio["conteudoHidden"] is True

    # 2) Base populada (cenário controlado com bairro Sul de imoveis_ativos = 0 -> '—')
    _popular_cenario_controlado(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))
    status_data = client.get("/api/status").json()
    filtros_data = client.get("/api/filtros").json()
    gerencial_base = client.get("/api/gerencial").json()
    gerencial_sul_zero = client.get("/api/gerencial?bairro=Sul&categoria=residencial").json()
    gerencial_5_filtros = client.get(
        "/api/gerencial?data_inicio=2026-01-01&data_fim=2026-03-31"
        "&bairro=Centro&categoria=residencial&servico_id=SRV-001"
    ).json()
    gerencial_4_filtros = client.get(
        "/api/gerencial?data_inicio=2026-01-01&data_fim=2026-03-31"
        "&bairro=Centro&categoria=residencial"
    ).json()

    chave_5_filtros = (
        "data_inicio=2026-01-01&data_fim=2026-03-31"
        "&bairro=Centro&categoria=residencial&servico_id=SRV-001"
    )
    pop_res = _executar_modulo_gerencial(
        status_data,
        filtros_data,
        {
            "default": gerencial_base,
            "bairro=Sul&categoria=residencial": gerencial_sul_zero,
            chave_5_filtros: gerencial_5_filtros,
            "data_inicio=2026-01-01&data_fim=2026-03-31&bairro=Centro&categoria=residencial": (
                gerencial_4_filtros
            ),
        },
    )
    assert pop_res["consoleErrors"] == []
    inicial = pop_res["inicial"]
    assert isinstance(inicial, dict)
    assert inicial["gerencialFetches"] == 1
    assert inicial["conteudoHidden"] is False
    assert inicial["kpiPrazo"] == "66,67%"
    assert inicial["kpiTma"] == "19,67 h"
    assert inicial["kpiBacklog"] == "4"
    assert "15/03/2026" in str(inicial["kpiBacklogRef"])
    assert inicial["kpiReinc"] == "37,50%"
    assert inicial["kpiRec"] == "1.666,67"
    assert set(inicial["chartsIds"]) == {
        "chart-gerencial-os-prazo",
        "chart-gerencial-tempo-servico",
        "chart-gerencial-reclamacoes-bairro",
        "chart-gerencial-backlog",
    }

    apos_filtro = pop_res["aposFiltro"]
    assert isinstance(apos_filtro, dict)
    url_atual = str(apos_filtro["urlAtual"])
    assert "data_inicio=2026-01-01" in url_atual
    assert "data_fim=2026-03-31" in url_atual
    assert "bairro=Centro" in url_atual
    assert "servico_id=SRV-001" in url_atual
    assert "categoria=" not in url_atual
    assert apos_filtro["kpiRec"] == "3.000,00"
    assert apos_filtro["notaBacklogAtiva"] == "true"
    assert apos_filtro["notaRecAtiva"] == "true"

    apos_clique = pop_res["aposCliqueBarra"]
    assert isinstance(apos_clique, dict)
    # Clique em SRV-001 (já selecionado) limpa o filtro; clique em Centro (já selecionado) limpa
    assert apos_clique["servicoSelecionado"] == ""
    assert apos_clique["bairroSelecionado"] == ""

    apos_sul_zero = pop_res["aposFiltroSulZero"]
    assert isinstance(apos_sul_zero, dict)
    assert apos_sul_zero["kpiRec"] == "—"

    apos_recarga = pop_res["aposRecarga"]
    assert isinstance(apos_recarga, dict)
    assert apos_recarga["fetchesAposTroca"] == apos_recarga["fetchesAntesTroca"]
    assert apos_recarga["fetchesAposAtualizar"] == apos_recarga["fetchesAposTroca"] + 1

    # 3) Datas invertidas na URL: exibe erro de validação sem disparar /api/gerencial
    inv_res = _executar_modulo_gerencial(
        status_data,
        filtros_data,
        {"default": gerencial_base},
        initial_search="?data_inicio=2026-03-01&data_fim=2026-02-01",
    )
    assert inv_res["consoleErrors"] == []
    inv_inicial = inv_res["inicial"]
    assert isinstance(inv_inicial, dict)
    assert inv_inicial["gerencialFetches"] == 0
    assert inv_inicial["erroFiltrosHidden"] is False

    # 4) Bairro inexistente na URL é limpo via history.replaceState após carregar metadados
    stale_res = _executar_modulo_gerencial(
        status_data,
        filtros_data,
        {"default": gerencial_base},
        initial_search="?bairro=Inexistente",
    )
    assert stale_res["consoleErrors"] == []
    stale_inicial = stale_res["inicial"]
    assert isinstance(stale_inicial, dict)
    assert "bairro=" not in str(stale_inicial["urlAtual"])
