import csv
import hashlib
import os
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


@dataclass(frozen=True)
class RawArtifact:
    fonte: str
    data_carga: date
    hash_sha256: str
    caminho: Path


def _calcular_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _csv_para_tabela_strings(source_csv: Path) -> pa.Table:
    with source_csv.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"Arquivo CSV sem cabeçalho: {source_csv}")
        colunas: dict[str, list[str]] = {campo: [] for campo in reader.fieldnames}
        for linha in reader:
            for campo in reader.fieldnames:
                valor = linha.get(campo)
                colunas[campo].append("" if valor is None else valor)

    schema = pa.schema([(campo, pa.string()) for campo in reader.fieldnames])
    return pa.table(colunas, schema=schema)


def gravar_raw_parquet(
    fonte: str,
    source_csv: Path,
    raw_dir: Path,
    data_carga: date,
) -> RawArtifact:
    """Grava o CSV na camada raw em Parquet imutável endereçado por hash.

    Caminho: ``<raw_dir>/<fonte>/data_carga=YYYY-MM-DD/<hash_sha256>.parquet``.
    Se o hash já existir na partição do dia, o arquivo existente é reaproveitado.
    """
    hash_sha256 = _calcular_sha256(source_csv)
    partition_dir = raw_dir / fonte / f"data_carga={data_carga.isoformat()}"
    target_path = partition_dir / f"{hash_sha256}.parquet"

    if target_path.exists():
        return RawArtifact(
            fonte=fonte,
            data_carga=data_carga,
            hash_sha256=hash_sha256,
            caminho=target_path,
        )

    partition_dir.mkdir(parents=True, exist_ok=True)
    table = _csv_para_tabela_strings(source_csv)

    fd, tmp_name = tempfile.mkstemp(dir=partition_dir, suffix=".parquet.tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        pq.write_table(table, tmp_path)
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return RawArtifact(
        fonte=fonte,
        data_carga=data_carga,
        hash_sha256=hash_sha256,
        caminho=target_path,
    )
