import contextlib
import csv
import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import openpyxl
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
        colunas = tuple(reader.fieldnames)
        registros = list(reader)
    return _registros_para_tabela_strings(colunas, registros)


def _registros_para_tabela_strings(
    colunas: tuple[str, ...],
    registros: list[dict[str, str]],
) -> pa.Table:
    dados: dict[str, list[str]] = {campo: [] for campo in colunas}
    for registro in registros:
        for campo in colunas:
            valor = registro.get(campo)
            dados[campo].append("" if valor is None else valor)
    schema = pa.schema([(campo, pa.string()) for campo in colunas])
    return pa.table(dados, schema=schema)


def _gravar_parquet_por_hash(
    fonte: str,
    hash_sha256: str,
    table_factory: Callable[[], pa.Table],
    raw_dir: Path,
    data_carga: date,
) -> RawArtifact:
    partition_dir = raw_dir / fonte / f"data_carga={data_carga.isoformat()}"
    target_path = partition_dir / f"{hash_sha256}.parquet"

    if not target_path.exists():
        partition_dir.mkdir(parents=True, exist_ok=True)
        table = table_factory()

        fd, tmp_name = tempfile.mkstemp(dir=partition_dir, suffix=".parquet.tmp")
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            pq.write_table(table, tmp_path)
            with contextlib.suppress(FileExistsError):
                os.link(tmp_path, target_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    return RawArtifact(
        fonte=fonte,
        data_carga=data_carga,
        hash_sha256=hash_sha256,
        caminho=target_path,
    )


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
    return _gravar_parquet_por_hash(
        fonte=fonte,
        hash_sha256=hash_sha256,
        table_factory=lambda: _csv_para_tabela_strings(source_csv),
        raw_dir=raw_dir,
        data_carga=data_carga,
    )


def _json_para_tabela_strings(source_json: Path, colunas: tuple[str, ...]) -> pa.Table:
    dados = json.loads(source_json.read_text(encoding="utf-8"))
    if not isinstance(dados, list):
        raise ValueError(f"Arquivo JSON deve conter uma lista JSON na raiz: {source_json}")
    registros: list[dict[str, str]] = []
    for indice, item in enumerate(dados, start=1):
        if not isinstance(item, dict):
            raise ValueError(
                f"Item {indice} do arquivo JSON deve ser um objeto JSON: {source_json}"
            )
        linha: dict[str, str] = {}
        for campo in colunas:
            valor = item.get(campo)
            linha[campo] = "" if valor is None else str(valor)
        registros.append(linha)
    return _registros_para_tabela_strings(colunas, registros)


def gravar_raw_json_parquet(
    fonte: str,
    source_json: Path,
    colunas: tuple[str, ...],
    raw_dir: Path,
    data_carga: date,
) -> RawArtifact:
    """Grava o JSON (lista de objetos) na camada raw em Parquet endereçado por hash."""
    hash_sha256 = _calcular_sha256(source_json)
    return _gravar_parquet_por_hash(
        fonte=fonte,
        hash_sha256=hash_sha256,
        table_factory=lambda: _json_para_tabela_strings(source_json, colunas),
        raw_dir=raw_dir,
        data_carga=data_carga,
    )


def gravar_raw_registros_parquet(
    fonte: str,
    colunas: tuple[str, ...],
    registros: list[dict[str, str]],
    payload_canonico: bytes,
    raw_dir: Path,
    data_carga: date,
) -> RawArtifact:
    """Grava registros estruturados na camada raw em Parquet endereçado por hash."""
    hash_sha256 = hashlib.sha256(payload_canonico).hexdigest()
    return _gravar_parquet_por_hash(
        fonte=fonte,
        hash_sha256=hash_sha256,
        table_factory=lambda: _registros_para_tabela_strings(colunas, registros),
        raw_dir=raw_dir,
        data_carga=data_carga,
    )


def _valor_celula_para_texto(valor: object) -> str:
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        return valor.isoformat(sep=" ", timespec="seconds")
    if isinstance(valor, date):
        return valor.isoformat()
    return str(valor)


def _extrair_registros_xlsx(
    source_xlsx: Path,
    sheet_name: str,
    colunas: tuple[str, ...],
) -> list[dict[str, str]]:
    wb = openpyxl.load_workbook(source_xlsx, read_only=True, data_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            raise ValueError(f"Aba '{sheet_name}' não encontrada em: {source_xlsx}")
        ws = wb[sheet_name]
        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if header_row is None or all(
            celula is None or str(celula).strip() == "" for celula in header_row
        ):
            raise ValueError(f"Aba '{sheet_name}' sem cabeçalho em: {source_xlsx}")

        indice_por_coluna: dict[str, int] = {
            str(celula).strip(): idx
            for idx, celula in enumerate(header_row)
            if celula is not None and str(celula).strip() != ""
        }

        registros: list[dict[str, str]] = []
        for row in rows_iter:
            if not row or all(celula is None or str(celula).strip() == "" for celula in row):
                continue
            linha: dict[str, str] = {}
            for campo in colunas:
                idx = indice_por_coluna.get(campo)
                valor = row[idx] if idx is not None and idx < len(row) else None
                linha[campo] = _valor_celula_para_texto(valor)
            registros.append(linha)
    finally:
        wb.close()

    return registros


def gravar_raw_xlsx_parquet(
    fonte: str,
    source_xlsx: Path,
    sheet_name: str,
    colunas: tuple[str, ...],
    raw_dir: Path,
    data_carga: date,
) -> RawArtifact:
    """Grava uma aba de planilha Excel (.xlsx) na camada raw em Parquet endereçado por hash.

    O hash é calculado sobre o conteúdo extraído da aba (e não sobre o arquivo .xlsx
    inteiro), para que alterações em outra aba não dupliquem Parquet de conteúdo igual.
    """
    registros = _extrair_registros_xlsx(source_xlsx, sheet_name, colunas)
    payload_canonico = json.dumps(
        {"sheet": sheet_name, "columns": colunas, "rows": registros},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return gravar_raw_registros_parquet(
        fonte=fonte,
        colunas=colunas,
        registros=registros,
        payload_canonico=payload_canonico,
        raw_dir=raw_dir,
        data_carga=data_carga,
    )
