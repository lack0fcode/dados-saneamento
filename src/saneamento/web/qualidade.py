from collections import Counter
from math import ceil

import psycopg

from saneamento.config import WebSettings
from saneamento.web.db import (
    COMANDO_CARGA,
    MENSAGEM_SEM_CARGA,
    as_date,
    as_datetime,
    as_int,
    as_optional_datetime,
    as_optional_float,
    as_status_carga,
    buscar_ultima_carga_geral,
    buscar_ultima_carga_sucesso,
    classificar_erro_banco,
    open_reader_connection,
)
from saneamento.web.kpi_runner import configurar_parametros_kpi, executar_sql_kpi
from saneamento.web.schemas import (
    EstadoBanco,
    FiltrosQualidadeAplicados,
    HistoricoCargaItem,
    QualidadeKpis,
    QualidadeResponse,
    RegistroRejeitadoItem,
    RegistrosRejeitadosPaginado,
    RejeitadosPorMotivoItem,
    ResumoCargaGeral,
    TaxaRejeicaoFonteItem,
)


def _qualidade_indisponivel(
    estado: EstadoBanco,
    mensagem: str,
    filtros: FiltrosQualidadeAplicados,
    *,
    ultima_carga_geral: ResumoCargaGeral | None = None,
    alerta_falha: bool = False,
) -> QualidadeResponse:
    return QualidadeResponse(
        pronto=False,
        estado=estado,
        data_referencia_padrao=None,
        mensagem=mensagem,
        comando_sugerido=COMANDO_CARGA,
        ultima_carga_sucesso=None,
        ultima_carga_geral=ultima_carga_geral,
        alerta_ultima_carga_falhou=alerta_falha,
        filtros_aplicados=filtros,
        kpis=None,
        taxa_rejeicao_por_fonte=[],
        rejeitados_por_motivo=[],
        rejeitados=RegistrosRejeitadosPaginado(
            itens=[],
            total_itens=0,
            total_sem_busca=0,
            pagina=filtros.pagina,
            tamanho_pagina=filtros.tamanho_pagina,
            total_paginas=0,
        ),
        historico_cargas=[],
    )


def _corresponde_busca_rejeitado(item: RegistroRejeitadoItem, termo: str) -> bool:
    campos = (
        item.fonte,
        item.registro_identificador,
        item.motivo,
        item.detalhe,
    )
    return any(termo in campo.lower() for campo in campos)


def obter_dados_qualidade(
    settings: WebSettings,
    filtros: FiltrosQualidadeAplicados,
) -> QualidadeResponse:
    """Executa as consultas oficiais da visão Qualidade via pbi_reader somente leitura."""
    try:
        with open_reader_connection(settings) as conn:
            ultima_sucesso = buscar_ultima_carga_sucesso(conn)
            ultima_geral = buscar_ultima_carga_geral(conn)
            alerta_falha = ultima_geral is not None and ultima_geral.status == "falha"

            if ultima_sucesso is None:
                return _qualidade_indisponivel(
                    "sem_carga",
                    MENSAGEM_SEM_CARGA,
                    filtros,
                    ultima_carga_geral=ultima_geral,
                    alerta_falha=alerta_falha,
                )

            parametros = {
                "saneamento.fonte": filtros.fonte,
                "saneamento.motivo": filtros.motivo,
            }

            with conn.transaction():
                configurar_parametros_kpi(conn, parametros)
                rows_07 = executar_sql_kpi(conn, "07_taxa_rejeicao.sql")
                rows_10 = executar_sql_kpi(conn, "10_rejeitados_ultima_carga_sucesso.sql")
                rows_11 = executar_sql_kpi(conn, "11_historico_cargas.sql")
    except psycopg.Error as exc:
        estado, mensagem = classificar_erro_banco(exc)
        return _qualidade_indisponivel(estado, mensagem, filtros)

    taxa_matriz = [
        TaxaRejeicaoFonteItem(
            carga_id=as_int(row[0]),
            fonte=str(row[1]),
            recebidos=as_int(row[2]),
            aceitos=as_int(row[3]),
            rejeitados=as_int(row[4]),
            taxa_rejeicao_pct=as_optional_float(row[5]),
        )
        for row in rows_07
    ]
    consolidado = next((item for item in taxa_matriz if item.fonte == "consolidado"), None)
    kpis = QualidadeKpis(
        carga_id=ultima_sucesso.carga_id if consolidado is None else consolidado.carga_id,
        recebidos=0 if consolidado is None else consolidado.recebidos,
        aceitos=0 if consolidado is None else consolidado.aceitos,
        rejeitados=0 if consolidado is None else consolidado.rejeitados,
        taxa_rejeicao_pct=None if consolidado is None else consolidado.taxa_rejeicao_pct,
    )

    rejeitados_todos = [
        RegistroRejeitadoItem(
            carga_id=as_int(row[0]),
            data_carga=as_date(row[1], "data_carga"),
            fonte=str(row[2]),
            registro_identificador=str(row[3]),
            motivo=str(row[4]),
            detalhe=str(row[5]),
            registrado_em=as_datetime(row[6], "registrado_em"),
        )
        for row in rows_10
    ]

    contagem_motivos = Counter(item.motivo for item in rejeitados_todos)
    rejeitados_por_motivo = [
        RejeitadosPorMotivoItem(motivo=motivo, quantidade=qtd)
        for motivo, qtd in sorted(
            contagem_motivos.items(),
            key=lambda par: (-par[1], par[0]),
        )
    ]

    total_sem_busca = len(rejeitados_todos)
    termo_busca = None if filtros.busca is None else filtros.busca.lower()
    rejeitados_filtrados = (
        rejeitados_todos
        if termo_busca is None
        else [
            item
            for item in rejeitados_todos
            if _corresponde_busca_rejeitado(item, termo_busca)
        ]
    )
    total_itens = len(rejeitados_filtrados)
    total_paginas = ceil(total_itens / filtros.tamanho_pagina) if total_itens > 0 else 0
    inicio = (filtros.pagina - 1) * filtros.tamanho_pagina
    fim = inicio + filtros.tamanho_pagina
    itens_pagina = rejeitados_filtrados[inicio:fim]

    historico_cargas = [
        HistoricoCargaItem(
            carga_id=as_int(row[0]),
            data_carga=as_date(row[1], "data_carga"),
            status=as_status_carga(row[2]),
            iniciada_em=as_datetime(row[3], "iniciada_em"),
            finalizada_em=as_optional_datetime(row[4], "finalizada_em"),
            duracao_segundos=as_optional_float(row[5]),
            qtd_fontes=as_int(row[6]),
            total_recebidos=as_int(row[7]),
            total_aceitos=as_int(row[8]),
            total_rejeitados=as_int(row[9]),
            taxa_rejeicao_pct=as_optional_float(row[10]),
            mensagem_erro=None if row[11] is None else str(row[11]),
        )
        for row in rows_11
    ]

    return QualidadeResponse(
        pronto=True,
        estado="pronto",
        data_referencia_padrao=ultima_sucesso.data_carga,
        mensagem=None,
        comando_sugerido=None,
        ultima_carga_sucesso=ultima_sucesso,
        ultima_carga_geral=ultima_geral,
        alerta_ultima_carga_falhou=alerta_falha,
        filtros_aplicados=filtros,
        kpis=kpis,
        taxa_rejeicao_por_fonte=taxa_matriz,
        rejeitados_por_motivo=rejeitados_por_motivo,
        rejeitados=RegistrosRejeitadosPaginado(
            itens=itens_pagina,
            total_itens=total_itens,
            total_sem_busca=total_sem_busca,
            pagina=filtros.pagina,
            tamanho_pagina=filtros.tamanho_pagina,
            total_paginas=total_paginas,
        ),
        historico_cargas=historico_cargas,
    )
