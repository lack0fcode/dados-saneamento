import hashlib
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq

from saneamento.raw import gravar_raw_parquet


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
