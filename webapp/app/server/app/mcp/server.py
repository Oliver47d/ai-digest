"""Standard MCP registration, using verified OIDC for every business call."""

import os
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from .editorial import register_editorial_tools


def create_mcp():
    server = MCPServer("ai-intel-studio", version="0.1.0")
    register_editorial_tools(server)
    hosts = [
        value.strip()
        for value in os.environ.get(
            "MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,[::1]:*"
        ).split(",")
        if value.strip()
    ]
    origins = [
        value.strip()
        for value in os.environ.get(
            "MCP_ALLOWED_ORIGINS", "http://127.0.0.1:*,http://localhost:*"
        ).split(",")
        if value.strip()
    ]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )
    http = server.streamable_http_app(
        streamable_http_path="/",
        json_response=True,
        stateless_http=True,
        max_request_body_size=2 * 1024 * 1024,
        transport_security=security,
    )
    return server, http
