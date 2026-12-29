import csv
from datetime import date
from pathlib import Path

from saneamento.generator import gerar_imoveis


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
