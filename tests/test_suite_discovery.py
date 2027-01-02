"""Check the reviewed FFmpeg roster through MCP and at the dispatch boundary."""

import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import server
from mcp_tools import suite_advertise


@asynccontextmanager
async def connect(root):
    params = StdioServerParameters(
        command=sys.executable, args=[str(Path(server.__file__).resolve())],
        env={"FFMPEG_MCP_INPUT_ROOT": root, "FFMPEG_MCP_OUTPUT_ROOT": root},
    )
    with anyio.fail_after(30):
        async with stdio_client(params) as streams:
            async with ClientSession(*streams, read_timeout_seconds=20) as session:
                info = await session.initialize()
                yield session, info.protocol_version


def digest(tool, protocol):
    data = [tool.input_schema, tool.output_schema, protocol]
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


class SuiteDiscoveryTest(unittest.TestCase):
    async def discover(self, client, query, warning=None):
        reply = await client.call_tool("capabilities", query)
        body = reply.structured_content
        self.assertEqual(len(reply.content), 1)
        self.assertEqual(json.loads(reply.content[0].text), body)
        self.assertEqual(reply.is_error, warning is not None)
        if warning:
            self.assertEqual(body, {**PAGES["expired"], "warnings": [warning]})
        else:
            self.assertEqual(body["status"], "ok")
        return body

    def test_stdio_roster_and_restart(self):
        with tempfile.TemporaryDirectory(prefix="private-media-") as root:
            anyio.run(self.check_roster, root)

    async def check_roster(self, root):
        async with connect(root) as (client, protocol):
            listing = (await client.list_tools()).tools
            self.assertEqual(sorted(tool.name for tool in listing), PAGES["order"])
            tools = {tool.name: tool for tool in listing}
            self.assertEqual(tools["capabilities"].input_schema, EXAMPLE["input_schema"])
            self.assertEqual(tools["capabilities"].output_schema, EXAMPLE["output_schema"])
            self.assertEqual(protocol, EXAMPLE["protocol"])
            self.assertEqual(await self.discover(client, EXAMPLE["request"]), EXAMPLE["response"])

            defaults = await self.discover(client, {"contract_version": 1})
            self.assertEqual(defaults["operations"], [EXPECTED[name] for name in PAGES["order"][:20]])
            self.assertTrue(defaults["next_cursor"])

            query = PAGES["request"]
            for index, name in enumerate(PAGES["order"]):
                page = await self.discover(client, query)
                self.assertNotIn(root, str(page))
                self.assertEqual(set(page), set(EXAMPLE["response"]))
                self.assertEqual(page["server"], "ffmpeg")
                self.assertEqual(page["contract_version"], 1)
                self.assertEqual(page["warnings"], [])
                self.assertEqual(page["operations"], [EXPECTED[name]])
                self.assertEqual(page["operations"][0]["schema_digest"], digest(tools[name], protocol))
                cursor = page["next_cursor"]
                if index == 0:
                    first_cursor = cursor
                if index + 1 < len(PAGES["order"]):
                    self.assertIsInstance(cursor, str)
                    self.assertTrue(1 <= len(cursor) <= 4096)
                    query = {**query, "cursor": cursor}
            self.assertIs(cursor, PAGES["terminal"])

            resume = {**PAGES["request"], "cursor": first_cursor}
            for change in ({"tool": "probe"}, {"limit": 2}, {"cursor": "private/file.wav"}):
                await self.discover(client, {**resume, **change}, "stale_cursor")
            for bad in (
                {}, {"contract_version": True}, {"contract_version": 1.0},
                {"contract_version": "1"}, {"contract_version": 2}, {"contract_version": None},
                *({"contract_version": 1, "limit": v} for v in (True, 0, 101, "1", 1.0, None)),
                *({"contract_version": 1, "tool": v} for v in (None, False, root, "a" * 65)),
                *({"contract_version": 1, "cursor": v} for v in (None, 1, "", "a" * 4097)),
                {"contract_version": 1, "input_root": root},
                {"contract_version": 1, "unknown": "private/file.wav"},
            ):
                await self.discover(client, bad, "invalid_request")

        async with connect(root) as (restarted, protocol):
            self.assertEqual(protocol, EXAMPLE["protocol"])
            await self.discover(restarted, resume, "stale_cursor")

    def test_negotiated_protocol(self):
        with tempfile.TemporaryDirectory() as root:
            anyio.run(self.check_protocol, root)

    async def check_protocol(self, root):
        with patch("mcp.client.session.LATEST_HANDSHAKE_VERSION", "2025-06-18"):
            async with connect(root) as (client, protocol):
                self.assertEqual(protocol, "2025-06-18")
                tools = (await client.list_tools()).tools
                tool = next(item for item in tools if item.name == "capabilities")
                body = await self.discover(client, EXAMPLE["request"])
                self.assertEqual(body["operations"], [
                    dict(EXPECTED["capabilities"], schema_digest=digest(tool, protocol))
                ])

    def test_listing_and_schema_changes(self):
        tools = anyio.run(server.mcp.list_tools)
        probe = next(tool for tool in tools if tool.name == "probe")
        for changes, warning in (
            ({"name": "replacement"}, "listing_changed"),
            ({"input_schema": {**probe.input_schema, "title": "changed"}}, "contract_changed"),
            ({"output_schema": {"type": "object"}}, "contract_changed"),
        ):
            listing = [tool.model_copy(update=changes) if tool is probe else tool for tool in tools]
            with self.subTest(changes=changes), patch.object(server.mcp, "list_tools", return_value=listing):
                anyio.run(self.discover, server.mcp, PAGES["request"], warning)

    def test_expiry_without_media_or_files(self):
        with (
            patch.object(suite_advertise, "time") as clock,
            patch.object(server.fs, "scope", side_effect=AssertionError("file scope")),
            patch.object(server, "dispatch", side_effect=AssertionError("media dispatch")),
            patch("builtins.open", side_effect=AssertionError("file read")),
            patch.object(Path, "open", side_effect=AssertionError("file read")),
            patch("subprocess.Popen", side_effect=AssertionError("native probe")),
        ):
            clock.monotonic.return_value = 100
            page = anyio.run(self.discover, server.mcp, PAGES["request"])
            query = {**PAGES["request"], "cursor": page["next_cursor"]}
            clock.monotonic.return_value = 399
            second = anyio.run(self.discover, server.mcp, query)
            self.assertEqual(second["operations"], [EXPECTED["capabilities"]])
            clock.monotonic.return_value = 400
            anyio.run(self.discover, server.mcp, query, "stale_cursor")


# Fixed v1 examples. The installed server and tests do not need the plan.
EXAMPLE = {
    "protocol": "2025-11-25",
    "input_schema": {
        "type": "object",
        "properties": {
            "contract_version": {"type": "integer", "const": 1},
            "tool": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,63}$", "default": None},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            "cursor": {"type": "string", "minLength": 1, "maxLength": 4096, "default": None},
        },
        "additionalProperties": False,
        "required": ["contract_version"],
    },
    "output_schema": None,
    "request": {"contract_version": 1, "tool": "capabilities", "limit": 20},
    "response": {
        "contract_version": 1,
        "server": "ffmpeg",
        "status": "ok",
        "operations": [
            {
                "tool": "capabilities",
                "action": "discover",
                "subject": "media.capabilities",
                "meaning": "support",
                "inputs": [],
                "outputs": [],
                "units": {},
                "approval": "none",
                "effect": "read",
                "private": False,
                "proofs": ["native_status"],
                "probe": None,
                "limits": {"request_bytes": 524288, "timeout_seconds": 600},
                "native_only": "Use discovery outside workflow steps.",
                "details": {},
                "availability": "unknown",
                "reason": "not_probed",
                "schema_digest": "9b8240c3f5384509afa0e1d7109996ebaea3ac2b9d3641099947513372323b66",
                "options": [
                    {"field": "contract_version", "type": "integer", "required": True},
                    {"field": "tool", "type": "string", "required": False},
                    {"field": "limit", "type": "integer", "required": False},
                    {"field": "cursor", "type": "string", "required": False},
                ],
                "continuation": {
                    "field": "cursor",
                    "type": "string",
                    "next": "next_cursor",
                    "terminal": None,
                    "query": "same_selection",
                },
            },
        ],
        "next_cursor": None,
        "warnings": [],
    },
    "pagination": {
        "request": {"contract_version": 1, "limit": 1},
        "order": [
            "burn_subtitles",
            "capabilities",
            "compress_video",
            "convert_audio",
            "convert_video",
            "create_contact_sheet",
            "create_waveform",
            "extract_audio",
            "extract_subtitles",
            "generate_thumbnail",
            "join_clips",
            "list_media_formats",
            "list_roots",
            "normalize_audio",
            "probe",
            "remux_video",
            "resize_video",
            "rotate_video",
            "split_audio_channels",
            "trim_media",
            "trim_silence",
        ],
        "terminal": None,
        "expired": {
            "contract_version": 1,
            "server": "ffmpeg",
            "status": "error",
            "operations": [],
            "next_cursor": None,
            "warnings": ["stale_cursor"],
        },
    },
}
PAGES = EXAMPLE["pagination"]

EXPECTED = {
    "burn_subtitles": {
        "tool": "burn_subtitles",
        "action": "compose",
        "subject": "video.subtitles",
        "meaning": "subtitled_video",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "subtitles",
                "field": "subtitles",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "87d4c4a7a82ad803b1c2f42ba605d1dab2454d85d3c2a4b2f739f5ee2188e2ef",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"video_index": "stream_index", "audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "compress_video": {
        "tool": "compress_video",
        "action": "convert",
        "subject": "video.compression",
        "meaning": "sharing_video",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "50c4432752cf9a239deddd5fa1c227ecd654a29b08f89fe32018f8ec36329334",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "profile", "type": "string", "required": False},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"video_index": "stream_index", "audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "convert_audio": {
        "tool": "convert_audio",
        "action": "convert",
        "subject": "audio.format",
        "meaning": "audio_files",
        "inputs": [
            {
                "many": False,
                "glob": True,
                "min_count": 1,
                "max_resolved": 16,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "on_glob": "existing_directory",
                "required": True,
            },
        ],
        "schema_digest": "4da49ebdb5e7701ac91140907df78348ae881eb95a3a5b18ce8d594f091c6efb",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "profile", "type": "string", "required": False},
        ],
        "units": {"audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "convert_video": {
        "tool": "convert_video",
        "action": "convert",
        "subject": "video.format",
        "meaning": "video_files",
        "inputs": [
            {
                "many": False,
                "glob": True,
                "min_count": 1,
                "max_resolved": 16,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "on_glob": "existing_directory",
                "required": True,
            },
        ],
        "schema_digest": "f59fe897435eb7e3890d50e2e066906af6ef6a204f3401f2076f9140cff48892",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "profile", "type": "string", "required": False},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"video_index": "stream_index", "audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "create_contact_sheet": {
        "tool": "create_contact_sheet",
        "action": "compose",
        "subject": "video.contact_sheet",
        "meaning": "frame_grid",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "b496575f471403af184a564e51c15b673082b1e83b03b367167d8ce3a7c32c14",
        "options": [
            {"field": "columns", "type": "integer", "required": False},
            {"field": "rows", "type": "integer", "required": False},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"video_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "create_waveform": {
        "tool": "create_waveform",
        "action": "compose",
        "subject": "audio.waveform",
        "meaning": "waveform_image",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "37d1235f645df804b9a48ab88c9d1bf2442e83e5cc81ffbb0491d9e94d03fb60",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "duration_seconds", "type": "number|null", "required": False},
            {"field": "height", "type": "integer", "required": False},
            {"field": "start_seconds", "type": "number", "required": False},
            {"field": "width", "type": "integer", "required": False},
        ],
        "units": {
            "start_seconds": "seconds",
            "duration_seconds": "seconds",
            "width": "pixels",
            "height": "pixels",
            "audio_index": "stream_index",
        },
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "extract_audio": {
        "tool": "extract_audio",
        "action": "export",
        "subject": "media.audio_stream",
        "meaning": "audio_file",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "8f24ca5b41b620988d5a6ba07f545ef8ca1b31fcbc987b6d2474ffce8279134d",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "duration_seconds", "type": "number|null", "required": False},
            {"field": "profile", "type": "string", "required": False},
            {"field": "start_seconds", "type": "number", "required": False},
        ],
        "units": {
            "start_seconds": "seconds",
            "duration_seconds": "seconds",
            "audio_index": "stream_index",
        },
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "extract_subtitles": {
        "tool": "extract_subtitles",
        "action": "export",
        "subject": "video.subtitles",
        "meaning": "subtitle_file",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "e5ad6a47677ed318697140854236af9f07660b435f28d69d6cf312238ec3ef81",
        "options": [{"field": "subtitle_index", "type": "integer", "required": True}],
        "units": {"subtitle_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "generate_thumbnail": {
        "tool": "generate_thumbnail",
        "action": "export",
        "subject": "video.thumbnail",
        "meaning": "frame_image",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "b17a1800f3353492c7ef9e000a80682044a7db5dd80a325f26a309924e064e24",
        "options": [
            {"field": "timestamp_seconds", "type": "number", "required": True},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"timestamp_seconds": "seconds", "video_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "join_clips": {
        "tool": "join_clips",
        "action": "compose",
        "subject": "video.clips",
        "meaning": "joined_video",
        "inputs": [
            {
                "many": True,
                "glob": False,
                "min_count": 2,
                "max_resolved": 8,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "5e72ba269a0a6a6a85dd68fb21e8a91e861d430717776810908a744dd31335ea",
        "options": [{"field": "mode", "type": "string", "required": False}],
        "units": {},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "list_media_formats": {
        "tool": "list_media_formats",
        "action": "discover",
        "subject": "media.formats",
        "meaning": "format_support",
        "inputs": [],
        "outputs": [],
        "schema_digest": "282e249d6ce509897f818af438423d561752c6df9f73e27cca9e2c9efa043ccb",
        "options": [],
        "units": {},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "read",
        "private": False,
        "probe": None,
        "proofs": ["native_status"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 1800},
        "native_only": None,
        "details": {},
    },
    "list_roots": {
        "tool": "list_roots",
        "action": "discover",
        "subject": "media.roots",
        "meaning": "root_grants",
        "inputs": [],
        "outputs": [],
        "schema_digest": "282e249d6ce509897f818af438423d561752c6df9f73e27cca9e2c9efa043ccb",
        "options": [],
        "units": {},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "read",
        "private": True,
        "probe": None,
        "proofs": ["native_status"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 600},
        "native_only": None,
        "details": {},
    },
    "normalize_audio": {
        "tool": "normalize_audio",
        "action": "convert",
        "subject": "audio.loudness",
        "meaning": "normalized_audio",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "c92e0f6233d9970cf59429d633cd8ee0f81b63315161000d26d6e8e48339b9df",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "preset", "type": "string", "required": False},
        ],
        "units": {"audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "probe": {
        "tool": "probe",
        "action": "inspect",
        "subject": "media.streams",
        "meaning": "stream_info",
        "inputs": [
            {
                "many": False,
                "glob": True,
                "min_count": 1,
                "max_resolved": 16,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [],
        "schema_digest": "376196fdbeb6a78108d6a94448d58e7782f18f01ae4bc46cd4cf20c008832669",
        "options": [],
        "units": {},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "read",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 1800},
        "native_only": None,
        "details": {},
    },
    "remux_video": {
        "tool": "remux_video",
        "action": "convert",
        "subject": "video.container",
        "meaning": "copied_streams",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "93d40320dc61475f8a8a4931d20a62fdc56f02af922e898aeb1b42167b11c575",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "profile", "type": "string", "required": False},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"video_index": "stream_index", "audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "resize_video": {
        "tool": "resize_video",
        "action": "convert",
        "subject": "video.dimensions",
        "meaning": "resized_video",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "ee127a01065e1a792b0772f699dd7542f2225e5a2d8389a223930fb72eebb72f",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "height", "type": "integer", "required": False},
            {"field": "mode", "type": "string", "required": False},
            {"field": "video_index", "type": "integer|null", "required": False},
            {"field": "width", "type": "integer", "required": False},
        ],
        "units": {
            "width": "pixels",
            "height": "pixels",
            "video_index": "stream_index",
            "audio_index": "stream_index",
        },
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "rotate_video": {
        "tool": "rotate_video",
        "action": "convert",
        "subject": "video.orientation",
        "meaning": "rotated_video",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "71f844362f64174c8db5f0a56e408cdc4cdf4394098142b683e51c430b12a2d4",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "turn", "type": "string", "required": True},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {"video_index": "stream_index", "audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "split_audio_channels": {
        "tool": "split_audio_channels",
        "action": "export",
        "subject": "audio.channels",
        "meaning": "channel_files",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "63732546c9ca61de92886f1f06fe4a314216f9684c2ccc4a1aeb8b7afc84c207",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "mode", "type": "string", "required": False},
        ],
        "units": {"audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": "Split mode derives two file names from one destination.",
        "details": {},
    },
    "trim_media": {
        "tool": "trim_media",
        "action": "convert",
        "subject": "media.interval",
        "meaning": "trimmed_media",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "3b36d961d9eeebf6f9f9b9cf3b2a91d7106fdf08bd89539a75f779aec4bec834",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "end_seconds", "type": "number", "required": True},
            {"field": "start_seconds", "type": "number", "required": True},
            {"field": "video_index", "type": "integer|null", "required": False},
        ],
        "units": {
            "start_seconds": "seconds",
            "end_seconds": "seconds",
            "video_index": "stream_index",
            "audio_index": "stream_index",
        },
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "trim_silence": {
        "tool": "trim_silence",
        "action": "convert",
        "subject": "audio.silence",
        "meaning": "trimmed_audio",
        "inputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "source",
                "field": "input",
                "kind": "file",
                "required": True,
            },
        ],
        "outputs": [
            {
                "many": False,
                "glob": False,
                "min_count": 1,
                "max_resolved": 1,
                "role": "destination",
                "field": "output",
                "kind": "file",
                "required": True,
            },
        ],
        "schema_digest": "e4597110e53256b09c9f0a81107b2af986094c66f3c3b320ab71d5553498a728",
        "options": [
            {"field": "audio_index", "type": "integer|null", "required": False},
            {"field": "edges", "type": "string", "required": False},
        ],
        "units": {"audio_index": "stream_index"},
        "continuation": None,
        "approval": "none",
        "availability": "unknown",
        "reason": "not_probed",
        "effect": "write",
        "private": False,
        "probe": "list_media_formats",
        "proofs": ["native_status", "artifact_receipt_if_written"],
        "limits": {"request_bytes": 524288, "timeout_seconds": 7200},
        "native_only": None,
        "details": {},
    },
    "capabilities": {
        "tool": "capabilities",
        "action": "discover",
        "subject": "media.capabilities",
        "meaning": "support",
        "inputs": [],
        "outputs": [],
        "units": {},
        "approval": "none",
        "effect": "read",
        "private": False,
        "proofs": ["native_status"],
        "probe": None,
        "limits": {"request_bytes": 524288, "timeout_seconds": 600},
        "native_only": "Use discovery outside workflow steps.",
        "details": {},
        "availability": "unknown",
        "reason": "not_probed",
        "schema_digest": "9b8240c3f5384509afa0e1d7109996ebaea3ac2b9d3641099947513372323b66",
        "options": [
            {"field": "contract_version", "type": "integer", "required": True},
            {"field": "tool", "type": "string", "required": False},
            {"field": "limit", "type": "integer", "required": False},
            {"field": "cursor", "type": "string", "required": False},
        ],
        "continuation": {
            "field": "cursor",
            "type": "string",
            "next": "next_cursor",
            "terminal": None,
            "query": "same_selection",
        },
    },
}
