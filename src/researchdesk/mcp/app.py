"""The public MCP service (contract sections 1 and 7): `POST /mcp` and `POST /mcp/u/{user}` on port 8003.

Anyone's Claude can add `https://TUNNEL-HOST/mcp/u/HANDLE`. The handle becomes the `user` of every call the tools
make. There is no login: a handle is not proof of identity (contract section 3).

* `RD_PUBLIC_HOST` is the tunnel hostname the server accepts besides localhost. The SDK answers only localhost
  otherwise, as a guard against DNS rebinding, and a non-localhost `host=` does not allowlist it (SDK deploy docs,
  https://py.sdk.modelcontextprotocol.io/run/deploy/), so the hostname goes into `TransportSecuritySettings`.
* Replies are plain JSON, not a stream (`json_response=True`), because Cloudflare quick tunnels do not support
  Server-Sent Events, and each request stands alone (`stateless_http=True`), so no session has to survive a restart.
* A handle that does not match `[a-z0-9-]{1,32}` gets 400. Any `x-rd-user` header a client sends is replaced, so the
  header the tools read always comes from the path.
"""
from __future__ import annotations

import json
import os

import httpx
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

from researchdesk import contracts as c
from researchdesk.mcp.server import USER_HEADER, build_server

SERVICE = "mcp"
USER_PREFIX = "/mcp/u/"


def security_settings(public_host: str) -> TransportSecuritySettings:
    """Localhost always; the tunnel hostname too when RD_PUBLIC_HOST is set."""
    hosts = ["localhost:*", "127.0.0.1:*", "[::1]:*"]
    origins = ["http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"]
    if public_host:
        hosts += [public_host, f"{public_host}:*"]
        origins += [f"https://{public_host}"]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def route(path: str) -> str | None:
    """The user a path stands for, or None when it is not an MCP path. An invalid handle returns ''."""
    if path in ("/mcp", "/mcp/"):
        return "anon"
    if path.startswith(USER_PREFIX):
        handle = path[len(USER_PREFIX):].rstrip("/")
        return handle if c.valid_user(handle) else ""
    return None


async def _reply(send: Send, status: int, body: dict) -> None:
    data = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
    await send({"type": "http.response.body", "body": data})


def create_app(settings: c.Settings, transport: httpx.AsyncBaseTransport | None = None):
    inner = build_server(settings, transport).streamable_http_app(
        streamable_http_path="/mcp", json_response=True, stateless_http=True,
        transport_security=security_settings(settings.public_host))

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":  # the SDK app starts and stops its session manager here
            await inner(scope, receive, send)
            return
        if scope["type"] != "http":
            return
        path = scope["path"]
        if path == "/health" and scope["method"] == "GET":
            await _reply(send, 200, {"status": "ok", "service": SERVICE, "contract_version": c.CONTRACT_VERSION})
            return
        user = route(path)
        if user is None:
            await _reply(send, 404, {"detail": "not found"})
            return
        if user == "":
            await _reply(send, 400, {"detail": "user must match [a-z0-9-]{1,32}"})
            return
        headers = [(k, v) for k, v in scope["headers"] if k.lower() != USER_HEADER.encode()]
        headers.append((USER_HEADER.encode(), user.encode()))
        await inner(dict(scope, path="/mcp", raw_path=b"/mcp", headers=headers), receive, send)

    return app


app = create_app(c.Settings.from_env(os.environ))
