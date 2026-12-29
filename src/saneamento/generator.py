import csv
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

NUM_IMOVEIS_VALIDOS = 800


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
    for imovel_id, status, dt_cad, dt_inat in casos_data:
        bairro = rng.choice(BAIRROS)
        erros.append(
            {
                "imovel_id": imovel_id,
                "nome_titular": _gerar_nome_ficticio(rng),
                "cpf_titular": _gerar_cpf_ficticio(rng),
                "endereco_completo": _gerar_endereco_ficticio(rng, bairro),
                "bairro": bairro,
                "categoria": "residencial",
                "status": status,
                "data_cadastro": dt_cad,
                "data_inativacao": dt_inat,
            }
        )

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
