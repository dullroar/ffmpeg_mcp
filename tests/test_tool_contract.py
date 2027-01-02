"""Test validation, bounded dispatch and publishing at the tool boundary."""

import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import anyio

from mcp_tools import native, paths, workflows
from server import mcp


class ToolContractTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.inputs = self.base / "in"
        self.outputs = self.base / "out"
        self.inputs.mkdir()
        self.outputs.mkdir()
        environment = patch.dict("os.environ", {
            "FFMPEG_MCP_INPUT_ROOT": str(self.inputs),
            "FFMPEG_MCP_OUTPUT_ROOT": str(self.outputs),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.source = self.inputs / "source.wav"
        self.write_wave(self.source)

    @staticmethod
    def write_wave(path):
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", ""))
            audio.writeframes(b"\0\0" * 800)

    @staticmethod
    def call(tool, arguments):
        return anyio.run(mcp.call_tool, tool, arguments)

    def error(self, result, code):
        self.assertTrue(result.is_error, result)
        self.assertEqual(result.structured_content["error"]["code"], code)

    def test_mcp_11_comparable_instants(self):
        probe = {"format": {"tags": {"creation_time": "2020-01-01T01:00:00+01:00", "date": "2020"}},
                 "streams": [{"index": 1, "tags": {"creation_time": "2020-01-01T00:00:00Z"}}]}
        evidence = workflows.date_evidence(probe)
        self.assertFalse(evidence["disagreement"])
        self.assertEqual(evidence["unresolved"], 1)
        probe["streams"][0]["tags"]["creation_time"] = "2020-01-02T00:00:00Z"
        self.assertTrue(workflows.date_evidence(probe)["disagreement"])

    def test_discovery_has_flat_closed_schemas(self):
        tools = {tool.name: tool.input_schema for tool in anyio.run(mcp.list_tools)}
        self.assertEqual(set(tools), {
            "list_roots", "list_media_formats", "probe", "convert_video", "convert_audio", "extract_audio",
            "generate_thumbnail", "compress_video", "trim_media", "resize_video", "remux_video",
            "join_clips", "normalize_audio", "create_contact_sheet", "rotate_video",
            "extract_subtitles", "burn_subtitles", "split_audio_channels",
            "create_waveform", "trim_silence", "capabilities",
        })
        self.assertFalse(tools["list_roots"]["properties"])
        self.assertFalse(tools["list_media_formats"]["properties"])
        self.assertEqual(tools["capabilities"], {
            "type": "object",
            "properties": {
                "contract_version": {"type": "integer", "const": 1},
                "tool": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,63}$", "default": None},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "cursor": {"type": "string", "minLength": 1, "maxLength": 4096, "default": None},
            },
            "additionalProperties": False,
            "required": ["contract_version"],
        })
        for name, schema in tools.items():
            if name not in {"list_roots", "list_media_formats", "capabilities"}:
                self.assertTrue({"input_root", "output_root", "include_hidden", "allow_hydration",
                                 "allow_appdata_write"} <= schema["properties"].keys())
            self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            tools["convert_video"]["properties"]["profile"]["enum"],
            ["mp4_playback", "mpeg2_ps", "mp4_hevc"],
        )
        self.assertEqual(
            tools["generate_thumbnail"]["required"], ["input", "output", "timestamp_seconds"],
        )
        self.assertEqual(
            tools["extract_audio"]["properties"]["start_seconds"]["maximum"], 1800,
        )

    def test_discovery_checks_readers_and_does_not_advertise_failed_writers(self):
        with patch.object(native.Native, "run", side_effect=[
            b" D  mov,mp4,m4a,3gp  QuickTime\n D  wav  WAV\n D  concat  External\n",
            b" D  mov,mp4,m4a,3gp  QuickTime\n D  concat  External\n",
        ]):
            self.assertEqual(native.Native().conversion_inputs(), ["mov"])
        with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
            self.error(self.call("list_media_formats", {"input_root": "."}), "invalid_input")
        with patch.object(native.shutil, "which", return_value=None):
            self.error(self.call("list_media_formats", {}), "unsupported_capability")

        encode = native.Native.encode

        def missing_mp3(instance, source, stage, args, *rest):
            if "libmp3lame" in args:
                raise paths.ToolError("unsupported_capability", "private diagnostic")
            return encode(instance, source, stage, args, *rest)

        with patch.object(native.Native, "encode", missing_mp3), patch.object(
            native.Native, "sample_video", side_effect=native.native_failure("private sample failure")
        ):
            result = self.call("list_media_formats", {}).structured_content
        self.assertEqual(result["outputs"], ["flac"])
        self.assertFalse(result["profiles"]["mp3_podcast"]["available"])
        self.assertEqual(result["profiles"]["mp3_podcast"]["reason"], "unsupported_capability")
        self.assertEqual(result["profiles"]["mp4_playback"]["reason"], "sample_unavailable")
        self.assertNotIn("private", str(result))
        self.assertEqual(list(self.outputs.iterdir()), [])

    def test_hevc_rejects_risky_inputs_and_unverified_output(self):
        request = workflows.ConvertVideoRequest(input="sample.mov", output="new.mp4", profile="mp4_hevc")
        video = dict(codec_type="video", codec_name="h264", index=0, width=640, height=360,
                     pix_fmt="yuv420p", nb_frames="25", color_transfer="bt709")
        def media(**updates):
            return workflows.describe({"format": {"duration": "1", "format_name": "mp4"},
                                       "streams": [{**video, **updates}]})
        for bad in (dict(codec_name="hevc"), dict(codec_name="av1"), dict(codec_name="vp9"),
                    dict(color_transfer="smpte2084"), dict(field_order="tt"),
                    dict(width=321), dict(pix_fmt="yuv420p10le")):
            with self.subTest(bad=bad), self.assertRaises(paths.ToolError):
                workflows.Encoding(request, media(**bad), ".mp4")
        encoding = workflows.Encoding(request, media(), ".mp4")
        for change in (dict(nb_frames="24"), dict(color_transfer="unknown"), dict(width=320)):
            with self.subTest(change=change), self.assertRaises(paths.ToolError):
                encoding.verify(media(codec_name="hevc", codec_tag_string="hvc1", **change), ["hevc"], "mp4")
        with patch.object(native.Native, "run", return_value=b"private report"):
            with self.assertRaises(paths.ToolError):
                native.Native().similarity(paths.LocalFile(self.source), paths.LocalFile(self.source))

    def test_local_scope_applies_to_exact_files_batches_and_secondary_inputs(self):
        album = self.inputs / "album"
        exports = self.outputs / "exports"
        album.mkdir()
        exports.mkdir()
        self.write_wave(album / "normal.wav")
        self.write_wave(album / ".hidden.wav")
        options = {"input_root": str(album), "output_root": str(exports)}
        args = {**options, "input": "*.wav", "output": "."}
        result = self.call("convert_audio", args)
        self.assertFalse(result.is_error, result)
        self.assertEqual([row["input"] for row in result.structured_content["results"]], ["normal.wav"])
        self.assertTrue((exports / "normal.flac").is_file())
        hidden = {"input": str(album / ".hidden.wav")}
        self.assertTrue(self.call("probe", hidden).is_error)
        self.assertFalse(self.call("probe", {**hidden, "include_hidden": True}).is_error)
        with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
            self.assertTrue(self.call("probe", {**options, "input": str(self.source)}).is_error)
            self.assertTrue(self.call("probe", {**hidden, "include_hidden": "true"}).is_error)
            self.assertTrue(self.call("join_clips", {
                **options, "input": ["normal.wav", str(self.source)], "output": "joined.mp4",
            }).is_error)
            self.assertTrue(self.call("convert_audio", {
                **options, "input": "normal.wav", "output": str(self.outputs / "elsewhere.flac"),
            }).is_error)
        self.assertFalse(self.call("probe", {"input": "source.wav"}).is_error)

    def test_bad_arguments_never_reach_native(self):
        base = {"input": "source.wav", "output": "target.flac"}
        with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
            for extra in (
                {"args": ["-i", "source.wav"]}, {"output_format": "flac"}, {"profile": "mp4"},
                {"audio_index": "0"}, {"audio_index": True}, {"audio_index": 32},
                {"input": "https://localhost/source.wav"}, {"input": "file:source.wav"},
                {"input": "pipe:0"}, {"input": "-i"}, {"input": "source.wav[0]"},
                {"input": "image%04d.wav"}, {"input": "../in/source.wav"},
                {"input": str(self.base / "outside.wav")}, {"output": "target.mp3"},
            ):
                with self.subTest(extra=extra):
                    self.error(self.call("convert_audio", base | extra), "invalid_input")
            for seconds in ("1", True, -1, 1801, float("inf"), float("nan")):
                with self.subTest(seconds=seconds):
                    self.error(self.call("generate_thumbnail", {
                        "input": "source.wav", "output": "thumb.jpg", "timestamp_seconds": seconds,
                    }), "invalid_input")
            base = {"input": "source.wav", "output": "target.mp4"}
            for dimensions in ({"width": 65}, {"width": "1280"}, {"height": 62},
                               {"width": 1920, "height": 1920}, {"mode": "stretch"}):
                with self.subTest(dimensions=dimensions):
                    self.error(self.call("resize_video", base | dimensions), "invalid_input")
            self.error(self.call("trim_media", base | {"start_seconds": 1, "end_seconds": 1}),
                       "invalid_input")
            self.error(self.call("extract_audio", base | {"output": "target.flac",
                                                          "start_seconds": 1799, "duration_seconds": 2}),
                       "invalid_input")
            self.error(self.call("remux_video", base | {"start_seconds": 1}), "invalid_input")
            self.error(self.call("ffmpeg_passthrough", {"args": []}), "unsupported_capability")

    def test_escaping_links_and_conflicts_never_reach_native(self):
        outside = self.base / "outside.wav"
        self.write_wave(outside)
        (self.inputs / "escape.wav").symlink_to(outside)
        (self.outputs / "escape").symlink_to(self.base, target_is_directory=True)
        (self.outputs / "used.flac").symlink_to(self.outputs / "missing.flac")
        with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
            self.error(self.call("probe", {"input": "escape.wav"}), "invalid_input")
            self.error(self.call("convert_audio", {
                "input": "source.wav", "output": "escape/target.flac",
            }), "invalid_input")
            self.error(self.call("convert_audio", {
                "input": "source.wav", "output": "used.flac",
            }), "conflict")

    def test_glob_limit_and_duplicate_destinations(self):
        self.write_wave(self.inputs / "source.WAV")
        with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
            result = self.call("convert_audio", {"input": "source.*", "output": "."})
            self.assertEqual([entry["error"]["code"] for entry in result.structured_content["results"]],
                             ["conflict", "conflict"])
            for index in range(paths.MAX_BATCH_FILES):
                self.write_wave(self.inputs / f"{index}.wav")
            self.error(self.call("probe", {"input": "*.wav"}), "invalid_input")

    def test_video_batch_preflight_and_isolation(self):
        videos = self.inputs / "videos"
        videos.mkdir()
        for name in ("a.avi", "A.mov", "taken.mov", "café.avi", "cafe\u0301.mov"):
            (videos / name).write_bytes(b"synthetic")
        occupied = self.outputs / "taken.mp4"
        occupied.write_bytes(b"keep")
        with patch.object(native.Native, "run", side_effect=AssertionError("native dispatch")):
            result = self.call("convert_video", {"input": "videos/*.*", "output": ".", "profile": "mp4_playback"})
            rows = result.structured_content["results"]
            self.assertEqual([r["error"]["code"] for r in rows], ["conflict"] * 5)
            self.error(self.call("convert_video", {"input": "videos/*.avi", "output": "absent"}), "invalid_input")
            self.error(self.call("convert_video", {"input": "videos/*.avi", "output": "taken.mp4"}), "invalid_input")
            self.error(self.call("convert_video", {"input": "../*.avi", "output": "."}), "invalid_input")
            self.error(self.call("extract_audio", {"input": "videos/*.avi", "output": "."}), "invalid_input")
        self.assertEqual(occupied.read_bytes(), b"keep")
        self.assertEqual(list(self.outputs.iterdir()), [occupied])

    def test_batch_rechecks_availability_and_contains_output_denials(self):
        self.write_wave(self.inputs / "changed.wav")
        self.write_wave(self.inputs / "blocked.wav")
        check = paths.fs.check
        scans = []

        def policy(path, **options):
            if path.name == "changed.wav":
                scans.append(options.get("discover"))
                if len(scans) == 2:
                    raise paths.fs.Denied("hydration_required")
            if path.name == "blocked.flac":
                raise paths.fs.Denied("link")
            return check(path, **options)

        with patch.object(paths.fs, "check", policy):
            result = self.call("convert_audio", {"input": "*.wav", "output": ".", "allow_hydration": True})
        self.assertEqual(scans, [True, True])
        blocked, changed, written = result.structured_content["results"]
        self.assertEqual(blocked["error"]["code"], "invalid_input")
        self.assertEqual(changed["error"]["code"], "hydration_required")
        self.assertTrue(written["ok"])
        self.assertEqual(list(self.outputs.iterdir()), [self.outputs / "source.flac"])

    def test_single_glob_match_keeps_batch_shape(self):
        result = self.call("convert_audio", {"input": "*.wav", "output": "."})
        self.assertFalse(result.is_error, result)
        [entry] = result.structured_content["results"]
        self.assertEqual(entry["output"], "source.flac")
        self.assertEqual(entry["artifact"]["streams"][0]["codec"], "flac")

    def test_batch_keeps_sorted_outcomes_and_cleans_failed_staging(self):
        (self.inputs / "first.wav").write_bytes(b"Invalid media")
        result = self.call("convert_audio", {"input": "*.wav", "output": "."})
        self.assertFalse(result.is_error, result)
        failed, succeeded = result.structured_content["results"]
        self.assertEqual((failed["input"], failed["error"]["code"]), ("first.wav", "native_failure"))
        self.assertEqual((succeeded["input"], succeeded["output"]), ("source.wav", "source.flac"))
        self.assertEqual(list(self.outputs.iterdir()), [self.outputs / "source.flac"])

    def test_staging_rejects_failed_native_and_atomic_publish_preserves_collision(self):
        encode = native.Native.encode

        def fail_after_write(instance, source, stage, *args):
            stage.path.write_bytes(b"Incomplete media")
            raise native.native_failure("Synthetic processing failure.")

        def create_racing_output(instance, source, stage, *args):
            encode(instance, source, stage, *args)
            (self.outputs / "target.flac").write_bytes(b"Existing output.")

        args = {"input": "source.wav", "output": "target.flac"}
        with patch.object(native.Native, "encode", fail_after_write):
            self.error(self.call("convert_audio", args), "native_failure")
        self.assertEqual(list(self.outputs.iterdir()), [])
        with patch.object(native.Native, "encode", create_racing_output):
            self.error(self.call("convert_audio", args), "conflict")
        self.assertEqual(list(self.outputs.iterdir()), [self.outputs / "target.flac"])
        self.assertEqual((self.outputs / "target.flac").read_bytes(), b"Existing output.")

    def test_missing_backend_and_subprocess_bounds(self):
        with patch.object(native.shutil, "which", return_value=None):
            self.error(self.call("probe", {"input": "source.wav"}), "unsupported_capability")
        with patch.object(native, "MAX_CAPTURE_BYTES", 128):
            self.error(self.call("probe", {"input": "source.wav"}), "native_failure")
        with patch.object(native, "MAX_JOB_SECONDS", 0):
            self.error(self.call("probe", {"input": "source.wav"}), "native_failure")
        with patch.object(workflows, "MAX_OUTPUT_BYTES", 128):
            self.error(self.call("convert_audio", {"input": "source.wav", "output": "target.flac"}),
                       "native_failure")
        self.assertEqual(list(self.outputs.iterdir()), [])

    def test_timeout_stops_a_running_child(self):
        runner = native.Native()
        runner.deadline = monotonic() + 0.25
        with patch.object(native.shutil, "which", return_value=sys.executable):
            with self.assertRaisesRegex(paths.ToolError, "reached its time limit"):
                runner.run("ffprobe", ["-c", "from time import sleep; sleep(30)"], ())

    def test_external_media_references_are_outside_supported_formats(self):
        (self.inputs / "list.wav").write_text("ffconcat version 1.0\nfile source.wav\n", encoding="ascii")
        self.error(self.call("probe", {"input": "list.wav"}), "native_failure")

    def test_still_verifier_and_failed_thumbnail_stages(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=96x64:d=1",
                        "-c:v", "mpeg4", str(self.inputs / "clip.avi")], check=True, timeout=15)
        args = {"input": "clip.avi", "output": "still.jpg", "timestamp_seconds": 0}
        for method, stage in (("encode", "encode"), ("verify_jpeg", "derivative_probe")):
            with patch.object(native.Native, method, side_effect=native.native_failure("fixture")):
                failed = self.call("generate_thumbnail", args)
                self.assertEqual(failed.structured_content["error"]["stage"], stage)
                self.assertFalse((self.outputs / "still.jpg").exists())
        self.assertFalse(self.call("generate_thumbnail", args).is_error)
        data = (self.outputs / "still.jpg").read_bytes()
        with patch.object(native.Native, "probe", side_effect=native.native_failure("no JPEG probe")):
            (self.inputs / "still.jpg").write_bytes(data)
            result = self.call("probe", {"input": "still.jpg"})
            self.assertEqual(result.structured_content["media"]["streams"][0]["width"], 96)
            (self.inputs / "still.jpg").write_bytes(data[:-10])
            self.error(self.call("probe", {"input": "still.jpg"}), "native_failure")

    def test_video_workflows_produce_the_requested_output_profiles(self):
        subprocess.run([
            "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi",
            "-i", "color=blue:s=320x180:r=25:d=2", "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=8000:duration=2",
            "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(self.inputs / "video.avi"),
        ], check=True, timeout=15)
        cases = [
            ("convert_video", "legacy.mpg", {"profile": "mpeg2_ps"}, ["mpeg2video", "mp2"]),
            ("convert_video", "play.mp4", {}, ["h264", "aac"]),
            ("compress_video", "share.mp4", {}, ["h264", "aac"]),
            ("generate_thumbnail", "thumb.jpg", {"timestamp_seconds": 1}, ["mjpeg"]),
            ("extract_audio", "track.flac", {"start_seconds": 0.5, "duration_seconds": 1}, ["flac"]),
        ]
        for tool, output, arguments, codecs in cases:
            with self.subTest(tool=tool, output=output):
                result = self.call(tool, {"input": "video.avi", "output": output, **arguments})
                self.assertFalse(result.is_error, result)
                artifact = result.structured_content["artifact"]
                self.assertEqual([stream["codec"] for stream in artifact["streams"]], codecs)
                self.assertGreater(artifact["size_bytes"], 0)
                if tool == "extract_audio":
                    self.assertAlmostEqual(artifact["duration_seconds"], 1, delta=0.01)
                elif tool == "generate_thumbnail":
                    self.assertEqual(artifact["streams"][0]["width"], 320)


if __name__ == "__main__":
    unittest.main()

class ArchiveProbeTest(unittest.TestCase):
    def test_sparse_batch_and_late_index(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", {
            "FFMPEG_MCP_INPUT_ROOT": temp, "FFMPEG_MCP_OUTPUT_ROOT": temp,
        }):
            root = Path(temp)
            small = root / "small.mp4"
            for target, codec in [(small, "mpeg4"), (root / "large.wmv", "wmv2")]:
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                                "color=blue:s=96x64:d=1", "-c:v", codec, str(target)],
                               check=True, timeout=15)
            with (root / "large.wmv").open("ab") as file:
                file.truncate((1 << 30) + 1)
            data = small.read_bytes()
            index = data.index(b"moov") - 4
            with (root / "late.mp4").open("wb") as file:
                file.write(data[:index])
                file.write((1 << 30).to_bytes(4, "big") + b"free")
                file.seek(index + (1 << 30))
                file.write(data[index:])
            (root / "empty.mov").touch()
            (root / "broken.mov").write_bytes(data[:12])
            result = workflows.run(workflows.ProbeRequest(input="*"))
            rows = {entry["input"]: entry for entry in result["results"]}
            self.assertFalse(rows["empty.mov"]["ok"])
            self.assertFalse(rows["broken.mov"]["ok"])
            self.assertTrue(rows["small.mp4"]["ok"])
            for name in ("large.wmv", "late.mp4"):
                self.assertTrue(rows[name]["ok"], rows[name])
                media = rows[name]["media"]
                self.assertGreater(media["size_bytes"], 1 << 30)
                self.assertTrue(media["detection_partial"])
                self.assertLessEqual(media["io"]["bytes_read"], 32 << 20)
                self.assertLessEqual(media["io"]["seeks"], 256)
                self.assertEqual(media["streams"][0]["width"], 96)
                with self.assertRaisesRegex(paths.ToolError, "1 GiB"):
                    workflows.run(workflows.ConvertVideoRequest(input=name, output="copy.mp4"))
            self.assertEqual(len(list(root.iterdir())), 5)

    def test_placeholder_is_reported_without_opening(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", {"FFMPEG_MCP_INPUT_ROOT": temp}):
            path = Path(temp) / "cloud.wmv"
            path.touch()
            original = paths.fs.check

            def check(candidate, **options):
                if candidate.name == path.name:
                    raise paths.fs.Denied("hydration_required")
                return original(candidate, **options)

            with patch.object(paths.fs, "check", check), patch.object(workflows, "pinned") as pin:
                result = workflows.run(workflows.ProbeRequest(input="*.wmv"))
                self.assertEqual(result["results"][0]["error"]["code"], "hydration_required")
                pin.assert_not_called()

    def test_hard_io_bounds(self):
        import io
        from mcp_tools import _probe
        meter = _probe.Meter(io.BytesIO(b"abcdef"))
        with patch.object(_probe, "MAX_READ", 3), patch.object(_probe, "MAX_SEEKS", 1):
            self.assertEqual(meter.read(5), b"abc")
            meter.seek(0)
            with self.assertRaises(OSError):
                meter.read(1)
            with self.assertRaises(OSError):
                meter.seek(0)
