from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[3]
KPI_SQL_DIR = PROJECT_ROOT / "sql" / "kpis"

PARAMETROS_KPI_CANONICOS: tuple[str, ...] = (
    "saneamento.data_inicio",
    "saneamento.data_fim",
    "saneamento.bairro",
    "saneamento.categoria",
    "saneamento.servico_id",
    "saneamento.tipo_chamado",
    "saneamento.fonte",
    "saneamento.motivo",
    "saneamento.data_referencia",
    "saneamento.incluir_consolidado",
)


def listar_arquivos_sql_kpi() -> tuple[str, ...]:
    """Lista em ordem os arquivos oficiais em sql/kpis/."""
    return tuple(sorted(path.name for path in KPI_SQL_DIR.glob("*.sql")))


@lru_cache(maxsize=16)
def carregar_sql_kpi(nome_arquivo: str) -> str:
    """Carrega o conteúdo de uma consulta oficial em sql/kpis/."""
    return (KPI_SQL_DIR / nome_arquivo).read_text(encoding="utf-8")


def configurar_parametros_kpi(
    conn: psycopg.Connection[tuple[object, ...]],
    parametros: Mapping[str, str | None],
) -> None:
    """Define todos os parâmetros canônicos na transação atual via set_config."""
    desconhecidos = set(parametros) - set(PARAMETROS_KPI_CANONICOS)
    if desconhecidos:
        nomes = ", ".join(sorted(desconhecidos))
        raise ValueError(f"Parâmetros KPI desconhecidos: {nomes}")

    for chave in PARAMETROS_KPI_CANONICOS:
        valor = parametros.get(chave)
        conn.execute("SELECT set_config(%s, %s, true)", (chave, "" if valor is None else valor))


def executar_sql_kpi(
    conn: psycopg.Connection[tuple[object, ...]],
    nome_arquivo: str,
) -> list[tuple[object, ...]]:
    """Executa uma consulta oficial em sql/kpis/ na transação somente leitura ativa."""
    return conn.execute(carregar_sql_kpi(nome_arquivo)).fetchall()
