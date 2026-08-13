import ipaddress

import httpx
import pytest

from app.core.crypto import normalize_allowed_origin, request_origin, validate_header_name
from app.core.outbound_policy import (
    OutboundPolicy,
    OutboundPolicyError,
    PolicyAsyncHTTPTransport,
    UnsafeDestinationError,
    UnsafeHeaderError,
    validate_headers,
    validate_url_template,
)


def resolver_for(*addresses: str):
    async def resolve(_hostname: str, _port: int):
        return addresses

    return resolve


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x",
        "http://127.1/x",
        "http://2130706433/x",
        "http://0x7f000001/x",
        "http://0177.0.0.1/x",
        "http://[::1]/x",
        "http://[::ffff:127.0.0.1]/x",
        "http://10.0.0.1/x",
        "http://172.16.0.1/x",
        "http://192.168.0.1/x",
        "http://169.254.169.254/latest/meta-data",
        "http://[fc00::1]/x",
        "http://[fe80::1]/x",
        "http://[ff02::1]/x",
        "http://[::]/x",
        "http://192.0.2.10/x",
    ],
)
async def test_policy_rejects_dangerous_literal_address_classes(url):
    with pytest.raises(UnsafeDestinationError):
        await OutboundPolicy().validate_url(url)


@pytest.mark.parametrize(
    "hostname",
    [
        "localhost",
        "LOCALHOST.",
        "service.localhost",
        "private.example",
    ],
)
async def test_policy_rejects_names_when_any_dns_record_is_private(hostname):
    policy = OutboundPolicy(resolver=resolver_for("93.184.216.34", "127.0.0.1"))

    with pytest.raises(UnsafeDestinationError):
        await policy.validate_url(f"https://{hostname}/data")


async def test_localhost_names_are_rejected_even_if_a_resolver_returns_public_data():
    policy = OutboundPolicy(resolver=resolver_for("93.184.216.34"))

    with pytest.raises(UnsafeDestinationError, match="localhost"):
        await policy.validate_url("https://service.LOCALHOST./data")


@pytest.mark.parametrize(
    "hostname",
    [
        "ⓛocalhost",
        "xn--ocalhost-9jg.example",
        "127.0.0.1.nip.io",
    ],
)
async def test_unicode_punycode_and_dns_aliases_cannot_bypass_address_policy(hostname):
    policy = OutboundPolicy(resolver=resolver_for("127.0.0.1"))

    with pytest.raises(UnsafeDestinationError):
        await policy.validate_url(f"https://{hostname}/data")


@pytest.mark.parametrize(
    "hostname",
    [
        "metadata.google.internal",
        "Metadata.Google.Internal.",
        "metadata.azure.internal",
        "metadata.internal",
        "instance-data",
        "x.metadata.google.internal",
    ],
)
async def test_metadata_hostnames_are_rejected_without_dns(hostname):
    calls = 0

    async def resolver(_hostname: str, _port: int):
        nonlocal calls
        calls += 1
        return ("93.184.216.34",)

    with pytest.raises(UnsafeDestinationError, match="metadata"):
        await OutboundPolicy(resolver=resolver).validate_url(f"http://{hostname}/")
    assert calls == 0


async def test_policy_accepts_public_https_and_checks_every_a_and_aaaa_record():
    seen = []

    async def resolver(hostname: str, port: int):
        seen.append((hostname, port))
        return ("93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946")

    result = await OutboundPolicy(resolver=resolver).validate_url(
        "https://EXAMPLE.com.:443/a?b=1"
    )

    assert seen == [("example.com", 443)]
    assert result.parsed.origin == "https://example.com"
    assert result.addresses == (
        ipaddress.ip_address("93.184.216.34"),
        ipaddress.ip_address("2606:2800:220:1:248:1893:25c8:1946"),
    )
    assert result.administrator_exception is False


async def test_exact_private_origin_exception_allows_intentional_local_api_only():
    policy = OutboundPolicy(
        ["http://dev.internal:8000"],
        resolver=resolver_for("10.10.0.5"),
    )

    allowed = await policy.validate_url("http://DEV.internal:8000/v1")
    assert allowed.administrator_exception is True

    with pytest.raises(UnsafeDestinationError):
        await policy.validate_url("http://dev.internal:8001/v1")


async def test_private_exception_cannot_allow_a_hostname_that_resolves_to_metadata():
    policy = OutboundPolicy(
        ["http://dev.internal:8000"],
        resolver=resolver_for("169.254.169.254"),
    )

    with pytest.raises(UnsafeDestinationError, match="metadata"):
        await policy.validate_url("http://dev.internal:8000/v1")


@pytest.mark.parametrize(
    "origin",
    [
        "http://metadata.google.internal",
        "http://169.254.169.254",
        "http://169.254.170.2",
        "http://100.100.100.200",
        "http://168.63.129.16",
        "http://169.254.1.1:8000",
        "http://[fe80::1]:8000",
        "http://dev.internal:22",
        "http://224.0.0.1:8000",
        "http://0.0.0.0:8000",
    ],
)
def test_administrator_exceptions_cannot_enable_metadata_or_dangerous_ports(origin):
    with pytest.raises(UnsafeDestinationError):
        OutboundPolicy([origin], resolver=resolver_for("10.0.0.5"))


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x",
        "//example.com/x",
        "https://user:pass@example.com/x",
        "https://example.com:0/x",
        "https://example.com:65536/x",
        "https://example.com:22/x",
        "https://example.com/x#fragment",
        "https://example.com\\@127.0.0.1/x",
        " https://example.com/x",
        "https://example.com/\r\nHost:evil",
    ],
)
async def test_policy_rejects_malformed_or_unsafe_urls_before_resolution(url):
    with pytest.raises(OutboundPolicyError):
        await OutboundPolicy(resolver=resolver_for("93.184.216.34")).validate_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "{{input.scheme}}://api.example.com/v1",
        "https://{{input.host}}/v1",
        "https://api.{{step_1.output.domain}}/v1",
        "https://api.example.com:{{input.port}}/v1",
        "https://{{step_1.output.user}}@api.example.com/v1",
    ],
)
def test_url_template_rejects_all_authority_interpolation(url):
    with pytest.raises(OutboundPolicyError, match="scheme or authority"):
        validate_url_template(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://api.example.com/v1/{{input.id}}",
        "https://api.example.com/v1?q={{step_1.output.query}}",
    ],
)
def test_url_template_allows_path_and_query_interpolation(url):
    validate_url_template(url)


@pytest.mark.parametrize(
    "name",
    [
        "Host",
        "Connection",
        "Keep-Alive",
        "Proxy-Authenticate",
        "Proxy-Authorization",
        "Proxy-Connection",
        "TE",
        "Trailer",
        "Transfer-Encoding",
        "Upgrade",
        "Content-Length",
    ],
)
def test_reserved_and_hop_by_hop_request_headers_are_rejected(name):
    with pytest.raises(UnsafeHeaderError, match="managed by the HTTP transport"):
        validate_headers({name: "value"})


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("Bad Header", "value"),
        ("X-Test", "value\r\nHost: localhost"),
        ("X-Test", "value\nInjected: yes"),
        ("X-Test", "value\x00tail"),
    ],
)
def test_invalid_header_names_and_crlf_values_are_rejected(name, value):
    with pytest.raises(UnsafeHeaderError):
        validate_headers({name: value})


def test_safe_headers_are_normalized_without_changing_names():
    assert validate_headers({"Accept": "application/json", "X-Count": 3}) == {
        "Accept": "application/json",
        "X-Count": "3",
    }


@pytest.mark.parametrize("name", ["Host", "Content-Length", "Proxy-Authorization"])
def test_connection_api_key_header_cannot_take_over_transport(name):
    with pytest.raises(ValueError, match="managed by the HTTP transport"):
        validate_header_name(name)


def test_connection_origins_share_strict_url_parser():
    assert request_origin("HTTPS://Example.COM.:443/v1") == "https://example.com"
    assert normalize_allowed_origin("http://LOCALHOST.:8000") == "http://localhost:8000"
    with pytest.raises(ValueError):
        normalize_allowed_origin("https://127.1")


async def test_dns_change_to_private_is_rejected_on_the_next_validation():
    answers = iter((("93.184.216.34",), ("127.0.0.1",)))

    async def changing_resolver(_hostname: str, _port: int):
        return next(answers)

    policy = OutboundPolicy(resolver=changing_resolver)
    await policy.validate_url("https://change.example/data")
    with pytest.raises(UnsafeDestinationError):
        await policy.validate_url("https://change.example/data")


async def test_transport_pins_validated_ip_and_preserves_original_host_and_tls_sni():
    captured = None

    async def handler(request: httpx.Request):
        nonlocal captured
        captured = request
        return httpx.Response(200, json={"ok": True})

    transport = PolicyAsyncHTTPTransport(
        OutboundPolicy(resolver=resolver_for("93.184.216.34"))
    )
    await transport._transport.aclose()
    transport._transport = httpx.MockTransport(handler)

    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        response = await client.get("https://public.example:8443/v1?q=ok")

    assert response.json() == {"ok": True}
    assert str(captured.url) == "https://93.184.216.34:8443/v1?q=ok"
    assert captured.headers["Host"] == "public.example:8443"
    assert captured.extensions["sni_hostname"] == "public.example"
    assert response.request.url == httpx.URL("https://public.example:8443/v1?q=ok")


async def test_redirect_target_is_revalidated_and_private_redirect_never_connects():
    connected = []

    async def resolver(hostname: str, _port: int):
        return ("93.184.216.34",) if hostname == "public.example" else ("127.0.0.1",)

    async def handler(request: httpx.Request):
        connected.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://private.example/admin"})

    transport = PolicyAsyncHTTPTransport(OutboundPolicy(resolver=resolver))
    await transport._transport.aclose()
    transport._transport = httpx.MockTransport(handler)

    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        with pytest.raises(UnsafeDestinationError):
            await client.get("https://public.example/start")

    assert connected == ["https://93.184.216.34/start"]
