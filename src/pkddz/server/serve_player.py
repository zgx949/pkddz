"""Player schema and local MCP transport security for serve assembly."""

from mcp.server.transport_security import TransportSecuritySettings
from pydantic import TypeAdapter

from pkddz.agents import ToolDefinition, export_mcp_tools
from pkddz.store import JsonObject

_JSON_OBJECT = TypeAdapter(JsonObject)


def schema(definition: ToolDefinition) -> JsonObject:
    """Export only the established player tool schema."""
    schemas = {str(tool["name"]): tool["inputSchema"] for tool in export_mcp_tools()}
    return _JSON_OBJECT.validate_python(schemas[definition.name])


def security() -> TransportSecuritySettings:
    """Confine the transport to explicit loopback host and origin patterns."""
    return TransportSecuritySettings(
        allowed_hosts=[
            "127.0.0.1:*",
            "localhost:*",
            "[::1]:*",
            "127.0.0.1",
            "localhost",
            "[::1]",
        ],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
    )
