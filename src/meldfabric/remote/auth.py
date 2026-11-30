"""Credential selection for the authentication schemes advertised by an A2A Card."""

from __future__ import annotations

import httpx
from a2a.types import AgentCard, APIKeySecurityScheme, HTTPAuthSecurityScheme, OAuth2SecurityScheme

from meldfabric.config.models import RemoteAgentAuth
from meldfabric.errors import RemoteAgentUnreachableError


def discovery_options(card: AgentCard) -> list[RemoteAgentAuth]:
    schemes = card.security_schemes or {}
    options: list[RemoteAgentAuth] = []
    for requirement in card.security or [{}]:
        if not requirement:
            options.append(RemoteAgentAuth(kind="none"))
            continue
        if len(requirement) != 1:
            continue
        name, scopes = next(iter(requirement.items()))
        if name not in schemes:
            continue
        scheme = schemes[name].root
        if isinstance(scheme, HTTPAuthSecurityScheme) and scheme.scheme.lower() == "bearer":
            options.append(RemoteAgentAuth(kind="bearer"))
        elif isinstance(scheme, APIKeySecurityScheme) and scheme.in_ == "header":
            options.append(RemoteAgentAuth(kind="api_key", header_name=scheme.name))
        elif isinstance(scheme, OAuth2SecurityScheme) and scheme.flows.client_credentials:
            options.append(
                RemoteAgentAuth(
                    kind="oauth2",
                    token_url=scheme.flows.client_credentials.token_url,
                    scopes=scopes,
                )
            )
    return options


def select_auth(
    card: AgentCard, configured: RemoteAgentAuth, credential: str | None
) -> RemoteAgentAuth:
    options = discovery_options(card)
    if not card.security and configured.kind != "auto":
        return configured
    if not card.security and credential:
        return RemoteAgentAuth(kind="bearer")
    matching = [option for option in options if configured.kind in {"auto", option.kind}]
    if configured.header_name and configured.kind == "api_key":
        matching = [
            option
            for option in matching
            if option.header_name and option.header_name.lower() == configured.header_name.lower()
        ]
    if configured.token_url and configured.kind == "oauth2":
        matching = [option for option in matching if option.token_url == configured.token_url]
    if configured.kind == "auto":
        # OAuth client credentials need an explicitly approved token service.
        usable = [option for option in matching if option.kind in {"bearer", "api_key"}]
        if credential and len(usable) == 1:
            return usable[0]
        matching = [option for option in matching if option.kind == "none"]
    if not matching:
        raise RemoteAgentUnreachableError(
            "Select a supported authentication scheme declared by the A2A Agent Card"
        )
    selected = matching[0]
    if selected.kind == "oauth2":
        return selected.model_copy(
            update={
                "client_id": configured.client_id,
                "token_url": configured.token_url,
                "scopes": list(dict.fromkeys([*selected.scopes, *configured.scopes])),
            }
        )
    return selected


async def credential_headers(
    auth: RemoteAgentAuth,
    credential: str | None,
    timeout: float,
    transport: httpx.AsyncBaseTransport | None,
) -> dict[str, str]:
    if auth.kind == "none":
        return {}
    if not credential:
        raise RemoteAgentUnreachableError("Credentials are required by this A2A endpoint")
    if auth.kind == "bearer":
        return {"Authorization": f"Bearer {credential}"}
    if auth.kind == "api_key" and auth.header_name:
        return {auth.header_name: credential}
    if auth.kind != "oauth2" or not auth.client_id or not auth.token_url:
        raise RemoteAgentUnreachableError("Complete the A2A authentication settings")

    from authlib.integrations.httpx_client import AsyncOAuth2Client

    try:
        url = httpx.URL(auth.token_url)
        if url.scheme != "https" or not url.host or url.userinfo or url.fragment:
            raise RemoteAgentUnreachableError("The OAuth token URL must use HTTPS")
        async with AsyncOAuth2Client(
            auth.client_id,
            credential,
            scope=" ".join(auth.scopes) or None,
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
        ) as client:
            token = await client.fetch_token(str(url), grant_type="client_credentials")
        if token.get("token_type", "").lower() != "bearer" or not token.get("access_token"):
            raise RemoteAgentUnreachableError("The OAuth server did not return a Bearer token")
        return {"Authorization": f"Bearer {token['access_token']}"}
    except RemoteAgentUnreachableError:
        raise
    except Exception as exc:
        raise RemoteAgentUnreachableError("Could not obtain an A2A OAuth access token") from exc
