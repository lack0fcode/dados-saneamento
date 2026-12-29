import csv
import json
import math
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import openpyxl

from saneamento.chuva import extrair_registros_chuva, ler_chuva_fixture
from saneamento.generator import (
    CHAMADOS_COLUNAS,
    ORDENS_SERVICO_COLUNAS,
    ORDENS_SERVICO_SHEET,
    SERVICOS_COLUNAS,
    SERVICOS_SHEET,
    gerar_chamados,
    gerar_faturas,
    gerar_imoveis,
    gerar_ordens_servico,
)
from tests.helpers import pearson

FIXTURE_CHUVA_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "fixtures" / "open_meteo_chuva.json"
)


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


def test_gerar_chamados_is_deterministic_with_fixed_seed(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)
    registros_chuva = extrair_registros_chuva(ler_chuva_fixture(FIXTURE_CHUVA_PATH))

    first = gerar_chamados(
        tmp_path / "chamados_a.json", imoveis_csv, registros_chuva, ref_date, seed=42
    )
    second = gerar_chamados(
        tmp_path / "chamados_b.json", imoveis_csv, registros_chuva, ref_date, seed=42
    )

    assert first.read_bytes() == second.read_bytes()


def test_gerar_chamados_correlates_reclamacoes_with_rain_and_includes_four_error_classes(
    tmp_path: Path,
) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)
    registros_chuva = extrair_registros_chuva(ler_chuva_fixture(FIXTURE_CHUVA_PATH))
    output = gerar_chamados(
        tmp_path / "chamados.json", imoveis_csv, registros_chuva, ref_date, seed=42
    )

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

    rows = json.loads(output.read_text(encoding="utf-8"))
    assert isinstance(rows, list)
    assert len(rows) > 1500
    assert tuple(rows[0].keys()) == CHAMADOS_COLUNAS

    tipos = {r["tipo"] for r in rows if r["tipo"]}
    assert tipos == {"solicitação", "informação", "reclamação"}

    # Cobertura de pelo menos 12 meses distintos
    valid_months = set()
    for r in rows:
        dt_txt = r["data_abertura"]
        if len(dt_txt) == 10:
            try:
                dt = date.fromisoformat(dt_txt)
            except ValueError:
                continue
            if dt <= ref_date:
                valid_months.add(dt.strftime("%Y-%m"))
    assert len(valid_months) >= 12

    # Correlação visível entre chuva diária e reclamações válidas (excluindo erros propositais)
    chuva_por_dia: dict[date, float] = {}
    for ch in registros_chuva:
        dt_txt = ch["data_medicao"]
        prec_txt = ch["precipitacao_mm"]
        if len(dt_txt) != 10 or not prec_txt:
            continue
        try:
            dt = date.fromisoformat(dt_txt)
            prec = float(prec_txt)
        except ValueError:
            continue
        if dt <= ref_date and math.isfinite(prec) and prec >= 0 and dt not in chuva_por_dia:
            chuva_por_dia[dt] = prec

    reclamacoes_por_dia: Counter[date] = Counter()
    ids_vistos: set[str] = set()
    for r in rows:
        cid = r["chamado_id"]
        if not cid or cid.startswith("CHM-ERR-") or cid in ids_vistos:
            continue
        ids_vistos.add(cid)
        if r["tipo"] == "reclamação":
            reclamacoes_por_dia[date.fromisoformat(r["data_abertura"])] += 1

    dias = sorted(chuva_por_dia)
    xs = [chuva_por_dia[d] for d in dias]
    ys = [float(reclamacoes_por_dia[d]) for d in dias]
    dry = [reclamacoes_por_dia[d] for d in dias if chuva_por_dia[d] == 0.0]
    heavy = [reclamacoes_por_dia[d] for d in dias if chuva_por_dia[d] >= 20.0]
    assert len(dry) > 0 and len(heavy) > 0
    assert (sum(heavy) / len(heavy)) >= 3.0 * (sum(dry) / len(dry))
    assert pearson(xs, ys) > 0.65

    # Erros propositais: duplicado
    non_empty_ids = [r["chamado_id"] for r in rows if r["chamado_id"]]
    assert len(non_empty_ids) - len(set(non_empty_ids)) >= 3

    # Erros propositais: campo_obrigatorio
    missing_required = [
        r
        for r in rows
        if not r["chamado_id"] or not r["imovel_id"] or not r["tipo"] or not r["data_abertura"]
    ]
    assert len(missing_required) == 4

    # Erros propositais: data_incoerente
    incoherent = 0
    for r in rows:
        if not r["chamado_id"] or not r["imovel_id"] or not r["tipo"] or not r["data_abertura"]:
            continue
        try:
            dt_ab = date.fromisoformat(r["data_abertura"])
        except ValueError:
            incoherent += 1
            continue
        if dt_ab > ref_date:
            incoherent += 1
            continue
        dt_enc_txt = r["data_encerramento"]
        if dt_enc_txt:
            try:
                dt_enc = date.fromisoformat(dt_enc_txt)
            except ValueError:
                incoherent += 1
                continue
            if dt_enc < dt_ab or dt_enc > ref_date or r["status"] == "aberto":
                incoherent += 1
    assert incoherent == 4

    # Erros propositais: chave_inexistente
    missing_fk = [
        r
        for r in rows
        if r["chamado_id"]
        and r["imovel_id"]
        and r["tipo"]
        and r["data_abertura"]
        and r["imovel_id"] not in valid_imovel_ids
    ]
    assert len(missing_fk) == 3


def test_gerar_chamados_ignores_overflow_and_non_finite_rain_values(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)
    registros_chuva = [
        {"data_medicao": "2026-12-23", "precipitacao_mm": "10.0"},
        {"data_medicao": "2026-12-24", "precipitacao_mm": "1e12"},
        {"data_medicao": "2026-12-25", "precipitacao_mm": "NaN"},
        {"data_medicao": "2026-12-26", "precipitacao_mm": "-5.0"},
        {"data_medicao": "2026-12-27", "precipitacao_mm": "Infinity"},
        {"data_medicao": "2026-12-28", "precipitacao_mm": "1000000"},
    ]

    output = gerar_chamados(
        tmp_path / "chamados_overflow.json", imoveis_csv, registros_chuva, ref_date, seed=42
    )
    rows = json.loads(output.read_text(encoding="utf-8"))

    reclamacoes_validas_por_dia: Counter[str] = Counter()
    ids_vistos: set[str] = set()
    for r in rows:
        cid = r["chamado_id"]
        if not cid or cid.startswith("CHM-ERR-") or cid in ids_vistos:
            continue
        ids_vistos.add(cid)
        if r["tipo"] == "reclamação":
            reclamacoes_validas_por_dia[r["data_abertura"]] += 1

    # Valores inválidos (NaN, negativo, infinito, overflow >= 1_000_000) caem no baseline (1..2)
    for dt_invalida in ("2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"):
        assert 1 <= reclamacoes_validas_por_dia[dt_invalida] <= 2


def test_gerar_ordens_servico_is_deterministic_with_fixed_seed(tmp_path: Path) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)
    registros_chuva = extrair_registros_chuva(ler_chuva_fixture(FIXTURE_CHUVA_PATH))
    chamados_json = gerar_chamados(
        tmp_path / "chamados.json", imoveis_csv, registros_chuva, ref_date, seed=42
    )

    first = gerar_ordens_servico(
        tmp_path / "os_a.xlsx",
        imoveis_csv,
        chamados_json,
        registros_chuva,
        ref_date,
        seed=42,
    )
    second = gerar_ordens_servico(
        tmp_path / "os_b.xlsx",
        imoveis_csv,
        chamados_json,
        registros_chuva,
        ref_date,
        seed=42,
    )

    assert first.read_bytes() == second.read_bytes()


def test_gerar_ordens_servico_produces_expected_volume_patterns_and_four_error_classes(
    tmp_path: Path,
) -> None:
    ref_date = date(2026, 12, 29)
    imoveis_csv = gerar_imoveis(tmp_path / "imoveis.csv", ref_date, seed=42)
    registros_chuva = extrair_registros_chuva(ler_chuva_fixture(FIXTURE_CHUVA_PATH))
    chamados_json = gerar_chamados(
        tmp_path / "chamados.json", imoveis_csv, registros_chuva, ref_date, seed=42
    )
    output = gerar_ordens_servico(
        tmp_path / "ordens_servico.xlsx",
        imoveis_csv,
        chamados_json,
        registros_chuva,
        ref_date,
        seed=42,
    )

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
    chamados_rows = json.loads(chamados_json.read_text(encoding="utf-8"))
    valid_chamado_ids = {
        r["chamado_id"]
        for r in chamados_rows
        if r["chamado_id"]
        and r["imovel_id"] in valid_imovel_ids
        and r["tipo"] in {"solicitação", "informação", "reclamação"}
        and r["data_abertura"]
        and not r["chamado_id"].startswith("CHM-ERR-")
    }

    wb = openpyxl.load_workbook(output, read_only=True, data_only=True)
    try:
        assert SERVICOS_SHEET in wb.sheetnames
        assert ORDENS_SERVICO_SHEET in wb.sheetnames

        servicos_sheet_rows = list(wb[SERVICOS_SHEET].iter_rows(values_only=True))
        assert tuple(servicos_sheet_rows[0]) == SERVICOS_COLUNAS
        servicos = [
            {
                col: ("" if val is None else str(val))
                for col, val in zip(SERVICOS_COLUNAS, row, strict=True)
            }
            for row in servicos_sheet_rows[1:]
        ]
        assert len(servicos) == 5
        assert {s["nome"] for s in servicos} == {
            "Vazamento",
            "Entupimento",
            "Manutenção de rede",
            "Ligação de esgoto",
            "Inspeção",
        }
        prazo_por_servico = {s["servico_id"]: int(s["prazo_horas"]) for s in servicos}
        assert all(p > 0 for p in prazo_por_servico.values())

        os_sheet_rows = list(wb[ORDENS_SERVICO_SHEET].iter_rows(values_only=True))
        assert tuple(os_sheet_rows[0]) == ORDENS_SERVICO_COLUNAS
        assert set(ORDENS_SERVICO_COLUNAS).isdisjoint(
            {
                "nome_titular",
                "cpf_titular",
                "cpf_hmac",
                "endereco_completo",
                "nome_solicitante",
                "cpf_solicitante",
            }
        )
        rows = [
            {
                col: ("" if val is None else str(val))
                for col, val in zip(ORDENS_SERVICO_COLUNAS, row, strict=True)
            }
            for row in os_sheet_rows[1:]
        ]
    finally:
        wb.close()

    # Volume ~3.000 OS
    assert 2700 <= len(rows) <= 3500

    valid_rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for r in rows:
        oid = r["ordem_servico_id"]
        if not oid or oid.startswith("OS-ERR-") or oid in seen_ids:
            continue
        seen_ids.add(oid)
        valid_rows.append(r)

    # Cobertura de 12 meses, todos os 5 serviços e todos os 4 status
    valid_months = {r["data_abertura"][:7] for r in valid_rows}
    assert len(valid_months) >= 12
    assert {r["servico_id"] for r in valid_rows} == set(prazo_por_servico.keys())
    statuses = {r["status"] for r in valid_rows}
    assert statuses == {"aberta", "em_andamento", "concluida", "cancelada"}

    # Backlog e canceladas
    assert sum(1 for r in valid_rows if r["status"] in {"aberta", "em_andamento"}) > 0
    assert sum(1 for r in valid_rows if r["status"] == "cancelada") > 0

    # OS concluídas no prazo e fora do prazo
    no_prazo = 0
    fora_prazo = 0
    for r in valid_rows:
        if r["status"] != "concluida":
            continue
        ts_ab = datetime.fromisoformat(r["data_abertura"])
        ts_conc = datetime.fromisoformat(r["data_conclusao"])
        horas = (ts_conc - ts_ab).total_seconds() / 3600.0
        if horas <= prazo_por_servico[r["servico_id"]]:
            no_prazo += 1
        else:
            fora_prazo += 1
    assert no_prazo > 0 and fora_prazo > 0

    # OS com vínculo a Chamado válido e abertas diretamente
    com_chamado = [r for r in valid_rows if r["chamado_id"]]
    sem_chamado = [r for r in valid_rows if not r["chamado_id"]]
    assert len(com_chamado) > 0 and len(sem_chamado) > 0
    assert all(r["chamado_id"] in valid_chamado_ids for r in com_chamado)

    # Reincidência em até 30 dias corridos (apenas OS não canceladas)
    aberturas_por_chave: dict[tuple[str, str], list[date]] = {}
    for r in valid_rows:
        if r["status"] == "cancelada":
            continue
        chave = (r["imovel_id"], r["servico_id"])
        aberturas_por_chave.setdefault(chave, []).append(
            datetime.fromisoformat(r["data_abertura"]).date()
        )
    reincidentes = 0
    for datas in aberturas_por_chave.values():
        datas.sort()
        for prev, curr in zip(datas, datas[1:], strict=False):
            if 0 <= (curr - prev).days <= 30:
                reincidentes += 1
    assert reincidentes > 0

    # Correlação de vazamentos/entupimentos com chuva
    chuva_por_dia: dict[date, float] = {}
    for ch in registros_chuva:
        dt_txt = ch["data_medicao"]
        prec_txt = ch["precipitacao_mm"]
        if len(dt_txt) != 10 or not prec_txt:
            continue
        try:
            dt = date.fromisoformat(dt_txt)
            prec = float(prec_txt)
        except ValueError:
            continue
        if dt <= ref_date and math.isfinite(prec) and prec >= 0 and dt not in chuva_por_dia:
            chuva_por_dia[dt] = prec

    vaz_ent_por_dia: Counter[date] = Counter()
    for r in valid_rows:
        if r["servico_id"] in {"SRV-001", "SRV-002"}:
            vaz_ent_por_dia[datetime.fromisoformat(r["data_abertura"]).date()] += 1

    dias = sorted(chuva_por_dia)
    xs = [chuva_por_dia[d] for d in dias]
    ys = [float(vaz_ent_por_dia[d]) for d in dias]
    dry = [vaz_ent_por_dia[d] for d in dias if chuva_por_dia[d] == 0.0]
    heavy = [vaz_ent_por_dia[d] for d in dias if chuva_por_dia[d] >= 20.0]
    assert len(dry) > 0 and len(heavy) > 0
    assert (sum(heavy) / len(heavy)) >= 3.0 * (sum(dry) / len(dry))
    assert pearson(xs, ys) > 0.65

    # Erros propositais das 4 classes
    non_empty_ids = [r["ordem_servico_id"] for r in rows if r["ordem_servico_id"]]
    assert len(non_empty_ids) - len(set(non_empty_ids)) == 3

    missing_required = [
        r
        for r in rows
        if not r["ordem_servico_id"]
        or not r["imovel_id"]
        or not r["servico_id"]
        or not r["data_abertura"]
    ]
    assert len(missing_required) == 4

    incoherent = 0
    for r in rows:
        if (
            not r["ordem_servico_id"]
            or not r["imovel_id"]
            or not r["servico_id"]
            or not r["data_abertura"]
        ):
            continue
        try:
            dt_ab = datetime.fromisoformat(r["data_abertura"])
        except ValueError:
            incoherent += 1
            continue
        if dt_ab.date() > ref_date:
            incoherent += 1
            continue
        if r["data_conclusao"]:
            try:
                dt_conc = datetime.fromisoformat(r["data_conclusao"])
            except ValueError:
                incoherent += 1
                continue
            if dt_conc < dt_ab or dt_conc.date() > ref_date or r["status"] != "concluida":
                incoherent += 1
    assert incoherent == 4

    missing_fk = [
        r
        for r in rows
        if r["ordem_servico_id"].startswith("OS-ERR-FK-")
        and (
            r["imovel_id"] not in valid_imovel_ids
            or r["servico_id"] not in prazo_por_servico
            or (r["chamado_id"] and r["chamado_id"] not in valid_chamado_ids)
        )
    ]
    assert len(missing_fk) == 5
