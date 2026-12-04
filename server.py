"""Expose the bounded FFmpeg tools over FastMCP stdio or SSE."""

import json
from threading import BoundedSemaphore

import anyio
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, Tool
from pydantic import ValidationError

from mcp_tools import expanded, workflows
from mcp_tools.paths import ToolError

slots = BoundedSemaphore(2)
TOOLS = workflows.TOOLS | expanded.TOOLS


def error_result(error: ToolError) -> CallToolResult:
    return CallToolResult(
        isError=True,
        content=[TextContent(type="text", text=f"{error.code}: {error}")],
        structuredContent={"ok": False, "error": error.result()},
    )


class MediaServer(FastMCP):
    async def list_tools(self) -> list[Tool]:
        return [
            Tool(name=name, description=description, inputSchema=model.model_json_schema())
            for name, (model, description) in TOOLS.items()
        ]

    async def call_tool(self, name: str, arguments: dict) -> CallToolResult:
        if name not in TOOLS:
            return error_result(ToolError("unsupported_capability", "The requested tool is unavailable."))
        model, _ = TOOLS[name]
        try:
            request = model.model_validate(arguments)
        except ValidationError:
            return error_result(ToolError("invalid_input", "The arguments do not match the tool schema."))

        if not slots.acquire(blocking=False):
            return error_result(ToolError("conflict", "Both media jobs are busy. Retry later."))
        try:
            run = expanded.run if name in expanded.TOOLS else workflows.run
            result = await anyio.to_thread.run_sync(run, request)
        except ToolError as error:
            return error_result(error)
        finally:
            slots.release()
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result))],
            structuredContent=result,
        )


mcp = MediaServer("FFmpeg Media Processing")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="FFmpeg Media Processing MCP server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse"])
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for SSE transport")
    parser.add_argument("--port", type=int, default=8000, help="Bind port for SSE transport")
    args = parser.parse_args()

    if args.transport == "sse":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport="sse")
    else:
        mcp.run()
