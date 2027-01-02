"""Check the FFmpeg suite contract with real media and a local consumer double."""

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import anyio

from mcp_tools import native, paths
from server import mcp
from test_core_workflows import ffmpeg


# Keep the fixed example independent of the plan and the peer installation.
HANDOFF = {
    "producer": {
        "id": "make", "server": "ffmpeg", "tool": "generate_thumbnail",
        "request": {
            "contract_version": 1,
            "options": {"timestamp_seconds": 2, "video_index": 0},
            "inputs": {"source": {"path": "clip.mp4"}},
            "outputs": {"destination": {"path": "frame.jpg"}},
        },
    },
    "arguments": {"timestamp_seconds": 2, "video_index": 0, "input": "clip.mp4", "output": "frame.jpg"},
    "verified_file": "frame.jpg",
    "consumer": {
        "id": "check", "server": "vips", "tool": "get_info",
        "request": {
            "contract_version": 1, "options": {},
            "inputs": {"source": {"$file": "make", "path": "frame.jpg"}},
        },
    },
    "consumer_arguments": {"input_path": "frame.jpg"},
    "consumer_schema_digest": "f3d1384d8c6febdab3289bdba5132edb541d23d763d9d498f5322e334739bcc3",
}


def ffprobe(path, *options):
    return json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", *options, "-of", "json", str(path)], timeout=15,
    ))


def receipt(producer, destination, root):
    data = (root / destination).read_bytes()
    return {"$file": producer, "path": destination, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def handoff(consume, *, result, proof, source, roots, output_root, grants, schema_digest):
    """Model only the fixed single-file route. Never open a path from a tool result."""
    producer = HANDOFF["producer"]
    consumer = HANDOFF["consumer"]
    destination = producer["request"]["outputs"]["destination"]["path"]
    route = (consumer["server"], consumer["tool"])
    required = {(producer["server"], producer["tool"]), route}
    if not required <= grants or roots != [output_root]:
        return "denied"
    if schema_digest != HANDOFF["consumer_schema_digest"]:
        return "contract_changed"
    if (result.get("ok") is not True or result.get("partial") or "results" in result
            or result.get("output") != destination):
        return "incomplete"
    if not proof or source != {"$file": producer["id"], "path": destination}:
        return "unverified"
    path = output_root / destination
    if path.is_symlink() or not path.is_file() or proof != receipt(producer["id"], destination, output_root):
        return "unverified"
    if result.get("artifact", {}).get("size_bytes") != proof["size"]:
        return "unverified"
    return consume(*route, {"input_path": source["path"]})


class SuiteHandoffTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.root = base / "in"
        self.output = base / "out"
        self.root.mkdir()
        self.output.mkdir()
        environment = patch.dict("os.environ", {
            "FFMPEG_MCP_INPUT_ROOT": str(self.root),
            "FFMPEG_MCP_OUTPUT_ROOT": str(self.output),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def call(self, name, arguments, *, error=None):
        server, tool = name.split(".")
        self.assertEqual(server, "ffmpeg")
        reply = anyio.run(mcp.call_tool, tool, arguments)
        self.assertEqual(reply.is_error, error is not None)
        result = reply.structured_content
        if error:
            self.assertIs(result["ok"], False)
            self.assertEqual(result["error"]["code"], error)
        elif tool != "capabilities":
            self.assertIs(result["ok"], True)
        return result

    def operation(self, tool):
        page = self.call("ffmpeg.capabilities", {"contract_version": 1, "tool": tool})
        self.assertEqual((page["server"], page["status"]), ("ffmpeg", "ok"))
        operation, = page["operations"]
        self.assertEqual(operation["tool"], tool)
        return operation

    def arguments(self, tool, request):
        operation = self.operation(tool)
        self.assertEqual(request["contract_version"], 1)
        if tool == "generate_thumbnail":
            self.assertEqual(operation["units"], {"timestamp_seconds": "seconds", "video_index": "stream_index"})
        arguments = request["options"].copy()
        self.assertLessEqual(arguments.keys(), {option["field"] for option in operation["options"]})
        for side in ("inputs", "outputs"):
            role, = operation[side]
            self.assertFalse(role["many"] or role["glob"])
            arguments[role["field"]] = request[side][role["role"]]["path"]
        return arguments

    def test_profiles_need_native_evidence(self):
        schemas = {tool.name: tool.input_schema for tool in anyio.run(mcp.list_tools)}
        names = {}
        for tool in ("convert_audio", "convert_video"):
            operation = self.operation(tool)
            self.assertIn("profile", {option["field"] for option in operation["options"]})
            self.assertEqual((operation["availability"], operation["reason"]), ("unknown", "not_probed"))
            self.assertEqual(operation["probe"], "list_media_formats")
            for name in schemas[tool]["properties"]["profile"]["enum"]:
                names[name] = tool

        baseline = self.call("ffmpeg.list_media_formats", {})["profiles"]
        self.assertEqual({name: row["tool"] for name, row in baseline.items()}, names)
        for row in baseline.values():
            self.assertIs(row["available"], True)
            self.assertTrue(row["codecs"])

        encode = native.Native.encode

        def without_h264(instance, source, stage, args, *rest):
            if "libx264" in args:
                raise paths.ToolError("unsupported_capability", "private diagnostic")
            return encode(instance, source, stage, args, *rest)

        with patch.object(native.Native, "encode", without_h264):
            catalog = self.call("ffmpeg.list_media_formats", {})
        self.assertNotIn("private", json.dumps(catalog))
        profiles = catalog["profiles"]
        failed = profiles.pop("mp4_playback")
        self.assertIs(failed["available"], False)
        self.assertEqual(failed["reason"], "unsupported_capability")
        self.assertEqual(profiles, {k: v for k, v in baseline.items() if k != "mp4_playback"})

        with patch.object(native.Native, "sample_video", side_effect=native.native_failure("no sample")):
            untested = self.call("ffmpeg.list_media_formats", {})["profiles"]
        for name, tool in names.items():
            if tool == "convert_video":
                self.assertIs(untested[name]["available"], False)
                self.assertEqual(untested[name]["reason"], "sample_unavailable")
                self.assertNotIn("codecs", untested[name])
        self.assertEqual(self.operation("convert_video")["availability"], "unknown")
        with patch("server.dispatch", side_effect=AssertionError("native dispatch")):
            for extra in ({"profile": "-c:v copy"}, {"extra_args": ["-c:v", "copy"]}):
                self.call("ffmpeg.convert_video", {"input": "clip.mp4", "output": "out.mp4", **extra},
                          error="invalid_input")
        self.assertFalse(any(self.output.iterdir()))

    def make_clip(self):
        clip = self.root / "clip.mp4"
        colors = ("lime", "blue", "yellow", "cyan", "magenta")
        filters = [f"drawbox=color={color}:t=fill:enable='gte(t,{i / 2})'"
                   for i, color in enumerate(colors, 1)]
        ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:r=20:d=3", "-vf", ",".join(filters),
               "-c:v", "libx264", "-threads", "1", str(clip))
        original = clip.read_bytes()
        self.addCleanup(lambda: self.assertTrue(clip.read_bytes() == original))
        return clip

    def check_thumbnail(self, arguments, dimensions):
        source = self.root / arguments["input"]
        index = arguments["video_index"]
        seconds = arguments["timestamp_seconds"]
        frames = ffprobe(source, "-select_streams", str(index), "-show_entries", "frame=pts_time")["frames"]
        expected = next(float(f["pts_time"]) for f in frames if float(f["pts_time"]) >= seconds)
        result = self.call("ffmpeg.generate_thumbnail", arguments)
        self.assertEqual(result["selected_streams"], {"video": index})
        self.assertEqual(result["requested"], {"timestamp_seconds": seconds})
        actual = result["actual"]
        self.assertAlmostEqual(actual["timestamp_seconds"], expected, places=5)
        self.assertEqual((actual["width"], actual["height"]), dimensions)
        self.assertEqual(result["output"], arguments["output"])
        frame = self.output / arguments["output"]
        reported, = result["artifact"]["streams"]
        self.assertEqual((reported["codec"], reported["width"], reported["height"]), ("mjpeg", *dimensions))
        stream, = ffprobe(frame, "-show_streams")["streams"]
        self.assertEqual((stream["index"], stream["codec_type"], stream["codec_name"]), (0, "video", "mjpeg"))
        self.assertEqual((stream["width"], stream["height"]), dimensions)
        self.assertEqual(result["artifact"]["size_bytes"], frame.stat().st_size)
        return result

    def test_select_stream_and_seek(self):
        clip = self.root / "two.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:r=25:d=3",
               "-f", "lavfi", "-i", "color=blue:s=160x90:r=10:d=3",
               "-map", "0:v", "-map", "1:v", "-c:v", "libx264", "-threads", "1", str(clip))
        saved = clip.read_bytes()
        args = {"input": clip.name, "output": "second.jpg", "video_index": 1, "timestamp_seconds": 1.01}
        self.check_thumbnail(args, (160, 90))
        for change in ({"video_index": 2}, {"timestamp_seconds": 2.99}, {"timestamp_seconds": 4}):
            with self.subTest(change=change):
                failed = self.call("ffmpeg.generate_thumbnail", {**args, **change, "output": "failed.jpg"},
                                   error="invalid_input")
                self.assertEqual(failed["error"]["stage"], "seek")
                self.assertEqual([p.name for p in self.output.iterdir()], ["second.jpg"])
                self.assertTrue(clip.read_bytes() == saved)

    def test_contact_sheet_uses_one_video_in_time_order(self):
        clip = self.make_clip()
        grid = {"columns": 2, "rows": 3}
        arguments = self.arguments("create_contact_sheet", {
            "contract_version": 1, "options": grid,
            "inputs": {"source": {"path": clip.name}}, "outputs": {"destination": {"path": "sheet.png"}},
        })
        self.assertEqual(arguments, {"input": clip.name, "output": "sheet.png", **grid})
        sheet = self.call("ffmpeg.create_contact_sheet", arguments)
        self.assertEqual(sheet["requested"], grid)
        self.assertEqual(sheet["selected_streams"], {"video": 0})
        path = self.output / "sheet.png"
        stream, = ffprobe(path, "-show_streams")["streams"]
        self.assertEqual((stream["codec_name"], stream["width"], stream["height"]), ("png", 320, 270))
        pixels = ffmpeg("-i", str(path), "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "-")
        self.assertEqual(len(pixels), 320 * 270 * 3)
        for i, rgb in enumerate(((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (0, 1, 1), (1, 0, 1))):
            row, column = divmod(i, 2)
            offset = ((row * 90 + 45) * 320 + column * 160 + 80) * 3
            self.assertEqual(tuple(int(c > 128) for c in pixels[offset:offset + 3]), rgb)
        with patch("server.dispatch", side_effect=AssertionError("native dispatch")):
            for field in ("input", "input_paths"):
                self.call("ffmpeg.create_contact_sheet", {field: ["a.jpg", "b.jpg"], "output": "bad.png", **grid},
                          error="invalid_input")
        self.assertFalse((self.output / "bad.png").exists())

    def test_verified_handoff(self):
        clip = self.make_clip()
        media = self.call("ffmpeg.probe", {"input": clip.name})["media"]
        self.assertIs(media["detection_partial"], False)
        self.assertAlmostEqual(media["duration_seconds"], 3)
        video, = media["streams"]
        self.assertEqual((video["index"], video["type"], video["width"], video["height"]),
                         (0, "video", 320, 180))

        producer = HANDOFF["producer"]
        self.assertEqual((producer["server"], producer["tool"]), ("ffmpeg", "generate_thumbnail"))
        arguments = self.arguments(producer["tool"], producer["request"])
        self.assertEqual(arguments, HANDOFF["arguments"])
        self.assertEqual(arguments["output"], HANDOFF["verified_file"])
        frame = self.output / arguments["output"]
        self.assertFalse(frame.exists())
        result = self.check_thumbnail(arguments, (320, 180))
        saved = frame.read_bytes()
        proof = receipt(producer["id"], arguments["output"], self.output)
        self.assertEqual(proof["size"], result["artifact"]["size_bytes"])
        self.assertTrue(proof["sha256"] == hashlib.sha256(saved).hexdigest())

        consumer = HANDOFF["consumer"]
        source = consumer["request"]["inputs"]["source"]
        grants = {("ffmpeg", "generate_thumbnail"), ("vips", "get_info")}
        plan = dict(result=result, proof=proof, source=source, output_root=self.output,
                    roots=[self.output], grants=grants, schema_digest=HANDOFF["consumer_schema_digest"])

        def get_info(server, tool, arguments):
            self.assertEqual((server, tool), ("vips", "get_info"))
            self.assertEqual(arguments, HANDOFF["consumer_arguments"])
            stream, = ffprobe(self.output / arguments["input_path"], "-show_streams")["streams"]
            return {"width": stream["width"], "height": stream["height"]}

        consume = Mock(side_effect=get_info)

        def reject(code, **changes):
            self.assertEqual(handoff(consume, **{**plan, **changes}), code)
            consume.assert_not_called()

        reject("denied", roots=[])
        reject("denied", roots=[self.root])
        reject("denied", roots=[self.output, self.root])
        for grant in grants:
            reject("denied", grants=grants - {grant})
        reject("contract_changed", schema_digest="0" * 64)
        reject("unverified", proof=None)
        reject("unverified", proof={**proof, "size": proof["size"] + 1})
        reject("unverified", proof={**proof, "sha256": "0" * 64})
        reject("unverified", result={**result, "artifact": {}})
        for change in ({"path": "./frame.jpg"}, {"$file": "other"}):
            reject("unverified", source={**source, **change})
            reject("unverified", proof={**proof, **change})
        reject("incomplete", result={**result, "output": "other.jpg"})
        reject("incomplete", result={**result, "ok": False})
        reject("incomplete", result={**result, "partial": True})
        reject("incomplete", result={**result, "results": [result, {"ok": False}]})

        # A conflict must preserve the first publication and cannot authorize a read.
        failed = self.call("ffmpeg.generate_thumbnail", arguments, error="conflict")
        self.assertEqual(failed["error"]["stage"], "publish")
        self.assertTrue(frame.read_bytes() == saved)
        reject("incomplete", result=failed)

        info = handoff(consume, **plan)
        consume.assert_called_once_with(consumer["server"], consumer["tool"], HANDOFF["consumer_arguments"])
        self.assertEqual((info["width"], info["height"]), (320, 180))
        consume.reset_mock()
        # Change one byte after verification. The length still matches the receipt.
        frame.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
        reject("unverified")
