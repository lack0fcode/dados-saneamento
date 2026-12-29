import csv
import io
import json
import math
import random
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl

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

SERVICOS_SHEET = "servicos"
ORDENS_SERVICO_SHEET = "ordens_servico"

SERVICOS_COLUNAS: tuple[str, ...] = (
    "servico_id",
    "nome",
    "prazo_horas",
)

ORDENS_SERVICO_COLUNAS: tuple[str, ...] = (
    "ordem_servico_id",
    "imovel_id",
    "servico_id",
    "chamado_id",
    "status",
    "data_abertura",
    "data_conclusao",
)

CATALOGO_SERVICOS: tuple[tuple[str, str, int], ...] = (
    ("SRV-001", "Vazamento", 24),
    ("SRV-002", "Entupimento", 24),
    ("SRV-003", "Manutenção de rede", 72),
    ("SRV-004", "Ligação de esgoto", 120),
    ("SRV-005", "Inspeção", 48),
)

_PRAZO_POR_SERVICO: dict[str, int] = {
    servico_id: prazo for servico_id, _nome, prazo in CATALOGO_SERVICOS
}
_SERVICOS_CHUVA: tuple[str, ...] = ("SRV-001", "SRV-002")
_SERVICOS_OUTROS: tuple[str, ...] = ("SRV-003", "SRV-004", "SRV-005")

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


def _classificar_chamados_json(
    chamados_json: Path,
    valid_imovel_ids: set[str],
    data_referencia: date,
) -> tuple[list[tuple[str, str, date]], list[str]]:
    dados = json.loads(chamados_json.read_text(encoding="utf-8"))
    if not isinstance(dados, list):
        return [], []

    chamados_validos: list[tuple[str, str, date]] = []
    chamados_rejeitaveis: list[str] = []
    ids_vistos: set[str] = set()
    tipos_validos = set(MOTIVOS_POR_TIPO.keys())
    canais_validos = set(CANAIS_CHAMADO)

    for item in dados:
        if not isinstance(item, dict):
            continue
        chamado_id = str(item.get("chamado_id") or "").strip()
        imovel_id = str(item.get("imovel_id") or "").strip()
        tipo = str(item.get("tipo") or "").strip().lower()
        canal = str(item.get("canal") or "").strip().lower()
        motivo_contato = str(item.get("motivo_contato") or "").strip()
        status = str(item.get("status") or "").strip().lower()
        dt_ab_txt = str(item.get("data_abertura") or "").strip()
        dt_enc_txt = str(item.get("data_encerramento") or "").strip()

        dt_ab = _parse_data_iso_ou_none(dt_ab_txt)
        dt_enc = _parse_data_iso_ou_none(dt_enc_txt) if dt_enc_txt else None

        eh_valido = (
            bool(chamado_id)
            and bool(imovel_id)
            and imovel_id in valid_imovel_ids
            and tipo in tipos_validos
            and canal in canais_validos
            and bool(motivo_contato)
            and status in ("aberto", "encerrado")
            and dt_ab is not None
            and dt_ab <= data_referencia
            and (status != "encerrado" or dt_enc_txt != "")
            and (not dt_enc_txt or dt_enc is not None)
            and (dt_enc is None or (dt_ab <= dt_enc <= data_referencia))
            and not (status == "aberto" and dt_enc is not None)
        )
        if not eh_valido:
            if chamado_id and chamado_id not in ids_vistos:
                chamados_rejeitaveis.append(chamado_id)
            continue
        if chamado_id in ids_vistos:
            continue
        ids_vistos.add(chamado_id)
        assert dt_ab is not None
        chamados_validos.append((chamado_id, imovel_id, dt_ab))

    chamados_rejeitaveis = [cid for cid in chamados_rejeitaveis if cid not in ids_vistos]
    return chamados_validos, chamados_rejeitaveis


def _qtd_vazamento_entupimento_para_chuva(rng: random.Random, precipitacao_mm: float) -> int:
    if precipitacao_mm < 1.0:
        return rng.randint(2, 4)
    if precipitacao_mm < 10.0:
        return rng.randint(4, 6)
    if precipitacao_mm < 25.0:
        return rng.randint(8, 12)
    return rng.randint(13, 18) + min(8, int(precipitacao_mm // 15))


def _montar_ordem_servico_valida(
    rng: random.Random,
    ordem_servico_id: str,
    imovel_id: str,
    servico_id: str,
    chamado_id: str,
    dia: date,
    data_referencia: date,
    *,
    forcar_nao_cancelada: bool = False,
) -> dict[str, str]:
    hora_abertura = rng.randint(7, 19)
    minuto_abertura = rng.randint(0, 59)
    ts_abertura = datetime(dia.year, dia.month, dia.day, hora_abertura, minuto_abertura, 0)
    fim_referencia = datetime(
        data_referencia.year, data_referencia.month, data_referencia.day, 23, 59, 0
    )
    if ts_abertura > fim_referencia:
        ts_abertura = fim_referencia

    dias_ate_ref = (data_referencia - dia).days
    roll = rng.random()
    if dias_ate_ref <= 7:
        if roll < 0.30:
            status = "aberta"
        elif roll < 0.65:
            status = "em_andamento"
        elif roll < 0.93 or forcar_nao_cancelada:
            status = "concluida"
        else:
            status = "cancelada"
    elif not forcar_nao_cancelada and roll < 0.07:
        status = "cancelada"
    elif dias_ate_ref <= 20 and roll < 0.09:
        status = "em_andamento"
    else:
        status = "concluida"

    data_conclusao = ""
    if status == "concluida":
        prazo_horas = _PRAZO_POR_SERVICO[servico_id]
        if rng.random() < 0.75:
            duracao_horas = rng.randint(2, prazo_horas)
        else:
            duracao_horas = rng.randint(prazo_horas + 2, int(prazo_horas * 2.5))
        ts_conclusao = ts_abertura + timedelta(hours=duracao_horas)
        if ts_conclusao > fim_referencia:
            if ts_abertura >= fim_referencia:
                status = "aberta"
            else:
                ts_conclusao = fim_referencia
                data_conclusao = ts_conclusao.isoformat(sep=" ", timespec="seconds")
        else:
            data_conclusao = ts_conclusao.isoformat(sep=" ", timespec="seconds")

    return {
        "ordem_servico_id": ordem_servico_id,
        "imovel_id": imovel_id,
        "servico_id": servico_id,
        "chamado_id": chamado_id,
        "status": status,
        "data_abertura": ts_abertura.isoformat(sep=" ", timespec="seconds"),
        "data_conclusao": data_conclusao,
    }


def _montar_erros_ordens_servico(
    validas: list[dict[str, str]],
    imoveis_rejeitaveis: list[str],
    chamados_rejeitaveis: list[str],
    data_referencia: date,
) -> list[dict[str, str]]:
    if not validas:
        return []

    def _pegar_valida(idx: int) -> dict[str, str]:
        return dict(validas[idx % len(validas)])

    erros: list[dict[str, str]] = []

    # 3 duplicados (reutilizam ordem_servico_id de registros válidos)
    for idx in (0, 10, 25):
        erros.append(_pegar_valida(idx))

    # 4 campo_obrigatorio
    campos_obrigatorios = ("ordem_servico_id", "imovel_id", "servico_id", "data_abertura")
    for offset, campo in enumerate(campos_obrigatorios, start=1):
        linha = _pegar_valida(offset)
        linha["ordem_servico_id"] = f"OS-ERR-OBR-{offset:03d}"
        linha["chamado_id"] = ""
        linha[campo] = ""
        erros.append(linha)

    # 4 data_incoerente
    dt_ab_ref = datetime(
        (data_referencia - timedelta(days=5)).year,
        (data_referencia - timedelta(days=5)).month,
        (data_referencia - timedelta(days=5)).day,
        10,
        0,
        0,
    )
    dt_ab_futura = datetime(
        (data_referencia + timedelta(days=10)).year,
        (data_referencia + timedelta(days=10)).month,
        (data_referencia + timedelta(days=10)).day,
        10,
        0,
        0,
    )
    casos_data = [
        ("OS-ERR-DAT-001", "2026-02-30 10:00:00", "", "aberta"),
        (
            "OS-ERR-DAT-002",
            dt_ab_futura.isoformat(sep=" ", timespec="seconds"),
            "",
            "aberta",
        ),
        (
            "OS-ERR-DAT-003",
            dt_ab_ref.isoformat(sep=" ", timespec="seconds"),
            (dt_ab_ref - timedelta(hours=6)).isoformat(sep=" ", timespec="seconds"),
            "concluida",
        ),
        (
            "OS-ERR-DAT-004",
            dt_ab_ref.isoformat(sep=" ", timespec="seconds"),
            (dt_ab_ref + timedelta(hours=6)).isoformat(sep=" ", timespec="seconds"),
            "aberta",
        ),
    ]
    for offset, (ordem_id, dt_abertura, dt_conclusao, status) in enumerate(casos_data, start=1):
        linha = _pegar_valida(offset + 4)
        linha.update(
            {
                "ordem_servico_id": ordem_id,
                "chamado_id": "",
                "status": status,
                "data_abertura": dt_abertura,
                "data_conclusao": dt_conclusao,
            }
        )
        erros.append(linha)

    # 5 chave_inexistente
    imovel_rejeitavel = imoveis_rejeitaveis[0] if imoveis_rejeitaveis else "IMV-99902"
    chamado_rejeitavel = chamados_rejeitaveis[0] if chamados_rejeitaveis else "CHM-999998"
    imovel_valido_base = validas[0]["imovel_id"]
    dt_abertura_fk = datetime(
        (data_referencia - timedelta(days=2)).year,
        (data_referencia - timedelta(days=2)).month,
        (data_referencia - timedelta(days=2)).day,
        10,
        0,
        0,
    ).isoformat(sep=" ", timespec="seconds")
    casos_fk = [
        ("OS-ERR-FK-001", "IMV-99901", "SRV-001", ""),
        ("OS-ERR-FK-002", imovel_rejeitavel, "SRV-001", ""),
        ("OS-ERR-FK-003", imovel_valido_base, "SRV-999", ""),
        ("OS-ERR-FK-004", imovel_valido_base, "SRV-001", "CHM-999999"),
        ("OS-ERR-FK-005", imovel_valido_base, "SRV-001", chamado_rejeitavel),
    ]
    for ordem_id, imovel_id, servico_id, chamado_id in casos_fk:
        erros.append(
            {
                "ordem_servico_id": ordem_id,
                "imovel_id": imovel_id,
                "servico_id": servico_id,
                "chamado_id": chamado_id,
                "status": "aberta",
                "data_abertura": dt_abertura_fk,
                "data_conclusao": "",
            }
        )

    return erros


def _salvar_workbook_deterministico(
    wb: openpyxl.Workbook,
    output_path: Path,
    data_referencia: date,
) -> None:
    fixed_dt = datetime(data_referencia.year, data_referencia.month, data_referencia.day, 0, 0, 0)
    wb.properties.created = fixed_dt
    wb.properties.modified = fixed_dt
    wb.properties.creator = "saneamento"
    wb.properties.lastModifiedBy = "saneamento"

    raw_buffer = io.BytesIO()
    wb.save(raw_buffer)
    raw_buffer.seek(0)

    fixed_zip_dt = (data_referencia.year, data_referencia.month, data_referencia.day, 0, 0, 0)
    fixed_iso_z = f"{fixed_dt.isoformat()}Z".encode()
    out_buffer = io.BytesIO()
    with (
        zipfile.ZipFile(raw_buffer, mode="r") as src_zip,
        zipfile.ZipFile(out_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as dst_zip,
    ):
        for name in sorted(src_zip.namelist()):
            content = src_zip.read(name)
            if name == "docProps/core.xml":
                # openpyxl.save() sobrescreve dcterms:modified com o relógio atual
                content = re.sub(
                    rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)",
                    rb"\g<1>" + fixed_iso_z + rb"\g<2>",
                    content,
                )
            info = zipfile.ZipInfo(filename=name, date_time=fixed_zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            dst_zip.writestr(info, content)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(out_buffer.getvalue())


def gerar_ordens_servico(
    output_path: Path,
    imoveis_csv: Path,
    chamados_json: Path,
    registros_chuva: list[dict[str, str]],
    data_referencia: date,
    seed: int = 42,
) -> Path:
    """Gera a planilha Excel reproduzível (Serviços e ~3.000 Ordens de Serviço)."""
    rng = random.Random(seed + 3)
    imoveis_validos, imoveis_rejeitaveis = _classificar_imoveis_csv(imoveis_csv, data_referencia)
    valid_imovel_ids = {imovel_id for imovel_id, _cat, _cad, _inat in imoveis_validos}
    chamados_validos, chamados_rejeitaveis = _classificar_chamados_json(
        chamados_json, valid_imovel_ids, data_referencia
    )
    chuva_por_dia = _mapear_chuva_por_dia(registros_chuva, data_referencia)

    chamados_por_dia: dict[date, list[tuple[str, str]]] = {}
    for chamado_id, imovel_id, dt_ab in chamados_validos:
        chamados_por_dia.setdefault(dt_ab, []).append((chamado_id, imovel_id))

    validas: list[dict[str, str]] = []
    historico_nao_canceladas: list[tuple[str, str, date]] = []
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
        elegiveis_set = set(elegiveis)

        chamados_recentes: list[tuple[str, str]] = []
        for delta in (0, 1, 2):
            for cid, iid in chamados_por_dia.get(dia - timedelta(days=delta), ()):
                if iid in elegiveis_set:
                    chamados_recentes.append((cid, iid))

        precip = chuva_por_dia.get(dia, 0.0)
        qtd_chuva = _qtd_vazamento_entupimento_para_chuva(rng, precip)
        qtd_outros = rng.randint(2, 3)

        servicos_do_dia: list[str] = [rng.choice(_SERVICOS_CHUVA) for _ in range(qtd_chuva)] + [
            rng.choice(_SERVICOS_OUTROS) for _ in range(qtd_outros)
        ]

        for servico_id in servicos_do_dia:
            if chamados_recentes and rng.random() < 0.55:
                chamado_id, imovel_id = rng.choice(chamados_recentes)
            else:
                chamado_id = ""
                imovel_id = rng.choice(elegiveis)

            os_row = _montar_ordem_servico_valida(
                rng,
                f"OS-{sequencial:06d}",
                imovel_id,
                servico_id,
                chamado_id,
                dia,
                data_referencia,
            )
            validas.append(os_row)
            if os_row["status"] != "cancelada":
                historico_nao_canceladas.append((imovel_id, servico_id, dia))
            sequencial += 1

        # Reincidência controlada: mesmo Serviço no mesmo Imóvel em até 30 dias corridos
        if rng.random() < 0.50:
            candidatos_reincidencia = [
                (iid, sid)
                for iid, sid, dt_prev in historico_nao_canceladas
                if 3 <= (dia - dt_prev).days <= 25 and iid in elegiveis_set
            ]
            if candidatos_reincidencia:
                imovel_id, servico_id = rng.choice(candidatos_reincidencia)
                os_reinc = _montar_ordem_servico_valida(
                    rng,
                    f"OS-{sequencial:06d}",
                    imovel_id,
                    servico_id,
                    "",
                    dia,
                    data_referencia,
                    forcar_nao_cancelada=True,
                )
                validas.append(os_reinc)
                sequencial += 1

    erros = _montar_erros_ordens_servico(
        validas, imoveis_rejeitaveis, chamados_rejeitaveis, data_referencia
    )
    registros_os = validas + erros

    wb = openpyxl.Workbook()
    ws_servicos = wb.active
    assert ws_servicos is not None
    ws_servicos.title = SERVICOS_SHEET
    ws_servicos.append(list(SERVICOS_COLUNAS))
    for servico_id, nome, prazo_horas in CATALOGO_SERVICOS:
        ws_servicos.append([servico_id, nome, prazo_horas])

    ws_os = wb.create_sheet(title=ORDENS_SERVICO_SHEET)
    ws_os.append(list(ORDENS_SERVICO_COLUNAS))
    for registro in registros_os:
        ws_os.append([registro[col] for col in ORDENS_SERVICO_COLUNAS])

    _salvar_workbook_deterministico(wb, output_path, data_referencia)
    return output_path
