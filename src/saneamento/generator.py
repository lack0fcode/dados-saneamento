import csv
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

BAIRROS: tuple[str, ...] = (
    "Centro",
    "Jardim das Águas",
    "Vila Nova",
    "Parque Industrial",
    "Bela Vista",
    "Santa Luzia",
    "Alto da Serra",
    "Vila Esperança",
    "Jardim Botânico",
    "Porto Velho",
    "São Cristóvão",
    "Horizonte Azul",
)

CATEGORIAS: tuple[str, ...] = ("residencial", "comercial", "industrial", "publico")
PESOS_CATEGORIAS: tuple[float, ...] = (0.70, 0.18, 0.07, 0.05)

PRIMEIROS_NOMES: tuple[str, ...] = (
    "Ana",
    "Bruno",
    "Carla",
    "Diego",
    "Eduarda",
    "Felipe",
    "Gabriela",
    "Henrique",
    "Isabela",
    "João",
    "Larissa",
    "Marcos",
)

SOBRENOMES: tuple[str, ...] = (
    "Almeida",
    "Barbosa",
    "Cardoso",
    "Duarte",
    "Ferreira",
    "Gomes",
    "Lima",
    "Martins",
    "Nogueira",
    "Oliveira",
    "Pereira",
    "Ribeiro",
)

LOGRADOUROS: tuple[str, ...] = (
    "Rua das Acácias",
    "Avenida Brasil",
    "Rua do Comércio",
    "Travessa da Fonte",
    "Rua São José",
    "Avenida Central",
    "Rua das Palmeiras",
    "Alameda dos Ipês",
)

IMOVEIS_HEADERS: tuple[str, ...] = (
    "imovel_id",
    "nome_titular",
    "cpf_titular",
    "endereco_completo",
    "bairro",
    "categoria",
    "status",
    "data_cadastro",
    "data_inativacao",
)

FATURAS_HEADERS: tuple[str, ...] = (
    "fatura_id",
    "imovel_id",
    "mes_referencia",
    "data_emissao",
    "data_vencimento",
    "data_pagamento",
    "volume_faturado_m3",
    "valor_fatura",
    "status_pagamento",
)

CHAMADOS_COLUNAS: tuple[str, ...] = (
    "chamado_id",
    "imovel_id",
    "nome_solicitante",
    "cpf_solicitante",
    "tipo",
    "canal",
    "motivo_contato",
    "status",
    "data_abertura",
    "data_encerramento",
)

CANAIS_CHAMADO: tuple[str, ...] = ("telefone", "whatsapp", "app", "portal", "presencial")
PESOS_CANAIS_CHAMADO: tuple[float, ...] = (0.35, 0.25, 0.20, 0.12, 0.08)

MOTIVOS_POR_TIPO: dict[str, tuple[str, ...]] = {
    "reclamação": ("vazamento_esgoto", "entupimento_rede", "retorno_esgoto", "mau_cheiro"),
    "solicitação": (
        "ligacao_esgoto",
        "manutencao_ramal",
        "desobstrucao_preventiva",
        "segunda_via_fatura",
    ),
    "informação": (
        "duvida_tarifa",
        "consulta_prazo",
        "atualizacao_cadastral",
        "status_atendimento",
    ),
}

NUM_IMOVEIS_VALIDOS = 800

FAIXAS_VOLUME_M3: dict[str, tuple[float, float]] = {
    "residencial": (8.0, 28.0),
    "comercial": (20.0, 95.0),
    "industrial": (80.0, 420.0),
    "publico": (30.0, 150.0),
}

TARIFA_POR_M3: dict[str, float] = {
    "residencial": 6.80,
    "comercial": 9.50,
    "industrial": 12.20,
    "publico": 8.40,
}


def _gerar_cpf_ficticio(rng: random.Random) -> str:
    digitos = [rng.randint(0, 9) for _ in range(11)]
    return (
        f"{digitos[0]}{digitos[1]}{digitos[2]}."
        f"{digitos[3]}{digitos[4]}{digitos[5]}."
        f"{digitos[6]}{digitos[7]}{digitos[8]}-"
        f"{digitos[9]}{digitos[10]}"
    )


def _gerar_nome_ficticio(rng: random.Random) -> str:
    return f"{rng.choice(PRIMEIROS_NOMES)} {rng.choice(SOBRENOMES)}"


def _gerar_endereco_ficticio(rng: random.Random, bairro: str) -> str:
    numero = rng.randint(10, 2400)
    return f"{rng.choice(LOGRADOUROS)}, {numero} - {bairro}"


def _montar_linha_valida(
    rng: random.Random,
    indice: int,
    data_referencia: date,
) -> dict[str, str]:
    bairro = BAIRROS[(indice - 1) % len(BAIRROS)]
    categoria = rng.choices(CATEGORIAS, weights=PESOS_CATEGORIAS, k=1)[0]
    status = "inativo" if rng.random() < 0.10 else "ativo"
    dias_atras = rng.randint(30, 1460)
    data_cadastro = data_referencia - timedelta(days=dias_atras)
    data_inativacao = ""
    if status == "inativo":
        dias_ativo = rng.randint(1, max(1, dias_atras - 1))
        data_inativacao = (data_cadastro + timedelta(days=dias_ativo)).isoformat()

    return {
        "imovel_id": f"IMV-{indice:05d}",
        "nome_titular": _gerar_nome_ficticio(rng),
        "cpf_titular": _gerar_cpf_ficticio(rng),
        "endereco_completo": _gerar_endereco_ficticio(rng, bairro),
        "bairro": bairro,
        "categoria": categoria,
        "status": status,
        "data_cadastro": data_cadastro.isoformat(),
        "data_inativacao": data_inativacao,
    }


def _montar_erros_propositais(
    rng: random.Random,
    validos: list[dict[str, str]],
    data_referencia: date,
) -> list[dict[str, str]]:
    erros: list[dict[str, str]] = []

    # 3 registros duplicados (reutilizam imovel_id de registros válidos)
    for idx in (0, 10, 25):
        copia = dict(validos[idx])
        erros.append(copia)

    # 4 registros com campo_obrigatorio ausente
    campos_faltantes = ("imovel_id", "bairro", "categoria", "data_cadastro")
    for offset, campo in enumerate(campos_faltantes, start=1):
        imovel_id = f"IMV-ERR-OBR-{offset:03d}"
        linha = _montar_linha_valida(rng, NUM_IMOVEIS_VALIDOS + offset, data_referencia)
        linha["imovel_id"] = imovel_id
        linha[campo] = ""
        erros.append(linha)

    # 4 registros com data_incoerente
    data_futura = (data_referencia + timedelta(days=30)).isoformat()
    casos_data = [
        ("IMV-ERR-DAT-001", "ativo", data_futura, ""),
        ("IMV-ERR-DAT-002", "ativo", "2025-02-30", ""),
        (
            "IMV-ERR-DAT-003",
            "inativo",
            (data_referencia - timedelta(days=60)).isoformat(),
            (data_referencia - timedelta(days=120)).isoformat(),
        ),
        (
            "IMV-ERR-DAT-004",
            "ativo",
            (data_referencia - timedelta(days=90)).isoformat(),
            (data_referencia - timedelta(days=10)).isoformat(),
        ),
    ]
    for offset, (imovel_id, status, dt_cad, dt_inat) in enumerate(casos_data, start=1):
        linha = _montar_linha_valida(rng, NUM_IMOVEIS_VALIDOS + offset, data_referencia)
        linha.update(
            {
                "imovel_id": imovel_id,
                "categoria": "residencial",
                "status": status,
                "data_cadastro": dt_cad,
                "data_inativacao": dt_inat,
            }
        )
        erros.append(linha)

    return erros


def gerar_imoveis(output_path: Path, data_referencia: date, seed: int = 42) -> Path:
    """Gera o cadastro fictício e reproduzível de Imóveis do ERP em CSV."""
    rng = random.Random(seed)
    validos = [
        _montar_linha_valida(rng, indice, data_referencia)
        for indice in range(1, NUM_IMOVEIS_VALIDOS + 1)
    ]
    erros = _montar_erros_propositais(rng, validos, data_referencia)
    registros = validos + erros

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=IMOVEIS_HEADERS)
        writer.writeheader()
        writer.writerows(registros)

    return output_path


def _ultimos_12_meses(data_referencia: date) -> list[date]:
    ano = data_referencia.year
    mes = data_referencia.month
    meses: list[date] = []
    for _ in range(12):
        meses.append(date(ano, mes, 1))
        mes -= 1
        if mes == 0:
            mes = 12
            ano -= 1
    meses.reverse()
    return meses


def _parse_data_iso_ou_none(valor: str) -> date | None:
    limpo = valor.strip()
    if len(limpo) != 10:
        return None
    try:
        return date.fromisoformat(limpo)
    except ValueError:
        return None


def _classificar_imoveis_csv(
    imoveis_csv: Path,
    data_referencia: date,
) -> tuple[list[tuple[str, str, date, date | None]], list[str]]:
    imoveis_validos: list[tuple[str, str, date, date | None]] = []
    imoveis_rejeitaveis: list[str] = []
    ids_vistos: set[str] = set()

    with imoveis_csv.open("r", encoding="utf-8", newline="") as handle:
        for linha in csv.DictReader(handle):
            imovel_id = (linha.get("imovel_id") or "").strip()
            bairro = (linha.get("bairro") or "").strip()
            categoria = (linha.get("categoria") or "").strip().lower()
            status = (linha.get("status") or "").strip().lower()
            dt_cad_txt = (linha.get("data_cadastro") or "").strip()
            dt_inat_txt = (linha.get("data_inativacao") or "").strip()

            dt_cad = _parse_data_iso_ou_none(dt_cad_txt)
            dt_inat = _parse_data_iso_ou_none(dt_inat_txt) if dt_inat_txt else None

            eh_valido = (
                bool(imovel_id)
                and bool(bairro)
                and categoria in CATEGORIAS
                and status in ("ativo", "inativo")
                and dt_cad is not None
                and dt_cad <= data_referencia
                and (not dt_inat_txt or dt_inat is not None)
                and (dt_inat is None or (dt_cad <= dt_inat <= data_referencia))
                and not (status == "ativo" and dt_inat is not None)
            )
            if not eh_valido:
                if imovel_id and imovel_id not in ids_vistos:
                    imoveis_rejeitaveis.append(imovel_id)
                continue
            if imovel_id in ids_vistos:
                continue
            ids_vistos.add(imovel_id)
            assert dt_cad is not None
            imoveis_validos.append((imovel_id, categoria, dt_cad, dt_inat))

    imoveis_rejeitaveis = [iid for iid in imoveis_rejeitaveis if iid not in ids_vistos]
    return imoveis_validos, imoveis_rejeitaveis


def _montar_fatura_valida(
    rng: random.Random,
    fatura_id: str,
    imovel_id: str,
    categoria: str,
    mes_ref: date,
    data_referencia: date,
) -> dict[str, str]:
    data_emissao = mes_ref
    data_vencimento = data_emissao + timedelta(days=15)

    if data_vencimento > data_referencia:
        status_pagamento = "em_aberto"
        data_pagamento = ""
    elif rng.random() < 0.88:
        status_pagamento = "paga"
        limite_pagamento = min(data_vencimento + timedelta(days=7), data_referencia)
        dias_ate_pagamento = rng.randint(0, max(0, (limite_pagamento - data_emissao).days))
        data_pagamento = (data_emissao + timedelta(days=dias_ate_pagamento)).isoformat()
    else:
        status_pagamento = "vencida"
        data_pagamento = ""

    vol_min, vol_max = FAIXAS_VOLUME_M3.get(categoria, (8.0, 28.0))
    volume = round(rng.uniform(vol_min, vol_max), 2)
    tarifa = TARIFA_POR_M3.get(categoria, 6.80)
    valor = round(volume * tarifa + 22.50, 2)

    return {
        "fatura_id": fatura_id,
        "imovel_id": imovel_id,
        "mes_referencia": mes_ref.strftime("%Y-%m"),
        "data_emissao": data_emissao.isoformat(),
        "data_vencimento": data_vencimento.isoformat(),
        "data_pagamento": data_pagamento,
        "volume_faturado_m3": f"{volume:.2f}",
        "valor_fatura": f"{valor:.2f}",
        "status_pagamento": status_pagamento,
    }


def _montar_erros_faturas(
    validas: list[dict[str, str]],
    imoveis_rejeitaveis: list[str],
    data_referencia: date,
) -> list[dict[str, str]]:
    if not validas:
        return []

    def _pegar_valida(idx: int) -> dict[str, str]:
        return dict(validas[idx % len(validas)])

    mes_base = date(data_referencia.year, data_referencia.month, 1)
    erros: list[dict[str, str]] = []

    # 3 duplicados: 2 cópias exatas + 1 novo fatura_id repetindo (imovel_id, mes_referencia)
    erros.append(_pegar_valida(0))
    erros.append(_pegar_valida(1))
    dup_grao = _pegar_valida(2)
    dup_grao["fatura_id"] = "FAT-ERR-DUP-001"
    erros.append(dup_grao)

    # 4 campo_obrigatorio
    campos_obrigatorios = ("fatura_id", "imovel_id", "mes_referencia", "valor_fatura")
    for offset, campo in enumerate(campos_obrigatorios, start=1):
        linha = _pegar_valida(offset + 2)
        linha["fatura_id"] = f"FAT-ERR-OBR-{offset:03d}"
        linha[campo] = ""
        erros.append(linha)

    # 4 data_incoerente
    dt_emissao_base = mes_base.isoformat()
    dt_emissao_dia_05 = (mes_base + timedelta(days=5)).isoformat()
    dt_venc_dia_02 = (mes_base + timedelta(days=2)).isoformat()
    dt_pag_futura = (data_referencia + timedelta(days=10)).isoformat()
    dt_venc_ok = (mes_base + timedelta(days=15)).isoformat()

    casos_data = [
        ("FAT-ERR-DAT-001", "2026-13", dt_emissao_base, dt_venc_ok, "", "em_aberto"),
        ("FAT-ERR-DAT-002", mes_base.strftime("%Y-%m"), "2026-02-30", dt_venc_ok, "", "em_aberto"),
        (
            "FAT-ERR-DAT-003",
            mes_base.strftime("%Y-%m"),
            dt_emissao_dia_05,
            dt_venc_dia_02,
            "",
            "em_aberto",
        ),
        (
            "FAT-ERR-DAT-004",
            mes_base.strftime("%Y-%m"),
            dt_emissao_base,
            dt_venc_ok,
            dt_pag_futura,
            "paga",
        ),
    ]
    for idx, (fat_id, mes_ref, dt_emi, dt_venc, dt_pag, status_pag) in enumerate(casos_data):
        linha = _pegar_valida(idx + 7)
        linha.update(
            {
                "fatura_id": fat_id,
                "mes_referencia": mes_ref,
                "data_emissao": dt_emi,
                "data_vencimento": dt_venc,
                "data_pagamento": dt_pag,
                "status_pagamento": status_pag,
            }
        )
        erros.append(linha)

    # 3 chave_inexistente (inclui o primeiro imóvel rejeitável de imoveis.csv, quando existir)
    terceiro_imovel_inexistente = (
        imoveis_rejeitaveis[0] if imoveis_rejeitaveis else "IMV-99903"
    )
    ids_inexistentes = ("IMV-99901", "IMV-99902", terceiro_imovel_inexistente)
    for offset, imovel_id_inexistente in enumerate(ids_inexistentes, start=1):
        erros.append(
            {
                "fatura_id": f"FAT-ERR-FK-{offset:03d}",
                "imovel_id": imovel_id_inexistente,
                "mes_referencia": mes_base.strftime("%Y-%m"),
                "data_emissao": dt_emissao_base,
                "data_vencimento": dt_venc_ok,
                "data_pagamento": "",
                "volume_faturado_m3": "15.00",
                "valor_fatura": "124.50",
                "status_pagamento": (
                    "em_aberto" if (mes_base + timedelta(days=15)) > data_referencia else "vencida"
                ),
            }
        )

    return erros


def gerar_faturas(
    output_path: Path,
    imoveis_csv: Path,
    data_referencia: date,
    seed: int = 42,
) -> Path:
    """Gera 12 meses fictícios e reproduzíveis de Faturas do ERP em CSV."""
    rng = random.Random(seed + 1)
    imoveis_validos, imoveis_rejeitaveis = _classificar_imoveis_csv(imoveis_csv, data_referencia)
    meses = _ultimos_12_meses(data_referencia)

    validas: list[dict[str, str]] = []
    sequencial = 1
    for imovel_id, categoria, dt_cadastro, dt_inativacao in imoveis_validos:
        mes_cadastro = date(dt_cadastro.year, dt_cadastro.month, 1)
        mes_inativacao = (
            date(dt_inativacao.year, dt_inativacao.month, 1)
            if dt_inativacao is not None
            else None
        )
        for mes_ref in meses:
            if mes_ref < mes_cadastro:
                continue
            if mes_inativacao is not None and mes_ref > mes_inativacao:
                continue
            validas.append(
                _montar_fatura_valida(
                    rng,
                    f"FAT-{sequencial:06d}",
                    imovel_id,
                    categoria,
                    mes_ref,
                    data_referencia,
                )
            )
            sequencial += 1

    erros = _montar_erros_faturas(validas, imoveis_rejeitaveis, data_referencia)
    registros = validas + erros

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FATURAS_HEADERS)
        writer.writeheader()
        writer.writerows(registros)

    return output_path


def _mapear_chuva_por_dia(
    registros_chuva: list[dict[str, str]],
    data_referencia: date,
) -> dict[date, float]:
    chuva_por_dia: dict[date, float] = {}
    for registro in registros_chuva:
        dt = _parse_data_iso_ou_none(registro.get("data_medicao") or "")
        if dt is None or dt > data_referencia or dt in chuva_por_dia:
            continue
        prec_txt = (registro.get("precipitacao_mm") or "").strip()
        if not prec_txt:
            continue
        try:
            precip = float(prec_txt)
        except ValueError:
            continue
        if not math.isfinite(precip) or precip < 0 or precip >= 1_000_000:
            continue
        chuva_por_dia[dt] = precip
    return chuva_por_dia


def _qtd_reclamacoes_para_chuva(rng: random.Random, precipitacao_mm: float) -> int:
    if precipitacao_mm < 1.0:
        return rng.randint(1, 2)
    if precipitacao_mm < 10.0:
        return rng.randint(2, 4)
    if precipitacao_mm < 25.0:
        return rng.randint(5, 8)
    return rng.randint(9, 14) + min(10, int(precipitacao_mm // 15))


def _montar_chamado_valido(
    rng: random.Random,
    chamado_id: str,
    imovel_id: str,
    tipo: str,
    data_abertura: date,
    data_referencia: date,
    precipitacao_mm: float,
) -> dict[str, str]:
    canal = rng.choices(CANAIS_CHAMADO, weights=PESOS_CANAIS_CHAMADO, k=1)[0]
    if tipo == "reclamação" and precipitacao_mm >= 10.0:
        motivo_contato = rng.choices(
            MOTIVOS_POR_TIPO["reclamação"],
            weights=(0.35, 0.35, 0.25, 0.05),
            k=1,
        )[0]
    else:
        motivo_contato = rng.choice(MOTIVOS_POR_TIPO[tipo])

    dias_ate_ref = (data_referencia - data_abertura).days
    if dias_ate_ref <= 5 and rng.random() < 0.65:
        status = "aberto"
        data_encerramento = ""
    else:
        status = "encerrado"
        dias_resolucao = rng.randint(0, min(10, dias_ate_ref))
        data_encerramento = (data_abertura + timedelta(days=dias_resolucao)).isoformat()

    return {
        "chamado_id": chamado_id,
        "imovel_id": imovel_id,
        "nome_solicitante": _gerar_nome_ficticio(rng),
        "cpf_solicitante": _gerar_cpf_ficticio(rng),
        "tipo": tipo,
        "canal": canal,
        "motivo_contato": motivo_contato,
        "status": status,
        "data_abertura": data_abertura.isoformat(),
        "data_encerramento": data_encerramento,
    }


def _montar_erros_chamados(
    validos: list[dict[str, str]],
    imoveis_rejeitaveis: list[str],
    data_referencia: date,
) -> list[dict[str, str]]:
    if not validos:
        return []

    def _pegar_valido(idx: int) -> dict[str, str]:
        return dict(validos[idx % len(validos)])

    erros: list[dict[str, str]] = []

    # 3 duplicados (reutilizam chamado_id de registros válidos)
    for idx in (0, 5, 10):
        erros.append(_pegar_valido(idx))

    # 4 campo_obrigatorio
    campos_obrigatorios = ("chamado_id", "imovel_id", "tipo", "data_abertura")
    for offset, campo in enumerate(campos_obrigatorios, start=1):
        linha = _pegar_valido(offset)
        linha["chamado_id"] = f"CHM-ERR-OBR-{offset:03d}"
        linha[campo] = ""
        erros.append(linha)

    # 4 data_incoerente
    casos_data = [
        ("CHM-ERR-DAT-001", "2026-02-30", "", "aberto"),
        (
            "CHM-ERR-DAT-002",
            (data_referencia + timedelta(days=10)).isoformat(),
            "",
            "aberto",
        ),
        (
            "CHM-ERR-DAT-003",
            (data_referencia - timedelta(days=5)).isoformat(),
            (data_referencia - timedelta(days=10)).isoformat(),
            "encerrado",
        ),
        (
            "CHM-ERR-DAT-004",
            (data_referencia - timedelta(days=10)).isoformat(),
            (data_referencia - timedelta(days=5)).isoformat(),
            "aberto",
        ),
    ]
    for offset, (chamado_id, dt_abertura, dt_encerramento, status) in enumerate(
        casos_data, start=1
    ):
        linha = _pegar_valido(offset + 4)
        linha.update(
            {
                "chamado_id": chamado_id,
                "data_abertura": dt_abertura,
                "data_encerramento": dt_encerramento,
                "status": status,
            }
        )
        erros.append(linha)

    # 3 chave_inexistente (inclui o primeiro imóvel rejeitável de imoveis.csv, quando existir)
    terceiro_imovel_inexistente = (
        imoveis_rejeitaveis[0] if imoveis_rejeitaveis else "IMV-99903"
    )
    ids_inexistentes = ("IMV-99901", "IMV-99902", terceiro_imovel_inexistente)
    dt_abertura_fk = (data_referencia - timedelta(days=2)).isoformat()
    for offset, imovel_id_inexistente in enumerate(ids_inexistentes, start=1):
        linha = _pegar_valido(offset + 8)
        linha.update(
            {
                "chamado_id": f"CHM-ERR-FK-{offset:03d}",
                "imovel_id": imovel_id_inexistente,
                "tipo": "reclamação",
                "canal": "telefone",
                "motivo_contato": "vazamento_esgoto",
                "status": "aberto",
                "data_abertura": dt_abertura_fk,
                "data_encerramento": "",
            }
        )
        erros.append(linha)

    return erros


def gerar_chamados(
    output_path: Path,
    imoveis_csv: Path,
    registros_chuva: list[dict[str, str]],
    data_referencia: date,
    seed: int = 42,
) -> Path:
    """Gera 12 meses fictícios e reproduzíveis de Chamados do CRM correlacionados à chuva."""
    rng = random.Random(seed + 2)
    imoveis_validos, imoveis_rejeitaveis = _classificar_imoveis_csv(imoveis_csv, data_referencia)
    chuva_por_dia = _mapear_chuva_por_dia(registros_chuva, data_referencia)

    validos: list[dict[str, str]] = []
    sequencial = 1
    data_inicio = data_referencia - timedelta(days=364)
    for offset in range(365):
        dia = data_inicio + timedelta(days=offset)
        elegiveis = [
            imovel_id
            for imovel_id, _categoria, dt_cad, dt_inat in imoveis_validos
            if dt_cad <= dia and (dt_inat is None or dt_inat >= dia)
        ]
        if not elegiveis:
            continue

        precip = chuva_por_dia.get(dia, 0.0)
        contagens = (
            ("solicitação", rng.randint(1, 3)),
            ("informação", rng.randint(1, 3)),
            ("reclamação", _qtd_reclamacoes_para_chuva(rng, precip)),
        )
        for tipo, quantidade in contagens:
            for _ in range(quantidade):
                imovel_id = rng.choice(elegiveis)
                validos.append(
                    _montar_chamado_valido(
                        rng,
                        f"CHM-{sequencial:06d}",
                        imovel_id,
                        tipo,
                        dia,
                        data_referencia,
                        precip,
                    )
                )
                sequencial += 1

    erros = _montar_erros_chamados(validos, imoveis_rejeitaveis, data_referencia)
    registros = validos + erros

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(registros, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path
