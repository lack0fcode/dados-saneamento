from decimal import ROUND_HALF_UP, Decimal
from math import ceil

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
    ChamadosVsChuvaItem,
    EstadoBanco,
    FiltrosOperacionalAplicados,
    ImoveisReincidenciaPaginado,
    ImovelReincidenciaItem,
    KpiChamadosOperacional,
    KpiOsReincidentes,
    KpiPrecipitacao,
    KpiVazamentosEntupimentos,
    OperacionalKpis,
    OperacionalResponse,
    OperacionalSeries,
    TipoChamadoFiltro,
    VazamentosEntupimentosBairroItem,
)


def _as_tipo_chamado(valor: object) -> TipoChamadoFiltro:
    texto = str(valor).strip().lower()
    if texto == "reclamação":
        return "reclamação"
    if texto == "solicitação":
        return "solicitação"
    if texto == "informação":
        return "informação"
    if texto == "todos":
        return "todos"
    raise ValueError(f"Tipo de chamado inesperado: {texto}")


def _operacional_indisponivel(
    estado: EstadoBanco,
    mensagem: str,
    filtros: FiltrosOperacionalAplicados,
) -> OperacionalResponse:
    return OperacionalResponse(
        pronto=False,
        estado=estado,
        data_referencia_padrao=None,
        mensagem=mensagem,
        comando_sugerido=COMANDO_CARGA,
        filtros_aplicados=filtros,
        kpis=None,
        series=OperacionalSeries(
            vazamentos_entupimentos_bairro=[],
            chamados_vs_chuva=[],
            imoveis_reincidencia=ImoveisReincidenciaPaginado(
                itens=[],
                total_itens=0,
                total_sem_busca=0,
                pagina=filtros.pagina,
                tamanho_pagina=filtros.tamanho_pagina,
                total_paginas=0,
            ),
        ),
    )


def _corresponde_busca_reincidencia(item: ImovelReincidenciaItem, termo: str) -> bool:
    campos = (
        item.imovel_id,
        item.bairro,
        item.categoria,
        item.status_imovel,
        item.servico_id,
        item.servico_nome,
    )
    return any(termo in campo.lower() for campo in campos)


def obter_dados_operacional(
    settings: WebSettings,
    filtros: FiltrosOperacionalAplicados,
) -> OperacionalResponse:
    """Executa as consultas oficiais da visão Operacional via pbi_reader somente leitura."""
    try:
        with open_reader_connection(settings) as conn:
            ultima_sucesso = buscar_ultima_carga_sucesso(conn)
            if ultima_sucesso is None:
                return _operacional_indisponivel("sem_carga", MENSAGEM_SEM_CARGA, filtros)

            parametros = {
                "saneamento.data_inicio": (
                    None if filtros.data_inicio is None else filtros.data_inicio.isoformat()
                ),
                "saneamento.data_fim": (
                    None if filtros.data_fim is None else filtros.data_fim.isoformat()
                ),
                "saneamento.bairro": filtros.bairro,
                "saneamento.servico_id": filtros.servico_id,
                "saneamento.tipo_chamado": filtros.tipo_chamado,
            }

            with conn.transaction():
                configurar_parametros_kpi(conn, parametros)
                rows_05 = executar_sql_kpi(conn, "05_imoveis_reincidencia.sql")
                rows_08 = executar_sql_kpi(conn, "08_vazamentos_entupimentos_bairro.sql")
                rows_09 = executar_sql_kpi(conn, "09_chamados_vs_chuva.sql")
    except psycopg.Error as exc:
        estado, mensagem = classificar_erro_banco(exc)
        return _operacional_indisponivel(estado, mensagem, filtros)

    vazamentos_bairro = [
        VazamentosEntupimentosBairroItem(
            bairro=str(row[0]),
            vazamentos=as_int(row[1]),
            entupimentos=as_int(row[2]),
            total_ocorrencias=as_int(row[3]),
        )
        for row in rows_08
    ]
    total_vazamentos = sum(item.vazamentos for item in vazamentos_bairro)
    total_entupimentos = sum(item.entupimentos for item in vazamentos_bairro)

    chamados_vs_chuva = [
        ChamadosVsChuvaItem(
            data=as_date(row[0], "data"),
            ano_mes=str(row[1]),
            precipitacao_mm=as_optional_float(row[2]),
            chuva_mm=as_optional_float(row[3]),
            horas_precipitacao=as_optional_float(row[4]),
            tipo_filtro=_as_tipo_chamado(row[5]),
            qtd_chamados=as_int(row[6]),
        )
        for row in rows_09
    ]

    precipitacao_total = sum(
        (Decimal(str(row[2])) for row in rows_09 if row[2] is not None),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    dias_com_chuva = sum(
        1 for row in rows_09 if row[2] is not None and Decimal(str(row[2])) > 0
    )
    dias_medidos = sum(1 for row in rows_09 if row[2] is not None)

    reincidencias_todas = [
        ImovelReincidenciaItem(
            imovel_id=str(row[0]),
            bairro=str(row[1]),
            categoria=str(row[2]),
            status_imovel=str(row[3]),
            servico_id=str(row[4]),
            servico_nome=str(row[5]),
            qtd_reincidencias=as_int(row[6]),
            primeira_reincidencia=as_date(row[7], "primeira_reincidencia"),
            ultima_reincidencia=as_date(row[8], "ultima_reincidencia"),
        )
        for row in rows_05
    ]

    total_sem_busca = len(reincidencias_todas)
    termo_busca = None if filtros.busca is None else filtros.busca.lower()
    reincidencias_filtradas = (
        reincidencias_todas
        if termo_busca is None
        else [
            item
            for item in reincidencias_todas
            if _corresponde_busca_reincidencia(item, termo_busca)
        ]
    )
    total_itens = len(reincidencias_filtradas)
    total_paginas = ceil(total_itens / filtros.tamanho_pagina) if total_itens > 0 else 0
    inicio = (filtros.pagina - 1) * filtros.tamanho_pagina
    fim = inicio + filtros.tamanho_pagina
    itens_pagina = reincidencias_filtradas[inicio:fim]

    return OperacionalResponse(
        pronto=True,
        estado="pronto",
        data_referencia_padrao=ultima_sucesso.data_carga,
        mensagem=None,
        comando_sugerido=None,
        filtros_aplicados=filtros,
        kpis=OperacionalKpis(
            vazamentos_entupimentos=KpiVazamentosEntupimentos(
                vazamentos=total_vazamentos,
                entupimentos=total_entupimentos,
                total_ocorrencias=total_vazamentos + total_entupimentos,
            ),
            os_reincidentes=KpiOsReincidentes(
                total_reincidencias=sum(item.qtd_reincidencias for item in reincidencias_todas),
                imoveis_afetados=len({item.imovel_id for item in reincidencias_todas}),
            ),
            chamados=KpiChamadosOperacional(
                tipo_filtro=filtros.tipo_chamado,
                total_chamados=sum(item.qtd_chamados for item in chamados_vs_chuva),
                dias_com_chamados=sum(1 for item in chamados_vs_chuva if item.qtd_chamados > 0),
            ),
            precipitacao=KpiPrecipitacao(
                precipitacao_total_mm=float(precipitacao_total),
                dias_com_chuva=dias_com_chuva,
                dias_medidos=dias_medidos,
            ),
        ),
        series=OperacionalSeries(
            vazamentos_entupimentos_bairro=vazamentos_bairro,
            chamados_vs_chuva=chamados_vs_chuva,
            imoveis_reincidencia=ImoveisReincidenciaPaginado(
                itens=itens_pagina,
                total_itens=total_itens,
                total_sem_busca=total_sem_busca,
                pagina=filtros.pagina,
                tamanho_pagina=filtros.tamanho_pagina,
                total_paginas=total_paginas,
            ),
        ),
    )
