from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

EstadoBanco = Literal["pronto", "sem_carga", "nao_inicializado", "banco_indisponivel"]
StatusCarga = Literal["em_andamento", "sucesso", "falha"]


class RespostaBase(BaseModel):
    pronto: bool
    estado: EstadoBanco
    data_referencia_padrao: date | None
    mensagem: str | None
    comando_sugerido: str | None


class ResumoCargaSucesso(BaseModel):
    carga_id: int
    data_carga: date
    iniciada_em: datetime
    finalizada_em: datetime | None
    status: Literal["sucesso"]
    total_recebidos: int
    total_aceitos: int
    total_rejeitados: int
    taxa_rejeicao_pct: float | None


class ResumoCargaGeral(BaseModel):
    carga_id: int
    data_carga: date
    iniciada_em: datetime
    finalizada_em: datetime | None
    status: StatusCarga
    mensagem_erro: str | None


class StatusResponse(RespostaBase):
    ultima_carga_sucesso: ResumoCargaSucesso | None
    ultima_carga_geral: ResumoCargaGeral | None
    alerta_ultima_carga_falhou: bool


class ServicoFiltro(BaseModel):
    servico_id: str
    nome: str
    prazo_horas: int


class PeriodoFiltro(BaseModel):
    data_min: date | None
    data_max: date | None
    meses: list[str]


class FiltrosResponse(RespostaBase):
    periodo: PeriodoFiltro
    bairros: list[str]
    categorias: list[str]
    servicos: list[ServicoFiltro]
    tipos_chamado: list[str]
    fontes: list[str]
    motivos_rejeicao: list[str]


class FiltrosGerencialAplicados(BaseModel):
    data_inicio: date | None = None
    data_fim: date | None = None
    bairro: str | None = None
    categoria: str | None = None
    servico_id: str | None = None


class KpiOsNoPrazo(BaseModel):
    os_concluidas: int
    os_no_prazo: int
    os_fora_prazo: int
    pct_no_prazo: float | None


class KpiTempoMedioAtendimento(BaseModel):
    os_concluidas: int
    tempo_medio_horas: float | None


class KpiBacklog(BaseModel):
    data_referencia: date
    total_backlog: int
    abertas: int
    em_andamento: int


class KpiReincidencia(BaseModel):
    os_nao_canceladas: int
    os_reincidentes: int
    pct_reincidencia: float | None


class KpiReclamacoesPorMilImoveis(BaseModel):
    reclamacoes: int
    imoveis_ativos: int
    imoveis_totais: int
    reclamacoes_por_mil_imoveis: float | None


class GerencialKpis(BaseModel):
    os_no_prazo: KpiOsNoPrazo
    tempo_medio_atendimento: KpiTempoMedioAtendimento
    backlog: KpiBacklog
    reincidencia: KpiReincidencia
    reclamacoes_por_mil_imoveis: KpiReclamacoesPorMilImoveis


class OsNoPrazoMensalItem(BaseModel):
    ano_mes: str
    os_concluidas: int
    os_no_prazo: int
    os_fora_prazo: int
    pct_no_prazo: float | None


class TempoMedioServicoItem(BaseModel):
    servico_id: str
    servico_nome: str
    prazo_horas: int
    os_concluidas: int
    tempo_medio_horas: float | None


class ReclamacoesPorBairroItem(BaseModel):
    bairro: str
    reclamacoes: int
    imoveis_ativos: int
    imoveis_totais: int
    reclamacoes_por_mil_imoveis: float | None


class GerencialSeries(BaseModel):
    os_no_prazo_mensal: list[OsNoPrazoMensalItem]
    tempo_medio_por_servico: list[TempoMedioServicoItem]
    reclamacoes_por_bairro: list[ReclamacoesPorBairroItem]
    backlog_composicao: KpiBacklog | None


class GerencialResponse(RespostaBase):
    filtros_aplicados: FiltrosGerencialAplicados
    kpis: GerencialKpis | None
    series: GerencialSeries


TipoChamadoFiltro = Literal["reclamação", "solicitação", "informação", "todos"]


class FiltrosOperacionalAplicados(BaseModel):
    data_inicio: date | None = None
    data_fim: date | None = None
    bairro: str | None = None
    servico_id: str | None = None
    tipo_chamado: TipoChamadoFiltro = "reclamação"
    busca: str | None = None
    pagina: int = 1
    tamanho_pagina: int = 20


class KpiVazamentosEntupimentos(BaseModel):
    vazamentos: int
    entupimentos: int
    total_ocorrencias: int


class KpiOsReincidentes(BaseModel):
    total_reincidencias: int
    imoveis_afetados: int


class KpiChamadosOperacional(BaseModel):
    tipo_filtro: TipoChamadoFiltro
    total_chamados: int
    dias_com_chamados: int


class KpiPrecipitacao(BaseModel):
    precipitacao_total_mm: float
    dias_com_chuva: int
    dias_medidos: int


class OperacionalKpis(BaseModel):
    vazamentos_entupimentos: KpiVazamentosEntupimentos
    os_reincidentes: KpiOsReincidentes
    chamados: KpiChamadosOperacional
    precipitacao: KpiPrecipitacao


class VazamentosEntupimentosBairroItem(BaseModel):
    bairro: str
    vazamentos: int
    entupimentos: int
    total_ocorrencias: int


class ChamadosVsChuvaItem(BaseModel):
    data: date
    ano_mes: str
    precipitacao_mm: float | None
    chuva_mm: float | None
    horas_precipitacao: float | None
    tipo_filtro: TipoChamadoFiltro
    qtd_chamados: int


class ImovelReincidenciaItem(BaseModel):
    imovel_id: str
    bairro: str
    categoria: str
    status_imovel: str
    servico_id: str
    servico_nome: str
    qtd_reincidencias: int
    primeira_reincidencia: date
    ultima_reincidencia: date


class ImoveisReincidenciaPaginado(BaseModel):
    itens: list[ImovelReincidenciaItem]
    total_itens: int
    total_sem_busca: int
    pagina: int
    tamanho_pagina: int
    total_paginas: int


class OperacionalSeries(BaseModel):
    vazamentos_entupimentos_bairro: list[VazamentosEntupimentosBairroItem]
    chamados_vs_chuva: list[ChamadosVsChuvaItem]
    imoveis_reincidencia: ImoveisReincidenciaPaginado


class OperacionalResponse(RespostaBase):
    filtros_aplicados: FiltrosOperacionalAplicados
    kpis: OperacionalKpis | None
    series: OperacionalSeries


class FiltrosQualidadeAplicados(BaseModel):
    fonte: str | None = None
    motivo: str | None = None
    busca: str | None = None
    pagina: int = 1
    tamanho_pagina: int = 20


class QualidadeKpis(BaseModel):
    carga_id: int
    recebidos: int
    aceitos: int
    rejeitados: int
    taxa_rejeicao_pct: float | None


class TaxaRejeicaoFonteItem(BaseModel):
    carga_id: int
    fonte: str
    recebidos: int
    aceitos: int
    rejeitados: int
    taxa_rejeicao_pct: float | None


class RejeitadosPorMotivoItem(BaseModel):
    motivo: str
    quantidade: int


class RegistroRejeitadoItem(BaseModel):
    carga_id: int
    data_carga: date
    fonte: str
    registro_identificador: str
    motivo: str
    detalhe: str
    registrado_em: datetime


class RegistrosRejeitadosPaginado(BaseModel):
    itens: list[RegistroRejeitadoItem]
    total_itens: int
    total_sem_busca: int
    pagina: int
    tamanho_pagina: int
    total_paginas: int


class HistoricoCargaItem(BaseModel):
    carga_id: int
    data_carga: date
    status: StatusCarga
    iniciada_em: datetime
    finalizada_em: datetime | None
    duracao_segundos: float | None
    qtd_fontes: int
    total_recebidos: int
    total_aceitos: int
    total_rejeitados: int
    taxa_rejeicao_pct: float | None
    mensagem_erro: str | None


class QualidadeResponse(RespostaBase):
    ultima_carga_sucesso: ResumoCargaSucesso | None
    ultima_carga_geral: ResumoCargaGeral | None
    alerta_ultima_carga_falhou: bool
    filtros_aplicados: FiltrosQualidadeAplicados
    kpis: QualidadeKpis | None
    taxa_rejeicao_por_fonte: list[TaxaRejeicaoFonteItem]
    rejeitados_por_motivo: list[RejeitadosPorMotivoItem]
    rejeitados: RegistrosRejeitadosPaginado
    historico_cargas: list[HistoricoCargaItem]


class CheckAuditoriaLgpd(BaseModel):
    codigo: str
    titulo: str
    aprovado: bool
    detalhe: str


class AuditoriaLgpdBloco(BaseModel):
    usuario_conectado: str
    todas_aprovadas: bool
    checks: list[CheckAuditoriaLgpd]


class ContagemTabelaItem(BaseModel):
    schema_nome: str
    tabela: str
    registros: int


class IntervaloDimData(BaseModel):
    data_min: date | None
    data_max: date | None
    total_dias: int
    total_meses: int


class DistribuicaoStatusImovel(BaseModel):
    status: str
    quantidade: int


class InvarianteFonteItem(BaseModel):
    fonte: str
    recebidos: int
    aceitos: int
    rejeitados: int
    invariante_ok: bool


class SaudeDwBloco(BaseModel):
    contagens_tabelas: list[ContagemTabelaItem]
    dim_data: IntervaloDimData
    distribuicao_imoveis: list[DistribuicaoStatusImovel]
    servicos: list[ServicoFiltro]
    invariantes_fontes: list[InvarianteFonteItem]
    todas_invariantes_ok: bool


class FaturaPorStatusItem(BaseModel):
    status_pagamento: str
    quantidade: int
    volume_total_m3: float
    valor_total: float


class EvidenciaFaturasBloco(BaseModel):
    fora_dos_kpis_prd: bool
    aviso: str
    total_faturas: int
    mes_min: date | None
    mes_max: date | None
    meses_cobertos: int
    por_status_pagamento: list[FaturaPorStatusItem]


class ConsultaSqlKpiItem(BaseModel):
    arquivo: str
    titulo: str
    sql: str


class GovernancaResponse(RespostaBase):
    auditoria_lgpd: AuditoriaLgpdBloco | None
    saude_dw: SaudeDwBloco | None
    evidencia_faturas: EvidenciaFaturasBloco | None
    consultas_sql: list[ConsultaSqlKpiItem]
