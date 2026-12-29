import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from saneamento.config import Settings

CHUVA_COLUNAS: tuple[str, ...] = (
    "data_medicao",
    "precipitacao_mm",
    "chuva_mm",
    "horas_precipitacao",
)


def _fetch_url_bytes(url: str) -> bytes:
    with urlopen(url, timeout=30) as response:
        content: bytes = response.read()
        return content


def ler_chuva_fixture(fixture_path: Path) -> dict[str, object]:
    """Lê uma fixture JSON local no formato da resposta Archive do Open-Meteo."""
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Fixture de chuva inválida (esperado objeto JSON): {fixture_path}")
    return data


def extrair_chuva_api(
    base_url: str,
    latitude: float,
    longitude: float,
    start_date: date,
    end_date: date,
    timezone: str,
    fetcher: Callable[[str], bytes] | None = None,
) -> dict[str, object]:
    """Consulta a série diária de chuvas na API Open-Meteo."""
    params = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "daily": "precipitation_sum,rain_sum,precipitation_hours",
            "timezone": timezone,
        }
    )
    url = f"{base_url}?{params}"
    fetch = fetcher or _fetch_url_bytes
    raw_bytes = fetch(url)
    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Resposta da API Open-Meteo inválida (esperado objeto JSON)")
    return data


def obter_payload_chuva(
    settings: Settings,
    data_carga: date,
    fixture_path: Path | None = None,
    fetcher: Callable[[str], bytes] | None = None,
) -> dict[str, object]:
    """Obtém o payload de chuva da fixture offline ou da API Open-Meteo."""
    if fixture_path is not None:
        return ler_chuva_fixture(fixture_path)

    modo = settings.chuva_modo.strip().lower()
    if modo == "offline":
        return ler_chuva_fixture(settings.chuva_fixture_path)
    if modo == "api":
        return extrair_chuva_api(
            base_url=settings.open_meteo_base_url,
            latitude=settings.open_meteo_latitude,
            longitude=settings.open_meteo_longitude,
            start_date=data_carga - timedelta(days=364),
            end_date=data_carga,
            timezone=settings.open_meteo_timezone,
            fetcher=fetcher,
        )
    raise ValueError(f"CHUVA_MODO inválido: {settings.chuva_modo!r} (use 'offline' ou 'api')")


def serializar_payload_canonico(payload: dict[str, object]) -> bytes:
    """Serializa o payload de forma determinística para hash, ignorando generationtime_ms."""
    canonico = {chave: valor for chave, valor in payload.items() if chave != "generationtime_ms"}
    return json.dumps(canonico, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _valor_como_texto(valor: object) -> str:
    if valor is None:
        return ""
    return str(valor)


def extrair_registros_chuva(payload: dict[str, object]) -> list[dict[str, str]]:
    """Extrai as séries diárias do payload Open-Meteo preservando strings literais."""
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        raise ValueError("Payload de chuva sem objeto 'daily'")

    times = daily.get("time")
    if not isinstance(times, list):
        raise ValueError("Payload de chuva sem lista 'daily.time'")

    precip = daily.get("precipitation_sum")
    rain = daily.get("rain_sum")
    hours = daily.get("precipitation_hours")

    total = len(times)
    registros: list[dict[str, str]] = []
    for idx in range(total):
        p_val = precip[idx] if isinstance(precip, list) and idx < len(precip) else None
        r_val = rain[idx] if isinstance(rain, list) and idx < len(rain) else None
        h_val = hours[idx] if isinstance(hours, list) and idx < len(hours) else None
        registros.append(
            {
                "data_medicao": _valor_como_texto(times[idx]),
                "precipitacao_mm": _valor_como_texto(p_val),
                "chuva_mm": _valor_como_texto(r_val),
                "horas_precipitacao": _valor_como_texto(h_val),
            }
        )
    return registros
