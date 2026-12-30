from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

EstadoBanco = Literal["pronto", "sem_carga", "nao_inicializado", "banco_indisponivel"]


class ResumoCargaSucesso(BaseModel):
    carga_id: int
    data_carga: date
    iniciada_em: datetime
    finalizada_em: datetime | None
    status: str
    total_recebidos: int
    total_aceitos: int
    total_rejeitados: int
    taxa_rejeicao_pct: float | None


class ResumoCargaGeral(BaseModel):
    carga_id: int
    data_carga: date
    iniciada_em: datetime
    finalizada_em: datetime | None
    status: str
    mensagem_erro: str | None


class StatusResponse(BaseModel):
    pronto: bool
    estado: EstadoBanco
    ultima_carga_sucesso: ResumoCargaSucesso | None
    ultima_carga_geral: ResumoCargaGeral | None
    alerta_ultima_carga_falhou: bool
    data_referencia_padrao: date | None
    mensagem: str | None
    comando_sugerido: str | None


class ServicoFiltro(BaseModel):
    servico_id: str
    nome: str
    prazo_horas: int


class PeriodoFiltro(BaseModel):
    data_min: date | None
    data_max: date | None
    meses: list[str]


class FiltrosResponse(BaseModel):
    pronto: bool
    estado: EstadoBanco
    data_referencia_padrao: date | None
    periodo: PeriodoFiltro
    bairros: list[str]
    categorias: list[str]
    servicos: list[ServicoFiltro]
    tipos_chamado: list[str]
    fontes: list[str]
    motivos_rejeicao: list[str]
    mensagem: str | None
    comando_sugerido: str | None
