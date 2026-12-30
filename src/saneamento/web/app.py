from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from saneamento.config import WebSettings, load_web_settings
from saneamento.web.db import obter_metadados_filtros, obter_status_cargas
from saneamento.web.gerencial import obter_dados_gerencial
from saneamento.web.schemas import (
    FiltrosGerencialAplicados,
    FiltrosResponse,
    GerencialResponse,
    StatusResponse,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _normalizar_filtro(valor: str | None) -> str | None:
    if valor is None:
        return None
    limpo = valor.strip()
    return limpo or None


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

    @app.get("/api/gerencial", response_model=GerencialResponse)
    def gerencial(
        data_inicio: Annotated[date | None, Query()] = None,
        data_fim: Annotated[date | None, Query()] = None,
        bairro: Annotated[str | None, Query()] = None,
        categoria: Annotated[str | None, Query()] = None,
        servico_id: Annotated[str | None, Query()] = None,
    ) -> GerencialResponse:
        if data_inicio is not None and data_fim is not None and data_inicio > data_fim:
            raise HTTPException(
                status_code=422,
                detail="data_inicio deve ser menor ou igual a data_fim.",
            )
        filtros_aplicados = FiltrosGerencialAplicados(
            data_inicio=data_inicio,
            data_fim=data_fim,
            bairro=_normalizar_filtro(bairro),
            categoria=_normalizar_filtro(categoria),
            servico_id=_normalizar_filtro(servico_id),
        )
        return obter_dados_gerencial(web_settings, filtros_aplicados)

    return app
