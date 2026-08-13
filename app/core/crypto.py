import ipaddress
import re

from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from app.core.outbound_policy import (
    RESERVED_REQUEST_HEADERS,
    canonical_origin,
    parse_destination,
)


class ConnectionEncryptionError(RuntimeError):
    """Base error for unavailable or unusable connection encryption."""


class MissingEncryptionKeyError(ConnectionEncryptionError):
    """Raised when connection encryption was requested without configuration."""


class InvalidEncryptionKeyError(ConnectionEncryptionError):
    """Raised when the configured connection encryption key is not a Fernet key."""


class DecryptionError(ConnectionEncryptionError):
    """Raised when encrypted connection material cannot be decrypted."""


_HEADER_NAME_PATTERN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_LOCALHOST_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _fernet(key: SecretStr | str | None) -> Fernet:
    if key is None:
        raise MissingEncryptionKeyError(
            "APILOOM_CONNECTION_ENCRYPTION_KEY is required to store or use API connections"
        )
    value = key.get_secret_value() if isinstance(key, SecretStr) else key
    if not value or value == "replace-with-a-generated-fernet-key":
        raise MissingEncryptionKeyError(
            "APILOOM_CONNECTION_ENCRYPTION_KEY must be set to a generated Fernet key"
        )
    try:
        return Fernet(value.encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise InvalidEncryptionKeyError(
            "APILOOM_CONNECTION_ENCRYPTION_KEY is not a valid Fernet key"
        ) from exc


def encrypt_secret(secret: str, key: SecretStr | str | None) -> str:
    """Encrypt a non-empty connection secret for database storage."""

    if not secret:
        raise ValueError("connection secret must not be empty")
    return _fernet(key).encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str, key: SecretStr | str | None) -> str:
    """Decrypt a stored secret without ever including its value in an error."""

    try:
        return _fernet(key).decrypt(token.encode("ascii")).decode("utf-8")
    except ConnectionEncryptionError:
        raise
    except (InvalidToken, UnicodeError, ValueError) as exc:
        raise DecryptionError(
            "the stored connection secret cannot be decrypted with the configured key"
        ) from exc


def validate_header_name(value: str) -> str:
    """Validate an HTTP field name using the RFC token character set."""

    normalized = value.strip()
    if not normalized or not _HEADER_NAME_PATTERN.fullmatch(normalized):
        raise ValueError("API-key header_name must be a valid HTTP header token")
    if normalized.lower() in RESERVED_REQUEST_HEADERS:
        raise ValueError("API-key header_name must not be managed by the HTTP transport")
    return normalized


def _parse_origin(value: str):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("allowed_origin must be a non-empty origin without surrounding spaces")
    if any(character.isspace() for character in value):
        raise ValueError("allowed_origin must not contain whitespace")
    if "*" in value:
        raise ValueError("allowed_origin must not contain a wildcard host")
    try:
        return parse_destination(value, origin_only=True)
    except ValueError as exc:
        raise ValueError(f"allowed_origin is invalid: {exc}") from exc


def request_origin(value: str) -> str:
    """Return a canonical origin for an already resolved outbound request URL."""

    return canonical_origin(value)


def normalize_allowed_origin(value: str) -> str:
    """Validate and normalize a safe, exact origin for credential binding."""

    parsed = _parse_origin(value)
    hostname = parsed.hostname
    explicit_localhost = hostname in _LOCALHOST_HOSTS

    if parsed.scheme != "https" and not explicit_localhost:
        raise ValueError("allowed_origin must use HTTPS except for explicit localhost development")
    if hostname in {"metadata.google.internal", "metadata.azure.internal", "metadata.internal"}:
        raise ValueError("allowed_origin must not target a cloud metadata service")
    if not explicit_localhost:
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and (
            not address.is_global
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
            or address.is_loopback
            or address.is_link_local
            or address.is_private
        ):
            raise ValueError("allowed_origin must not target a non-public address")

    return parsed.origin
