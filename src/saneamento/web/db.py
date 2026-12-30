from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from math import ceil
from typing import Literal, TypeVar

import psycopg

from saneamento.config import WebSettings
from saneamento.web.schemas import (
    EstadoBanco,
    FiltrosResponse,
    PeriodoFiltro,
    ResumoCargaGeral,
    ResumoCargaSucesso,
    ServicoFiltro,
    StatusCarga,
    StatusResponse,
    TipoChamadoFiltro,
)

T = TypeVar("T")

COMANDO_CARGA = "make run"

MOTIVOS_REJEICAO_CANONICOS: tuple[str, ...] = (
    "campo_obrigatorio",
    "chave_inexistente",
    "data_incoerente",
    "duplicado",
)

MENSAGEM_SEM_CARGA = (
    "Nenhuma carga com status sucesso foi encontrada. "
    "Execute make run para carregar os dados iniciais."
)


@contextmanager
def open_reader_connection(
    settings: WebSettings,
) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """Abre conexão somente leitura exclusivamente com o usuário pbi_reader."""
    with psycopg.connect(settings.pbi_reader_dsn, connect_timeout=3) as conn:
        conn.read_only = True
        yield conn


def classificar_erro_banco(
    exc: psycopg.Error,
) -> tuple[Literal["nao_inicializado", "banco_indisponivel"], str]:
    if isinstance(
        exc,
        (
            psycopg.errors.UndefinedTable,
            psycopg.errors.InvalidSchemaName,
            psycopg.errors.InsufficientPrivilege,
        ),
    ):
        return (
            "nao_inicializado",
            "O banco de dados ainda não foi inicializado com os schemas analíticos. "
            "Execute make run para criar as tabelas e carregar os dados.",
        )

    if isinstance(exc, psycopg.OperationalError):
        texto = str(exc).lower()
        if any(
            termo in texto
            for termo in ("does not exist", "authentication failed", "password", "role")
        ):
            return (
                "nao_inicializado",
                "O usuário somente leitura pbi_reader ou o banco ainda não foi inicializado. "
                "Execute make run para preparar o ambiente e carregar os dados.",
            )
        return (
            "banco_indisponivel",
            "Não foi possível conectar ao PostgreSQL. "
            "Verifique se o banco está ativo e execute make run.",
        )

    return (
        "banco_indisponivel",
        "Não foi possível consultar o PostgreSQL. "
        "Verifique o ambiente e execute make run.",
    )


def _status_erro(estado: EstadoBanco, mensagem: str) -> StatusResponse:
    return StatusResponse(
        pronto=False,
        estado=estado,
        ultima_carga_sucesso=None,
        ultima_carga_geral=None,
        alerta_ultima_carga_falhou=False,
        data_referencia_padrao=None,
        mensagem=mensagem,
        comando_sugerido=COMANDO_CARGA,
    )


def _filtros_vazios(estado: EstadoBanco, mensagem: str) -> FiltrosResponse:
    return FiltrosResponse(
        pronto=False,
        estado=estado,
        data_referencia_padrao=None,
        periodo=PeriodoFiltro(data_min=None, data_max=None, meses=[]),
        bairros=[],
        categorias=[],
        servicos=[],
        tipos_chamado=[],
        fontes=[],
        motivos_rejeicao=[],
        mensagem=mensagem,
        comando_sugerido=COMANDO_CARGA,
    )


def as_int(valor: object) -> int:
    if isinstance(valor, (int, Decimal)):
        return int(valor)
    return 0


def as_date(valor: object, campo: str) -> date:
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    raise TypeError(f"Esperada data em {campo}, recebido {type(valor).__name__}")


def as_datetime(valor: object, campo: str) -> datetime:
    if isinstance(valor, datetime):
        return valor
    raise TypeError(f"Esperado timestamp em {campo}, recebido {type(valor).__name__}")


def as_optional_datetime(valor: object, campo: str) -> datetime | None:
    if valor is None:
        return None
    return as_datetime(valor, campo)


def as_status_carga(valor: object) -> StatusCarga:
    texto = str(valor)
    if texto == "em_andamento":
        return "em_andamento"
    if texto == "sucesso":
        return "sucesso"
    if texto == "falha":
        return "falha"
    raise ValueError(f"Status de carga inesperado: {texto}")


def as_tipo_chamado(valor: object) -> TipoChamadoFiltro:
    texto = str(valor).strip().lower()
    if texto == "reclamação":
        return "reclamação"
    if texto == "solicitação":
        return "solicitação"
    if texto == "informação":
        return "informação"
    if texto == "todos":
        return "todos"
    raise ValueError(
        "tipo_chamado inválido. Valores aceitos: reclamação, solicitação, informação, todos."
    )


def paginar_itens(
    itens: Sequence[T],
    *,
    busca: str | None,
    corresponde: Callable[[T, str], bool],
    pagina: int,
    tamanho_pagina: int,
) -> tuple[list[T], int, int, int]:
    """Filtra por busca textual (case-insensitive) e fatia a página solicitada."""
    total_sem_busca = len(itens)
    termo = None if busca is None else busca.lower()
    filtrados = (
        list(itens) if termo is None else [item for item in itens if corresponde(item, termo)]
    )
    total_itens = len(filtrados)
    total_paginas = ceil(total_itens / tamanho_pagina) if total_itens > 0 else 0
    inicio = (pagina - 1) * tamanho_pagina
    return filtrados[inicio : inicio + tamanho_pagina], total_itens, total_sem_busca, total_paginas


def as_optional_float(valor: object) -> float | None:
    if isinstance(valor, (int, float, Decimal)):
        return float(valor)
    return None


def buscar_ultima_carga_sucesso(
    conn: psycopg.Connection[tuple[object, ...]],
) -> ResumoCargaSucesso | None:
    row = conn.execute(
        """
        SELECT
            c.carga_id,
            c.data_carga,
            c.iniciada_em,
            c.finalizada_em,
            c.status,
            COALESCE(SUM(f.recebidos), 0)::integer AS total_recebidos,
            COALESCE(SUM(f.aceitos), 0)::integer AS total_aceitos,
            COALESCE(SUM(f.rejeitados), 0)::integer AS total_rejeitados,
            ROUND(
                (100.0 * SUM(f.rejeitados) / NULLIF(SUM(f.recebidos), 0))::numeric,
                2
            ) AS taxa_rejeicao_pct
        FROM quality.log_cargas AS c
        LEFT JOIN quality.log_cargas_fontes AS f
            ON f.carga_id = c.carga_id
        WHERE c.status = 'sucesso'
        GROUP BY
            c.carga_id,
            c.data_carga,
            c.iniciada_em,
            c.finalizada_em,
            c.status
        ORDER BY c.carga_id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    (
        carga_id,
        data_carga,
        iniciada_em,
        finalizada_em,
        _status,
        total_recebidos,
        total_aceitos,
        total_rejeitados,
        taxa_rejeicao_pct,
    ) = row
    return ResumoCargaSucesso(
        carga_id=as_int(carga_id),
        data_carga=as_date(data_carga, "data_carga"),
        iniciada_em=as_datetime(iniciada_em, "iniciada_em"),
        finalizada_em=as_optional_datetime(finalizada_em, "finalizada_em"),
        status="sucesso",
        total_recebidos=as_int(total_recebidos),
        total_aceitos=as_int(total_aceitos),
        total_rejeitados=as_int(total_rejeitados),
        taxa_rejeicao_pct=as_optional_float(taxa_rejeicao_pct),
    )


def buscar_ultima_carga_geral(
    conn: psycopg.Connection[tuple[object, ...]],
) -> ResumoCargaGeral | None:
    row = conn.execute(
        """
        SELECT
            carga_id,
            data_carga,
            iniciada_em,
            finalizada_em,
            status,
            mensagem_erro
        FROM quality.log_cargas
        ORDER BY carga_id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    carga_id, data_carga, iniciada_em, finalizada_em, status, mensagem_erro = row
    return ResumoCargaGeral(
        carga_id=as_int(carga_id),
        data_carga=as_date(data_carga, "data_carga"),
        iniciada_em=as_datetime(iniciada_em, "iniciada_em"),
        finalizada_em=as_optional_datetime(finalizada_em, "finalizada_em"),
        status=as_status_carga(status),
        mensagem_erro=None if mensagem_erro is None else str(mensagem_erro),
    )


def obter_status_cargas(settings: WebSettings) -> StatusResponse:
    """Retorna o status consolidado da última carga bem-sucedida e da última execução geral."""
    try:
        with open_reader_connection(settings) as conn:
            ultima_sucesso = buscar_ultima_carga_sucesso(conn)
            ultima_geral = buscar_ultima_carga_geral(conn)
    except psycopg.Error as exc:
        estado, mensagem = classificar_erro_banco(exc)
        return _status_erro(estado, mensagem)

    alerta_falha = ultima_geral is not None and ultima_geral.status == "falha"
    if ultima_sucesso is None:
        return StatusResponse(
            pronto=False,
            estado="sem_carga",
            ultima_carga_sucesso=None,
            ultima_carga_geral=ultima_geral,
            alerta_ultima_carga_falhou=alerta_falha,
            data_referencia_padrao=None,
            mensagem=MENSAGEM_SEM_CARGA,
            comando_sugerido=COMANDO_CARGA,
        )

    return StatusResponse(
        pronto=True,
        estado="pronto",
        ultima_carga_sucesso=ultima_sucesso,
        ultima_carga_geral=ultima_geral,
        alerta_ultima_carga_falhou=alerta_falha,
        data_referencia_padrao=ultima_sucesso.data_carga,
        mensagem=None,
        comando_sugerido=None,
    )


def obter_metadados_filtros(settings: WebSettings) -> FiltrosResponse:
    """Retorna metadados disponíveis para os filtros das visões analíticas."""
    try:
        with open_reader_connection(settings) as conn:
            ultima_sucesso = buscar_ultima_carga_sucesso(conn)
            if ultima_sucesso is None:
                return _filtros_vazios("sem_carga", MENSAGEM_SEM_CARGA)

            periodo_row = conn.execute(
                """
                WITH datas AS (
                    SELECT data_abertura::date AS data_evento
                    FROM dw.fato_ordem_servico
                    UNION ALL
                    SELECT data_abertura
                    FROM dw.fato_chamado
                    UNION ALL
                    SELECT data
                    FROM dw.fato_chuva
                )
                SELECT
                    MIN(data_evento) AS data_min,
                    MAX(data_evento) AS data_max,
                    ARRAY_AGG(
                        DISTINCT TO_CHAR(data_evento, 'YYYY-MM')
                        ORDER BY TO_CHAR(data_evento, 'YYYY-MM')
                    ) AS meses
                FROM datas
                """
            ).fetchone()
            data_min: date | None = None
            data_max: date | None = None
            meses: list[str] = []
            if periodo_row is not None:
                raw_min, raw_max, raw_meses = periodo_row
                if isinstance(raw_min, date):
                    data_min = raw_min
                if isinstance(raw_max, date):
                    data_max = raw_max
                if isinstance(raw_meses, list):
                    meses = [str(item) for item in raw_meses if item is not None]

            bairros = [
                str(row[0])
                for row in conn.execute(
                    "SELECT DISTINCT bairro FROM dw.dim_imovel ORDER BY bairro"
                ).fetchall()
            ]
            categorias = [
                str(row[0])
                for row in conn.execute(
                    "SELECT DISTINCT categoria FROM dw.dim_imovel ORDER BY categoria"
                ).fetchall()
            ]
            servicos = [
                ServicoFiltro(
                    servico_id=str(servico_id),
                    nome=str(nome),
                    prazo_horas=as_int(prazo_horas),
                )
                for servico_id, nome, prazo_horas in conn.execute(
                    """
                    SELECT servico_id, nome, prazo_horas
                    FROM dw.dim_servico
                    ORDER BY nome
                    """
                ).fetchall()
            ]
            tipos_chamado = [
                str(row[0])
                for row in conn.execute(
                    "SELECT DISTINCT tipo FROM dw.fato_chamado ORDER BY tipo"
                ).fetchall()
            ]
            fontes = [
                str(row[0])
                for row in conn.execute(
                    """
                    SELECT DISTINCT fonte
                    FROM quality.log_cargas_fontes
                    WHERE carga_id = %s
                    ORDER BY fonte
                    """,
                    (ultima_sucesso.carga_id,),
                ).fetchall()
            ]
    except psycopg.Error as exc:
        estado, mensagem = classificar_erro_banco(exc)
        return _filtros_vazios(estado, mensagem)

    return FiltrosResponse(
        pronto=True,
        estado="pronto",
        data_referencia_padrao=ultima_sucesso.data_carga,
        periodo=PeriodoFiltro(data_min=data_min, data_max=data_max, meses=meses),
        bairros=bairros,
        categorias=categorias,
        servicos=servicos,
        tipos_chamado=tipos_chamado,
        fontes=fontes,
        motivos_rejeicao=list(MOTIVOS_REJEICAO_CANONICOS),
        mensagem=None,
        comando_sugerido=None,
    )
