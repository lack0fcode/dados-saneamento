import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo


def _montar_pbi_reader_dsn(
    *,
    postgres_host: str,
    postgres_port: int,
    postgres_db: str,
    pbi_reader_user: str,
    pbi_reader_password: str,
) -> str:
    return make_conninfo(
        host=postgres_host,
        port=postgres_port,
        dbname=postgres_db,
        user=pbi_reader_user,
        password=pbi_reader_password,
    )


@dataclass(frozen=True)
class WebSettings:
    postgres_host: str
    postgres_port: int
    postgres_db: str
    pbi_reader_user: str = "pbi_reader"
    pbi_reader_password: str = "pbi_reader_dev"
    web_host: str = "127.0.0.1"
    web_port: int = 8000

    @property
    def pbi_reader_dsn(self) -> str:
        return _montar_pbi_reader_dsn(
            postgres_host=self.postgres_host,
            postgres_port=self.postgres_port,
            postgres_db=self.postgres_db,
            pbi_reader_user=self.pbi_reader_user,
            pbi_reader_password=self.pbi_reader_password,
        )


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
    chuva_modo: str = "offline"
    chuva_fixture_path: Path = Path("data/fixtures/open_meteo_chuva.json")
    open_meteo_base_url: str = "https://archive-api.open-meteo.com/v1/archive"
    open_meteo_latitude: float = -23.5505
    open_meteo_longitude: float = -46.6333
    open_meteo_timezone: str = "America/Sao_Paulo"
    pbi_reader_user: str = "pbi_reader"
    pbi_reader_password: str = "pbi_reader_dev"

    @property
    def dsn(self) -> str:
        return make_conninfo(
            host=self.postgres_host,
            port=self.postgres_port,
            dbname=self.postgres_db,
            user=self.postgres_user,
            password=self.postgres_password,
        )

    @property
    def pbi_reader_dsn(self) -> str:
        return _montar_pbi_reader_dsn(
            postgres_host=self.postgres_host,
            postgres_port=self.postgres_port,
            postgres_db=self.postgres_db,
            pbi_reader_user=self.pbi_reader_user,
            pbi_reader_password=self.pbi_reader_password,
        )

    def to_web_settings(
        self,
        *,
        web_host: str = "127.0.0.1",
        web_port: int = 8000,
    ) -> WebSettings:
        return WebSettings(
            postgres_host=self.postgres_host,
            postgres_port=self.postgres_port,
            postgres_db=self.postgres_db,
            pbi_reader_user=self.pbi_reader_user,
            pbi_reader_password=self.pbi_reader_password,
            web_host=web_host,
            web_port=web_port,
        )


def _ler_env_obrigatoria(nome: str, padrao: str) -> str:
    valor = os.getenv(nome, padrao).strip()
    if not valor:
        raise ValueError(f"Variável de ambiente {nome} não pode ser vazia")
    return valor


def _ler_porta(nome: str, padrao: str) -> int:
    bruto = os.getenv(nome, padrao).strip()
    msg = f"Variável de ambiente {nome} deve ser um inteiro entre 1 e 65535"
    try:
        porta = int(bruto)
    except ValueError as exc:
        raise ValueError(msg) from exc
    if not 1 <= porta <= 65535:
        raise ValueError(msg)
    return porta


def load_web_settings(*, carregar_dotenv: bool = True) -> WebSettings:
    """Carrega apenas configurações web e de leitura via pbi_reader."""
    if carregar_dotenv:
        load_dotenv()

    return WebSettings(
        postgres_host=_ler_env_obrigatoria("POSTGRES_HOST", "localhost"),
        postgres_port=_ler_porta("POSTGRES_PORT", "5433"),
        postgres_db=_ler_env_obrigatoria("POSTGRES_DB", "saneamento"),
        pbi_reader_user=_ler_env_obrigatoria("PBI_READER_USER", "pbi_reader"),
        pbi_reader_password=_ler_env_obrigatoria("PBI_READER_PASSWORD", "pbi_reader_dev"),
        web_host=_ler_env_obrigatoria("WEB_HOST", "127.0.0.1"),
        web_port=_ler_porta("WEB_PORT", "8000"),
    )


def load_settings() -> Settings:
    """Carrega configurações de variáveis de ambiente (com suporte a .env)."""
    load_dotenv()

    hmac_secret_key = os.getenv("HMAC_SECRET_KEY", "").strip()
    if not hmac_secret_key:
        raise ValueError("Variável de ambiente HMAC_SECRET_KEY é obrigatória")

    pbi_reader_user = _ler_env_obrigatoria("PBI_READER_USER", "pbi_reader")
    pbi_reader_password = _ler_env_obrigatoria("PBI_READER_PASSWORD", "pbi_reader_dev")

    return Settings(
        postgres_host=_ler_env_obrigatoria("POSTGRES_HOST", "localhost"),
        postgres_port=_ler_porta("POSTGRES_PORT", "5433"),
        postgres_db=_ler_env_obrigatoria("POSTGRES_DB", "saneamento"),
        postgres_user=os.getenv("POSTGRES_USER", "saneamento"),
        postgres_password=os.getenv("POSTGRES_PASSWORD", "saneamento_dev"),
        hmac_secret_key=hmac_secret_key,
        data_input_dir=Path(os.getenv("DATA_INPUT_DIR", "data/input")),
        raw_dir=Path(os.getenv("RAW_DIR", "raw")),
        chuva_modo=os.getenv("CHUVA_MODO", "offline").strip().lower(),
        chuva_fixture_path=Path(
            os.getenv("CHUVA_FIXTURE_PATH", "data/fixtures/open_meteo_chuva.json")
        ),
        open_meteo_base_url=os.getenv(
            "OPEN_METEO_BASE_URL",
            "https://archive-api.open-meteo.com/v1/archive",
        ).strip(),
        open_meteo_latitude=float(os.getenv("OPEN_METEO_LATITUDE", "-23.5505")),
        open_meteo_longitude=float(os.getenv("OPEN_METEO_LONGITUDE", "-46.6333")),
        open_meteo_timezone=os.getenv("OPEN_METEO_TIMEZONE", "America/Sao_Paulo").strip(),
        pbi_reader_user=pbi_reader_user,
        pbi_reader_password=pbi_reader_password,
    )
