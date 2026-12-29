from saneamento.config import load_settings
from saneamento.pipeline import executar_carga


def main() -> None:
    settings = load_settings()
    resultado = executar_carga(settings)
    fonte = resultado.fonte
    print(
        f"Carga {resultado.carga_id} ({resultado.data_carga}) concluída: {resultado.status}\n"
        f"  fonte={fonte.fonte} hash_raw={fonte.hash_raw[:12]}...\n"
        f"  raw={fonte.caminho_raw}\n"
        f"  recebidos={fonte.recebidos} aceitos={fonte.aceitos} rejeitados={fonte.rejeitados}"
    )


if __name__ == "__main__":
    main()
