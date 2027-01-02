"""Test a media conversion through the MCP stdio entry point."""

import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


SERVER = Path(__file__).resolve().parents[1] / "server.py"
SAMPLE_RATE = 8_000
FRAME_COUNT = 800


class StdioTest(unittest.TestCase):
    def test_convert_audio_to_flac(self):
        with tempfile.TemporaryDirectory(prefix="ffmpeg-mcp-stdio-") as directory:
            source = Path(directory) / "input.wav"
            output = Path(directory) / "output.flac"
            with wave.open(str(source), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(SAMPLE_RATE)
                audio.writeframes(b"\0\0" * FRAME_COUNT)

            anyio.run(self.convert_audio, source, output)

            result = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-select_streams", "a:0",
                    "-show_entries", "stream=codec_name,sample_rate,channels,duration_ts",
                    "-of", "json", str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(json.loads(result.stdout)["streams"], [{
                "codec_name": "flac",
                "sample_rate": str(SAMPLE_RATE),
                "channels": 1,
                "duration_ts": FRAME_COUNT,
            }])

    async def convert_audio(self, source: Path, output: Path):
        server = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env={
            "FFMPEG_MCP_INPUT_ROOT": str(source.parent),
            "FFMPEG_MCP_OUTPUT_ROOT": str(output.parent),
        })
        with anyio.fail_after(30):
            async with stdio_client(server) as (reader, writer):
                async with ClientSession(
                    reader, writer, read_timeout_seconds=20
                ) as session:
                    info = await session.initialize()
                    assert info.server_info.version, "Missing implementation version"
                    tools = await session.list_tools()
                    self.assertEqual({tool.name for tool in tools.tools}, {
                        "list_roots", "list_media_formats", "compress_video", "convert_audio", "convert_video",
                        "extract_audio", "generate_thumbnail",
                        "probe", "trim_media", "resize_video", "remux_video",
                        "join_clips", "normalize_audio", "create_contact_sheet", "rotate_video",
                        "extract_subtitles", "burn_subtitles", "split_audio_channels",
                        "create_waveform", "trim_silence", "capabilities",
                    })
                    roots = await session.call_tool("list_roots", {})
                    self.assertFalse(roots.is_error, roots)
                    self.assertIn(str(source.parent), roots.structured_content["input_roots"])
                    catalog = await session.call_tool("list_media_formats", {})
                    self.assertFalse(catalog.is_error, catalog.content)
                    formats = catalog.structured_content
                    self.assertIn(".mp4", formats["input_extensions"]["mov"])
                    self.assertIn("wav", formats["inputs"])
                    self.assertNotIn("concat", formats["inputs"])
                    self.assertEqual(formats["outputs"], ["flac", "mp3", "mp4", "mpg"])
                    self.assertEqual(formats["limits"]["max_batch_files"], 16)
                    profiles = formats["profiles"]
                    self.assertEqual({k: v["codecs"] for k, v in profiles.items()}, {
                        "flac_lossless": ["flac"], "mp3_podcast": ["mp3"],
                        "mp4_playback": ["h264", "aac"], "mpeg2_ps": ["mpeg2video", "mp2"],
                        "mp4_hevc": ["hevc", "aac"],
                    })
                    for tool in tools.tools:
                        if tool.name in {"convert_audio", "convert_video"}:
                            schema = tool.input_schema["properties"]["profile"]
                            for name in schema["enum"]:
                                row = profiles[name]
                                self.assertEqual(row["tool"], tool.name)
                                self.assertTrue(row["available"] and row["batch"])
                                self.assertEqual(row["default"], name == schema["default"])
                    self.assertEqual(list(source.parent.iterdir()), [source])
                    # MCP-11. Compare the actual muxed evidence with native ffprobe.
                    for day in (1, 2):
                        path = source.parent / f"dated{day}.mp4"
                        subprocess.run([
                            "ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                            "color=black:s=32x32:d=1", "-c:v", "mpeg4", "-metadata",
                            f"creation_time=2001-02-0{day}T04:05:06Z", "-metadata", "title=private",
                            str(path),
                        ], check=True, timeout=10)
                    result = await session.call_tool("probe", {"input": "dated*.mp4"})
                    self.assertFalse(result.is_error, result.content)
                    rows = result.structured_content["results"]
                    self.assertEqual(len(rows), 2)
                    for row in rows:
                        data = subprocess.run([
                            "ffprobe", "-v", "error", "-show_format", "-of", "json",
                            str(source.parent / row["input"]),
                        ], check=True, capture_output=True, timeout=10)
                        original = json.loads(data.stdout)["format"]["tags"]
                        self.assertEqual(original["title"], "private")
                        self.assertNotIn("private", str(row))
                        evidence = row["media"]["date_evidence"]
                        self.assertEqual(evidence["observations"][0]["raw"], original["creation_time"])
                        self.assertEqual(evidence["observations"][0]["source"], "format")
                        self.assertEqual(evidence["observations"][0]["offset"], "Z")
                        self.assertFalse(evidence["disagreement"])

                    rejected = await session.call_tool("convert_audio", {
                        "input": str(source),
                        "output": str(output),
                        "output_format": "flac",
                    })
                    self.assertTrue(rejected.is_error, rejected.content)
                    self.assertEqual(rejected.structured_content["error"]["code"], "invalid_input")
                    self.assertFalse(output.exists())
                    result = await session.call_tool("convert_audio", {
                        "input": str(source),
                        "output": str(output),
                        "profile": "flac_lossless",
                    })
                    self.assertFalse(result.is_error, result.content)
                    self.assertEqual(result.structured_content["output"], output.name)
                    self.assertTrue(output.is_file(), result.content)
