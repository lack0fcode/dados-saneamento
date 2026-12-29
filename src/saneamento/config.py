import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo


@dataclass(frozen=True)
class Settings:
    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    hmac_secret_key: str
    data_input_dir: Path
    raw_dir: Path

    @property
    def dsn(self) -> str:
        return make_conninfo(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.postgres_db,
            user=self.postgres_user,
            password=self.postgres_password,
        )


def load_settings() -> Settings:
    """Carrega configurações de variáveis de ambiente (com suporte a .env)."""
    load_dotenv()

    hmac_secret_key = os.getenv("HMAC_SECRET_KEY", "").strip()
    if not hmac_secret_key:
        raise ValueError("Variável de ambiente HMAC_SECRET_KEY é obrigatória")

    return Settings(
        postgres_host=os.getenv("POSTGRES_HOST", "localhost"),
        postgres_port=int(os.getenv("POSTGRES_PORT", "5433")),
        postgres_db=os.getenv("POSTGRES_DB", "saneamento"),
        postgres_user=os.getenv("POSTGRES_USER", "saneamento"),
        postgres_password=os.getenv("POSTGRES_PASSWORD", "saneamento_dev"),
        hmac_secret_key=hmac_secret_key,
        data_input_dir=Path(os.getenv("DATA_INPUT_DIR", "data/input")),
        raw_dir=Path(os.getenv("RAW_DIR", "raw")),
    )
