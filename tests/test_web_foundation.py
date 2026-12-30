import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from saneamento.config import Settings, WebSettings, load_web_settings
from saneamento.pipeline import executar_carga
from saneamento.security import provisionar_pbi_reader
from saneamento.web import create_app
from saneamento.web.db import open_reader_connection
from tests.helpers import falha_injetada_rejeitados

LOAD_DATE = date(2026, 12, 29)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL_PATH = PROJECT_ROOT / "sql" / "001_schema.sql"
WEB_SRC_DIR = PROJECT_ROOT / "src" / "saneamento" / "web"

VARS_CONFIG_WEB = (
    "WEB_HOST",
    "WEB_PORT",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "PBI_READER_USER",
    "PBI_READER_PASSWORD",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "HMAC_SECRET_KEY",
    "RAW_DIR",
)


def _limpar_env_web(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in VARS_CONFIG_WEB:
        monkeypatch.delenv(var, raising=False)


def test_load_web_settings_uses_defaults_without_admin_or_hmac_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _limpar_env_web(monkeypatch)

    web = load_web_settings(carregar_dotenv=False)

    assert isinstance(web, WebSettings)
    assert web.web_host == "127.0.0.1"
    assert web.web_port == 8000
    assert web.postgres_host == "localhost"
    assert web.postgres_port == 5433
    assert web.postgres_db == "saneamento"
    assert web.pbi_reader_user == "pbi_reader"
    assert web.pbi_reader_password == "pbi_reader_dev"
    assert "user=pbi_reader" in web.pbi_reader_dsn
    assert not hasattr(web, "dsn")
    assert not hasattr(web, "postgres_user")
    assert not hasattr(web, "postgres_password")
    assert not hasattr(web, "hmac_secret_key")
    assert not hasattr(web, "raw_dir")


def test_load_web_settings_respects_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _limpar_env_web(monkeypatch)
    monkeypatch.setenv("WEB_HOST", "127.0.0.2")
    monkeypatch.setenv("WEB_PORT", "8123")
    monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setenv("POSTGRES_PORT", "5544")
    monkeypatch.setenv("POSTGRES_DB", "saneamento_web")
    monkeypatch.setenv("PBI_READER_USER", "leitor_bi")
    monkeypatch.setenv("PBI_READER_PASSWORD", "senha_leitor")

    web = load_web_settings(carregar_dotenv=False)

    assert web.web_host == "127.0.0.2"
    assert web.web_port == 8123
    assert web.postgres_host == "127.0.0.1"
    assert web.postgres_port == 5544
    assert web.postgres_db == "saneamento_web"
    assert web.pbi_reader_user == "leitor_bi"
    assert web.pbi_reader_password == "senha_leitor"


@pytest.mark.parametrize(
    ("var_name", "valor", "mensagem"),
    [
        ("WEB_HOST", "   ", "WEB_HOST"),
        ("PBI_READER_USER", "", "PBI_READER_USER"),
        ("PBI_READER_PASSWORD", "   ", "PBI_READER_PASSWORD"),
        ("WEB_PORT", "abc", "WEB_PORT"),
        ("WEB_PORT", "0", "WEB_PORT"),
        ("WEB_PORT", "65536", "WEB_PORT"),
    ],
)
def test_load_web_settings_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    var_name: str,
    valor: str,
    mensagem: str,
) -> None:
    _limpar_env_web(monkeypatch)
    monkeypatch.setenv(var_name, valor)

    with pytest.raises(ValueError, match=mensagem):
        load_web_settings(carregar_dotenv=False)


def _inicializar_schema_vazio(db_settings: Settings) -> None:
    schema_sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    with psycopg.connect(db_settings.dsn, autocommit=True) as conn:
        conn.execute(schema_sql)
    provisionar_pbi_reader(db_settings)


def test_api_handles_uninitialized_database_gracefully(db_settings: Settings) -> None:
    client = TestClient(create_app(db_settings.to_web_settings()))

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["pronto"] is False
    assert status_data["estado"] == "nao_inicializado"
    assert status_data["comando_sugerido"] == "make run"
    assert status_data["ultima_carga_sucesso"] is None
    assert "make run" in status_data["mensagem"]

    filtros_resp = client.get("/api/filtros")
    assert filtros_resp.status_code == 200
    filtros_data = filtros_resp.json()
    assert filtros_data["pronto"] is False
    assert filtros_data["estado"] == "nao_inicializado"
    assert filtros_data["comando_sugerido"] == "make run"
    assert filtros_data["bairros"] == []


def test_api_handles_missing_reader_role_without_leaking_password(
    db_settings: Settings,
) -> None:
    segredo = "senha-super-secreta-nao-vazar"
    web_settings = WebSettings(
        postgres_host=db_settings.postgres_host,
        postgres_port=db_settings.postgres_port,
        postgres_db=db_settings.postgres_db,
        pbi_reader_user="role_inexistente_teste",
        pbi_reader_password=segredo,
    )
    client = TestClient(create_app(web_settings))

    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pronto"] is False
    assert data["estado"] == "nao_inicializado"
    assert data["comando_sugerido"] == "make run"
    assert segredo not in resp.text


def test_api_handles_initialized_database_with_no_loads(db_settings: Settings) -> None:
    _inicializar_schema_vazio(db_settings)
    client = TestClient(create_app(db_settings.to_web_settings()))

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["pronto"] is False
    assert status_data["estado"] == "sem_carga"
    assert status_data["ultima_carga_sucesso"] is None
    assert status_data["ultima_carga_geral"] is None
    assert status_data["alerta_ultima_carga_falhou"] is False
    assert status_data["comando_sugerido"] == "make run"

    filtros_resp = client.get("/api/filtros")
    assert filtros_resp.status_code == 200
    filtros_data = filtros_resp.json()
    assert filtros_data["pronto"] is False
    assert filtros_data["estado"] == "sem_carga"
    assert filtros_data["comando_sugerido"] == "make run"
    assert filtros_data["bairros"] == []
    assert filtros_data["servicos"] == []


def test_api_handles_database_with_only_failed_load(db_settings: Settings) -> None:
    _inicializar_schema_vazio(db_settings)
    with psycopg.connect(db_settings.dsn, autocommit=True) as conn:
        conn.execute(
            """
            INSERT INTO quality.log_cargas (data_carga, finalizada_em, status, mensagem_erro)
            VALUES (%s, NOW(), 'falha', 'erro simulado inicial')
            """,
            (date(2026, 12, 29),),
        )

    client = TestClient(create_app(db_settings.to_web_settings()))
    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pronto"] is False
    assert data["estado"] == "sem_carga"
    assert data["ultima_carga_sucesso"] is None
    assert data["ultima_carga_geral"]["status"] == "falha"
    assert data["ultima_carga_geral"]["mensagem_erro"] == "erro simulado inicial"
    assert data["alerta_ultima_carga_falhou"] is True
    assert data["comando_sugerido"] == "make run"


def test_api_handles_unreachable_database_without_leaking_password() -> None:
    segredo = "senha-secreta-porta-fechada"
    web_settings = WebSettings(
        postgres_host="127.0.0.1",
        postgres_port=1,
        postgres_db="saneamento_inexistente",
        pbi_reader_user="pbi_reader",
        pbi_reader_password=segredo,
    )
    client = TestClient(create_app(web_settings))

    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pronto"] is False
    assert data["estado"] == "banco_indisponivel"
    assert data["comando_sugerido"] == "make run"
    assert segredo not in resp.text


def test_api_status_and_filtros_with_populated_database(db_settings: Settings) -> None:
    resultado = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    client = TestClient(create_app(db_settings.to_web_settings()))

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["pronto"] is True
    assert status_data["estado"] == "pronto"
    assert status_data["data_referencia_padrao"] == LOAD_DATE.isoformat()
    assert status_data["alerta_ultima_carga_falhou"] is False
    assert status_data["mensagem"] is None
    assert status_data["comando_sugerido"] is None

    ultima = status_data["ultima_carga_sucesso"]
    assert ultima["carga_id"] == resultado.carga_id
    assert ultima["data_carga"] == LOAD_DATE.isoformat()
    assert ultima["status"] == "sucesso"
    assert ultima["total_recebidos"] == resultado.total_recebidos
    assert ultima["total_aceitos"] == resultado.total_aceitos
    assert ultima["total_rejeitados"] == resultado.total_rejeitados
    expected_taxa = round(100.0 * resultado.total_rejeitados / resultado.total_recebidos, 2)
    assert ultima["taxa_rejeicao_pct"] == expected_taxa
    assert status_data["ultima_carga_geral"]["carga_id"] == resultado.carga_id
    assert status_data["ultima_carga_geral"]["status"] == "sucesso"

    filtros_resp = client.get("/api/filtros")
    assert filtros_resp.status_code == 200
    filtros_data = filtros_resp.json()
    assert filtros_data["pronto"] is True
    assert filtros_data["estado"] == "pronto"
    assert filtros_data["data_referencia_padrao"] == LOAD_DATE.isoformat()
    assert len(filtros_data["bairros"]) == 12
    assert set(filtros_data["categorias"]) == {"residencial", "comercial", "industrial", "publico"}
    assert len(filtros_data["servicos"]) >= 5
    for servico in filtros_data["servicos"]:
        assert servico["servico_id"]
        assert servico["nome"]
        assert servico["prazo_horas"] > 0
    assert set(filtros_data["tipos_chamado"]) == {"informação", "reclamação", "solicitação"}
    assert set(filtros_data["fontes"]) == {
        "chamados",
        "chuva",
        "faturas",
        "imoveis",
        "ordens_servico",
        "servicos",
    }
    assert set(filtros_data["motivos_rejeicao"]) == {
        "campo_obrigatorio",
        "chave_inexistente",
        "data_incoerente",
        "duplicado",
    }
    periodo = filtros_data["periodo"]
    assert periodo["data_min"] is not None
    assert periodo["data_max"] is not None
    assert periodo["data_min"] <= periodo["data_max"]
    assert len(periodo["meses"]) > 0


def test_api_status_preserves_last_successful_load_after_failure(db_settings: Settings) -> None:
    first = executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)

    with (
        falha_injetada_rejeitados(db_settings, "chuva", "falha simulada apos sucesso"),
        pytest.raises(psycopg.errors.RaiseException, match="falha simulada"),
    ):
        executar_carga(db_settings, data_carga=LOAD_DATE, seed=99)

    client = TestClient(create_app(db_settings.to_web_settings()))
    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pronto"] is True
    assert data["estado"] == "pronto"
    assert data["alerta_ultima_carga_falhou"] is True
    assert data["ultima_carga_sucesso"]["carga_id"] == first.carga_id
    assert data["ultima_carga_sucesso"]["status"] == "sucesso"
    assert data["ultima_carga_geral"]["carga_id"] == first.carga_id + 1
    assert data["ultima_carga_geral"]["status"] == "falha"
    assert "falha simulada apos sucesso" in data["ultima_carga_geral"]["mensagem_erro"]


def test_index_and_static_assets_are_100_percent_offline() -> None:
    client = TestClient(create_app(load_web_settings(carregar_dotenv=False)))

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert 'lang="pt-BR"' in html
    for label in (
        "Gerencial",
        "Operacional",
        "Qualidade",
        "Verificação &amp; Governança",
        "Atualizar dados",
        "/static/vendor/chart.umd.min.js",
        "/static/app.css",
        '<script type="module" src="/static/js/app.js"></script>',
    ):
        assert label in html

    assert re.search(r'\b(?:src|href)\s*=\s*["\']https?://', html, flags=re.IGNORECASE) is None

    chart_resp = client.get("/static/vendor/chart.umd.min.js")
    assert chart_resp.status_code == 200
    assert len(chart_resp.content) > 50_000
    assert "Chart" in chart_resp.text

    css_resp = client.get("/static/app.css")
    assert css_resp.status_code == 200
    assert "@layer" in css_resp.text

    hidden_panel_match = re.search(
        r'\.tabpanels-stack\s*>\s*\[role="tabpanel"\]\[hidden\]\s*\{([^}]*)\}',
        css_resp.text,
    )
    assert hidden_panel_match is not None
    hidden_panel_block = hidden_panel_match.group(1)
    assert "pointer-events: none" in hidden_panel_block
    assert "align-self: start" in hidden_panel_block
    assert "display: none" not in hidden_panel_block
    assert "visibility: hidden" not in hidden_panel_block

    active_panel_match = re.search(
        r'\.tabpanels-stack\s*>\s*\[role="tabpanel"\]:not\(\[hidden\]\)\s*\{([^}]*)\}',
        css_resp.text,
    )
    assert active_panel_match is not None
    active_panel_block = active_panel_match.group(1)
    assert "position: relative" in active_panel_block
    assert "z-index: 1" in active_panel_block

    for modulo in (
        "app.js",
        "gerencial.js",
        "state.js",
        "formatters.js",
        "ui.js",
        "views/operacional.js",
        "views/qualidade.js",
        "views/governanca.js",
    ):
        mod_resp = client.get(f"/static/js/{modulo}")
        assert mod_resp.status_code == 200, f"Módulo ausente: /static/js/{modulo}"

    app_js_resp = client.get("/static/js/app.js")
    assert "/api/status" in app_js_resp.text
    assert "/api/filtros" in app_js_resp.text
    assert not (WEB_SRC_DIR / "static" / "app.js").exists()


def test_web_reader_connection_is_strictly_read_only_pbi_reader(db_settings: Settings) -> None:
    _inicializar_schema_vazio(db_settings)
    web_settings = db_settings.to_web_settings()

    with open_reader_connection(web_settings) as conn:
        user_row = conn.execute("SELECT current_user").fetchone()
        assert user_row == (db_settings.pbi_reader_user,)

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT COUNT(*) FROM staging.imoveis")
        conn.rollback()

        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute(
                "INSERT INTO dw.dim_servico (servico_id, nome, prazo_horas) VALUES ('X', 'X', 1)"
            )
        conn.rollback()


def test_web_backend_modules_have_no_forbidden_admin_or_staging_references() -> None:
    py_files = sorted(WEB_SRC_DIR.glob("*.py"))
    assert len(py_files) >= 4
    padroes_sempre_proibidos = (
        r"\bstaging\.",
        r"\b(?:from|join|into|update|table)\s+staging\b",
        r"raw/",
        r"\bpostgres_user\b",
        r"\bpostgres_password\b",
        r"\bhmac_secret_key\b",
        r"(?<!pbi_reader)\.dsn\b",
    )
    for path in py_files:
        conteudo = path.read_text(encoding="utf-8")
        for padrao in padroes_sempre_proibidos:
            assert re.search(padrao, conteudo, flags=re.IGNORECASE) is None, (
                f"Referência proibida ({padrao}) encontrada em {path}"
            )
        if path.name != "governanca.py":
            assert re.search(r"\bstaging\b", conteudo, flags=re.IGNORECASE) is None, (
                f"Referência proibida (staging) encontrada em {path}"
            )


def test_web_docs_and_config_contracts() -> None:
    env_example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "WEB_HOST=127.0.0.1" in env_example
    assert "WEB_PORT=8000" in env_example

    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^web:\s*db-up$", makefile, flags=re.MULTILINE) is not None
    assert "uv run python -m saneamento.web" in makefile

    glossary = (PROJECT_ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    for termo in ("**Carga**", "**Fonte**", "**Registro Rejeitado**", "**Data de Referência**"):
        assert termo in glossary

    adr_0003 = (PROJECT_ROOT / "docs" / "adr" / "0003-app-web-complementar.md").read_text(
        encoding="utf-8"
    )
    assert "pbi_reader" in adr_0003
    assert "FastAPI" in adr_0003
    assert "Chart.js" in adr_0003


def _executar_app_js_com_payloads(
    status_payload: dict[str, object],
    filtros_payload: dict[str, object],
) -> dict[str, object]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node não instalado no ambiente")

    html = (WEB_SRC_DIR / "static" / "index.html").read_text(encoding="utf-8")
    js_path = WEB_SRC_DIR / "static" / "js" / "app.js"
    ids = re.findall(r'\bid="([^"]+)"', html)

    harness = """
import { pathToFileURL } from "node:url";

const [jsPath, idsJson, statusJson, filtrosJson] = process.argv.slice(1);
const ids = JSON.parse(idsJson);
const statusData = JSON.parse(statusJson);
const filtrosData = JSON.parse(filtrosJson);
const elements = {};
for (const id of ids) {
  elements[id] = {
    id,
    dataset: {},
    textContent: "",
    innerHTML: "",
    value: "",
    min: "",
    max: "",
    hidden: false,
    disabled: false,
    children: [],
    appendChild(child) { this.children.push(child); return child; },
    replaceChildren(...items) { this.children = items; },
    setAttribute(k, v) { this[k] = String(v); },
    removeAttribute(k) { delete this[k]; },
    addEventListener() {},
    scrollIntoView() {},
    focus() {},
    getContext() { return {}; },
  };
}
let domReady = null;
const consoleErrors = [];
const emptyGerencial = {
  pronto: false,
  estado: "sem_carga",
  data_referencia_padrao: null,
  mensagem: null,
  comando_sugerido: "make run",
  filtros_aplicados: {},
  kpis: null,
  series: {
    os_no_prazo_mensal: [],
    tempo_medio_por_servico: [],
    reclamacoes_por_bairro: [],
    backlog_composicao: null,
  },
};
const windowObj = {
  Chart: Object.assign(function() { this.destroy = () => {}; }, { version: "4.4.7" }),
  location: { pathname: "/", search: "", hash: "" },
  history: { replaceState() {} },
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
  querySelectorAll: () => [],
  createElement: (tag) => ({
    tagName: tag.toUpperCase(),
    value: "",
    textContent: "",
    dataset: {},
    children: [],
    setAttribute() {},
    appendChild(child) { this.children.push(child); return child; },
  }),
  addEventListener: (ev, fn) => { if (ev === "DOMContentLoaded") domReady = fn; },
};
globalThis.fetch = async (url) => ({
  ok: true,
  status: 200,
  json: async () => {
    if (url.includes("/api/status")) return statusData;
    if (url.includes("/api/filtros")) return filtrosData;
    return emptyGerencial;
  },
});

await import(pathToFileURL(jsPath).href);
await Promise.resolve(domReady());
await new Promise((r) => setTimeout(r, 25));
process.stdout.write(JSON.stringify({
  consoleErrors,
  estadoPill: elements["status-carga"].dataset.estado || null,
  textoPill: elements["status-carga-texto"].textContent,
  bannerHidden: elements["banner-estado"].hidden,
  bannerTitulo: elements["banner-estado-titulo"].textContent,
  bannerComando: elements["banner-estado-comando"].textContent,
  stripHidden: elements["resumo-filtros"].hidden,
  metaDataRef: elements["meta-data-referencia"].textContent,
  metaBairros: elements["meta-bairros"].textContent,
  metaServicos: elements["meta-servicos"].textContent,
  metaFontes: elements["meta-fontes"].textContent,
  metaTiposChamado: elements["meta-tipos-chamado"].textContent,
  metaMotivosRejeicao: elements["meta-motivos-rejeicao"].textContent,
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
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node falhou: {proc.stderr}"
    resultado: dict[str, object] = json.loads(proc.stdout)
    return resultado


def test_frontend_app_js_renders_populated_and_empty_states_without_errors(
    db_settings: Settings,
) -> None:
    empty_client = TestClient(create_app(db_settings.to_web_settings()))
    empty_state = _executar_app_js_com_payloads(
        empty_client.get("/api/status").json(),
        empty_client.get("/api/filtros").json(),
    )
    assert empty_state["consoleErrors"] == []
    assert empty_state["estadoPill"] == "nao_inicializado"
    assert empty_state["bannerHidden"] is False
    assert empty_state["bannerComando"] == "make run"
    assert empty_state["stripHidden"] is True

    executar_carga(db_settings, data_carga=LOAD_DATE, seed=42)
    pop_client = TestClient(create_app(db_settings.to_web_settings()))
    pop_state = _executar_app_js_com_payloads(
        pop_client.get("/api/status").json(),
        pop_client.get("/api/filtros").json(),
    )
    assert pop_state["consoleErrors"] == []
    assert pop_state["estadoPill"] == "pronto"
    texto_pill = str(pop_state["textoPill"])
    assert "Carga #" in texto_pill
    assert "rejeitados" in texto_pill
    assert pop_state["bannerHidden"] is True
    assert pop_state["stripHidden"] is False
    assert pop_state["metaDataRef"] == "29/12/2026"
    assert "12" in str(pop_state["metaBairros"])
    assert pop_state["metaServicos"]
    assert "6" in str(pop_state["metaFontes"])
    assert "reclamação" in str(pop_state["metaTiposChamado"])
    assert "4" in str(pop_state["metaMotivosRejeicao"])
