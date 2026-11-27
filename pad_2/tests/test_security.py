import pytest
from fastapi import HTTPException

from shared.security import create_token, decode_token, hash_password, verify_password


def test_password_hash_verifies_without_storing_plaintext():
    password = "correct horse battery staple"
    encoded = hash_password(password)

    assert password not in encoded
    assert verify_password(password, encoded)
    assert not verify_password("wrong password", encoded)


def test_signed_token_round_trips_claims(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    token = create_token("user-123", "student")

    claims = decode_token(token)

    assert claims["sub"] == "user-123"
    assert claims["role"] == "student"


def test_tampered_token_is_rejected(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "a-test-secret-long-enough")
    token = create_token("user-123", "student")
    unsigned, signature = token.rsplit(".", 1)
    tampered = f"{unsigned}.{'A' if signature[0] != 'A' else 'B'}{signature[1:]}"

    with pytest.raises(HTTPException) as error:
        decode_token(tampered)

    assert error.value.status_code == 401
