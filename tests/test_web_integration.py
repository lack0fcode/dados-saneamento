import json
import re
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import psycopg
import pytest
import uvicorn
from fastapi.testclient import TestClient

from saneamento.config import Settings
from saneamento.pipeline import executar_carga
from saneamento.security import provisionar_pbi_reader
from saneamento.web import create_app

LOAD_DATE = date(2026, 12, 29)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
README_PATH = PROJECT_ROOT / "README.md"
SCHEMA_SQL_PATH = PROJECT_ROOT / "sql" / "001_schema.sql"
API_ROUTES = (
    "/api/status",
    "/api/filtros",
    "/api/gerencial",
    "/api/operacional",
    "/api/qualidade",
    "/api/governanca",
)


def test_readme_documents_web_app_reproduction_views_and_adrs() -> None:
    readme = README_PATH.read_text(encoding="utf-8")

    # Execução e configuração do app web
    assert "make web" in readme
    assert "uv run python -m saneamento.web" in readme
    assert "WEB_HOST" in readme
    assert "WEB_PORT" in readme
    assert "127.0.0.1:8000" in readme

    # Pré-requisitos e operação 100% offline sem Node.js
    assert "Node.js" in readme
    assert "offline" in readme.lower()
    assert "src/saneamento/web/static/vendor/chart.umd.min.js" in readme

    # Papel complementar ao Power BI
    assert "powerbi/especificacao_dashboard.md" in readme
    assert "complementar" in readme.lower()

    # As 4 visões e comportamentos principais
    for visao in ("Gerencial", "Operacional", "Qualidade", "Verificação & Governança"):
        assert visao in readme
    assert "Atualizar dados" in readme
    assert "sob demanda" in readme.lower()

    # Referências às ADRs e fronteiras de segurança/SQL
    assert "ADR 0003" in readme
    assert "docs/adr/0003-app-web-complementar.md" in readme
    assert "ADR 0004" in readme
    assert "docs/adr/0004-consultas-parametrizadas-como-fonte-unica.md" in readme
    assert "pbi_reader" in readme
    assert "sql/kpis/" in readme
    assert "set_config" in readme
    assert "current_setting" in readme

    # Estrutura do repositório inclui app web, glossário e ADRs
    assert "GLOSSARY.md" in readme
    assert "docs/adr/" in readme
    assert "web/" in readme


def _inicializar_schema_sem_carga(db_settings: Settings) -> None:
    schema_sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    with psycopg.connect(db_settings.dsn, autocommit=True) as conn:
        conn.execute(schema_sql)
    provisionar_pbi_reader(db_settings)


def test_all_web_routes_handle_uninitialized_and_empty_database_gracefully(
    db_settings: Settings,
) -> None:
    client = TestClient(create_app(db_settings.to_web_settings()))

    # Banco sem schemas (não inicializado)
    for rota in API_ROUTES:
        resp = client.get(rota)
        assert resp.status_code == 200, f"Status inesperado em {rota}"
        data = resp.json()
        assert data["pronto"] is False, f"{rota} não deveria estar pronto"
        assert data["estado"] == "nao_inicializado", f"Estado inesperado em {rota}"
        assert data["comando_sugerido"] == "make run"

    # Banco com schema aplicado e pbi_reader provisionado, mas sem nenhuma Carga
    _inicializar_schema_sem_carga(db_settings)
    for rota in API_ROUTES:
        resp = client.get(rota)
        assert resp.status_code == 200, f"Status inesperado em {rota}"
        data = resp.json()
        assert data["pronto"] is False, f"{rota} não deveria estar pronto"
        assert data["estado"] == "sem_carga", f"Estado inesperado em {rota}"
        assert data["comando_sugerido"] == "make run"


def test_all_web_routes_integrate_consistently_after_real_carga(
    db_settings: Settings,
) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert "Central de Dados de Esgoto e Atendimento" in index_resp.text

    payloads: dict[str, Any] = {}
    for rota in API_ROUTES:
        resp = client.get(rota)
        assert resp.status_code == 200, f"Status inesperado em {rota}"
        data = resp.json()
        assert data["pronto"] is True, f"{rota} deveria estar pronto"
        assert data["estado"] == "pronto", f"Estado inesperado em {rota}"
        payloads[rota] = data

    status = payloads["/api/status"]
    filtros = payloads["/api/filtros"]
    gerencial = payloads["/api/gerencial"]
    operacional = payloads["/api/operacional"]
    qualidade = payloads["/api/qualidade"]
    governanca = payloads["/api/governanca"]

    # Consistência de Carga e contagens entre status, qualidade e resultado do pipeline
    assert status["ultima_carga_sucesso"]["carga_id"] == resultado.carga_id
    assert qualidade["kpis"]["carga_id"] == resultado.carga_id
    assert qualidade["kpis"]["recebidos"] == resultado.total_recebidos
    assert qualidade["kpis"]["aceitos"] == resultado.total_aceitos
    assert qualidade["kpis"]["rejeitados"] == resultado.total_rejeitados

    # Consistência de Reincidência entre Gerencial e Operacional (sem filtros)
    assert (
        gerencial["kpis"]["reincidencia"]["os_reincidentes"]
        == operacional["kpis"]["os_reincidentes"]["total_reincidencias"]
    )

    # Governança: LGPD ao vivo, saúde do DW, Faturas e 11 consultas SQL
    auditoria = governanca["auditoria_lgpd"]
    assert auditoria["todas_aprovadas"] is True
    assert auditoria["usuario_conectado"] == db_settings.pbi_reader_user
    assert governanca["saude_dw"]["todas_invariantes_ok"] is True
    assert governanca["evidencia_faturas"]["total_faturas"] > 0
    assert len(governanca["consultas_sql"]) == 11

    # Filtros sincronizados entre /api/gerencial e /api/operacional com valores reais
    bairros = filtros["bairros"]
    servicos = filtros["servicos"]
    assert len(bairros) >= 2
    assert len(servicos) >= 1
    bairro_sel = str(bairros[0])
    servico_sel = str(servicos[0]["servico_id"])

    ger_filt_resp = client.get(
        "/api/gerencial",
        params={"bairro": bairro_sel, "servico_id": servico_sel},
    )
    op_filt_resp = client.get(
        "/api/operacional",
        params={"bairro": bairro_sel, "servico_id": servico_sel},
    )
    assert ger_filt_resp.status_code == 200
    assert op_filt_resp.status_code == 200

    ger_filt = ger_filt_resp.json()
    op_filt = op_filt_resp.json()
    assert ger_filt["filtros_aplicados"]["bairro"] == bairro_sel
    assert ger_filt["filtros_aplicados"]["servico_id"] == servico_sel
    assert op_filt["filtros_aplicados"]["bairro"] == bairro_sel
    assert op_filt["filtros_aplicados"]["servico_id"] == servico_sel
    assert (
        ger_filt["kpis"]["reincidencia"]["os_reincidentes"]
        == op_filt["kpis"]["os_reincidentes"]["total_reincidencias"]
    )

    # Qualidade ignora filtros do dw enviados via query string
    qual_com_dw_resp = client.get(
        "/api/qualidade",
        params={
            "bairro": bairro_sel,
            "servico_id": servico_sel,
            "data_inicio": "2026-01-01",
            "data_fim": "2026-01-31",
        },
    )
    assert qual_com_dw_resp.status_code == 200
    qual_com_dw = qual_com_dw_resp.json()
    assert qual_com_dw["kpis"] == qualidade["kpis"]
    assert qual_com_dw["taxa_rejeicao_por_fonte"] == qualidade["taxa_rejeicao_por_fonte"]


class _ThreadedUvicornServer(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return


@contextmanager
def _uvicorn_server(db_settings: Settings) -> Iterator[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    config = uvicorn.Config(
        create_app(db_settings.to_web_settings()),
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )
    server = _ThreadedUvicornServer(config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        daemon=True,
    )
    thread.start()
    try:
        deadline = time.monotonic() + 10.0
        while not server.started:
            if not thread.is_alive():
                raise RuntimeError("Servidor uvicorn encerrou antes de iniciar.")
            if time.monotonic() > deadline:
                raise TimeoutError("Tempo esgotado aguardando inicialização do uvicorn.")
            time.sleep(0.02)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        sock.close()


def _construir_harness_frontend() -> str:
    return r"""
import readline from "node:readline";
import { pathToFileURL } from "node:url";

const [jsPath, baseUrl, idsJson, tabsJson] = process.argv.slice(1);
const ids = JSON.parse(idsJson);
const tabsMeta = JSON.parse(tabsJson);

function makeElement(id = "", tagName = "DIV") {
  const listeners = new Map();
  const el = {
    id,
    tagName: tagName.toUpperCase(),
    dataset: {},
    textContent: "",
    innerHTML: "",
    value: "",
    min: "",
    max: "",
    className: "",
    hidden: false,
    disabled: false,
    tabIndex: 0,
    children: [],
    appendChild(child) {
      this.children.push(child);
      return child;
    },
    replaceChildren(...items) {
      this.children = items;
    },
    setAttribute(k, v) {
      this[k] = String(v);
      if (k === "hidden") this.hidden = true;
    },
    removeAttribute(k) {
      delete this[k];
      if (k === "hidden") this.hidden = false;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    async dispatch(type, extra = {}) {
      const event = {
        type,
        target: this,
        defaultPrevented: false,
        key: "",
        preventDefault() { this.defaultPrevented = true; },
        ...extra,
      };
      for (const fn of listeners.get(type) || []) {
        await fn(event);
      }
      return event;
    },
    scrollIntoView() {},
    focus() {},
    getContext() { return {}; },
  };
  return el;
}

const elements = {};
for (const id of ids) {
  elements[id] = makeElement(id);
}

const tabElements = [];
for (const meta of tabsMeta) {
  const tabEl = elements[meta.id] || makeElement(meta.id, "BUTTON");
  elements[meta.id] = tabEl;
  tabEl.dataset = { tab: meta.tab, title: meta.title };
  tabEl.textContent = meta.title;
  tabElements.push(tabEl);
}

const consoleErrors = [];
const requests = [];
const httpErrors = [];

const locationObj = {
  pathname: "/",
  search: "",
  hash: "",
};

const historyObj = {
  replaceState(_state, _title, url) {
    const parsed = new URL(String(url), baseUrl);
    locationObj.pathname = parsed.pathname;
    locationObj.search = parsed.search;
    locationObj.hash = parsed.hash;
  },
};

function ChartStub() {
  this.destroy = () => {};
}
ChartStub.version = "4.4.7";

globalThis.window = {
  Chart: ChartStub,
  location: locationObj,
  history: historyObj,
};
globalThis.history = historyObj;
globalThis.console = {
  ...console,
  error: (...args) => consoleErrors.push(args.map(String).join(" ")),
};

let domReady = null;
globalThis.document = {
  title: "",
  body: makeElement("body", "BODY"),
  activeElement: null,
  getElementById: (id) => elements[id] || null,
  querySelectorAll: (selector) => (selector === '[role="tab"]' ? tabElements : []),
  createElement: (tag) => makeElement("", tag),
  addEventListener: (ev, fn) => {
    if (ev === "DOMContentLoaded") {
      domReady = fn;
    }
  },
};

const nativeFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = async (url, init) => {
  const raw = String(url);
  const fullUrl = raw.startsWith("http") ? raw : new URL(raw, baseUrl).href;
  const resp = await nativeFetch(fullUrl, init);
  const parsed = new URL(fullUrl);
  const entry = { path: parsed.pathname, search: parsed.search, status: resp.status };
  requests.push(entry);
  if (resp.status >= 400) httpErrors.push(entry);
  return resp;
};

async function flush(ms = 20) {
  await new Promise((r) => setTimeout(r, ms));
}

async function waitFor(predicate, label, timeoutMs = 5000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (predicate()) return;
    await flush(15);
  }
  throw new Error(`Timeout aguardando condição: ${label}`);
}

function countPath(path) {
  return requests.filter((r) => r.path === path).length;
}

function requestsFor(path) {
  return requests.filter((r) => r.path === path);
}

const rl = readline.createInterface({ input: process.stdin });
const waitLine = () =>
  new Promise((resolve) => rl.once("line", (line) => resolve(line.trim())));

// Fase 1: banco não inicializado
await import(pathToFileURL(jsPath).href);
await Promise.resolve(domReady());
await flush(80);

const fase1AntesAbas = {
  statusEstado: elements["status-carga"].dataset.estado || null,
  bannerHidden: elements["banner-estado"].hidden,
  bannerComando: elements["banner-estado-comando"].textContent,
  stripHidden: elements["resumo-filtros"].hidden,
};

await elements["tab-operacional"].dispatch("click");
await flush(30);
await elements["tab-qualidade"].dispatch("click");
await flush(30);
await elements["tab-governanca"].dispatch("click");
await flush(30);
await elements["tab-gerencial"].dispatch("click");
await flush(30);

const phase1 = {
  ...fase1AntesAbas,
  consoleErrors: [...consoleErrors],
  httpErrors: [...httpErrors],
  countGerencial: countPath("/api/gerencial"),
  countOperacional: countPath("/api/operacional"),
  countQualidade: countPath("/api/qualidade"),
  countGovernanca: countPath("/api/governanca"),
};

process.stdout.write(JSON.stringify(phase1) + "\n");

const signal = await waitLine();
if (signal !== "populated") {
  rl.close();
  process.exit(0);
}

// Fase 2: clicar em "Atualizar dados" após executar_carga real
await elements["btn-atualizar"].dispatch("click");
await waitFor(
  () =>
    !elements["btn-atualizar"].disabled &&
    countPath("/api/gerencial") === 1 &&
    elements["gerencial-conteudo"].hidden === false,
  "carregamento inicial de /api/gerencial apos Atualizar dados",
);

const aposRefreshInicial = {
  statusEstado: elements["status-carga"].dataset.estado || null,
  bannerHidden: elements["banner-estado"].hidden,
  stripHidden: elements["resumo-filtros"].hidden,
  countGerencial: countPath("/api/gerencial"),
  countOperacional: countPath("/api/operacional"),
  countQualidade: countPath("/api/qualidade"),
  countGovernanca: countPath("/api/governanca"),
};

const bairrosOpcoes = elements["filtro-gerencial-bairro"].children
  .map((c) => c.value)
  .filter(Boolean);
const servicosOpcoes = elements["filtro-gerencial-servico"].children
  .map((c) => c.value)
  .filter(Boolean);

const bairroA = bairrosOpcoes[0];
const bairroB = bairrosOpcoes[1];
const servicoA = servicosOpcoes[0];
const dataInicio = elements["filtro-gerencial-inicio"].min || "2026-01-01";
const dataFim = elements["filtro-gerencial-fim"].max || "2026-12-31";

// Gerencial -> Operacional
elements["filtro-gerencial-inicio"].value = dataInicio;
elements["filtro-gerencial-fim"].value = dataFim;
elements["filtro-gerencial-bairro"].value = bairroA;
elements["filtro-gerencial-servico"].value = servicoA;
elements["filtro-gerencial-categoria"].value = "residencial";
const gerAntesFiltro = countPath("/api/gerencial");
await elements["form-filtros-gerencial"].dispatch("submit");
await waitFor(() => countPath("/api/gerencial") > gerAntesFiltro, "filtro gerencial");

const urlAposGerencial = locationObj.search;

await elements["tab-operacional"].dispatch("click");
await waitFor(
  () => countPath("/api/operacional") === 1 && elements["operacional-conteudo"].hidden === false,
  "carregamento sob demanda de /api/operacional",
);

const opReqInicial = requestsFor("/api/operacional").at(-1) || null;
const operState = {
  countOperacional: countPath("/api/operacional"),
  dataInicioInput: elements["filtro-op-inicio"].value,
  dataFimInput: elements["filtro-op-fim"].value,
  bairroSelect: elements["filtro-op-bairro"].value,
  servicoSelect: elements["filtro-op-servico"].value,
  conteudoHidden: elements["operacional-conteudo"].hidden,
};

// Operacional -> Gerencial
elements["filtro-op-bairro"].value = bairroB;
elements["filtro-op-tipo-chamado"].value = "todos";
const opAntesFiltro = countPath("/api/operacional");
await elements["form-filtros-operacional"].dispatch("submit");
await waitFor(() => countPath("/api/operacional") > opAntesFiltro, "filtro operacional");

const urlAposOperacional = locationObj.search;
const gerCountAntesVoltar = countPath("/api/gerencial");

await elements["tab-gerencial"].dispatch("click");
await waitFor(() => countPath("/api/gerencial") > gerCountAntesVoltar, "retorno para gerencial");

const gerReqRetorno = requestsFor("/api/gerencial").at(-1) || null;
const gerRetornoState = {
  countGerencial: countPath("/api/gerencial"),
  recarregouGerencial: countPath("/api/gerencial") > gerCountAntesVoltar,
  bairroSelect: elements["filtro-gerencial-bairro"].value,
  categoriaSelect: elements["filtro-gerencial-categoria"].value,
};

// Qualidade isolada dos filtros do dw
await elements["tab-qualidade"].dispatch("click");
await waitFor(
  () => countPath("/api/qualidade") === 1 && elements["qualidade-conteudo"].hidden === false,
  "carregamento sob demanda de /api/qualidade",
);

const qualReqInicial = requestsFor("/api/qualidade").at(-1) || null;
elements["filtro-qual-motivo"].value = "duplicado";
await elements["form-filtros-qualidade"].dispatch("submit");
await waitFor(() => countPath("/api/qualidade") === 2, "filtro motivo em qualidade");

const qualReqMotivo = requestsFor("/api/qualidade").at(-1) || null;
const urlAposQualidade = locationObj.search;
const qualState = {
  countQualidade: countPath("/api/qualidade"),
  conteudoHidden: elements["qualidade-conteudo"].hidden,
  qtdMatriz: elements["tbody-qual-matriz"].children.length,
  qtdHistorico: elements["tbody-qual-historico"].children.length,
};

// Verificação & Governança
await elements["tab-governanca"].dispatch("click");
await waitFor(
  () => countPath("/api/governanca") === 1 && elements["governanca-conteudo"].hidden === false,
  "carregamento sob demanda de /api/governanca",
);

const sqlSelect = elements["select-gov-sql"];
const sqlPrimeiro = elements["governanca-sql-codigo"].textContent;
const sqlOpcoes = sqlSelect.children.map((c) => c.value);
if (sqlOpcoes.length > 1) {
  sqlSelect.value = sqlOpcoes[1];
  await sqlSelect.dispatch("change");
}
const sqlSegundo = elements["governanca-sql-codigo"].textContent;

const govState = {
  countGovernanca: countPath("/api/governanca"),
  conteudoHidden: elements["governanca-conteudo"].hidden,
  lgpdResumo: elements["gov-lgpd-resumo"].textContent,
  invariantesBadge: elements["gov-invariantes-badge"].textContent,
  sqlCount: sqlOpcoes.length,
  sqlMudouAoSelecionar: sqlPrimeiro !== sqlSegundo && sqlSegundo.length > 0,
};

// Botão "Atualizar dados" na aba governanca invalida cache das demais
const statusAntes = countPath("/api/status");
const filtrosAntes = countPath("/api/filtros");
const govAntes = countPath("/api/governanca");
const gerAntesFinal = countPath("/api/gerencial");

await elements["btn-atualizar"].dispatch("click");
await waitFor(
  () =>
    !elements["btn-atualizar"].disabled &&
    countPath("/api/status") > statusAntes &&
    countPath("/api/filtros") > filtrosAntes &&
    countPath("/api/governanca") > govAntes,
  "Atualizar dados na aba governanca",
);

const aposRefreshGovernanca = {
  statusRecarregou: countPath("/api/status") > statusAntes,
  filtrosRecarregou: countPath("/api/filtros") > filtrosAntes,
  govRecarregou: countPath("/api/governanca") > govAntes,
};

await elements["tab-gerencial"].dispatch("click");
await waitFor(
  () => countPath("/api/gerencial") > gerAntesFinal,
  "recarregamento de gerencial apos refresh global",
);

const phase2 = {
  consoleErrors,
  httpErrors,
  aposRefreshInicial,
  filtrosUsados: { bairroA, bairroB, servicoA, dataInicio, dataFim },
  urlAposGerencial,
  opReqInicial,
  operState,
  urlAposOperacional,
  gerReqRetorno,
  gerRetornoState,
  qualReqInicial,
  qualReqMotivo,
  urlAposQualidade,
  qualState,
  govState,
  aposRefreshGovernanca,
  gerRecarregouAposRefreshGlobal: countPath("/api/gerencial") > gerAntesFinal,
};

process.stdout.write(JSON.stringify(phase2) + "\n");
rl.close();
"""


def test_frontend_integrated_flow_across_all_tabs_empty_to_populated(
    db_settings: Settings,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node não instalado no ambiente")

    html = (PROJECT_ROOT / "src" / "saneamento" / "web" / "static" / "index.html").read_text(
        encoding="utf-8"
    )
    js_path = PROJECT_ROOT / "src" / "saneamento" / "web" / "static" / "js" / "app.js"
    ids = re.findall(r'\bid="([^"]+)"', html)
    tabs_meta = [
        {"id": "tab-gerencial", "tab": "gerencial", "title": "Gerencial"},
        {"id": "tab-operacional", "tab": "operacional", "title": "Operacional"},
        {"id": "tab-qualidade", "tab": "qualidade", "title": "Qualidade"},
        {"id": "tab-governanca", "tab": "governanca", "title": "Verificação & Governança"},
    ]

    with _uvicorn_server(db_settings) as base_url:
        proc = subprocess.Popen(
            [
                node,
                "--input-type=module",
                "-e",
                _construir_harness_frontend(),
                str(js_path),
                base_url,
                json.dumps(ids),
                json.dumps(tabs_meta),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdin is not None
            assert proc.stdout is not None

            line1 = proc.stdout.readline()
            if not line1:
                err1 = proc.stderr.read() if proc.stderr else ""
                pytest.fail(f"node não respondeu na fase 1: {err1}")
            phase1: dict[str, Any] = json.loads(line1)

            assert phase1["consoleErrors"] == []
            assert phase1["httpErrors"] == []
            assert phase1["statusEstado"] == "nao_inicializado"
            assert phase1["bannerHidden"] is False
            assert phase1["bannerComando"] == "make run"
            assert phase1["stripHidden"] is True
            assert phase1["countGerencial"] == 0
            assert phase1["countOperacional"] == 0
            assert phase1["countQualidade"] == 0
            assert phase1["countGovernanca"] == 0

            # Popula o banco real e sinaliza a transição para a fase 2
            executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
            proc.stdin.write("populated\n")
            proc.stdin.flush()

            line2 = proc.stdout.readline()
            if not line2:
                err2 = proc.stderr.read() if proc.stderr else ""
                pytest.fail(f"node não respondeu na fase 2: {err2}")
            phase2: dict[str, Any] = json.loads(line2)
            stderr_out = proc.stderr.read() if proc.stderr else ""
            rc = proc.wait(timeout=10)
            assert rc == 0, f"node saiu com código {rc}: {stderr_out}"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    assert phase2["consoleErrors"] == []
    assert phase2["httpErrors"] == []

    # Transição vazio -> populado via "Atualizar dados" com carregamento sob demanda
    inicial = phase2["aposRefreshInicial"]
    assert inicial["statusEstado"] == "pronto"
    assert inicial["bannerHidden"] is True
    assert inicial["stripHidden"] is False
    assert inicial["countGerencial"] == 1
    assert inicial["countOperacional"] == 0
    assert inicial["countQualidade"] == 0
    assert inicial["countGovernanca"] == 0

    filtros = phase2["filtrosUsados"]
    bairro_a = filtros["bairroA"]
    bairro_b = filtros["bairroB"]
    servico_a = filtros["servicoA"]
    data_inicio = filtros["dataInicio"]
    data_fim = filtros["dataFim"]
    assert bairro_a and bairro_b and bairro_a != bairro_b
    assert servico_a
    assert data_inicio and data_fim

    # Gerencial -> Operacional via URL (categoria exclusiva da Gerencial)
    qs_ger = parse_qs(phase2["urlAposGerencial"].lstrip("?"))
    assert qs_ger["bairro"] == [bairro_a]
    assert qs_ger["servico_id"] == [servico_a]
    assert qs_ger["data_inicio"] == [data_inicio]
    assert qs_ger["data_fim"] == [data_fim]
    assert "categoria" not in qs_ger

    assert phase2["operState"]["countOperacional"] == 1
    assert phase2["operState"]["dataInicioInput"] == data_inicio
    assert phase2["operState"]["dataFimInput"] == data_fim
    assert phase2["operState"]["bairroSelect"] == bairro_a
    assert phase2["operState"]["servicoSelect"] == servico_a
    assert phase2["operState"]["conteudoHidden"] is False
    qs_op_req = parse_qs(phase2["opReqInicial"]["search"].lstrip("?"))
    assert qs_op_req["bairro"] == [bairro_a]
    assert qs_op_req["servico_id"] == [servico_a]
    assert qs_op_req["data_inicio"] == [data_inicio]
    assert qs_op_req["data_fim"] == [data_fim]

    # Operacional -> Gerencial (tipo_chamado fora da URL, categoria preservada)
    qs_op_url = parse_qs(phase2["urlAposOperacional"].lstrip("?"))
    assert qs_op_url["bairro"] == [bairro_b]
    assert qs_op_url["servico_id"] == [servico_a]
    assert qs_op_url["data_inicio"] == [data_inicio]
    assert qs_op_url["data_fim"] == [data_fim]
    assert "tipo_chamado" not in qs_op_url

    assert phase2["gerRetornoState"]["recarregouGerencial"] is True
    assert phase2["gerRetornoState"]["bairroSelect"] == bairro_b
    assert phase2["gerRetornoState"]["categoriaSelect"] == "residencial"
    qs_ger_ret = parse_qs(phase2["gerReqRetorno"]["search"].lstrip("?"))
    assert qs_ger_ret["bairro"] == [bairro_b]
    assert qs_ger_ret["categoria"] == ["residencial"]
    assert qs_ger_ret["data_inicio"] == [data_inicio]
    assert qs_ger_ret["data_fim"] == [data_fim]

    # Qualidade isolada dos filtros do dw
    qs_qual_init = parse_qs(phase2["qualReqInicial"]["search"].lstrip("?"))
    for param_dw in ("bairro", "servico_id", "data_inicio", "data_fim"):
        assert param_dw not in qs_qual_init
    qs_qual_motivo = parse_qs(phase2["qualReqMotivo"]["search"].lstrip("?"))
    assert qs_qual_motivo["motivo"] == ["duplicado"]
    assert phase2["urlAposQualidade"] == phase2["urlAposOperacional"]
    assert phase2["qualState"]["conteudoHidden"] is False
    assert phase2["qualState"]["qtdMatriz"] > 0
    assert phase2["qualState"]["qtdHistorico"] > 0

    # Verificação & Governança
    gov = phase2["govState"]
    assert gov["countGovernanca"] == 1
    assert gov["conteudoHidden"] is False
    assert "Aprovado" in gov["lgpdResumo"]
    assert gov["invariantesBadge"] == "Todas as invariantes OK"
    assert gov["sqlCount"] == 11
    assert gov["sqlMudouAoSelecionar"] is True

    # Atualização global invalida cache das abas
    assert phase2["aposRefreshGovernanca"]["statusRecarregou"] is True
    assert phase2["aposRefreshGovernanca"]["filtrosRecarregou"] is True
    assert phase2["aposRefreshGovernanca"]["govRecarregou"] is True
    assert phase2["gerRecarregouAposRefreshGlobal"] is True
