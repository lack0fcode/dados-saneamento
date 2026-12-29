import hashlib
import hmac

import pytest

from saneamento.crypto import pseudonimizar_cpf


def test_pseudonimizar_cpf_is_deterministic_and_ignores_mask() -> None:
    secret = "chave-teste-externa"
    expected = hmac.new(secret.encode("utf-8"), b"12345678901", hashlib.sha256).hexdigest()

    masked = pseudonimizar_cpf("123.456.789-01", secret)
    unmasked = pseudonimizar_cpf("12345678901", secret)

    assert masked == expected
    assert unmasked == expected
    assert masked != "12345678901"
    assert "123.456.789-01" not in masked


def test_pseudonimizar_cpf_depends_on_secret_key() -> None:
    first = pseudonimizar_cpf("123.456.789-01", "chave-a")
    second = pseudonimizar_cpf("123.456.789-01", "chave-b")

    assert first is not None
    assert second is not None
    assert first != second


@pytest.mark.parametrize("cpf", [None, "", "   ", "...---"])
def test_pseudonimizar_cpf_returns_none_when_empty(cpf: str | None) -> None:
    assert pseudonimizar_cpf(cpf, "chave-teste") is None


@pytest.mark.parametrize("secret", ["", "   "])
def test_pseudonimizar_cpf_requires_non_empty_secret(secret: str) -> None:
    with pytest.raises(ValueError, match="secret_key"):
        pseudonimizar_cpf("12345678901", secret)
