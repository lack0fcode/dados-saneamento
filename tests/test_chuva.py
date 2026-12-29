import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from saneamento.chuva import (
    extrair_chuva_api,
    extrair_registros_chuva,
    ler_chuva_fixture,
    obter_payload_chuva,
    serializar_payload_canonico,
)
from saneamento.config import Settings

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "open_meteo_chuva.json"


def _make_settings(
    tmp_path: Path,
    modo: str = "offline",
    fixture_path: Path | None = None,
) -> Settings:
    return Settings(
        postgres_host="localhost",
        postgres_port=5433,
        postgres_db="saneamento_test",
        postgres_user="saneamento",
        postgres_password="dev",
        hmac_secret_key="segredo-teste",
        data_input_dir=tmp_path / "input",
        raw_dir=tmp_path / "raw",
        chuva_modo=modo,
        chuva_fixture_path=fixture_path or FIXTURE_PATH,
    )


def test_ler_chuva_fixture_and_extrair_registros() -> None:
    payload = ler_chuva_fixture(FIXTURE_PATH)
    registros = extrair_registros_chuva(payload)

    assert len(registros) == 372
    assert list(registros[0].keys()) == [
        "data_medicao",
        "precipitacao_mm",
        "chuva_mm",
        "horas_precipitacao",
    ]
    assert registros[0]["data_medicao"] == "2025-12-30"
    assert any(r["data_medicao"] == "2026-02-30" for r in registros)
    assert any(r["data_medicao"] == "2025-12-28" and r["precipitacao_mm"] == "" for r in registros)


def test_extrair_chuva_api_builds_url_and_parses_response() -> None:
    captured_urls: list[str] = []
    fake_response = {
        "latitude": -23.5505,
        "longitude": -46.6333,
        "generationtime_ms": 0.456,
        "timezone": "America/Sao_Paulo",
        "daily": {
            "time": ["2026-12-28", "2026-12-29"],
            "precipitation_sum": [10.2, 0.0],
            "rain_sum": [10.2, 0.0],
            "precipitation_hours": [2.5, 0.0],
        },
    }

    def fake_fetcher(url: str) -> bytes:
        captured_urls.append(url)
        return json.dumps(fake_response).encode("utf-8")

    payload = extrair_chuva_api(
        base_url="https://archive-api.open-meteo.com/v1/archive",
        latitude=-23.5505,
        longitude=-46.6333,
        start_date=date(2025, 12, 30),
        end_date=date(2026, 12, 29),
        timezone="America/Sao_Paulo",
        fetcher=fake_fetcher,
    )

    assert payload == fake_response
    assert len(captured_urls) == 1
    parsed = urlparse(captured_urls[0])
    params = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "archive-api.open-meteo.com"
    assert params["latitude"] == ["-23.5505"]
    assert params["longitude"] == ["-46.6333"]
    assert params["start_date"] == ["2025-12-30"]
    assert params["end_date"] == ["2026-12-29"]
    assert params["daily"] == ["precipitation_sum,rain_sum,precipitation_hours"]
    assert params["timezone"] == ["America/Sao_Paulo"]


def test_serializar_payload_canonico_ignores_generationtime_ms() -> None:
    payload_a: dict[str, object] = {
        "generationtime_ms": 0.111,
        "latitude": -23.55,
        "daily": {"time": ["2026-12-29"], "precipitation_sum": [1.5]},
    }
    payload_b: dict[str, object] = {
        "latitude": -23.55,
        "daily": {"precipitation_sum": [1.5], "time": ["2026-12-29"]},
        "generationtime_ms": 9.999,
    }
    payload_c: dict[str, object] = {
        "latitude": -23.55,
        "daily": {"time": ["2026-12-29"], "precipitation_sum": [2.0]},
        "generationtime_ms": 0.111,
    }

    assert serializar_payload_canonico(payload_a) == serializar_payload_canonico(payload_b)
    assert serializar_payload_canonico(payload_a) != serializar_payload_canonico(payload_c)


def test_obter_payload_chuva_selects_mode_and_validates(tmp_path: Path) -> None:
    offline_settings = _make_settings(tmp_path, modo="offline")
    offline_payload = obter_payload_chuva(offline_settings, date(2026, 12, 29))
    assert "daily" in offline_payload

    api_called = False

    def fake_fetcher(_url: str) -> bytes:
        nonlocal api_called
        api_called = True
        return json.dumps({"daily": {"time": ["2026-12-29"], "precipitation_sum": [0.0]}}).encode(
            "utf-8"
        )

    api_settings = _make_settings(tmp_path, modo="api")
    api_payload = obter_payload_chuva(api_settings, date(2026, 12, 29), fetcher=fake_fetcher)
    assert api_called is True
    assert "daily" in api_payload

    invalid_settings = _make_settings(tmp_path, modo="invalido")
    with pytest.raises(ValueError, match="CHUVA_MODO"):
        obter_payload_chuva(invalid_settings, date(2026, 12, 29))
