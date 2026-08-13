"""Authoritative policy for APILoom outbound HTTP destinations.

The policy deliberately separates template validation (which performs no DNS
I/O) from request validation.  ``PolicyAsyncHTTPTransport`` uses the latter and
then connects to one of the exact addresses that was validated, closing the
usual DNS-rebinding gap between an application check and the socket connect.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx


class OutboundPolicyError(ValueError):
    """Raised when an outbound request violates the destination policy."""


class UnsafeDestinationError(OutboundPolicyError):
    """Raised when a syntactically valid destination is unsafe by default."""


class UnsafeHeaderError(OutboundPolicyError):
    """Raised when application data attempts to control HTTP transport headers."""


Resolver = Callable[[str, int], Awaitable[Iterable[str]]]

_HEADER_NAME_PATTERN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_INTERPOLATION_PATTERN = re.compile(r"\{\{.*?\}\}")
_ASCII_HOST_PATTERN = re.compile(
    r"^(?=.{1,253}\.?$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.?$"
)
_NON_CANONICAL_IP_PATTERN = re.compile(r"^[0-9A-Fa-fxX.]+$")

RESERVED_REQUEST_HEADERS = frozenset(
    {
        "connection",
        "content-length",
        "host",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)

_METADATA_HOSTS = frozenset(
    {
        "instance-data",
        "instance-data.ec2.internal",
        "metadata",
        "metadata.aws.internal",
        "metadata.azure.internal",
        "metadata.google.internal",
        "metadata.internal",
    }
)
_METADATA_ADDRESSES = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("100.100.100.200"),
        ipaddress.ip_address("168.63.129.16"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)
_DANGEROUS_HIGH_PORTS = frozenset(
    {
        1433,
        1521,
        2049,
        2375,
        2376,
        3306,
        3389,
        5432,
        5672,
        6379,
        9200,
        9300,
        11211,
        27017,
    }
)


@dataclass(frozen=True)
class ParsedDestination:
    url: str
    scheme: str
    hostname: str
    port: int
    origin: str
    explicit_port: bool


@dataclass(frozen=True)
class ValidatedDestination:
    parsed: ParsedDestination
    addresses: tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]
    administrator_exception: bool


def _canonical_hostname(hostname: str) -> str:
    if not hostname or any(
        ord(character) < 33 or ord(character) == 127 for character in hostname
    ):
        raise OutboundPolicyError("request URL contains an invalid hostname")
    if "%" in hostname:
        raise OutboundPolicyError(
            "request URL must not contain percent escapes or IPv6 zone IDs in its host"
        )

    candidate = hostname.rstrip(".")
    if not candidate:
        raise OutboundPolicyError("request URL contains an invalid hostname")
    try:
        return str(ipaddress.ip_address(candidate)).lower()
    except ValueError:
        pass

    try:
        ascii_hostname = candidate.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise OutboundPolicyError("request URL contains an invalid internationalized hostname") from exc
    if not _ASCII_HOST_PATTERN.fullmatch(ascii_hostname):
        raise OutboundPolicyError("request URL contains an invalid hostname")
    # Hosts that look like legacy inet_aton input are rejected instead of being
    # handed to platform-dependent resolvers (127.1, 0177.0.0.1, 0x7f000001).
    if _NON_CANONICAL_IP_PATTERN.fullmatch(ascii_hostname):
        raise UnsafeDestinationError("non-canonical numeric IP address forms are not allowed")
    return ascii_hostname


def parse_destination(value: str, *, origin_only: bool = False) -> ParsedDestination:
    """Strictly parse and canonicalize one absolute HTTP(S) destination."""

    if not isinstance(value, str) or not value or value != value.strip():
        raise OutboundPolicyError(
            "request URL must be a non-empty value without surrounding spaces"
        )
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise OutboundPolicyError("request URL must not contain control characters")
    if "\\" in value:
        raise OutboundPolicyError("request URL must not contain backslashes")
    if value.startswith("//"):
        raise OutboundPolicyError("scheme-relative request URLs are not allowed")
    try:
        parsed = urlsplit(value)
        explicit_port = parsed.port is not None
    except ValueError as exc:
        raise OutboundPolicyError("request URL contains an invalid host or port") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise OutboundPolicyError("request URL must be an absolute HTTP or HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise OutboundPolicyError("request URL must not contain embedded credentials")
    if parsed.fragment:
        raise OutboundPolicyError("request URL must not contain a fragment")

    hostname = _canonical_hostname(parsed.hostname)
    port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise OutboundPolicyError("request URL contains an invalid port")
    if (port < 1024 and port not in {80, 443}) or port in _DANGEROUS_HIGH_PORTS:
        raise UnsafeDestinationError(f"outbound HTTP requests to port {port} are not allowed")
    if origin_only and (parsed.path not in {"", "/"} or parsed.query):
        raise OutboundPolicyError("origin must not contain a path or query string")

    rendered_host = f"[{hostname}]" if ":" in hostname else hostname
    default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    origin = f"{scheme}://{rendered_host}{'' if default_port else f':{port}'}"
    return ParsedDestination(
        url=value,
        scheme=scheme,
        hostname=hostname,
        port=port,
        origin=origin,
        explicit_port=explicit_port,
    )


def canonical_origin(value: str) -> str:
    """Return an exact canonical origin from a URL or origin."""

    return parse_destination(value).origin


def validate_url_template(value: str) -> None:
    """Reject interpolation in URL scheme, userinfo, hostname, or port."""

    if not isinstance(value, str):
        raise OutboundPolicyError("request URL template must be a string")
    scheme_end = value.find("://")
    if scheme_end < 1:
        # Parse to return the more useful unsupported/scheme-relative error.
        parse_destination(value)
        return
    authority_start = scheme_end + 3
    authority_end = min(
        (
            position
            for position in (
                value.find("/", authority_start),
                value.find("?", authority_start),
                value.find("#", authority_start),
            )
            if position >= 0
        ),
        default=len(value),
    )
    authority_prefix = value[:authority_end]
    if (
        "{{" in authority_prefix
        or "}}" in authority_prefix
        or _INTERPOLATION_PATTERN.search(authority_prefix)
    ):
        raise OutboundPolicyError("interpolation is not allowed in URL scheme or authority")
    # Path/query tokens are intentionally not parsed as DNS names. Replace
    # their characters with a harmless scalar before strict URL validation.
    parse_destination(_INTERPOLATION_PATTERN.sub("template-value", value))


def validate_headers(headers: Mapping[str, Any]) -> dict[str, str]:
    """Validate user/planner headers and return a string-normalized copy."""

    normalized: dict[str, str] = {}
    seen: set[str] = set()
    for raw_name, raw_value in headers.items():
        name = str(raw_name)
        lowered = name.lower()
        if not _HEADER_NAME_PATTERN.fullmatch(name):
            raise UnsafeHeaderError("request header names must be valid HTTP field-name tokens")
        if lowered in seen:
            raise UnsafeHeaderError(f"duplicate request header {name!r} is not allowed")
        seen.add(lowered)
        if lowered in RESERVED_REQUEST_HEADERS:
            raise UnsafeHeaderError(f"request header {name!r} is managed by the HTTP transport")
        value = str(raw_value)
        if "\r" in value or "\n" in value or "\x00" in value:
            raise UnsafeHeaderError(f"request header {name!r} contains forbidden control characters")
        normalized[name] = value
    return normalized


def _is_metadata_hostname(hostname: str) -> bool:
    return hostname in _METADATA_HOSTS or any(
        hostname.endswith(f".{suffix}") for suffix in _METADATA_HOSTS
    )


def _is_localhost_name(hostname: str) -> bool:
    return hostname == "localhost" or hostname.endswith(".localhost")


def _normalized_address(
    value: str | ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    try:
        address = (
            value
            if isinstance(value, (ipaddress.IPv4Address, ipaddress.IPv6Address))
            else ipaddress.ip_address(value)
        )
    except ValueError as exc:
        raise OutboundPolicyError("DNS returned an invalid IP address") from exc
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _validate_address(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    administrator_exception: bool,
) -> None:
    normalized = _normalized_address(address)
    if normalized in _METADATA_ADDRESSES:
        raise UnsafeDestinationError("cloud metadata service destinations are never allowed")
    if (
        normalized.is_multicast
        or normalized.is_unspecified
        or normalized.is_reserved
        or normalized.is_link_local
    ):
        raise UnsafeDestinationError(
            f"destination address {normalized} is not a usable unicast address"
        )
    if not administrator_exception and (
        not normalized.is_global
        or normalized.is_loopback
        or normalized.is_private
    ):
        raise UnsafeDestinationError(
            f"destination address {normalized} is not a public unicast address"
        )


async def system_resolver(hostname: str, port: int) -> tuple[str, ...]:
    """Resolve all stream-capable IPv4/IPv6 addresses without making a request."""

    loop = asyncio.get_running_loop()
    records = await loop.getaddrinfo(
        hostname,
        port,
        family=0,
        type=socket.SOCK_STREAM,
        proto=socket.IPPROTO_TCP,
    )
    return tuple(dict.fromkeys(str(record[4][0]) for record in records))


class OutboundPolicy:
    """Validate public destinations with exact administrator exceptions."""

    def __init__(
        self,
        private_origins: Iterable[str] = (),
        *,
        resolver: Resolver = system_resolver,
    ) -> None:
        normalized_exceptions: set[str] = set()
        for origin in private_origins:
            parsed = parse_destination(origin, origin_only=True)
            if _is_metadata_hostname(parsed.hostname):
                raise UnsafeDestinationError("cloud metadata origins cannot be allowlisted")
            try:
                literal = _normalized_address(parsed.hostname)
            except OutboundPolicyError:
                literal = None
            if literal is not None:
                _validate_address(literal, administrator_exception=True)
            normalized_exceptions.add(parsed.origin)
        self.private_origins = frozenset(normalized_exceptions)
        self._resolver = resolver

    @staticmethod
    def validate_url_template(value: str) -> None:
        validate_url_template(value)

    @staticmethod
    def validate_headers(headers: Mapping[str, Any]) -> dict[str, str]:
        return validate_headers(headers)

    async def validate_url(self, value: str) -> ValidatedDestination:
        parsed = parse_destination(value)
        if _is_metadata_hostname(parsed.hostname):
            raise UnsafeDestinationError("cloud metadata service hostnames are never allowed")
        administrator_exception = parsed.origin in self.private_origins
        if _is_localhost_name(parsed.hostname) and not administrator_exception:
            raise UnsafeDestinationError(
                "localhost destinations require an exact administrator exception"
            )
        try:
            literal = _normalized_address(parsed.hostname)
        except OutboundPolicyError:
            try:
                resolved = tuple(await self._resolver(parsed.hostname, parsed.port))
            except (OSError, asyncio.TimeoutError) as exc:
                raise OutboundPolicyError("destination hostname could not be resolved") from exc
            if not resolved:
                raise OutboundPolicyError(
                    "destination hostname did not resolve to an address"
                ) from None
            addresses = tuple(
                dict.fromkeys(_normalized_address(item) for item in resolved)
            )
        else:
            addresses = (literal,)

        for address in addresses:
            _validate_address(address, administrator_exception=administrator_exception)
        return ValidatedDestination(parsed, addresses, administrator_exception)


class PolicyAsyncHTTPTransport(httpx.AsyncBaseTransport):
    """HTTPX transport that pins every connection to a policy-approved address."""

    def __init__(
        self,
        policy: OutboundPolicy,
        *,
        verify: Any = True,
        limits: httpx.Limits | None = None,
    ) -> None:
        self.policy = policy
        self._transport = httpx.AsyncHTTPTransport(
            verify=verify,
            trust_env=False,
            limits=limits or httpx.Limits(),
            retries=0,
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        destination = await self.policy.validate_url(str(request.url))
        address = destination.addresses[0]
        rendered_address = (
            f"[{address}]"
            if isinstance(address, ipaddress.IPv6Address)
            else str(address)
        )
        original = destination.parsed
        netloc = rendered_address
        default_port = (original.scheme == "https" and original.port == 443) or (
            original.scheme == "http" and original.port == 80
        )
        if not default_port:
            netloc = f"{netloc}:{original.port}"
        split = urlsplit(str(request.url))
        pinned_url = urlunsplit((original.scheme, netloc, split.path, split.query, ""))

        headers = request.headers.copy()
        headers["Host"] = original.origin.split("://", 1)[1]
        extensions = dict(request.extensions)
        extensions["sni_hostname"] = original.hostname
        pinned_request = httpx.Request(
            method=request.method,
            url=pinned_url,
            headers=headers,
            stream=request.stream,
            extensions=extensions,
        )
        response = await self._transport.handle_async_request(pinned_request)
        response.request = request
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()
