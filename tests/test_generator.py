import csv
from datetime import date
from pathlib import Path

from saneamento.generator import gerar_faturas, gerar_imoveis


def test_gerar_imoveis_is_deterministic_with_fixed_seed(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    first = gerar_imoveis(tmp_path / "a.csv", ref_date, seed=42)
    second = gerar_imoveis(tmp_path / "b.csv", ref_date, seed=42)

    assert first.read_bytes() == second.read_bytes()


def test_gerar_imoveis_produces_expected_domain_distribution_and_errors(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    output = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)

    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    # ~800 imóveis válidos + 11 registros com erro proposital
    assert 800 <= len(rows) <= 820

    expected_headers = [
        "imovel_id",
        "nome_titular",
        "cpf_titular",
        "endereco_completo",
        "bairro",
        "categoria",
        "status",
        "data_cadastro",
        "data_inativacao",
    ]
    assert list(rows[0].keys()) == expected_headers

    bairros = {r["bairro"] for r in rows if r["bairro"]}
    categorias = {r["categoria"] for r in rows if r["categoria"]}
    statuses = {r["status"] for r in rows if r["status"]}

    assert len(bairros) == 12
    assert categorias == {"residencial", "comercial", "industrial", "publico"}
    assert statuses == {"ativo", "inativo"}

    # Erros propositais: duplicado
    non_empty_ids = [r["imovel_id"] for r in rows if r["imovel_id"]]
    assert len(non_empty_ids) - len(set(non_empty_ids)) >= 3

    # Erros propositais: campo_obrigatorio
    missing_required = [
        r
        for r in rows
        if not r["imovel_id"] or not r["bairro"] or not r["categoria"] or not r["data_cadastro"]
    ]
    assert len(missing_required) >= 4

    # Erros propositais: data_incoerente (data inválida, futura, inativação < cadastro,
    # ou ativo com data_inativacao)
    incoherent = []
    for r in rows:
        dt_cad = r["data_cadastro"]
        dt_inat = r["data_inativacao"]
        if not dt_cad:
            continue
        try:
            parsed_cad = date.fromisoformat(dt_cad)
        except ValueError:
            incoherent.append(r)
            continue
        if parsed_cad > ref_date:
            incoherent.append(r)
            continue
        if dt_inat:
            try:
                parsed_inat = date.fromisoformat(dt_inat)
            except ValueError:
                incoherent.append(r)
                continue
            if parsed_inat < parsed_cad or parsed_inat > ref_date or r["status"] == "ativo":
                incoherent.append(r)
    assert len(incoherent) >= 4


def test_gerar_faturas_is_deterministic_with_fixed_seed(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)

    first = gerar_faturas(tmp_path / "faturas_a.csv", imoveis_csv, ref_date, seed=42)
    second = gerar_faturas(tmp_path / "faturas_b.csv", imoveis_csv, ref_date, seed=42)

    assert first.read_bytes() == second.read_bytes()


def test_gerar_faturas_produces_12_months_and_four_error_classes(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)
    output = gerar_faturas(tmp_path / "faturas.csv", imoveis_csv, ref_date, seed=42)

    with imoveis_csv.open(encoding="utf-8", newline="") as handle:
        imoveis_rows = list(csv.DictReader(handle))

    valid_imovel_ids = {
        r["imovel_id"]
        for r in imoveis_rows
        if r["imovel_id"]
        and r["bairro"]
        and r["categoria"] in {"residencial", "comercial", "industrial", "publico"}
        and r["status"] in {"ativo", "inativo"}
        and r["data_cadastro"]
        and not r["imovel_id"].startswith("IMV-ERR-")
    }

    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    expected_headers = [
        "fatura_id",
        "imovel_id",
        "mes_referencia",
        "data_emissao",
        "data_vencimento",
        "data_pagamento",
        "volume_faturado_m3",
        "valor_fatura",
        "status_pagamento",
    ]
    assert list(rows[0].keys()) == expected_headers

    # Sem dados pessoais em faturas.csv
    headers_set = set(expected_headers)
    assert headers_set.isdisjoint({"nome_titular", "cpf_titular", "cpf_hmac", "endereco_completo"})

    # 12 meses distintos válidos de referência (2026-01 a 2026-12)
    valid_months = {
        r["mes_referencia"]
        for r in rows
        if len(r["mes_referencia"]) == 7 and r["mes_referencia"][:4].isdigit()
        and 1 <= int(r["mes_referencia"][5:7]) <= 12
    }
    assert len(valid_months) == 12
    assert valid_months == {f"2026-{m:02d}" for m in range(1, 13)}

    # Valores positivos para registros preenchidos
    for r in rows:
        if r["volume_faturado_m3"]:
            assert float(r["volume_faturado_m3"]) > 0
        if r["valor_fatura"]:
            assert float(r["valor_fatura"]) > 0

    # Erros propositais: duplicado (por fatura_id e por imovel_id+mes_referencia)
    non_empty_ids = [r["fatura_id"] for r in rows if r["fatura_id"]]
    assert len(non_empty_ids) - len(set(non_empty_ids)) >= 2
    assert any(r["fatura_id"] == "FAT-ERR-DUP-001" for r in rows)

    # Erros propositais: campo_obrigatorio (fatura_id, imovel_id, mes_referencia, valor_fatura)
    missing_required = [
        r
        for r in rows
        if not r["fatura_id"]
        or not r["imovel_id"]
        or not r["mes_referencia"]
        or not r["valor_fatura"]
    ]
    assert len(missing_required) == 4

    # Erros propositais: data_incoerente
    incoherent = 0
    for r in rows:
        mes_ref = r["mes_referencia"]
        dt_emissao = r["data_emissao"]
        dt_venc = r["data_vencimento"]
        dt_pag = r["data_pagamento"]
        if not mes_ref or not r["fatura_id"] or not r["imovel_id"] or not r["valor_fatura"]:
            continue
        try:
            date.fromisoformat(f"{mes_ref}-01")
            parsed_emissao = date.fromisoformat(dt_emissao)
            parsed_venc = date.fromisoformat(dt_venc)
        except ValueError:
            incoherent += 1
            continue
        if parsed_venc < parsed_emissao:
            incoherent += 1
            continue
        if dt_pag:
            try:
                parsed_pag = date.fromisoformat(dt_pag)
            except ValueError:
                incoherent += 1
                continue
            if parsed_pag > ref_date:
                incoherent += 1
    assert incoherent == 4

    # Erros propositais: chave_inexistente
    missing_fk = [
        r
        for r in rows
        if r["imovel_id"]
        and r["fatura_id"]
        and r["mes_referencia"]
        and r["valor_fatura"]
        and r["imovel_id"] not in valid_imovel_ids
    ]
    assert len(missing_fk) == 3
