from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from saneamento.config import WebSettings, load_web_settings
from saneamento.web.db import obter_metadados_filtros, obter_status_cargas
from saneamento.web.schemas import FiltrosResponse, StatusResponse

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(settings: WebSettings | None = None) -> FastAPI:
    """Cria a aplicação FastAPI complementar somente leitura (pbi_reader)."""
    web_settings = settings if settings is not None else load_web_settings()
    app = FastAPI(
        title="Central de Dados de Esgoto e Atendimento",
        description=(
            "App web local complementar à especificação Power BI, "
            "conectado exclusivamente em modo somente leitura via pbi_reader."
        ),
        version="0.1.0",
    )
    app.state.web_settings = web_settings

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status", response_model=StatusResponse)
    def status() -> StatusResponse:
        return obter_status_cargas(web_settings)

    @app.get("/api/filtros", response_model=FiltrosResponse)
    def filtros() -> FiltrosResponse:
        return obter_metadados_filtros(web_settings)

    return app
