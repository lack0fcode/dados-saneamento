from decimal import ROUND_HALF_UP, Decimal

import psycopg

from saneamento.config import WebSettings
from saneamento.web.db import (
    COMANDO_CARGA,
    MENSAGEM_SEM_CARGA,
    as_date,
    as_int,
    as_optional_float,
    buscar_ultima_carga_sucesso,
    classificar_erro_banco,
    open_reader_connection,
)
from saneamento.web.kpi_runner import configurar_parametros_kpi, executar_sql_kpi
from saneamento.web.schemas import (
    EstadoBanco,
    FiltrosGerencialAplicados,
    GerencialKpis,
    GerencialResponse,
    GerencialSeries,
    KpiBacklog,
    KpiOsNoPrazo,
    KpiReclamacoesPorMilImoveis,
    KpiReincidencia,
    KpiTempoMedioAtendimento,
    OsNoPrazoMensalItem,
    ReclamacoesPorBairroItem,
    TempoMedioServicoItem,
)


def _arredondar_taxa(numerador: int, denominador: int, fator: int) -> float | None:
    if denominador <= 0:
        return None
    valor = (Decimal(numerador) * Decimal(fator)) / Decimal(denominador)
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _gerencial_indisponivel(
    estado: EstadoBanco,
    mensagem: str,
    filtros: FiltrosGerencialAplicados,
) -> GerencialResponse:
    return GerencialResponse(
        pronto=False,
        estado=estado,
        data_referencia_padrao=None,
        mensagem=mensagem,
        comando_sugerido=COMANDO_CARGA,
        filtros_aplicados=filtros,
        kpis=None,
        series=GerencialSeries(
            os_no_prazo_mensal=[],
            tempo_medio_por_servico=[],
            reclamacoes_por_bairro=[],
            backlog_composicao=None,
        ),
    )


def obter_dados_gerencial(
    settings: WebSettings,
    filtros: FiltrosGerencialAplicados,
) -> GerencialResponse:
    """Executa as consultas oficiais da visão Gerencial via pbi_reader em modo somente leitura."""
    try:
        with open_reader_connection(settings) as conn:
            ultima_sucesso = buscar_ultima_carga_sucesso(conn)
            if ultima_sucesso is None:
                return _gerencial_indisponivel("sem_carga", MENSAGEM_SEM_CARGA, filtros)

            parametros = {
                "saneamento.data_inicio": (
                    None if filtros.data_inicio is None else filtros.data_inicio.isoformat()
                ),
                "saneamento.data_fim": (
                    None if filtros.data_fim is None else filtros.data_fim.isoformat()
                ),
                "saneamento.bairro": filtros.bairro,
                "saneamento.categoria": filtros.categoria,
                "saneamento.servico_id": filtros.servico_id,
                "saneamento.incluir_consolidado": "true",
            }

            with conn.transaction():
                configurar_parametros_kpi(conn, parametros)
                rows_01 = executar_sql_kpi(conn, "01_os_no_prazo_mensal.sql")
                rows_02 = executar_sql_kpi(conn, "02_tempo_medio_atendimento_servico.sql")
                rows_03 = executar_sql_kpi(conn, "03_backlog_ordens_servico.sql")
                rows_04 = executar_sql_kpi(conn, "04_reincidencia.sql")
                rows_06 = executar_sql_kpi(conn, "06_reclamacoes_por_mil_imoveis.sql")
    except psycopg.Error as exc:
        estado, mensagem = classificar_erro_banco(exc)
        return _gerencial_indisponivel(estado, mensagem, filtros)

    os_no_prazo_mensal = [
        OsNoPrazoMensalItem(
            ano_mes=str(row[0]),
            os_concluidas=as_int(row[1]),
            os_no_prazo=as_int(row[2]),
            os_fora_prazo=as_int(row[3]),
            pct_no_prazo=as_optional_float(row[4]),
        )
        for row in rows_01
    ]
    total_concluidas = sum(item.os_concluidas for item in os_no_prazo_mensal)
    total_no_prazo = sum(item.os_no_prazo for item in os_no_prazo_mensal)
    total_fora_prazo = sum(item.os_fora_prazo for item in os_no_prazo_mensal)
    kpi_os_no_prazo = KpiOsNoPrazo(
        os_concluidas=total_concluidas,
        os_no_prazo=total_no_prazo,
        os_fora_prazo=total_fora_prazo,
        pct_no_prazo=_arredondar_taxa(total_no_prazo, total_concluidas, 100),
    )

    rows_02_servicos = [row for row in rows_02 if str(row[0]) != "consolidado"]
    tma_global_row = next((row for row in rows_02 if str(row[0]) == "consolidado"), None)

    tempo_medio_por_servico = [
        TempoMedioServicoItem(
            servico_id=str(row[0]),
            servico_nome=str(row[1]),
            prazo_horas=as_int(row[2]),
            os_concluidas=as_int(row[3]),
            tempo_medio_horas=as_optional_float(row[4]),
        )
        for row in rows_02_servicos
    ]
    kpi_tma = KpiTempoMedioAtendimento(
        os_concluidas=0 if tma_global_row is None else as_int(tma_global_row[3]),
        tempo_medio_horas=None if tma_global_row is None else as_optional_float(tma_global_row[4]),
    )

    if rows_03:
        b_data, b_total, b_abertas, b_em_andamento = rows_03[0]
        kpi_backlog = KpiBacklog(
            data_referencia=as_date(b_data, "data_referencia"),
            total_backlog=as_int(b_total),
            abertas=as_int(b_abertas),
            em_andamento=as_int(b_em_andamento),
        )
    else:
        kpi_backlog = KpiBacklog(
            data_referencia=ultima_sucesso.data_carga,
            total_backlog=0,
            abertas=0,
            em_andamento=0,
        )

    if rows_04:
        r_nao_canc, r_reinc, r_pct = rows_04[0]
        kpi_reincidencia = KpiReincidencia(
            os_nao_canceladas=as_int(r_nao_canc),
            os_reincidentes=as_int(r_reinc),
            pct_reincidencia=as_optional_float(r_pct),
        )
    else:
        kpi_reincidencia = KpiReincidencia(
            os_nao_canceladas=0,
            os_reincidentes=0,
            pct_reincidencia=None,
        )

    reclamacoes_por_bairro = [
        ReclamacoesPorBairroItem(
            bairro=str(row[0]),
            reclamacoes=as_int(row[1]),
            imoveis_ativos=as_int(row[2]),
            imoveis_totais=as_int(row[3]),
            reclamacoes_por_mil_imoveis=as_optional_float(row[4]),
        )
        for row in rows_06
    ]
    total_reclamacoes = sum(item.reclamacoes for item in reclamacoes_por_bairro)
    total_ativos = sum(item.imoveis_ativos for item in reclamacoes_por_bairro)
    total_imoveis = sum(item.imoveis_totais for item in reclamacoes_por_bairro)
    kpi_reclamacoes = KpiReclamacoesPorMilImoveis(
        reclamacoes=total_reclamacoes,
        imoveis_ativos=total_ativos,
        imoveis_totais=total_imoveis,
        reclamacoes_por_mil_imoveis=_arredondar_taxa(total_reclamacoes, total_ativos, 1000),
    )

    return GerencialResponse(
        pronto=True,
        estado="pronto",
        data_referencia_padrao=ultima_sucesso.data_carga,
        mensagem=None,
        comando_sugerido=None,
        filtros_aplicados=filtros,
        kpis=GerencialKpis(
            os_no_prazo=kpi_os_no_prazo,
            tempo_medio_atendimento=kpi_tma,
            backlog=kpi_backlog,
            reincidencia=kpi_reincidencia,
            reclamacoes_por_mil_imoveis=kpi_reclamacoes,
        ),
        series=GerencialSeries(
            os_no_prazo_mensal=os_no_prazo_mensal,
            tempo_medio_por_servico=tempo_medio_por_servico,
            reclamacoes_por_bairro=reclamacoes_por_bairro,
            backlog_composicao=kpi_backlog,
        ),
    )
