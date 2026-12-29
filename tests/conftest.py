from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from saneamento.config import Settings, load_settings

TEST_HMAC_SECRET = "chave-secreta-somente-teste-integracao"


@pytest.fixture(scope="session")
def test_database_name() -> str:
    base = load_settings()
    test_db = f"{base.postgres_db}_test"
    with psycopg.connect(base.dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (test_db,),
        ).fetchone()
        if exists is None:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(test_db)))
    return test_db


@pytest.fixture
def db_settings(tmp_path: Path, test_database_name: str) -> Iterator[Settings]:
    base = load_settings()
    settings = Settings(
        postgres_host=base.postgres_host,
        postgres_port=base.postgres_port,
        postgres_db=test_database_name,
        postgres_user=base.postgres_user,
        postgres_password=base.postgres_password,
        hmac_secret_key=TEST_HMAC_SECRET,
        data_input_dir=tmp_path / "input",
        raw_dir=tmp_path / "raw",
        pbi_reader_user=base.pbi_reader_user,
        pbi_reader_password=base.pbi_reader_password,
    )
    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        for schema in ("dw", "quality", "staging"):
            conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    yield settings
