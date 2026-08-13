import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.crypto import (
    DecryptionError,
    InvalidEncryptionKeyError,
    MissingEncryptionKeyError,
    decrypt_secret,
    encrypt_secret,
    normalize_allowed_origin,
    request_origin,
    validate_header_name,
)


def test_connection_secret_round_trip_is_encrypted_at_rest():
    key = SecretStr(Fernet.generate_key().decode("ascii"))
    plaintext = "domain-fixture-secret"

    encrypted = encrypt_secret(plaintext, key)

    assert encrypted != plaintext
    assert plaintext not in encrypted
    assert decrypt_secret(encrypted, key) == plaintext


def test_connection_encryption_errors_are_actionable_and_do_not_echo_secrets():
    with pytest.raises(MissingEncryptionKeyError, match="APILOOM_CONNECTION_ENCRYPTION_KEY"):
        encrypt_secret("never-echo-this", None)
    with pytest.raises(InvalidEncryptionKeyError, match="not a valid Fernet key"):
        encrypt_secret("never-echo-this", "not-a-key")

    key = Fernet.generate_key().decode("ascii")
    other_key = Fernet.generate_key().decode("ascii")
    encrypted = encrypt_secret("never-echo-this", key)
    with pytest.raises(DecryptionError, match="cannot be decrypted") as exc_info:
        decrypt_secret(encrypted, other_key)
    assert "never-echo-this" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("value", "normalized"),
    [
        ("https://API.Example.COM/", "https://api.example.com"),
        ("https://api.example.com:443", "https://api.example.com"),
        ("https://api.example.com:8443", "https://api.example.com:8443"),
        ("http://localhost:8000", "http://localhost:8000"),
        ("http://127.0.0.1:3000/", "http://127.0.0.1:3000"),
    ],
)
def test_allowed_origins_are_normalized(value, normalized):
    assert normalize_allowed_origin(value) == normalized


@pytest.mark.parametrize(
    "value",
    [
        "http://api.example.com",
        "https://api.example.com/v1",
        "https://api.example.com?tenant=1",
        "https://api.example.com#fragment",
        "https://user:password@api.example.com",
        "https://*.example.com",
        "https://10.0.0.1",
        "https://127.0.0.2",
        "https://169.254.169.254",
        "https://224.0.0.1",
        "https://metadata.google.internal",
        " https://api.example.com",
    ],
)
def test_allowed_origins_reject_unsafe_targets(value):
    with pytest.raises(ValueError):
        normalize_allowed_origin(value)


def test_request_origin_is_exact_and_strips_request_paths():
    assert request_origin("https://API.Example.com:443/v1/items?active=1") == (
        "https://api.example.com"
    )
    assert request_origin("https://api.example.com:8443/v1") == (
        "https://api.example.com:8443"
    )


@pytest.mark.parametrize(
    "name",
    ["X-API-Key", "X_Custom.Key", "Authorization", "x-tenant+token"],
)
def test_api_key_header_names_use_http_token_syntax(name):
    assert validate_header_name(name) == name


@pytest.mark.parametrize("name", ["", "Bad Header", "X-Test:\nInjected", "X-Test/"])
def test_invalid_api_key_header_names_are_rejected(name):
    with pytest.raises(ValueError, match="HTTP header token"):
        validate_header_name(name)
