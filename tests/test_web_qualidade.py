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
from tests.helpers import falha_injetada_rejeitados
from tests.test_kpi_queries import _executar_kpi_sql, _popular_cenario_controlado

LOAD_DATE = date(2026, 12, 29)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_STATIC_DIR = PROJECT_ROOT / "src" / "saneamento" / "web" / "static"


def _inicializar_schema_vazio(db_settings: Settings) -> None:
    _aplicar_schema(db_settings)
    provisionar_pbi_reader(db_settings)


def test_api_qualidade_handles_empty_and_unreachable_databases(db_settings: Settings) -> None:
    empty_client = TestClient(create_app(db_settings.to_web_settings()))
    resp_uninit = empty_client.get("/api/qualidade")
    assert resp_uninit.status_code == 200
    data_uninit = resp_uninit.json()
    assert data_uninit["pronto"] is False
    assert data_uninit["estado"] == "nao_inicializado"
    assert data_uninit["comando_sugerido"] == "make run"
    assert data_uninit["kpis"] is None

    _inicializar_schema_vazio(db_settings)
    resp_no_load = empty_client.get("/api/qualidade")
    assert resp_no_load.status_code == 200
    data_no_load = resp_no_load.json()
    assert data_no_load["pronto"] is False
    assert data_no_load["estado"] == "sem_carga"
    assert data_no_load["kpis"] is None

    segredo = "senha-secreta-qualidade"
    bad_settings = WebSettings(
        postgres_host="127.0.0.1",
        postgres_port=1,
        postgres_db="saneamento_inexistente",
        pbi_reader_user="pbi_reader",
        pbi_reader_password=segredo,
    )
    bad_client = TestClient(create_app(bad_settings))
    resp_down = bad_client.get("/api/qualidade")
    assert resp_down.status_code == 200
    data_down = resp_down.json()
    assert data_down["pronto"] is False
    assert data_down["estado"] == "banco_indisponivel"
    assert segredo not in resp_down.text


def test_api_qualidade_validates_pagination(db_settings: Settings) -> None:
    client = TestClient(create_app(db_settings.to_web_settings()))
    assert client.get("/api/qualidade?pagina=0").status_code == 422
    assert client.get("/api/qualidade?tamanho_pagina=0").status_code == 422
    assert client.get("/api/qualidade?tamanho_pagina=101").status_code == 422


def test_api_qualidade_unfiltered_matches_official_sql_kpis_1_to_1(db_settings: Settings) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp = client.get("/api/qualidade?tamanho_pagina=100")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pronto"] is True
    assert payload["estado"] == "pronto"
    assert payload["alerta_ultima_carga_falhou"] is False

    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        _, rows_07 = _executar_kpi_sql(conn, "07_taxa_rejeicao.sql")
        _, rows_10 = _executar_kpi_sql(conn, "10_rejeitados_ultima_carga_sucesso.sql")
        _, rows_11 = _executar_kpi_sql(conn, "11_historico_cargas.sql")

    assert payload["taxa_rejeicao_por_fonte"] == [
        {
            "carga_id": int(str(r[0])),
            "fonte": str(r[1]),
            "recebidos": int(str(r[2])),
            "aceitos": int(str(r[3])),
            "rejeitados": int(str(r[4])),
            "taxa_rejeicao_pct": None if r[5] is None else float(Decimal(str(r[5]))),
        }
        for r in rows_07
    ]

    consolidado = rows_07[-1]
    assert payload["kpis"] == {
        "carga_id": int(str(consolidado[0])),
        "recebidos": int(str(consolidado[2])),
        "aceitos": int(str(consolidado[3])),
        "rejeitados": int(str(consolidado[4])),
        "taxa_rejeicao_pct": float(Decimal(str(consolidado[5]))),
    }

    assert payload["rejeitados"]["total_itens"] == len(rows_10)
    assert payload["rejeitados"]["total_sem_busca"] == len(rows_10)
    assert len(payload["rejeitados"]["itens"]) == min(len(rows_10), 100)
    for item, row in zip(payload["rejeitados"]["itens"], rows_10, strict=False):
        assert item["carga_id"] == int(str(row[0]))
        assert item["data_carga"] == str(row[1])
        assert item["fonte"] == str(row[2])
        assert item["registro_identificador"] == str(row[3])
        assert item["motivo"] == str(row[4])
        assert item["detalhe"] == str(row[5])

    assert [
        (
            h["carga_id"],
            h["data_carga"],
            h["status"],
            h["qtd_fontes"],
            h["total_recebidos"],
            h["total_aceitos"],
            h["total_rejeitados"],
            h["taxa_rejeicao_pct"],
            h["mensagem_erro"],
        )
        for h in payload["historico_cargas"]
    ] == [
        (
            int(str(r[0])),
            str(r[1]),
            str(r[2]),
            int(str(r[6])),
            int(str(r[7])),
            int(str(r[8])),
            int(str(r[9])),
            None if r[10] is None else float(Decimal(str(r[10]))),
            None if r[11] is None else str(r[11]),
        )
        for r in rows_11
    ]


def test_api_qualidade_filters_isolation_search_and_pagination(db_settings: Settings) -> None:
    _popular_cenario_controlado(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    base = client.get("/api/qualidade").json()

    # Isolado dos filtros do dw
    com_dw_filtros = client.get(
        "/api/qualidade?data_inicio=2026-01-01&data_fim=2026-01-10&bairro=Norte&servico_id=SRV-003"
    ).json()
    assert com_dw_filtros["kpis"] == base["kpis"]
    assert com_dw_filtros["taxa_rejeicao_por_fonte"] == base["taxa_rejeicao_por_fonte"]
    assert com_dw_filtros["rejeitados"] == base["rejeitados"]
    assert com_dw_filtros["historico_cargas"] == base["historico_cargas"]

    # Filtro de Fonte é unificado em todos os visuais
    r_fonte = client.get("/api/qualidade?fonte=imoveis").json()
    assert r_fonte["kpis"] == {
        "carga_id": 2,
        "recebidos": 20,
        "aceitos": 18,
        "rejeitados": 2,
        "taxa_rejeicao_pct": 10.0,
    }
    assert [m["fonte"] for m in r_fonte["taxa_rejeicao_por_fonte"]] == ["imoveis", "consolidado"]

    r_inexistente = client.get("/api/qualidade?fonte=inexistente").json()
    assert r_inexistente["taxa_rejeicao_por_fonte"] == []
    assert r_inexistente["kpis"]["recebidos"] == 0
    assert r_inexistente["kpis"]["taxa_rejeicao_pct"] is None
    assert [r["registro_identificador"] for r in r_fonte["rejeitados"]["itens"]] == ["IMV-X"]
    assert r_fonte["rejeitados_por_motivo"] == [
        {"motivo": "campo_obrigatorio", "quantidade": 1},
    ]
    assert [h["carga_id"] for h in r_fonte["historico_cargas"]] == [3, 2, 1]

    # Filtro de Motivo atua apenas em quality.rejeitados (gráfico por motivo e tabela)
    r_motivo = client.get("/api/qualidade?motivo=chave_inexistente").json()
    assert r_motivo["kpis"] == base["kpis"]
    assert r_motivo["taxa_rejeicao_por_fonte"] == base["taxa_rejeicao_por_fonte"]
    assert r_motivo["rejeitados_por_motivo"] == [
        {"motivo": "chave_inexistente", "quantidade": 1},
    ]
    assert [r["registro_identificador"] for r in r_motivo["rejeitados"]["itens"]] == ["OS-X"]

    # Busca e paginação no servidor
    r_busca = client.get("/api/qualidade?busca=ausente").json()
    assert r_busca["rejeitados"]["total_itens"] == 1
    assert r_busca["rejeitados"]["total_sem_busca"] == 2
    assert r_busca["rejeitados"]["itens"][0]["registro_identificador"] == "IMV-X"
    assert r_busca["rejeitados_por_motivo"] == base["rejeitados_por_motivo"]

    r_pag2 = client.get("/api/qualidade?pagina=2&tamanho_pagina=1").json()
    assert r_pag2["rejeitados"]["total_paginas"] == 2
    assert r_pag2["rejeitados"]["pagina"] == 2
    assert [r["registro_identificador"] for r in r_pag2["rejeitados"]["itens"]] == ["OS-X"]


def test_api_qualidade_preserves_last_successful_load_after_failure_adr0002(
    db_settings: Settings,
) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with (
        falha_injetada_rejeitados(db_settings, "chuva", "erro simulado qualidade adr0002"),
        pytest.raises(psycopg.errors.RaiseException, match="erro simulado qualidade"),
    ):
        executar_carga(db_settings, data_carga=LOAD_DATE, seed=99)

    client = TestClient(create_app(db_settings.to_web_settings()))
    data = client.get("/api/qualidade").json()

    assert data["pronto"] is True
    assert data["alerta_ultima_carga_falhou"] is True
    assert data["ultima_carga_sucesso"]["carga_id"] == first.carga_id
    assert data["ultima_carga_geral"]["carga_id"] == first.carga_id + 1
    assert data["ultima_carga_geral"]["status"] == "falha"
    assert "erro simulado qualidade adr0002" in data["ultima_carga_geral"]["mensagem_erro"]

    assert data["kpis"]["carga_id"] == first.carga_id
    assert data["kpis"]["rejeitados"] == first.total_rejeitados
    assert data["rejeitados"]["total_itens"] == first.total_rejeitados
    assert all(item["carga_id"] == first.carga_id for item in data["rejeitados"]["itens"])
    assert [(h["carga_id"], h["status"]) for h in data["historico_cargas"]] == [
        (first.carga_id + 1, "falha"),
        (first.carga_id, "sucesso"),
    ]


def _executar_modulo_qualidade(
    status_payload: dict[str, object],
    filtros_payload: dict[str, object],
    qualidade_respostas: dict[str, dict[str, object]],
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

const [jsPath, idsJson, statusJson, filtrosJson, qualMapJson, initialSearch] =
  process.argv.slice(1);
const ids = JSON.parse(idsJson);
const statusData = JSON.parse(statusJson);
const filtrosData = JSON.parse(filtrosJson);
const qualidadeMap = JSON.parse(qualMapJson);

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
    return {
      ok: true,
      status: 200,
      json: async () => ({
        pronto: false,
        estado: "sem_carga",
        kpis: null,
        series: {
          os_no_prazo_mensal: [],
          tempo_medio_por_servico: [],
          reclamacoes_por_bairro: [],
          backlog_composicao: null,
        },
      }),
    };
  }
  if (url.includes("/api/qualidade")) {
    const u = new URL(url, "http://127.0.0.1:8000");
    const key = u.searchParams.toString();
    const payload = qualidadeMap[key] || qualidadeMap["default"];
    return { ok: true, status: 200, json: async () => payload };
  }
  return { ok: false, status: 404, json: async () => ({}) };
};

const flush = () => new Promise((r) => setTimeout(r, 40));

await import(pathToFileURL(jsPath).href);
await Promise.resolve(domReady());
await flush();

const fetchesAntesAbrir = fetchUrls.filter((u) => u.includes("/api/qualidade")).length;
await elements["tab-qualidade"].dispatch("click");
await flush();

const inicial = {
  fetchesAntesAbrir,
  fetchesAposAbrir: fetchUrls.filter((u) => u.includes("/api/qualidade")).length,
  primeiroFetchQual: fetchUrls.filter((u) => u.includes("/api/qualidade"))[0] || "",
  urlAtual: windowObj.location.search,
  conteudoHidden: elements["qualidade-conteudo"]?.hidden ?? null,
  alertaFalhaHidden: elements["qualidade-alerta-falha"]?.hidden ?? null,
  kpiTaxa: elements["kpi-qual-taxa-valor"]?.textContent ?? "",
  kpiRec: elements["kpi-qual-recebidos-valor"]?.textContent ?? "",
  kpiAce: elements["kpi-qual-aceitos-valor"]?.textContent ?? "",
  kpiRej: elements["kpi-qual-rejeitados-valor"]?.textContent ?? "",
  kpiUltimaGeral: elements["kpi-qual-ultima-geral-valor"]?.textContent ?? "",
  kpiUltimaGeralDetalhe: elements["kpi-qual-ultima-geral-detalhe"]?.textContent ?? "",
  qtdMatriz: elements["tbody-qual-matriz"]?.children?.length ?? 0,
  qtdRejeitados: elements["tbody-qual-rejeitados"]?.children?.length ?? 0,
  qtdHistorico: elements["tbody-qual-historico"]?.children?.length ?? 0,
  notaMotivoAtiva: elements["nota-qual-motivo-escopo"]?.dataset.avisoAtivo ?? "",
  notaHistFonteAtiva: elements["nota-qual-historico-fonte"]?.dataset.avisoAtivo ?? "",
  chartsIds: charts.filter((c) => !c.ref.destroyed).map((c) => c.id),
};

// Aplica filtro de motivo -> deve sinalizar nota discreta e manter URL do dw intacta
elements["filtro-qual-motivo"].value = "chave_inexistente";
await elements["form-filtros-qualidade"].dispatch("submit");
await flush();

const aposMotivo = {
  urlAtual: windowObj.location.search,
  ultimoFetchQual: fetchUrls.filter((u) => u.includes("/api/qualidade")).at(-1) || "",
  notaMotivoAtiva: elements["nota-qual-motivo-escopo"]?.dataset.avisoAtivo ?? "",
  qtdRejeitados: elements["tbody-qual-rejeitados"]?.children?.length ?? 0,
};

process.stdout.write(JSON.stringify({ consoleErrors, inicial, aposMotivo }));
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
            json.dumps(qualidade_respostas),
            initial_search,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node falhou: {proc.stderr}"
    resultado: dict[str, object] = json.loads(proc.stdout)
    return resultado


def test_frontend_qualidade_module_renders_real_payloads_and_adr0002_alert(
    db_settings: Settings,
) -> None:
    _popular_cenario_controlado(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    status_data = client.get("/api/status").json()
    filtros_data = client.get("/api/filtros").json()
    qual_base = client.get("/api/qualidade").json()
    qual_motivo = client.get("/api/qualidade?motivo=chave_inexistente").json()

    res = _executar_modulo_qualidade(
        status_data,
        filtros_data,
        {
            "default": qual_base,
            "motivo=chave_inexistente&pagina=1&tamanho_pagina=20": qual_motivo,
        },
        initial_search="?data_inicio=2026-01-01&bairro=Centro",
    )
    assert res["consoleErrors"] == []

    inicial = res["inicial"]
    assert isinstance(inicial, dict)
    assert inicial["fetchesAntesAbrir"] == 0
    assert inicial["fetchesAposAbrir"] == 1
    assert "data_inicio" not in str(inicial["primeiroFetchQual"])
    assert "bairro" not in str(inicial["primeiroFetchQual"])
    assert inicial["conteudoHidden"] is False
    assert inicial["alertaFalhaHidden"] is False
    assert inicial["kpiTaxa"] == "10,00%"
    assert inicial["kpiRec"] == "100"
    assert inicial["kpiAce"] == "90"
    assert inicial["kpiRej"] == "10"
    assert inicial["kpiUltimaGeral"] == "Falha"
    assert "Carga #3" in str(inicial["kpiUltimaGeralDetalhe"])
    assert "20/03/2026" in str(inicial["kpiUltimaGeralDetalhe"])
    assert inicial["qtdMatriz"] == 3
    assert inicial["qtdRejeitados"] == 2
    assert inicial["qtdHistorico"] == 3
    assert inicial["notaMotivoAtiva"] == "false"
    assert inicial["notaHistFonteAtiva"] == "false"
    assert inicial["chartsIds"] == ["chart-qualidade-motivos"]

    apos_motivo = res["aposMotivo"]
    assert isinstance(apos_motivo, dict)
    assert apos_motivo["notaMotivoAtiva"] == "true"
    assert apos_motivo["qtdRejeitados"] == 1
    assert "data_inicio=2026-01-01" in str(apos_motivo["urlAtual"])
    assert "bairro=Centro" in str(apos_motivo["urlAtual"])
    assert "motivo=chave_inexistente" in str(apos_motivo["ultimoFetchQual"])
