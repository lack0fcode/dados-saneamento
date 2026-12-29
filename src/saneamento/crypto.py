import hashlib
import hmac


def pseudonimizar_cpf(cpf: str | None, secret_key: str) -> str | None:
    """Pseudonimiza um CPF com HMAC-SHA256 usando chave secreta externa.

    Remove caracteres não numéricos antes do cálculo. Retorna None se não houver
    dígitos. Não representa anonimização (ver ADR 0001).
    """
    if not secret_key or not secret_key.strip():
        raise ValueError("secret_key deve ser informada e não pode ser vazia")

    if cpf is None:
        return None

    digits = "".join(ch for ch in cpf if ch.isdigit())
    if not digits:
        return None

    return hmac.new(
        secret_key.encode("utf-8"),
        digits.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
