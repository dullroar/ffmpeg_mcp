"""Verify the core workflows through MCP stdio with synthetic media."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().parents[1] / "server.py"


def ffmpeg(*args):
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-filter_threads", "1", *args],
        check=True, stdout=subprocess.PIPE, timeout=20,
    ).stdout


class CoreWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.source = cls.root / "inputs"
        cls.output = cls.root / "outputs"
        cls.source.mkdir()
        cls.output.mkdir()

        ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=3",
            "-f", "lavfi", "-i", "sine=f=440:r=48000:d=3",
            "-vf", "drawbox=color=blue:t=fill:enable='gte(t,1.2)'",
            "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(cls.source / "old.avi"),
        )
        tone = "aevalsrc=0.05*sin(2*PI*440*t)|0.09*sin(2*PI*880*t):s=48000:d=3:c=stereo"
        for bits in (16, 24):
            ffmpeg("-f", "lavfi", "-i", tone, "-c:a", f"pcm_s{bits}le", str(cls.source / f"tone{bits}.wav"))
        captions = cls.root / "captions.srt"
        captions.write_text("1\n00:00:01,200 --> 00:00:02,000\nSynthetic caption\n", encoding="ascii")
        chapters = cls.root / "chapters.txt"
        chapters.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=3000\n", encoding="ascii")
        ffmpeg(
            "-i", str(cls.source / "old.avi"), "-i", str(cls.source / "tone16.wav"),
            "-i", str(captions), "-f", "ffmetadata", "-i", str(chapters),
            "-map", "0:v", "-map", "0:a", "-map", "1:a", "-map", "2:s", "-map_chapters", "3",
            "-disposition:a:0", "0", "-disposition:a:1", "default",
            "-c:v", "libx264", "-g", "25", "-sc_threshold", "0", "-bf", "0",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-c:s", "srt", str(cls.source / "multi.mkv"),
        )
        ffmpeg(
            "-i", str(cls.source / "multi.mkv"), "-map", "0:0", "-map", "0:2", "-map_chapters", "-1",
            "-c", "copy", str(cls.source / "copy.mp4"),
        )
        ffmpeg(
            "-i", str(cls.source / "copy.mp4"), "-vf", "setsar=4/3", "-an",
            "-c:v", "libx264", str(cls.source / "anamorphic.mp4"),
        )
        ffmpeg(
            "-f", "lavfi", "-i", "color=blue:s=1440x1080:r=25:d=0.2",
            "-c:v", "mpeg4", str(cls.source / "large.avi"),
        )
        help_text = ffmpeg("-h", "full")
        rotation_input = ["-display_rotation", "90"] if b"-display_rotation" in help_text else []
        rotation_output = [] if rotation_input else ["-metadata:s:v:0", "rotate=90"]
        ffmpeg(
            *rotation_input, "-i", str(cls.source / "copy.mp4"),
            "-c", "copy", *rotation_output, str(cls.source / "portrait.mp4"),
        )

        ffmpeg(*(["-display_rotation", "-90"] if rotation_input else []), "-i", str(cls.source / "copy.mp4"),
               "-c", "copy", *([] if rotation_input else ["-metadata:s:v:0", "rotate=-90"]),
               str(cls.source / "turned.mov"))

    async def use_stdio(self, check):
        server = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env={
            "FFMPEG_MCP_INPUT_ROOT": str(self.source),
            "FFMPEG_MCP_OUTPUT_ROOT": str(self.output),
        })
        with anyio.fail_after(60):
            async with stdio_client(server) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=20) as session:
                    await session.initialize()
                    await check(session)

    async def call(self, session, tool, source, output=None, *, error=None, **arguments):
        arguments["input"] = source
        if output is not None:
            arguments["output"] = output
        result = await session.call_tool(tool, arguments)
        if error:
            self.assertTrue(result.is_error, result.content)
            self.assertEqual(result.structured_content["error"]["code"], error)
            if output:
                self.assertFalse((self.output / output).exists())
        else:
            self.assertFalse(result.is_error, result.content)
            if output and output != ".":
                self.assertEqual(result.structured_content["output"], output)
                self.assertEqual(result.structured_content["artifact"]["size_bytes"],
                                 (self.output / output).stat().st_size)
        return result.structured_content

    def test_probe_and_video_profiles(self):
        async def check(session):
            media = (await self.call(session, "probe", "multi.mkv"))["media"]
            self.assertIn("matroska", media["container"].split(","))
            self.assertAlmostEqual(media["duration_seconds"], 3, delta=0.1)
            self.assertEqual([(stream["index"], stream["type"], stream["codec"]) for stream in media["streams"]],
                             [(0, "video", "h264"), (1, "audio", "aac"), (2, "audio", "aac"),
                              (3, "subtitle", "subrip")])
            self.assertEqual([stream["channels"] for stream in media["streams"][1:3]], [1, 2])
            self.assertTrue(media["streams"][2]["default"])
            self.assertEqual(self.dimensions(media["streams"][0]), (320, 180))
            self.assertEqual(len(media["chapter_ids"]), 1)
            await self.call(session, "probe", "missing.mkv", error="invalid_input")

            legacy = await self.call(session, "convert_video", "old.avi", "legacy.mpg", profile="mpeg2_ps")
            self.assertEqual(legacy["selected_streams"], {"video": 0, "audio": 1})
            self.assertEqual(legacy["artifact"]["container"], "mpeg")
            self.assertAlmostEqual(legacy["artifact"]["duration_seconds"], 3, delta=0.1)
            video, audio = legacy["artifact"]["streams"]
            self.assertEqual((video["codec"], video["pixel_format"], video["frame_rate"]),
                             ("mpeg2video", "yuv420p", 25))
            self.assertEqual(self.dimensions(video), (320, 180))
            self.assertEqual((audio["codec"], audio["sample_rate"], audio["channels"]), ("mp2", 48000, 2))
            frame_probe = subprocess.run([
                "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                "-show_entries", "stream=nb_read_frames", "-of", "json", str(self.output / "legacy.mpg"),
            ], check=True, stdout=subprocess.PIPE, timeout=15)
            self.assertEqual(json.loads(frame_probe.stdout)["streams"][0]["nb_read_frames"], "75")

            playback = await self.call(session, "convert_video", "multi.mkv", "playback.mp4")
            self.assertEqual(playback["selected_streams"], {"video": 0, "audio": 2})
            self.assertEqual(playback["discarded_subtitle_indices"], [3])
            self.assertEqual(playback["discarded_chapter_ids"], media["chapter_ids"])
            self.assertEqual(playback["artifact"]["chapter_ids"], [])
            self.assert_playback(playback["artifact"])
            await self.call(session, "convert_video", "multi.mkv", "wrong.mp4", video_index=2, error="invalid_input")

            share = await self.call(session, "compress_video", "old.avi", "share.mp4")
            self.assert_playback(share["artifact"])
            self.assertEqual(self.dimensions(share["artifact"]["streams"][0]), (320, 180))
            self.assertLess(share["artifact"]["size_bytes"], (self.source / "old.avi").stat().st_size)
            scaled = await self.call(session, "compress_video", "large.avi", "scaled.mp4")
            [stream] = scaled["artifact"]["streams"]
            self.assertEqual(self.dimensions(stream), (960, 720))
            await self.call(session, "compress_video", "tone16.wav", "invalid.mp4", error="invalid_input")

        anyio.run(self.use_stdio, check)

    def test_hevc_review_copy(self):
        async def check(session):
            options = {"profile": "mp4_hevc"}
            result = await self.call(session, "convert_video", "copy.mp4", "compact.mp4", **options)
            video, audio = result["artifact"]["streams"]
            self.assertEqual((video["codec"], video["codec_tag"], self.dimensions(video)), ("hevc", "hvc1", (320, 180)))
            self.assertTrue(result["comparison"]["audio_copied"])
            self.assertFalse(result["comparison"]["metadata_preserved"])
            self.assertEqual(audio["codec"], "aac")
            original, compact = self.source / "copy.mp4", self.output / "compact.mp4"
            self.assertEqual(result["comparison"]["bytes_saved"], original.stat().st_size - compact.stat().st_size)
            self.assertGreater(result["comparison"]["ssim"], 0.9)
            def audio_bytes(path):
                return ffmpeg("-i", str(path), "-map", "0:a:0", "-c:a", "copy", "-f", "adts", "-")
            self.assertEqual(audio_bytes(original), audio_bytes(compact))
            for invalid in ("multi.mkv", "portrait.mp4"):
                await self.call(session, "convert_video", invalid, "rejected.mp4", error="unsupported_capability", **options)
        anyio.run(self.use_stdio, check)

    def test_video_batch_both_profiles_and_partial_results(self):
        async def check(session):
            for profile, suffix, codec in (
                ("mp4_playback", ".mp4", "h264"), ("mpeg2_ps", ".mpg", "mpeg2video"),
                ("mp4_hevc", ".mp4", "hevc"),
            ):
                directory = self.output / profile
                directory.mkdir()
                result = await session.call_tool("convert_video", {
                    "input": "*.avi", "output": profile + "/", "profile": profile,
                })
                self.assertFalse(result.is_error, result.content)
                silent, sound = result.structured_content["results"]
                self.assertEqual([silent["input"], sound["input"]], ["large.avi", "old.avi"])
                self.assertEqual(silent["selected_streams"], {"video": 0})
                self.assertEqual(sound["selected_streams"], {"video": 0, "audio": 1})
                for row in (silent, sound):
                    self.assertTrue(row["ok"], row)
                    self.assertEqual(row["output"], profile + "/" + Path(row["input"]).stem + suffix)
                    target = self.output / row["output"]
                    self.assertEqual(row["artifact"]["size_bytes"], target.stat().st_size)
                    self.assertEqual(row["artifact"]["streams"][0]["codec"], codec)
                    self.assertTrue(ffmpeg("-i", str(target), "-frames:v", "1", "-f", "rawvideo", "-"))

            # The explicit selector is absent from the first file. The second must still run.
            directory = self.output / "selected"
            directory.mkdir()
            request = {"input": "*.avi", "output": "selected", "audio_index": 1}
            result = await session.call_tool("convert_video", request)
            failed, succeeded = result.structured_content["results"]
            self.assertEqual(failed["error"]["code"], "invalid_input")
            self.assertTrue(succeeded["ok"])
            target = directory / "old.mp4"
            self.assertEqual(list(directory.iterdir()), [target])
            saved = target.read_bytes()
            replay = await session.call_tool("convert_video", request)
            self.assertEqual(replay.structured_content["results"][1]["error"]["code"], "conflict")
            self.assertEqual(target.read_bytes(), saved)

            with tempfile.TemporaryDirectory(dir=self.source) as temporary:
                inputs = Path(temporary)
                name = "café-映像.avi"
                shutil.copyfile(self.source / "old.avi", inputs / name)
                (inputs / "bad.avi").write_bytes(b"invalid video")
                result = await session.call_tool("convert_video", {
                    "input": inputs.name + "/*.avi", "output": "selected",
                })
                bad, good = result.structured_content["results"]
                self.assertEqual(bad["error"]["code"], "native_failure")
                self.assertEqual(good["output"], "selected/café-映像.mp4")
                self.assertTrue(good["ok"], good)
                self.assertTrue((directory / "café-映像.mp4").is_file())
                self.assertFalse((directory / "bad.mp4").exists())

        anyio.run(self.use_stdio, check)

    def test_audio_conversion_and_extraction(self):
        async def check(session):
            result = await self.call(session, "convert_audio", "tone*.wav", ".")
            self.assertEqual([entry["input"] for entry in result["results"]], ["tone16.wav", "tone24.wav"])
            for entry, bits in zip(result["results"], (16, 24)):
                self.assertTrue(entry["ok"], entry)
                self.assertEqual(entry["selected_streams"], {"audio": 0})
                [stream] = entry["artifact"]["streams"]
                self.assertEqual((stream["codec"], stream["bits_per_sample"]), ("flac", bits))
                self.assertEqual((stream["channels"], stream["sample_rate"]), (2, 48000))
                pcm = ["-map", "0:a:0", "-c:a", "pcm_s32le", "-f", "s32le", "-"]
                self.assertEqual(ffmpeg("-i", str(self.source / entry["input"]), *pcm),
                                 ffmpeg("-i", str(self.output / entry["output"]), *pcm))

            podcast = await self.call(session, "convert_audio", "tone16.wav", "podcast.mp3", profile="mp3_podcast")
            [stream] = podcast["artifact"]["streams"]
            self.assertEqual((stream["codec"], stream["sample_rate"], stream["channels"]), ("mp3", 48000, 2))
            self.assertAlmostEqual(podcast["artifact"]["duration_seconds"], 3, delta=0.05)
            await self.call(session, "convert_audio", "multi.mkv", "lossy.flac", error="unsupported_capability")

            extract = await self.call(session, "extract_audio", "multi.mkv", "range.flac",
                                      start_seconds=1.4, duration_seconds=0.8)
            self.assertEqual(extract["selected_streams"], {"audio": 2})
            self.assertEqual(extract["requested"], {"start_seconds": 1.4, "duration_seconds": 0.8})
            self.assertAlmostEqual(extract["artifact"]["duration_seconds"], 0.8, delta=0.025)
            [stream] = extract["artifact"]["streams"]
            self.assertEqual((stream["codec"], stream["sample_rate"], stream["channels"]), ("flac", 48000, 2))
            explicit = await self.call(session, "extract_audio", "multi.mkv", "selected.mp3",
                                       profile="mp3_podcast", audio_index=1)
            self.assertEqual(explicit["selected_streams"], {"audio": 1})
            await self.call(session, "extract_audio", "multi.mkv", "outside.flac",
                            start_seconds=2.8, duration_seconds=1, error="invalid_input")

        anyio.run(self.use_stdio, check)

    def test_verified_thumbnail(self):
        async def check(session):
            for name, dimensions in (("copy.mp4", (320, 180)), ("turned.mov", (180, 320))):
                output = name + ".jpg"
                result = await self.call(session, "generate_thumbnail", name, output, timestamp_seconds=1.19)
                self.assertEqual(result["requested"], {"timestamp_seconds": 1.19})
                actual = result["actual"]
                timestamps = subprocess.check_output([
                    "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time",
                    "-of", "json", str(self.source / name),
                ], timeout=15)
                expected = next(float(f["pts_time"]) for f in json.loads(timestamps)["frames"]
                                if float(f["pts_time"]) >= 1.19)
                self.assertAlmostEqual(actual["timestamp_seconds"], expected, places=5)
                self.assertEqual((actual["width"], actual["height"]), dimensions)
                self.assert_blue(self.output / output)
                saved = (self.output / output).read_bytes()
                duplicate = await session.call_tool("generate_thumbnail", {
                    "input": name, "output": output, "timestamp_seconds": 0,
                })
                self.assertTrue(duplicate.is_error)
                self.assertEqual(duplicate.structured_content["error"]["stage"], "publish")
                self.assertEqual(saved, (self.output / output).read_bytes())
                (self.source / output).write_bytes(saved)
                info = await self.call(session, "probe", output)
                self.assertEqual(info["media"]["streams"][0]["codec"], "mjpeg")
            (self.source / "broken.mp4").write_bytes(b"broken")
            for name, seconds, stage in (("broken.mp4", 0, "source_probe"), ("copy.mp4", 4, "seek")):
                failed = await session.call_tool("generate_thumbnail", {
                    "input": name, "output": "failed.jpg", "timestamp_seconds": seconds,
                })
                self.assertTrue(failed.is_error)
                self.assertEqual(failed.structured_content["error"]["stage"], stage)
                self.assertFalse((self.output / "failed.jpg").exists())

        anyio.run(self.use_stdio, check)

    def test_thumbnail_and_accurate_trim(self):
        async def check(session):
            await self.call(session, "generate_thumbnail", "old.avi", "thumb.jpg", timestamp_seconds=1.19)
            self.assert_blue(self.output / "thumb.jpg")
            await self.call(session, "generate_thumbnail", "old.avi", "no-frame.jpg",
                            timestamp_seconds=2.99, error="invalid_input")
            await self.call(session, "generate_thumbnail", "old.avi", "outside.jpg",
                            timestamp_seconds=9, error="invalid_input")

            clip = await self.call(session, "trim_media", "copy.mp4", "clip.mp4",
                                   start_seconds=1.4, end_seconds=2.2)
            self.assertEqual(clip["requested"], {"start_seconds": 1.4, "end_seconds": 2.2})
            self.assert_playback(clip["artifact"])
            self.assertAlmostEqual(clip["artifact"]["duration_seconds"], 0.8, delta=1 / 25 + 1024 / 48000)
            self.assert_blue(self.output / "clip.mp4")
            video = clip["artifact"]["streams"][0]
            self.assertAlmostEqual(video["start_seconds"], 0, delta=0.04)
            await self.call(session, "trim_media", "copy.mp4", "too-long.mp4",
                            start_seconds=2.5, end_seconds=3.5, error="invalid_input")

            audio = await self.call(session, "trim_media", "tone16.wav", "clip.wav",
                                    start_seconds=0.5, end_seconds=1.25)
            [stream] = audio["artifact"]["streams"]
            self.assertEqual((stream["codec"], stream["sample_rate"], stream["channels"]), ("pcm_s16le", 48000, 2))
            self.assertAlmostEqual(audio["artifact"]["duration_seconds"], 0.75, delta=1 / 48000)
            source_pcm = ffmpeg("-i", str(self.source / "tone16.wav"), "-f", "s16le", "-")
            self.assertEqual(ffmpeg("-i", str(self.output / "clip.wav"), "-f", "s16le", "-"),
                             source_pcm[24000 * 4:60000 * 4])
            await self.call(session, "trim_media", "tone16.wav", "wrong-container.mp4",
                            start_seconds=0.5, end_seconds=1.25, error="invalid_input")

        anyio.run(self.use_stdio, check)

    def test_resize_and_remux(self):
        async def check(session):
            probe = await self.call(session, "probe", "portrait.mp4")
            original = probe["media"]["streams"][0]
            self.assertEqual(self.dimensions(original), (320, 180))
            self.assertEqual((original["display_width"], original["display_height"]), (180, 320))
            padded = await self.call(session, "resize_video", "portrait.mp4", "pad.mp4",
                                     width=320, height=180, mode="pad")
            video = padded["artifact"]["streams"][0]
            self.assertEqual(self.dimensions(video), (320, 180))
            self.assertEqual(video["sample_aspect_ratio"], "1:1")
            self.assertFalse(video["rotation_degrees"])
            first_row = ffmpeg("-ss", "1.4", "-i", str(self.output / "pad.mp4"), "-frames:v", "1",
                               "-pix_fmt", "gray", "-f", "rawvideo", "-")[:320]
            content = [column for column, value in enumerate(first_row) if value > 15]
            self.assertAlmostEqual(len(content), 102, delta=2)
            self.assertAlmostEqual((content[0] + content[-1]) / 2, 159.5, delta=1)

            fitted = await self.call(session, "resize_video", "anamorphic.mp4", "fit.mp4",
                                     width=320, height=180)
            self.assertEqual(fitted["requested"], {"width": 320, "height": 180, "mode": "fit"})
            video = fitted["artifact"]["streams"][0]
            self.assertEqual(self.dimensions(video), (320, 136))
            self.assertEqual(video["sample_aspect_ratio"], "1:1")
            await self.call(session, "resize_video", "portrait.mp4", "wrong-stream.mp4", video_index=1,
                            error="invalid_input")

            remuxed = await self.call(session, "remux_video", "multi.mkv", "remux.mp4")
            self.assertEqual(remuxed["selected_streams"], {"video": 0, "audio": 2})
            self.assertEqual(remuxed["discarded_subtitle_indices"], [3])
            self.assertEqual(len(remuxed["discarded_chapter_ids"]), 1)
            self.assertEqual(remuxed["artifact"]["chapter_ids"], [])
            streamhash = ["-f", "streamhash", "-hash", "sha256", "-"]
            self.assertEqual(ffmpeg("-i", str(self.source / "multi.mkv"), "-map", "0:0", "-map", "0:2", *streamhash),
                             ffmpeg("-i", str(self.output / "remux.mp4"), "-map", "0:0", "-map", "0:1", *streamhash))
            rotated = await self.call(session, "remux_video", "portrait.mp4", "portrait-copy.mp4")
            self.assertEqual(rotated["artifact"]["streams"][0]["rotation_degrees"], original["rotation_degrees"])
            video_only = await self.call(session, "remux_video", "anamorphic.mp4", "aspect-copy.mp4")
            self.assertEqual(video_only["selected_streams"], {"video": 0})
            [video] = video_only["artifact"]["streams"]
            self.assertEqual(video["sample_aspect_ratio"], "4:3")
            await self.call(session, "remux_video", "old.avi", "incompatible.mp4", error="unsupported_capability")

        anyio.run(self.use_stdio, check)

    @staticmethod
    def dimensions(stream):
        return stream["width"], stream["height"]

    def assert_playback(self, artifact):
        self.assertIn("mp4", artifact["container"].split(","))
        video, audio = artifact["streams"]
        self.assertEqual((video["codec"], video["pixel_format"]), ("h264", "yuv420p"))
        self.assertEqual((audio["codec"], audio["profile"], audio["sample_rate"], audio["channels"]),
                         ("aac", "LC", 48000, 2))

    def assert_blue(self, path):
        red, green, blue = ffmpeg("-i", str(path), "-frames:v", "1", "-vf", "scale=1:1",
                                  "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        self.assertGreater(blue, 200)
        self.assertLess(max(red, green), 40)
