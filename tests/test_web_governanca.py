import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from saneamento.config import Settings, WebSettings
from saneamento.pipeline import _aplicar_schema, executar_carga
from saneamento.security import provisionar_pbi_reader
from saneamento.web import create_app

LOAD_DATE = date(2026, 12, 29)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
KPI_SQL_DIR = PROJECT_ROOT / "sql" / "kpis"
WEB_STATIC_DIR = PROJECT_ROOT / "src" / "saneamento" / "web" / "static"


def _inicializar_schema_vazio(db_settings: Settings) -> None:
    _aplicar_schema(db_settings)
    provisionar_pbi_reader(db_settings)


def test_api_governanca_handles_empty_and_unreachable_databases(db_settings: Settings) -> None:
    empty_client = TestClient(create_app(db_settings.to_web_settings()))
    resp_uninit = empty_client.get("/api/governanca")
    assert resp_uninit.status_code == 200
    data_uninit = resp_uninit.json()
    assert data_uninit["pronto"] is False
    assert data_uninit["estado"] == "nao_inicializado"
    assert data_uninit["comando_sugerido"] == "make run"
    assert data_uninit["auditoria_lgpd"] is None

    _inicializar_schema_vazio(db_settings)
    resp_no_load = empty_client.get("/api/governanca")
    assert resp_no_load.status_code == 200
    data_no_load = resp_no_load.json()
    assert data_no_load["pronto"] is False
    assert data_no_load["estado"] == "sem_carga"
    assert data_no_load["auditoria_lgpd"] is None

    segredo = "senha-secreta-governanca"
    bad_settings = WebSettings(
        postgres_host="127.0.0.1",
        postgres_port=1,
        postgres_db="saneamento_inexistente",
        pbi_reader_user="pbi_reader",
        pbi_reader_password=segredo,
    )
    bad_client = TestClient(create_app(bad_settings))
    resp_down = bad_client.get("/api/governanca")
    assert resp_down.status_code == 200
    data_down = resp_down.json()
    assert data_down["pronto"] is False
    assert data_down["estado"] == "banco_indisponivel"
    assert segredo not in resp_down.text


def test_api_governanca_returns_live_lgpd_audit_dw_health_faturas_and_sql(
    db_settings: Settings,
) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    resp = client.get("/api/governanca")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pronto"] is True
    assert payload["estado"] == "pronto"
    assert payload["data_referencia_padrao"] == LOAD_DATE.isoformat()

    # Bloco 1: Auditoria LGPD ao vivo via catálogo do PostgreSQL como pbi_reader
    auditoria = payload["auditoria_lgpd"]
    assert auditoria["usuario_conectado"] == db_settings.pbi_reader_user
    assert auditoria["todas_aprovadas"] is True
    assert len(auditoria["checks"]) == 5
    for check in auditoria["checks"]:
        assert check["aprovado"] is True, f"Check reprovado: {check}"
        assert check["detalhe"]

    ids_checks = {check["codigo"] for check in auditoria["checks"]}
    assert ids_checks == {
        "role_sem_privilegios_admin",
        "bloqueio_staging",
        "bloqueio_public",
        "somente_leitura_dw_quality",
        "ausencia_colunas_pii",
    }

    # Bloco 2: Saúde do modelo estrela e invariantes
    saude = payload["saude_dw"]
    contagens_map = {
        f"{item['schema_nome']}.{item['tabela']}": item["registros"]
        for item in saude["contagens_tabelas"]
    }
    assert set(contagens_map) == {
        "dw.dim_data",
        "dw.dim_imovel",
        "dw.dim_servico",
        "dw.fato_fatura",
        "dw.fato_chamado",
        "dw.fato_chuva",
        "dw.fato_ordem_servico",
        "quality.log_cargas",
        "quality.log_cargas_fontes",
        "quality.rejeitados",
    }
    with psycopg.connect(db_settings.pbi_reader_dsn) as conn:
        for qualified, count in contagens_map.items():
            row = conn.execute(f"SELECT COUNT(*)::integer FROM {qualified}").fetchone()
            assert row == (count,)

    dim_data = saude["dim_data"]
    assert dim_data["data_min"] is not None
    assert dim_data["data_max"] is not None
    assert dim_data["data_min"] <= dim_data["data_max"]
    assert dim_data["total_dias"] == contagens_map["dw.dim_data"]
    assert dim_data["total_meses"] >= 12

    imoveis_status = saude["distribuicao_imoveis"]
    assert sum(item["quantidade"] for item in imoveis_status) == contagens_map["dw.dim_imovel"]
    assert {item["status"] for item in imoveis_status} == {"ativo", "inativo"}

    servicos = saude["servicos"]
    assert len(servicos) == contagens_map["dw.dim_servico"]
    assert all(item["prazo_horas"] > 0 for item in servicos)

    assert saude["todas_invariantes_ok"] is True
    invariantes = saude["invariantes_fontes"]
    assert len(invariantes) == 7  # 6 fontes + consolidado
    assert all(item["invariante_ok"] is True for item in invariantes)
    consolidado = next(item for item in invariantes if item["fonte"] == "consolidado")
    assert (consolidado["recebidos"], consolidado["aceitos"], consolidado["rejeitados"]) == (
        resultado.total_recebidos,
        resultado.total_aceitos,
        resultado.total_rejeitados,
    )

    # Bloco 3: Evidência técnica ERP — Faturas (dw.fato_fatura)
    faturas = payload["evidencia_faturas"]
    assert faturas["fora_dos_kpis_prd"] is True
    assert "PRD" in faturas["aviso"]
    assert faturas["total_faturas"] == contagens_map["dw.fato_fatura"]
    assert faturas["mes_min"] is not None
    assert faturas["mes_max"] is not None
    assert faturas["meses_cobertos"] >= 12
    assert (
        sum(item["quantidade"] for item in faturas["por_status_pagamento"])
        == faturas["total_faturas"]
    )
    assert {item["status_pagamento"] for item in faturas["por_status_pagamento"]} == {
        "paga",
        "em_aberto",
        "vencida",
    }

    # Bloco 4: Conferência SQL (todos os 11 arquivos oficiais em sql/kpis/)
    consultas = payload["consultas_sql"]
    arquivos_disco = sorted(p.name for p in KPI_SQL_DIR.glob("*.sql"))
    assert len(arquivos_disco) == 11
    assert [item["arquivo"] for item in consultas] == arquivos_disco
    for item in consultas:
        conteudo_disco = (KPI_SQL_DIR / item["arquivo"]).read_text(encoding="utf-8")
        assert item["sql"] == conteudo_disco


def _executar_modulo_governanca(
    status_payload: dict[str, object],
    filtros_payload: dict[str, object],
    governanca_payload: dict[str, object],
) -> dict[str, object]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node não instalado no ambiente")

    html = (WEB_STATIC_DIR / "index.html").read_text(encoding="utf-8")
    js_path = WEB_STATIC_DIR / "js" / "app.js"
    ids = re.findall(r'\bid="([^"]+)"', html)

    harness = """
import { pathToFileURL } from "node:url";

const [jsPath, idsJson, statusJson, filtrosJson, govJson] = process.argv.slice(1);
const ids = JSON.parse(idsJson);
const statusData = JSON.parse(statusJson);
const filtrosData = JSON.parse(filtrosJson);
const govData = JSON.parse(govJson);

const docListeners = new Map();

function makeElement(id = "", tagName = "DIV") {
  const listeners = new Map();
  return {
    id,
    tagName,
    dataset: {},
    textContent: "",
    get innerText() { return this.textContent; },
    set innerText(v) { this.textContent = v; },
    innerHTML: "",
    value: "",
    hidden: false,
    disabled: false,
    tabIndex: 0,
    offsetWidth: 100,
    children: [],
    appendChild(child) { this.children.push(child); return child; },
    replaceChildren(...items) { this.children = items; },
    setAttribute(k, v) {
      this[k] = String(v);
      if (k === "hidden") this.hidden = true;
    },
    getAttribute(k) { return this[k] ?? null; },
    removeAttribute(k) {
      delete this[k];
      if (k === "hidden") this.hidden = false;
    },
    matches(sel) {
      if (sel === "input, textarea") {
        return this.tagName === "INPUT" || this.tagName === "TEXTAREA";
      }
      return false;
    },
    closest(sel) {
      if (sel === 'button[command^="--copy"]' && this.id === "btn-governanca-copiar-sql") {
        return this;
      }
      return null;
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
if (elements["btn-governanca-copiar-sql"]) {
  elements["btn-governanca-copiar-sql"].command = "--copy";
  elements["btn-governanca-copiar-sql"].commandfor = "governanca-sql-codigo";
  elements["btn-governanca-copiar-sql"].nextElementSibling =
    elements["governanca-copy-status"] || null;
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
const copiedTexts = [];
let shouldFailCopy = false;

const windowObj = {
  Chart: Object.assign(function() { this.destroy = () => {}; }, { version: "4.4.7" }),
  location: { pathname: "/", search: "", hash: "" },
  history: { replaceState() {} },
};

globalThis.window = windowObj;
globalThis.history = windowObj.history;
globalThis.requestAnimationFrame = (fn) => fn();
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: {
    clipboard: {
      writeText: async (text) => {
        if (shouldFailCopy) throw new Error("permission denied");
        copiedTexts.push(text);
      },
    },
  },
});
globalThis.console = {
  ...console,
  error: (...args) => consoleErrors.push(args.map(String).join(" ")),
};
globalThis.document = {
  title: "",
  getElementById: (id) => elements[id] || null,
  querySelectorAll: (sel) => (sel === '[role="tab"]' ? tabs : []),
  createElement: (tag) => makeElement("", tag.toUpperCase()),
  addEventListener: (ev, fn) => {
    if (ev === "DOMContentLoaded") {
      domReady = fn;
      return;
    }
    const arr = docListeners.get(ev) || [];
    arr.push(fn);
    docListeners.set(ev, arr);
  },
};

globalThis.fetch = async (url) => {
  fetchUrls.push(String(url));
  if (url.includes("/api/status")) return { ok: true, status: 200, json: async () => statusData };
  if (url.includes("/api/filtros")) return { ok: true, status: 200, json: async () => filtrosData };
  if (url.includes("/api/governanca")) return { ok: true, status: 200, json: async () => govData };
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
};

const flush = () => new Promise((r) => setTimeout(r, 40));

await import(pathToFileURL(jsPath).href);
await Promise.resolve(domReady());
await flush();

const fetchesAntesAbrir = fetchUrls.filter((u) => u.includes("/api/governanca")).length;
await elements["tab-governanca"].dispatch("click");
await flush();

const inicial = {
  fetchesAntesAbrir,
  fetchesAposAbrir: fetchUrls.filter((u) => u.includes("/api/governanca")).length,
  conteudoHidden: elements["governanca-conteudo"]?.hidden ?? null,
  qtdChecksLgpd: elements["lista-gov-lgpd"]?.children?.length ?? 0,
  qtdTabelas: elements["tbody-gov-tabelas"]?.children?.length ?? 0,
  qtdServicos: elements["tbody-gov-servicos"]?.children?.length ?? 0,
  qtdInvariantes: elements["tbody-gov-invariantes"]?.children?.length ?? 0,
  faturasTotal: elements["kpi-gov-faturas-total"]?.textContent ?? "",
  faturasAviso: elements["gov-faturas-aviso"]?.textContent ?? "",
  qtdFaturasStatus: elements["tbody-gov-faturas-status"]?.children?.length ?? 0,
  qtdSqlOptions: elements["select-gov-sql"]?.children?.length ?? 0,
  sqlInicial: elements["governanca-sql-codigo"]?.textContent ?? "",
};

// Seleciona o último arquivo SQL (11_historico_cargas.sql)
const ultimaOpcao = elements["select-gov-sql"]?.children?.at(-1);
elements["select-gov-sql"].value = ultimaOpcao?.value || "";
await elements["select-gov-sql"].dispatch("change");
await flush();
const sqlAposTroca = elements["governanca-sql-codigo"]?.textContent ?? "";

// Aciona botão copiar (sucesso)
const clickHandlers = docListeners.get("click") || [];
for (const fn of clickHandlers) {
  await fn({ defaultPrevented: false, target: elements["btn-governanca-copiar-sql"] });
}
await flush();
const copyOkStatus = elements["governanca-copy-status"]?.textContent ?? "";
const copyOkDisabled = elements["btn-governanca-copiar-sql"]?.disabled ?? false;

// Aciona botão copiar (falha de permissão)
shouldFailCopy = true;
for (const fn of clickHandlers) {
  await fn({ defaultPrevented: false, target: elements["btn-governanca-copiar-sql"] });
}
await flush();
const copyErrStatus = elements["governanca-copy-status"]?.textContent ?? "";
const copyErrDisabled = elements["btn-governanca-copiar-sql"]?.disabled ?? false;

process.stdout.write(JSON.stringify({
  consoleErrors,
  inicial,
  sqlAposTroca,
  copiedTexts,
  copyOkStatus,
  copyOkDisabled,
  copyErrStatus,
  copyErrDisabled,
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
            json.dumps(governanca_payload),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node falhou: {proc.stderr}"
    resultado: dict[str, object] = json.loads(proc.stdout)
    return resultado


def test_frontend_governanca_module_renders_real_payloads_and_copies_sql(
    db_settings: Settings,
) -> None:
    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    status_data = client.get("/api/status").json()
    filtros_data = client.get("/api/filtros").json()
    gov_data = client.get("/api/governanca").json()

    res = _executar_modulo_governanca(status_data, filtros_data, gov_data)
    assert res["consoleErrors"] == []

    inicial = res["inicial"]
    assert isinstance(inicial, dict)
    assert inicial["fetchesAntesAbrir"] == 0
    assert inicial["fetchesAposAbrir"] == 1
    assert inicial["conteudoHidden"] is False
    assert inicial["qtdChecksLgpd"] == 5
    assert inicial["qtdTabelas"] == 10
    assert inicial["qtdServicos"] == 5
    assert inicial["qtdInvariantes"] == 7
    assert inicial["faturasTotal"] != "—"
    assert "PRD" in str(inicial["faturasAviso"])
    assert inicial["qtdFaturasStatus"] == 3
    assert inicial["qtdSqlOptions"] == 11
    assert "01_os_no_prazo_mensal" in (
        KPI_SQL_DIR / "01_os_no_prazo_mensal.sql"
    ).name
    assert str(inicial["sqlInicial"]).strip() == (
        KPI_SQL_DIR / "01_os_no_prazo_mensal.sql"
    ).read_text(encoding="utf-8").strip()

    sql_11 = (KPI_SQL_DIR / "11_historico_cargas.sql").read_text(encoding="utf-8").strip()
    assert str(res["sqlAposTroca"]).strip() == sql_11
    assert res["copiedTexts"] == [sql_11]
    assert "SQL copiado" in str(res["copyOkStatus"])
    assert res["copyOkDisabled"] is False
    assert "Falha ao copiar" in str(res["copyErrStatus"])
    assert res["copyErrDisabled"] is False
