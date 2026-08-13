"""Deterministic, no-network request resolution for user review."""

import re
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit

from app.agent.executor import INPUT_INTERPOLATION_PATTERN
from app.agent.planner import JsonScalar, PlannedStep
from app.core.crypto import request_origin


@dataclass(frozen=True)
class ResolvedRequest:
    template_url: str
    resolved_url: str
    query: list[dict[str, str]]
    headers: dict[str, Any]
    payload: dict[str, Any]
    value_sources: list[dict[str, str]]


def _replace_inputs(
    value: str,
    inputs: Mapping[str, JsonScalar],
    *,
    query: bool,
) -> str:
    def replacement(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in inputs:
            raise ValueError(f"input.{name} is not available")
        scalar = inputs[name]
        rendered = "" if scalar is None else str(scalar).lower() if isinstance(scalar, bool) else str(scalar)
        return quote(rendered, safe="") if query else quote(rendered, safe="")

    return INPUT_INTERPOLATION_PATTERN.sub(replacement, value)


def resolve_request(
    step: PlannedStep,
    inputs: Mapping[str, JsonScalar],
    *,
    injected_headers: Mapping[str, str] | None = None,
) -> ResolvedRequest:
    parsed = urlsplit(step.url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("request URL must be absolute")
    if "{{" in f"{parsed.scheme}://{parsed.netloc}":
        raise ValueError("interpolation is not allowed in URL origins")
    path = _replace_inputs(parsed.path, inputs, query=False)
    query_string = _replace_inputs(parsed.query, inputs, query=True)
    resolved_url = urlunsplit((parsed.scheme, parsed.netloc, path, query_string, parsed.fragment))
    request_origin(resolved_url)
    def resolve_inputs_only(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: resolve_inputs_only(item) for key, item in value.items()}
        if isinstance(value, list):
            return [resolve_inputs_only(item) for item in value]
        if not isinstance(value, str):
            return value
        full = INPUT_INTERPOLATION_PATTERN.fullmatch(value)
        if full:
            return inputs[full.group(1)]
        return INPUT_INTERPOLATION_PATTERN.sub(
            lambda match: str(inputs[match.group(1)]),
            value,
        )

    resolved_headers = resolve_inputs_only(step.headers)
    for name, value in resolved_headers.items():
        if "\r" in str(name) or "\n" in str(name) or "\r" in str(value) or "\n" in str(value):
            raise ValueError("request headers may not contain CR or LF characters")
    headers: dict[str, Any] = dict(resolved_headers)
    for name in (injected_headers or {}):
        headers[name] = "[REDACTED]"
    payload = resolve_inputs_only(step.payload)
    sources: list[dict[str, str]] = []
    for context, value in (
        ("path", parsed.path),
        ("query", parsed.query),
        ("headers", str(step.headers)),
        ("payload", str(step.payload)),
    ):
        for match in INPUT_INTERPOLATION_PATTERN.finditer(value):
            source = {"token": match.group(0), "input": match.group(1), "context": context}
            if source not in sources:
                sources.append(source)
    return ResolvedRequest(
        template_url=step.url,
        resolved_url=resolved_url,
        query=[{"name": name, "value": value} for name, value in parse_qsl(query_string, keep_blank_values=True)],
        headers=headers,
        payload=payload,
        value_sources=sources,
    )
