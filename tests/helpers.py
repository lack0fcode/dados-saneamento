import math
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from saneamento.config import Settings


def pearson(xs: list[float], ys: list[float]) -> float:
    """Calcula o coeficiente de correlação de Pearson entre duas séries."""
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    return num / (den_x * den_y)


@contextmanager
def falha_injetada_rejeitados(
    settings: Settings,
    fonte: str,
    mensagem: str,
) -> Iterator[None]:
    """Injeta uma trigger temporária que aborta inserções em quality.rejeitados para a fonte."""
    with psycopg.connect(settings.dsn) as admin_conn:
        admin_conn.execute(
            f"""
            CREATE OR REPLACE FUNCTION quality.falhar_rejeitados_teste()
            RETURNS trigger AS $$
            BEGIN
                IF NEW.fonte = '{fonte}' THEN
                    RAISE EXCEPTION '{mensagem}';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER trg_falhar_rejeitados_teste
            BEFORE INSERT ON quality.rejeitados
            FOR EACH ROW EXECUTE FUNCTION quality.falhar_rejeitados_teste();
            """
        )
        admin_conn.commit()
    try:
        yield
    finally:
        with psycopg.connect(settings.dsn) as admin_conn:
            admin_conn.execute(
                "DROP TRIGGER IF EXISTS trg_falhar_rejeitados_teste ON quality.rejeitados"
            )
            admin_conn.execute("DROP FUNCTION IF EXISTS quality.falhar_rejeitados_teste()")
            admin_conn.commit()
