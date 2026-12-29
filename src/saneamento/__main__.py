from saneamento.config import load_settings
from saneamento.pipeline import executar_carga


def main() -> None:
    settings = load_settings()
    resultado = executar_carga(settings)
    linhas = [
        f"Carga {resultado.carga_id} ({resultado.data_carga}) concluída: {resultado.status}"
    ]
    for fonte in resultado.fontes.values():
        linhas.append(
            f"  fonte={fonte.fonte} hash_raw={fonte.hash_raw[:12]}... "
            f"raw={fonte.caminho_raw} "
            f"recebidos={fonte.recebidos} aceitos={fonte.aceitos} rejeitados={fonte.rejeitados}"
        )
    linhas.append(
        f"  total: recebidos={resultado.total_recebidos} "
        f"aceitos={resultado.total_aceitos} rejeitados={resultado.total_rejeitados}"
    )
    print("\n".join(linhas))


if __name__ == "__main__":
    main()
