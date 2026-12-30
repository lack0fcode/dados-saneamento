import json
import re
import shutil
import subprocess
from datetime import date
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


def test_api_operacional_handles_empty_and_unreachable_databases(db_settings: Settings) -> None:
    empty_client = TestClient(create_app(db_settings.to_web_settings()))
    resp_uninit = empty_client.get("/api/operacional")
    assert resp_uninit.status_code == 200
    data_uninit = resp_uninit.json()
    assert data_uninit["pronto"] is False
    assert data_uninit["estado"] == "nao_inicializado"
    assert data_uninit["comando_sugerido"] == "make run"
    assert data_uninit["kpis"] is None

    _inicializar_schema_vazio(db_settings)
    resp_no_load = empty_client.get("/api/operacional")
    assert resp_no_load.status_code == 200
    data_no_load = resp_no_load.json()
    assert data_no_load["pronto"] is False
    assert data_no_load["estado"] == "sem_carga"
    assert data_no_load["kpis"] is None

    segredo = "senha-secreta-operacional"
    bad_settings = WebSettings(
        postgres_host="127.0.0.1",
        postgres_port=1,
        postgres_db="saneamento_inexistente",
        pbi_reader_user="pbi_reader",
        pbi_reader_password=segredo,
    )
    bad_client = TestClient(create_app(bad_settings))
    resp_down = bad_client.get("/api/operacional")
    assert resp_down.status_code == 200
    data_down = resp_down.json()
    assert data_down["pronto"] is False
    assert data_down["estado"] == "banco_indisponivel"
    assert segredo not in resp_down.text


def test_api_operacional_validates_parameters(db_settings: Settings) -> None:
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp_invertido = client.get("/api/operacional?data_inicio=2026-03-01&data_fim=2026-02-01")
    assert resp_invertido.status_code == 422
    assert client.get("/api/operacional?data_inicio=invalida").status_code == 422
    assert client.get("/api/operacional?tipo_chamado=invalido").status_code == 422
    assert client.get("/api/operacional?pagina=0").status_code == 422
    assert client.get("/api/operacional?tamanho_pagina=0").status_code == 422
    assert client.get("/api/operacional?tamanho_pagina=101").status_code == 422


def test_api_operacional_unfiltered_matches_official_sql_kpis_1_to_1(db_settings: Settings) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp = client.get("/api/operacional?tamanho_pagina=100")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pronto"] is True
    assert payload["estado"] == "pronto"
    assert payload["data_referencia_padrao"] == LOAD_DATE.isoformat()
    assert payload["filtros_aplicados"]["tipo_chamado"] == "reclamação"

    resp_todos = client.get("/api/operacional?tipo_chamado=todos")
    assert resp_todos.status_code == 200
    payload_todos = resp_todos.json()
    assert payload_todos["filtros_aplicados"]["tipo_chamado"] == "todos"

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        _, rows_05 = _executar_kpi_sql(conn, "05_imoveis_reincidencia.sql")
        _, rows_08 = _executar_kpi_sql(conn, "08_vazamentos_entupimentos_bairro.sql")
        _, rows_09 = _executar_kpi_sql(conn, "09_chamados_vs_chuva.sql")
        _, rows_09_todos = _executar_kpi_sql(
            conn,
            "09_chamados_vs_chuva.sql",
            {"saneamento.tipo_chamado": "todos"},
        )

    assert payload["series"]["vazamentos_entupimentos_bairro"] == [
        {
            "bairro": str(r[0]),
            "vazamentos": int(str(r[1])),
            "entupimentos": int(str(r[2])),
            "total_ocorrencias": int(str(r[3])),
        }
        for r in rows_08
    ]
    assert payload["series"]["chamados_vs_chuva"] == [
        {
            "data": str(r[0]),
            "ano_mes": str(r[1]),
            "precipitacao_mm": None if r[2] is None else float(Decimal(str(r[2]))),
            "chuva_mm": None if r[3] is None else float(Decimal(str(r[3]))),
            "horas_precipitacao": None if r[4] is None else float(Decimal(str(r[4]))),
            "tipo_filtro": str(r[5]),
            "qtd_chamados": int(str(r[6])),
        }
        for r in rows_09
    ]
    assert payload_todos["series"]["chamados_vs_chuva"] == [
        {
            "data": str(r[0]),
            "ano_mes": str(r[1]),
            "precipitacao_mm": None if r[2] is None else float(Decimal(str(r[2]))),
            "chuva_mm": None if r[3] is None else float(Decimal(str(r[3]))),
            "horas_precipitacao": None if r[4] is None else float(Decimal(str(r[4]))),
            "tipo_filtro": str(r[5]),
            "qtd_chamados": int(str(r[6])),
        }
        for r in rows_09_todos
    ]

    # Paginação padrão = 20 e paridade 1:1 com rows_05
    resp_padrao = client.get("/api/operacional").json()
    assert resp_padrao["filtros_aplicados"]["tamanho_pagina"] == 20
    assert resp_padrao["series"]["imoveis_reincidencia"]["total_itens"] == len(rows_05)
    assert resp_padrao["series"]["imoveis_reincidencia"]["total_sem_busca"] == len(rows_05)
    if len(rows_05) <= 100:
        assert payload["series"]["imoveis_reincidencia"]["itens"] == [
            {
                "imovel_id": str(r[0]),
                "bairro": str(r[1]),
                "categoria": str(r[2]),
                "status_imovel": str(r[3]),
                "servico_id": str(r[4]),
                "servico_nome": str(r[5]),
                "qtd_reincidencias": int(str(r[6])),
                "primeira_reincidencia": str(r[7]),
                "ultima_reincidencia": str(r[8]),
            }
            for r in rows_05
        ]
    else:
        assert len(payload["series"]["imoveis_reincidencia"]["itens"]) == 100

    # Totais dos cartões operacionais batem com as séries SQL
    total_vaz = sum(int(str(r[1])) for r in rows_08)
    total_ent = sum(int(str(r[2])) for r in rows_08)
    assert payload["kpis"]["vazamentos_entupimentos"] == {
        "vazamentos": total_vaz,
        "entupimentos": total_ent,
        "total_ocorrencias": total_vaz + total_ent,
    }
    assert payload["kpis"]["os_reincidentes"] == {
        "total_reincidencias": sum(int(str(r[6])) for r in rows_05),
        "imoveis_afetados": len({str(r[0]) for r in rows_05}),
    }
    assert payload["kpis"]["chamados"] == {
        "tipo_filtro": "reclamação",
        "total_chamados": sum(int(str(r[6])) for r in rows_09),
        "dias_com_chamados": sum(1 for r in rows_09 if int(str(r[6])) > 0),
    }
    precip_soma = sum(
        (Decimal(str(r[2])) for r in rows_09 if r[2] is not None),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    assert payload["kpis"]["precipitacao"] == {
        "precipitacao_total_mm": float(precip_soma),
        "dias_com_chuva": sum(
            1 for r in rows_09 if r[2] is not None and Decimal(str(r[2])) > 0
        ),
        "dias_medidos": sum(1 for r in rows_09 if r[2] is not None),
    }


def test_api_operacional_enforces_business_rules_search_and_pagination(
    db_settings: Settings,
) -> None:
    _popular_cenario_controlado(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    base = client.get("/api/operacional").json()

    # Serviço filtra Imóveis com Reincidência, mantém Vazamentos/Entupimentos e Chamados vs Chuva
    r_srv = client.get("/api/operacional?servico_id=SRV-002").json()
    assert r_srv["kpis"]["os_reincidentes"] == {
        "total_reincidencias": 1,
        "imoveis_afetados": 1,
    }
    assert [i["imovel_id"] for i in r_srv["series"]["imoveis_reincidencia"]["itens"]] == ["IMV-B"]
    assert (
        r_srv["series"]["vazamentos_entupimentos_bairro"]
        == base["series"]["vazamentos_entupimentos_bairro"]
    )
    assert r_srv["kpis"]["vazamentos_entupimentos"] == base["kpis"]["vazamentos_entupimentos"]
    assert r_srv["series"]["chamados_vs_chuva"] == base["series"]["chamados_vs_chuva"]

    # Bairro recorta apenas Chamados mantendo a precipitação da cidade
    r_norte = client.get("/api/operacional?bairro=Norte").json()
    assert r_norte["kpis"]["chamados"] == {
        "tipo_filtro": "reclamação",
        "total_chamados": 0,
        "dias_com_chamados": 0,
    }
    assert r_norte["kpis"]["precipitacao"] == base["kpis"]["precipitacao"]
    assert [
        (d["data"], d["precipitacao_mm"], d["qtd_chamados"])
        for d in r_norte["series"]["chamados_vs_chuva"]
    ] == [
        ("2026-01-10", 35.5, 0),
        ("2026-01-11", 0.0, 0),
        ("2026-01-12", 10.0, 0),
    ]

    # Borda temporal da Reincidência (OS-04 em 2026-02-10 continua reincidente)
    r_borda = client.get("/api/operacional?data_inicio=2026-02-01&data_fim=2026-02-28").json()
    assert r_borda["kpis"]["os_reincidentes"] == {
        "total_reincidencias": 2,
        "imoveis_afetados": 2,
    }
    assert [
        (i["imovel_id"], i["qtd_reincidencias"])
        for i in r_borda["series"]["imoveis_reincidencia"]["itens"]
    ] == [("IMV-A", 1), ("IMV-B", 1)]

    # Busca no servidor (case-insensitive) e paginação não alteram os cartões KPI
    r_busca = client.get("/api/operacional?busca=entupimento").json()
    assert r_busca["kpis"]["os_reincidentes"] == base["kpis"]["os_reincidentes"]
    pag_busca = r_busca["series"]["imoveis_reincidencia"]
    assert pag_busca["total_itens"] == 1
    assert pag_busca["total_sem_busca"] == 2
    assert pag_busca["total_paginas"] == 1
    assert pag_busca["itens"][0]["imovel_id"] == "IMV-B"

    r_pag2 = client.get("/api/operacional?pagina=2&tamanho_pagina=1").json()
    pag2 = r_pag2["series"]["imoveis_reincidencia"]
    assert pag2["total_itens"] == 2
    assert pag2["total_paginas"] == 2
    assert pag2["pagina"] == 2
    assert pag2["tamanho_pagina"] == 1
    assert [i["imovel_id"] for i in pag2["itens"]] == ["IMV-B"]


def _executar_modulo_operacional(
    status_payload: dict[str, object],
    filtros_payload: dict[str, object],
    gerencial_respostas: dict[str, dict[str, object]],
    operacional_respostas: dict[str, dict[str, object]],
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

const [jsPath, idsJson, statusJson, filtrosJson, gerMapJson, opMapJson, initialSearch] =
  process.argv.slice(1);
const ids = JSON.parse(idsJson);
const statusData = JSON.parse(statusJson);
const filtrosData = JSON.parse(filtrosJson);
const gerencialMap = JSON.parse(gerMapJson);
const operacionalMap = JSON.parse(opMapJson);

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
    const u = new URL(url, "http://127.0.0.1:8000");
    const key = u.searchParams.toString();
    const payload = operacionalMap[key] || operacionalMap["default"];
    return { ok: true, status: 200, json: async () => payload };
  }
  return { ok: false, status: 404, json: async () => ({}) };
};

const flush = () => new Promise((r) => setTimeout(r, 40));

await import(pathToFileURL(jsPath).href);
await Promise.resolve(domReady());
await flush();

const fetchesAntesAbrirOperacional = fetchUrls.filter((u) => u.includes("/api/operacional")).length;

await elements["tab-operacional"].dispatch("click");
await flush();

const inicial = {
  fetchesAntesAbrirOperacional,
  fetchesAposAbrirOperacional: fetchUrls.filter((u) => u.includes("/api/operacional")).length,
  conteudoHidden: elements["operacional-conteudo"]?.hidden ?? null,
  kpiVazEnt: elements["kpi-op-vazamentos-valor"]?.textContent ?? "",
  kpiReinc: elements["kpi-op-reincidentes-valor"]?.textContent ?? "",
  kpiChamados: elements["kpi-op-chamados-valor"]?.textContent ?? "",
  kpiPrecip: elements["kpi-op-precipitacao-valor"]?.textContent ?? "",
  chartsIds: charts.filter((c) => !c.ref.destroyed).map((c) => c.id),
  qtdLinhasTabela: elements["tbody-op-reincidencia"]?.children?.length ?? 0,
  notaChuvaBairro: elements["nota-op-chuva-bairro"]?.dataset.avisoAtivo ?? "",
  notaPrecipBairro: elements["nota-op-precipitacao-bairro"]?.dataset.avisoAtivo ?? "",
  notaVazServico: elements["nota-op-vazamentos-servico"]?.dataset.avisoAtivo ?? "",
  notaChuvaServico: elements["nota-op-chuva-servico"]?.dataset.avisoAtivo ?? "",
};

// Aplica filtros (bairro + servico_id + tipo_chamado) e verifica sincronização URL
elements["filtro-op-bairro"].value = "Centro";
elements["filtro-op-servico"].value = "SRV-002";
elements["filtro-op-tipo-chamado"].value = "todos";
await elements["form-filtros-operacional"].dispatch("submit");
await flush();

const aposFiltro = {
  urlAtual: windowObj.location.search,
  notaChuvaBairro: elements["nota-op-chuva-bairro"]?.dataset.avisoAtivo ?? "",
  notaPrecipBairro: elements["nota-op-precipitacao-bairro"]?.dataset.avisoAtivo ?? "",
  notaVazServico: elements["nota-op-vazamentos-servico"]?.dataset.avisoAtivo ?? "",
  notaChuvaServico: elements["nota-op-chuva-servico"]?.dataset.avisoAtivo ?? "",
  ultimoFetchOp: fetchUrls.filter((u) => u.includes("/api/operacional")).at(-1) || "",
  kpiReinc: elements["kpi-op-reincidentes-valor"]?.textContent ?? "",
  kpiChamados: elements["kpi-op-chamados-valor"]?.textContent ?? "",
};

// Volta para Gerencial: deve sincronizar filtros compartilhados e refazer fetch de /api/gerencial
const fetchesGerAntesVoltar = fetchUrls.filter((u) => u.includes("/api/gerencial")).length;
await elements["tab-gerencial"].dispatch("click");
await flush();
const aposVoltarGerencial = {
  fetchesGerAntesVoltar,
  fetchesGerAposVoltar: fetchUrls.filter((u) => u.includes("/api/gerencial")).length,
  gerBairro: elements["filtro-gerencial-bairro"]?.value ?? "",
  gerServico: elements["filtro-gerencial-servico"]?.value ?? "",
};

// Retorna para Operacional e testa busca no servidor (reseta página para 1) + paginação
await elements["tab-operacional"].dispatch("click");
await flush();
elements["filtro-op-busca"].value = "entupimento";
await elements["form-busca-op-reincidencia"].dispatch("submit");
await flush();
const ultimoFetchBusca = fetchUrls.filter((u) => u.includes("/api/operacional")).at(-1) || "";

process.stdout.write(JSON.stringify({
  consoleErrors,
  inicial,
  aposFiltro,
  aposVoltarGerencial,
  ultimoFetchBusca,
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
            json.dumps(operacional_respostas),
            initial_search,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node falhou: {proc.stderr}"
    resultado: dict[str, object] = json.loads(proc.stdout)
    return resultado


def test_frontend_operacional_module_renders_real_payloads_and_syncs_filters(
    db_settings: Settings,
) -> None:
    _popular_cenario_controlado(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    status_data = client.get("/api/status").json()
    filtros_data = client.get("/api/filtros").json()
    gerencial_base = client.get("/api/gerencial").json()
    gerencial_centro_srv = client.get("/api/gerencial?bairro=Centro&servico_id=SRV-002").json()
    op_base = client.get("/api/operacional").json()
    op_filtrado = client.get(
        "/api/operacional?bairro=Centro&servico_id=SRV-002&tipo_chamado=todos"
    ).json()
    op_busca = client.get(
        "/api/operacional?bairro=Centro&servico_id=SRV-002&tipo_chamado=todos&busca=entupimento"
    ).json()

    res = _executar_modulo_operacional(
        status_data,
        filtros_data,
        {
            "default": gerencial_base,
            "bairro=Centro&servico_id=SRV-002": gerencial_centro_srv,
        },
        {
            "default": op_base,
            "bairro=Centro&servico_id=SRV-002&tipo_chamado=todos&pagina=1&tamanho_pagina=20": (
                op_filtrado
            ),
            (
                "bairro=Centro&servico_id=SRV-002&tipo_chamado=todos"
                "&busca=entupimento&pagina=1&tamanho_pagina=20"
            ): op_busca,
        },
    )
    assert res["consoleErrors"] == []

    inicial = res["inicial"]
    assert isinstance(inicial, dict)
    assert inicial["fetchesAntesAbrirOperacional"] == 0
    assert inicial["fetchesAposAbrirOperacional"] == 1
    assert inicial["conteudoHidden"] is False
    assert inicial["kpiVazEnt"] == "8"
    assert inicial["kpiReinc"] == "3"
    assert inicial["kpiChamados"] == "5"
    assert inicial["kpiPrecip"] == "45,50 mm"
    assert set(inicial["chartsIds"]) == {
        "chart-gerencial-os-prazo",
        "chart-gerencial-tempo-servico",
        "chart-gerencial-reclamacoes-bairro",
        "chart-gerencial-backlog",
        "chart-operacional-vazamentos",
        "chart-operacional-chuva",
    }
    assert inicial["qtdLinhasTabela"] == 2

    apos_filtro = res["aposFiltro"]
    assert isinstance(apos_filtro, dict)
    url_atual = str(apos_filtro["urlAtual"])
    assert "bairro=Centro" in url_atual
    assert "servico_id=SRV-002" in url_atual
    assert "tipo_chamado=" not in url_atual
    assert apos_filtro["notaChuvaBairro"] == "true"
    assert apos_filtro["notaPrecipBairro"] == "true"
    assert apos_filtro["notaVazServico"] == "true"
    assert apos_filtro["notaChuvaServico"] == "true"
    assert apos_filtro["kpiReinc"] == "1"

    apos_voltar = res["aposVoltarGerencial"]
    assert isinstance(apos_voltar, dict)
    assert apos_voltar["fetchesGerAposVoltar"] == apos_voltar["fetchesGerAntesVoltar"] + 1
    assert apos_voltar["gerBairro"] == "Centro"
    assert apos_voltar["gerServico"] == "SRV-002"

    assert "busca=entupimento" in str(res["ultimoFetchBusca"])
    assert "pagina=1" in str(res["ultimoFetchBusca"])
