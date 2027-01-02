"""Expose the bounded FFmpeg tools over MCPServer stdio or SSE."""

import json
from importlib.metadata import version as package_version
from threading import BoundedSemaphore

import anyio
from mcp.server import MCPServer
from mcp.types import CallToolResult, TextContent, Tool
from pydantic import ValidationError

import mcp_fs_policy as fs
from mcp_tools import expanded, suite_advertise, workflows
from mcp_tools.paths import ToolError, configured
from mcp_tools.suite_descriptors import DESCRIPTORS

slots = BoundedSemaphore(2)
TOOLS = workflows.TOOLS | expanded.TOOLS | {
    "list_roots": (workflows.ToolRequest, "List currently authorized local input and output roots."),
    "list_media_formats": (workflows.ToolRequest, "Check installed readers and test named audio and video conversion profiles. Show extensions and batch limits."),
}

DISCOVERY_SCHEMA = {
    "type": "object",
    "properties": {
        "contract_version": {"type": "integer", "const": 1},
        "tool": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,63}$", "default": None},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        "cursor": {"type": "string", "minLength": 1, "maxLength": 4096, "default": None},
    },
    "additionalProperties": False,
    "required": ["contract_version"],
}


def schema(model):
    result = model.model_json_schema()
    if model is not workflows.ToolRequest:
        result["properties"].update(fs.properties())
    return result


def dispatch(name, request, options):
    if name == "list_media_formats":
        return workflows.list_media_formats()
    with fs.scope(**options):
        if name == "list_roots":
            return fs.list_roots(inputs=configured(), outputs=configured(output=True))
        run = expanded.run if name in expanded.TOOLS else workflows.run
        return run(request)


def error_result(error: ToolError) -> CallToolResult:
    return CallToolResult(
        is_error=True,
        content=[TextContent(type="text", text=f"{error.code}: {error}")],
        structured_content={"ok": False, "error": error.result()},
    )


class MediaServer(MCPServer):
    async def list_tools(self) -> list[Tool]:
        tools = [
            Tool(name=name, description=description, input_schema=schema(model))
            for name, (model, description) in TOOLS.items()
        ]
        tools.append(Tool(
            name="capabilities",
            description="List reviewed FFmpeg operations without probing the host.",
            input_schema=DISCOVERY_SCHEMA,
        ))
        return tools

    async def call_tool(self, name: str, arguments: dict, context=None) -> CallToolResult:
        if name == "capabilities":
            if not suite_advertise.valid_request(arguments):
                result = suite_advertise.error("ffmpeg", "invalid_request")
            else:
                protocol = context.protocol_version if context else None
                schemas = {
                    tool.name: (tool.input_schema, tool.output_schema)
                    for tool in await self.list_tools()
                }
                result = suite_advertise.page(
                    "ffmpeg", DESCRIPTORS, schemas, protocol or suite_advertise.REVIEWED_PROTOCOL, arguments
                )
            return CallToolResult(
                is_error=result["status"] == "error",
                content=[TextContent(type="text", text=json.dumps(result))],
                structured_content=result,
            )
        if name not in TOOLS:
            return error_result(ToolError("unsupported_capability", "The requested tool is unavailable."))
        model, _ = TOOLS[name]
        try:
            arguments = arguments.copy()
            options = {} if model is workflows.ToolRequest else fs.pop_options(arguments)
            request = model.model_validate(arguments)
        except (ValidationError, fs.Denied):
            return error_result(ToolError("invalid_input", "The arguments do not match the tool schema."))

        if not slots.acquire(blocking=False):
            return error_result(ToolError("conflict", "Both media jobs are busy. Retry later."))
        try:
            result = await anyio.to_thread.run_sync(dispatch, name, request, options)
        except fs.Denied as error:
            code = error.code if error.code in {"hydration_required", "hydration_limit"} else "invalid_input"
            return error_result(ToolError(code, error.code))
        except ToolError as error:
            return error_result(error)
        finally:
            slots.release()
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result))],
            structured_content=result,
        )


mcp = MediaServer("FFmpeg Media Processing", version=package_version("mcp"))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="FFmpeg Media Processing MCP server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse"])
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for SSE transport")
    parser.add_argument("--port", type=int, default=8000, help="Bind port for SSE transport")
    args = parser.parse_args()

    if args.transport == "sse":
        mcp.run(transport="sse", host=args.host, port=args.port)
    else:
        mcp.run()
