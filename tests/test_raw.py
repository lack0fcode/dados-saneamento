import hashlib
import json
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pyarrow.parquet as pq
import pytest

from saneamento.raw import (
    gravar_raw_json_parquet,
    gravar_raw_parquet,
    gravar_raw_registros_parquet,
    gravar_raw_xlsx_parquet,
)


def test_gravar_raw_parquet_writes_hash_addressed_partition(tmp_path: Path) -> None:
    source = tmp_path / "imoveis.csv"
    source.write_text(
        "imovel_id,cpf_titular,data_cadastro\nIMV-00001,00123456789,2025-02-30\n",
        encoding="utf-8",
    )
    expected_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)

    artifact = gravar_raw_parquet("imoveis", source, raw_dir, load_date)

    expected_path = raw_dir / "imoveis" / "data_carga=2026-12-29" / f"{expected_hash}.parquet"
    assert artifact.caminho == expected_path
    assert artifact.hash_sha256 == expected_hash
    assert artifact.fonte == "imoveis"
    assert artifact.data_carga == load_date
    assert expected_path.exists()

    # Preserva strings literais (zeros à esquerda e datas inválidas) sem inferência de tipo
    table = pq.read_table(expected_path)
    assert table.to_pylist() == [
        {
            "imovel_id": "IMV-00001",
            "cpf_titular": "00123456789",
            "data_cadastro": "2025-02-30",
        }
    ]


def test_gravar_raw_parquet_reuses_existing_file_without_overwriting(tmp_path: Path) -> None:
    source = tmp_path / "imoveis.csv"
    source.write_text("imovel_id,bairro\nIMV-00001,Centro\n", encoding="utf-8")
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)

    first = gravar_raw_parquet("imoveis", source, raw_dir, load_date)
    stat_before = first.caminho.stat()

    second = gravar_raw_parquet("imoveis", source, raw_dir, load_date)
    stat_after = second.caminho.stat()

    partition = raw_dir / "imoveis" / "data_carga=2026-12-29"
    assert len(list(partition.glob("*.parquet"))) == 1
    assert first.caminho == second.caminho
    assert stat_after.st_ino == stat_before.st_ino
    assert stat_after.st_mtime_ns == stat_before.st_mtime_ns


def test_gravar_raw_parquet_keeps_both_files_when_content_changes_same_day(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)
    source = tmp_path / "imoveis.csv"

    source.write_text("imovel_id,bairro\nIMV-00001,Centro\n", encoding="utf-8")
    first = gravar_raw_parquet("imoveis", source, raw_dir, load_date)

    source.write_text("imovel_id,bairro\nIMV-00001,Bela Vista\n", encoding="utf-8")
    second = gravar_raw_parquet("imoveis", source, raw_dir, load_date)

    partition = raw_dir / "imoveis" / "data_carga=2026-12-29"
    files = sorted(partition.glob("*.parquet"))
    assert first.caminho != second.caminho
    assert first.caminho.exists()
    assert second.caminho.exists()
    assert len(files) == 2


def test_gravar_raw_registros_parquet_writes_hash_addressed_partition_and_reuses(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)
    colunas = ("data_medicao", "precipitacao_mm")
    registros = [
        {"data_medicao": "2026-02-30", "precipitacao_mm": "12.5"},
        {"data_medicao": "2026-03-01", "precipitacao_mm": ""},
    ]
    payload = b'{"daily":{"time":["2026-02-30","2026-03-01"]}}'
    expected_hash = hashlib.sha256(payload).hexdigest()

    first = gravar_raw_registros_parquet(
        "chuva", colunas, registros, payload, raw_dir, load_date
    )
    expected_path = raw_dir / "chuva" / "data_carga=2026-12-29" / f"{expected_hash}.parquet"
    assert first.caminho == expected_path
    assert first.hash_sha256 == expected_hash
    assert first.fonte == "chuva"
    assert first.data_carga == load_date
    assert expected_path.exists()

    # Strings literais preservadas sem coerção de tipo
    assert pq.read_table(expected_path).to_pylist() == registros

    stat_before = first.caminho.stat()
    second = gravar_raw_registros_parquet(
        "chuva", colunas, registros, payload, raw_dir, load_date
    )
    stat_after = second.caminho.stat()
    assert second.caminho == first.caminho
    assert stat_after.st_ino == stat_before.st_ino
    assert stat_after.st_mtime_ns == stat_before.st_mtime_ns

    # Payload diferente no mesmo dia gera novo arquivo sem remover o anterior
    novo_payload = b'{"daily":{"time":["2026-02-30","2026-03-02"]}}'
    third = gravar_raw_registros_parquet(
        "chuva", colunas, registros, novo_payload, raw_dir, load_date
    )
    partition = raw_dir / "chuva" / "data_carga=2026-12-29"
    assert third.caminho != first.caminho
    assert first.caminho.exists()
    assert third.caminho.exists()
    assert len(list(partition.glob("*.parquet"))) == 2


def test_gravar_raw_json_parquet_writes_hash_addressed_partition_and_reuses(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)
    colunas = ("chamado_id", "cpf_solicitante", "data_abertura", "data_encerramento")
    source = tmp_path / "chamados.json"
    source.write_text(
        json.dumps(
            [
                {
                    "chamado_id": "CHM-000001",
                    "cpf_solicitante": "00123456789",
                    "data_abertura": "2026-02-30",
                    "data_encerramento": None,
                },
                {
                    "chamado_id": "CHM-000002",
                    "cpf_solicitante": "00987654321",
                    "data_abertura": "2026-12-29",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    expected_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    first = gravar_raw_json_parquet("chamados", source, colunas, raw_dir, load_date)
    expected_path = raw_dir / "chamados" / "data_carga=2026-12-29" / f"{expected_hash}.parquet"
    assert first.caminho == expected_path
    assert first.hash_sha256 == expected_hash
    assert first.fonte == "chamados"
    assert first.data_carga == load_date
    assert expected_path.exists()

    # Preserva strings literais (zeros à esquerda, datas inválidas, None/ausente -> "")
    assert pq.read_table(expected_path).to_pylist() == [
        {
            "chamado_id": "CHM-000001",
            "cpf_solicitante": "00123456789",
            "data_abertura": "2026-02-30",
            "data_encerramento": "",
        },
        {
            "chamado_id": "CHM-000002",
            "cpf_solicitante": "00987654321",
            "data_abertura": "2026-12-29",
            "data_encerramento": "",
        },
    ]

    stat_before = first.caminho.stat()
    second = gravar_raw_json_parquet("chamados", source, colunas, raw_dir, load_date)
    stat_after = second.caminho.stat()
    assert second.caminho == first.caminho
    assert stat_after.st_ino == stat_before.st_ino
    assert stat_after.st_mtime_ns == stat_before.st_mtime_ns

    # Conteúdo diferente no mesmo dia mantém ambos os arquivos na partição
    source.write_text(
        json.dumps(
            [
                {
                    "chamado_id": "CHM-000003",
                    "cpf_solicitante": "00111222333",
                    "data_abertura": "2026-12-29",
                    "data_encerramento": "",
                }
            ]
        ),
        encoding="utf-8",
    )
    third = gravar_raw_json_parquet("chamados", source, colunas, raw_dir, load_date)
    partition = raw_dir / "chamados" / "data_carga=2026-12-29"
    assert third.caminho != first.caminho
    assert first.caminho.exists()
    assert third.caminho.exists()
    assert len(list(partition.glob("*.parquet"))) == 2


def test_gravar_raw_json_parquet_rejects_invalid_root_or_item(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)
    colunas = ("chamado_id",)

    not_list = tmp_path / "not_list.json"
    not_list.write_text(json.dumps({"chamado_id": "CHM-1"}), encoding="utf-8")
    with pytest.raises(ValueError, match="lista JSON"):
        gravar_raw_json_parquet("chamados", not_list, colunas, raw_dir, load_date)

    bad_item = tmp_path / "bad_item.json"
    bad_item.write_text(json.dumps(["nao-eh-objeto"]), encoding="utf-8")
    with pytest.raises(ValueError, match="objeto JSON"):
        gravar_raw_json_parquet("chamados", bad_item, colunas, raw_dir, load_date)


def test_gravar_raw_xlsx_parquet_writes_hash_addressed_partition_and_reuses(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)
    colunas = (
        "ordem_servico_id",
        "codigo_texto",
        "data_invalida",
        "data_hora",
        "data_simples",
        "opcional",
        "prazo_horas",
    )
    source = tmp_path / "ordens_servico.xlsx"

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "ordens_servico"
    ws.append(list(colunas))
    ws.append(
        [
            "OS-000001",
            "00123",
            "2026-02-30 10:00:00",
            datetime(2026, 12, 29, 8, 30, 0),
            date(2026, 12, 29),
            None,
            24,
        ]
    )
    # Linha contendo apenas strings vazias/espaços deve ser ignorada
    ws.append(["", "   ", None, "", "", None, ""])
    ws_srv = wb.create_sheet(title="servicos")
    ws_srv.append(["servico_id", "nome", "prazo_horas"])
    ws_srv.append(["SRV-001", "Vazamento", 24])
    wb.save(source)

    expected_rows = [
        {
            "ordem_servico_id": "OS-000001",
            "codigo_texto": "00123",
            "data_invalida": "2026-02-30 10:00:00",
            "data_hora": "2026-12-29 08:30:00",
            # openpyxl lê células de data do Excel como datetime à meia-noite
            "data_simples": "2026-12-29 00:00:00",
            "opcional": "",
            "prazo_horas": "24",
        }
    ]
    expected_payload = json.dumps(
        {"sheet": "ordens_servico", "columns": colunas, "rows": expected_rows},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    expected_hash = hashlib.sha256(expected_payload).hexdigest()

    first = gravar_raw_xlsx_parquet(
        "ordens_servico",
        source,
        "ordens_servico",
        colunas,
        raw_dir,
        load_date,
    )
    srv_first = gravar_raw_xlsx_parquet(
        "servicos",
        source,
        "servicos",
        ("servico_id", "nome", "prazo_horas"),
        raw_dir,
        load_date,
    )
    expected_path = (
        raw_dir / "ordens_servico" / "data_carga=2026-12-29" / f"{expected_hash}.parquet"
    )
    assert first.caminho == expected_path
    assert first.hash_sha256 == expected_hash
    assert first.fonte == "ordens_servico"
    assert first.data_carga == load_date
    assert expected_path.exists()
    assert pq.read_table(expected_path).to_pylist() == expected_rows

    stat_before = first.caminho.stat()
    srv_stat_before = srv_first.caminho.stat()
    second = gravar_raw_xlsx_parquet(
        "ordens_servico",
        source,
        "ordens_servico",
        colunas,
        raw_dir,
        load_date,
    )
    stat_after = second.caminho.stat()
    assert second.caminho == first.caminho
    assert stat_after.st_ino == stat_before.st_ino
    assert stat_after.st_mtime_ns == stat_before.st_mtime_ns

    # Modificar apenas a aba ordens_servico gera novo arquivo para ela sem duplicar servicos
    ws.append(
        [
            "OS-000002",
            "00456",
            "",
            datetime(2026, 12, 29, 9, 0, 0),
            date(2026, 12, 29),
            "vinculo",
            48,
        ]
    )
    wb.save(source)
    third = gravar_raw_xlsx_parquet(
        "ordens_servico",
        source,
        "ordens_servico",
        colunas,
        raw_dir,
        load_date,
    )
    srv_second = gravar_raw_xlsx_parquet(
        "servicos",
        source,
        "servicos",
        ("servico_id", "nome", "prazo_horas"),
        raw_dir,
        load_date,
    )
    partition = raw_dir / "ordens_servico" / "data_carga=2026-12-29"
    srv_partition = raw_dir / "servicos" / "data_carga=2026-12-29"
    assert third.caminho != first.caminho
    assert first.caminho.exists()
    assert third.caminho.exists()
    assert len(list(partition.glob("*.parquet"))) == 2
    assert srv_second.caminho == srv_first.caminho
    assert srv_second.caminho.stat().st_ino == srv_stat_before.st_ino
    assert len(list(srv_partition.glob("*.parquet"))) == 1


def test_gravar_raw_xlsx_parquet_rejects_missing_sheet_or_empty_header(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    load_date = date(2026, 12, 29)
    colunas = ("servico_id", "nome", "prazo_horas")

    missing_sheet = tmp_path / "missing_sheet.xlsx"
    wb = openpyxl.Workbook()
    wb.save(missing_sheet)
    with pytest.raises(ValueError, match="Aba .* não encontrada"):
        gravar_raw_xlsx_parquet(
            "servicos",
            missing_sheet,
            "servicos",
            colunas,
            raw_dir,
            load_date,
        )

    empty_header = tmp_path / "empty_header.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    assert ws2 is not None
    ws2.title = "servicos"
    wb2.save(empty_header)
    with pytest.raises(ValueError, match="sem cabeçalho"):
        gravar_raw_xlsx_parquet(
            "servicos",
            empty_header,
            "servicos",
            colunas,
            raw_dir,
            load_date,
        )
