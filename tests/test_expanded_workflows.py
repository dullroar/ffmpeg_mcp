"""Verify expanded media operations through MCP stdio and native decoding."""

import math
import os
import struct
import sys
import tempfile
import unittest
import wave
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_tools import native, workflows
from server import mcp
from test_core_workflows import SERVER, ffmpeg


def pcm(path):
    with wave.open(str(path)) as audio:
        data = audio.readframes(audio.getnframes())
        return struct.unpack(f"<{len(data) // 2}h", data)


class ExpandedWorkflowTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "out"
        self.output.mkdir()

    def make_video(self, name, color, *, audio=True):
        inputs = ["-f", "lavfi", "-i", f"color={color}:s=320x180:r=25:d=2"]
        if audio:
            inputs += ["-f", "lavfi", "-i", "sine=f=440:r=48000:d=2"]
        ffmpeg(*inputs, "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
               "-c:a", "aac", str(self.root / name))

    def write_wave(self, name, frames, channels=1, rate=48000):
        with wave.open(str(self.root / name), "wb") as audio:
            audio.setparams((channels, 2, rate, 0, "NONE", ""))
            audio.writeframes(b"".join(struct.pack("<h", sample) for sample in frames))

    def stereo(self):
        ffmpeg("-f", "lavfi", "-i",
               "aevalsrc=0.05*sin(2*PI*440*t)|0.09*sin(2*PI*880*t):s=48000:d=3:c=stereo",
               str(self.root / "stereo.wav"))

    def use_stdio(self, check):
        async def run():
            server = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env={
                "FFMPEG_MCP_INPUT_ROOT": str(self.root),
                "FFMPEG_MCP_OUTPUT_ROOT": str(self.output),
            })
            with anyio.fail_after(60):
                async with stdio_client(server) as (reader, writer):
                    async with ClientSession(
                        reader, writer, read_timeout_seconds=timedelta(seconds=20),
                    ) as session:
                        await session.initialize()
                        await check(session)

        anyio.run(run)

    async def call(self, session, tool, source, output, *, error=None, **arguments):
        result = await session.call_tool(tool, {"input": source, "output": output, **arguments})
        if error:
            self.assertTrue(result.isError, result.content)
            self.assertEqual(result.structuredContent["error"]["code"], error)
            if error != "conflict":
                self.assertFalse((self.output / output).exists())
        else:
            self.assertFalse(result.isError, result.content)
            details = result.structuredContent
            for record in details.get("artifacts", [details]):
                self.assertEqual((self.output / record["output"]).stat().st_size,
                                 record["artifact"]["size_bytes"])
        self.assertFalse(any(self.output.glob(".ffmpeg-mcp-*")))
        return result.structuredContent

    def test_join_preserves_order_in_both_modes_and_rejects_incompatible_copy(self):
        self.make_video("a.mp4", "red")
        self.make_video("z.mp4", "blue")
        self.make_video("silent.mp4", "red", audio=False)
        ffmpeg("-i", str(self.root / "a.mp4"), "-vf", "scale=160:90",
               "-c:v", "libx264", "-c:a", "copy", str(self.root / "small.mp4"))

        async def check(session):
            for mode, width, height in (("copy", 320, 180), ("normalize", 1280, 720)):
                order = ["z.mp4", "a.mp4" if mode == "copy" else "small.mp4"]
                output = f"{mode}.mp4"
                result = await self.call(session, "join_clips", order, output, mode=mode)
                self.assertEqual([item["input"] for item in result["sources"]], order)
                artifact = result["artifact"]
                self.assertAlmostEqual(artifact["duration_seconds"], 4, delta=0.10)
                video, audio = artifact["streams"]
                self.assertEqual((video["width"], video["height"]), (width, height))
                self.assertAlmostEqual(video["frame_rate"], 25, delta=0.2 if mode == "copy" else 0)
                self.assertEqual((video["codec"], audio["codec"]), ("h264", "aac"))
                for offset, dominant in (("0.5", 2), ("2.5", 0)):
                    color = ffmpeg("-ss", offset, "-i", str(self.output / output), "-an",
                                   "-vf", f"crop=2:2:{width // 2}:{height // 2}", "-frames:v", "1",
                                   "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "-")[:3]
                    self.assertGreater(color[dominant], 200)
                    self.assertLess(sum(color) - color[dominant], 40)
                await self.call(session, "join_clips", order, output, mode=mode, error="conflict")
            await self.call(session, "join_clips", ["a.mp4", "small.mp4"], "bad.mp4",
                            mode="copy", error="unsupported_capability")
            await self.call(session, "join_clips", ["a.mp4", "silent.mp4"], "bad.mp4", error="invalid_input")
            self.assertFalse((self.output / "bad.mp4").exists())

        self.use_stdio(check)

    def test_contact_sheet_sampling_and_rotation(self):
        ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:r=25:d=3",
               "-vf", "drawbox=color=blue:t=fill:enable='gte(t,1.2)'",
               "-c:v", "libx264", "-threads", "1", str(self.root / "video.mp4"))
        newer = b"-display_rotation " in ffmpeg("-h", "full")
        rotation_input = ["-display_rotation", "90"] if newer else []
        rotation_output = [] if newer else ["-metadata:s:v:0", "rotate=90"]
        ffmpeg(*rotation_input, "-i", str(self.root / "video.mp4"), "-c", "copy",
               *rotation_output, str(self.root / "portrait.mp4"))

        async def check(session):
            sheet = await self.call(session, "create_contact_sheet", "video.mp4", "sheet.png")
            stream = sheet["artifact"]["streams"][0]
            self.assertEqual((stream["codec"], stream["width"], stream["height"]), ("png", 480, 180))
            pixels = ffmpeg("-i", str(self.output / "sheet.png"), "-pix_fmt", "rgb24", "-threads", "1",
                            "-f", "rawvideo", "-")
            self.assertEqual(len(pixels), 480 * 180 * 3)
            for x, y, dominant in ((80, 45, 0), (400, 135, 2)):
                i = (y * 480 + x) * 3
                self.assertGreater(pixels[i + dominant], 200)
            for turn, geometry in (("clockwise_90", (320, 180)), ("half_turn", (180, 320)),
                                   ("counterclockwise_90", (320, 180))):
                rotated = await self.call(session, "rotate_video", "portrait.mp4", f"{turn}.mp4", turn=turn)
                video = rotated["artifact"]["streams"][0]
                self.assertEqual((video["width"], video["height"]), geometry)
                self.assertEqual(video["rotation_degrees"] or 0, 0)
            joined = await self.call(session, "join_clips", ["portrait.mp4"] * 2, "portrait-copy.mp4",
                                     mode="copy")
            video = joined["artifact"]["streams"][0]
            self.assertEqual((video["width"], video["height"], video["rotation_degrees"]), (320, 180, 90))
            await self.call(session, "create_contact_sheet", "video.mp4", "bad.png", rows=6, columns=6,
                            error="invalid_input")

        self.use_stdio(check)

    def test_subtitle_text_and_visible_burn(self):
        self.make_video("video.mp4", "blue")
        captions = self.root / "speaker's notes.srt"
        captions.write_text("1\n00:00:00,500 --> 00:00:01,500\n<i>Synthetic caption</i>\n", encoding="utf-8")
        vtt = self.root / "caption.vtt"
        vtt.write_text("WEBVTT\n\n00:00.500 --> 00:01.500\n<i>Synthetic caption</i>\n", encoding="utf-8")
        for codec, name, subtitle in (("srt", "text.mkv", captions), ("mov_text", "text.mp4", captions),
                                       ("webvtt", "text.webm", vtt)):
            if codec == "webvtt":
                ffmpeg("-i", str(vtt), "-c:s", "webvtt", str(self.root / name))
            else:
                ffmpeg("-i", str(self.root / "video.mp4"), "-i", str(subtitle), "-map", "0:v", "-map", "1:s",
                       "-c:v", "copy", "-c:s", codec, str(self.root / name))

        async def check(session):
            for name, index in (("text.mkv", 1), ("text.mp4", 1), ("text.webm", 0)):
                output = f"{name}.srt"
                extracted = await self.call(session, "extract_subtitles", name, output, subtitle_index=index)
                self.assertEqual(extracted["subtitle_treatment"], "plain_text")
                self.assertEqual(extracted["selected_streams"], {"subtitle": index})
                self.assertEqual((self.output / output).read_text(encoding="utf-8"),
                                 "1\n00:00:00,500 --> 00:00:01,500\nSynthetic caption\n")
            result = await self.call(session, "burn_subtitles", "video.mp4", "burned.mp4", subtitles=captions.name)
            self.assertEqual(result["subtitle_treatment"], "burned")
            plain, burned = (ffmpeg("-ss", "1", "-i", str(path), "-an", "-frames:v", "1",
                                    "-pix_fmt", "gray", "-threads", "1", "-f", "rawvideo", "-")
                             for path in (self.root / "video.mp4", self.output / "burned.mp4"))
            self.assertGreaterEqual(sum(abs(a - b) > 32 for a, b in zip(plain, burned, strict=True)), 100)
            await self.call(session, "extract_subtitles", "text.mp4", "bad.srt", subtitle_index=0,
                            error="invalid_input")
            invalid = self.root / "invalid.srt"
            invalid.write_bytes(b"\xff" * 32)
            await self.call(session, "burn_subtitles", "video.mp4", "bad.mp4", subtitles=invalid.name,
                            error="invalid_input")

        self.use_stdio(check)

    def test_audio_normalization_split_and_waveform(self):
        self.stereo()
        self.write_wave("silent.wav", [0] * 48000)
        self.write_wave("long.wav", [0] * (8000 * 61), rate=8000)
        self.write_wave("ranges.wav", [0] * 48000 + [8000, -8000] * 24000)

        async def check(session):
            normalized = await self.call(session, "normalize_audio", "stereo.wav", "normalized.wav")
            self.assertAlmostEqual(normalized["before"]["integrated_lufs"], -23.15, delta=0.5)
            self.assertAlmostEqual(normalized["after"]["integrated_lufs"], -16, delta=0.5)
            self.assertLessEqual(normalized["after"]["true_peak_dbtp"], -1.5)
            self.assertAlmostEqual(normalized["artifact"]["duration_seconds"], 3, delta=0.025)
            await self.call(session, "normalize_audio", "silent.wav", "bad.wav", error="invalid_input")
            split = await self.call(session, "split_audio_channels", "stereo.wav", "channels.wav")
            self.assertEqual([item["output"] for item in split["artifacts"]],
                             ["channels-left.wav", "channels-right.wav"])
            await self.call(session, "split_audio_channels", "stereo.wav", "channels.wav", error="conflict")
            await self.call(session, "split_audio_channels", "stereo.wav", "mono.wav", mode="mono")
            await self.call(session, "split_audio_channels", "silent.wav", "bad.wav", error="invalid_input")
            stereo = pcm(self.root / "stereo.wav")
            left, right, mono = (pcm(self.output / name) for name in
                                 ("channels-left.wav", "channels-right.wav", "mono.wav"))
            self.assertEqual(left, stereo[::2])
            self.assertEqual(right, stereo[1::2])
            self.assertLessEqual(max(abs(m - (a + b) / 2) for m, a, b in zip(mono, left, right, strict=True)), 1)
            waveform = await self.call(session, "create_waveform", "stereo.wav", "wave.png",
                                       start_seconds=1, duration_seconds=0.5, width=320, height=96)
            stream = waveform["artifact"]["streams"][0]
            self.assertEqual((stream["codec"], stream["width"], stream["height"]), ("png", 320, 96))
            self.assertEqual(waveform["processed_range_seconds"], {"start": 1, "duration": 0.5})
            for start, name in ((0, "quiet.png"), (1, "active.png")):
                await self.call(session, "create_waveform", "ranges.wav", name, start_seconds=start,
                                duration_seconds=0.5, width=320, height=96)
            quiet, active = (ffmpeg("-i", str(self.output / name), "-pix_fmt", "rgb24", "-threads", "1",
                                    "-f", "rawvideo", "-") for name in ("quiet.png", "active.png"))
            self.assertGreater(sum(pixel > 0 for pixel in active), sum(pixel > 0 for pixel in quiet) + 320)
            capped = await self.call(session, "create_waveform", "long.wav", "max.png")
            self.assertEqual(capped["processed_range_seconds"], {"start": 0, "duration": 60})
            await self.call(session, "create_waveform", "stereo.wav", "bad.png",
                            start_seconds=2.5, duration_seconds=1, error="invalid_input")

        self.use_stdio(check)

    def test_silence_trims_edges_and_keeps_the_interior_pause(self):
        silence = [0] * 24000
        tone = [int(4000 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(24000)]
        self.write_wave("speech.wav", silence + tone + silence + tone + silence)
        self.write_wave("silent.wav", silence)

        async def check(session):
            for edges, expected in (("both", 1.5), ("leading", 2), ("trailing", 2)):
                result = await self.call(session, "trim_silence", "speech.wav", f"{edges}.wav", edges=edges)
                self.assertEqual(result["original_duration_seconds"], 2.5)
                self.assertAlmostEqual(result["final_duration_seconds"], expected, delta=0.05)
                self.assertAlmostEqual(result["removed_seconds"], 2.5 - expected, delta=0.05)
            both = pcm(self.output / "both.wav")
            self.assertEqual(max(map(abs, both[int(0.55 * 48000):int(0.95 * 48000)])), 0)
            self.assertGreater(max(both[:24000]), 3000)
            self.assertGreater(max(both[-24000:]), 3000)
            await self.call(session, "trim_silence", "silent.wav", "bad.wav", error="invalid_input")
            self.assertFalse((self.output / "bad.wav").exists())

        self.use_stdio(check)

    def test_limits_preflight_and_split_rolls_back(self):
        self.stereo()
        with patch.dict("os.environ", {
            "FFMPEG_MCP_INPUT_ROOT": str(self.root),
            "FFMPEG_MCP_OUTPUT_ROOT": str(self.output),
        }):
            def call(tool, source, output, **options):
                result = anyio.run(mcp.call_tool, tool, {"input": source, "output": output, **options})
                self.assertTrue(result.isError, result.content)
                return result.structuredContent["error"]["code"]

            with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
                self.assertEqual(call("join_clips", ["stereo.wav"] * 9, "out.mp4"), "invalid_input")
                self.assertEqual(call("burn_subtitles", "stereo.wav", "out.mp4", subtitles="../captions.srt"),
                                 "invalid_input")
                self.assertEqual(call("create_waveform", "stereo.wav", "wave.png", duration_seconds=61),
                                 "invalid_input")
                (self.output / "target-right.wav").touch()
                self.assertEqual(call("split_audio_channels", "stereo.wav", "target.wav"), "conflict")
                (self.output / "target-right.wav").unlink()

            with patch.object(workflows, "MAX_OUTPUT_BYTES", 300000):
                self.assertEqual(call("split_audio_channels", "stereo.wav", "target.wav"), "native_failure")
            self.assertEqual(list(self.output.iterdir()), [])

            link = os.link

            def collide(stage, destination, *args, **kwargs):
                if destination.name == "target-right.wav":
                    destination.write_bytes(b"Existing output")
                return link(stage, destination, *args, **kwargs)

            with patch("mcp_tools.expanded.os.link", side_effect=collide):
                self.assertEqual(call("split_audio_channels", "stereo.wav", "target.wav"), "conflict")
            self.assertEqual([path.name for path in self.output.iterdir()], ["target-right.wav"])
            self.assertEqual((self.output / "target-right.wav").read_bytes(), b"Existing output")
