"""Run bounded, shell-free native operations."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Thread
from time import monotonic

from .paths import LocalFile, ToolError

MAX_SECONDS = 1800
MAX_JOB_SECONDS = 600
MAX_OUTPUT_BYTES = 512 << 20
MAX_CAPTURE_BYTES = 1 << 20
MAX_PIXELS = 3840 * 2160
MEMORY_OPTIONS = ["-max_alloc", str(128 << 20)]
# Extension examples for each permitted reader. The native probe identifies the container.
INPUT_EXTENSIONS = {
    "asf": [".asf", ".wmv", ".wma"], "avi": [".avi"], "mov": [".mov", ".mp4", ".m4a", ".3gp"],
    "matroska": [".mkv", ".mka"], "webm": [".webm"], "mpeg": [".mpg", ".mpeg", ".vob"],
    "mpegts": [".ts", ".m2ts"], "wav": [".wav"], "flac": [".flac"], "mp3": [".mp3"],
    "aac": [".aac"], "ogg": [".ogg", ".oga", ".opus"], "jpeg_pipe": [".jpg", ".jpeg"],
}
MEDIA_FORMATS = ",".join(INPUT_EXTENSIONS)
INPUT_LIMITS = [
    "-max_streams", "32", "-max_pixels", str(MAX_PIXELS),
    "-probesize", str(5 << 20), "-analyzeduration", "5000000",
]
INPUT_OPTIONS = ["-protocol_whitelist", "file", "-format_whitelist", MEDIA_FORMATS, *INPUT_LIMITS]
ENCODE_OPTIONS = [
    "-v", "error", "-xerror", "-nostdin", "-n", *MEMORY_OPTIONS,
    "-filter_threads", "1", "-filter_complex_threads", "1",
]
OUTPUT_OPTIONS = ["-map_metadata", "-1", "-map_chapters", "-1", "-threads", "1"]


def native_failure(message: str) -> ToolError:
    return ToolError("native_failure", message)


def fixed_seconds(value: float) -> str:
    return f"{value:.6f}"


class Native:
    def __init__(self):
        self.deadline = monotonic() + MAX_JOB_SECONDS

    def conversion_inputs(self) -> list[str]:
        """Report only allowed demuxers that both the reader and converter list."""
        names = set(INPUT_EXTENSIONS)
        for program in ("ffprobe", "ffmpeg"):
            listing = self.run(program, ["-hide_banner", "-demuxers"], ())
            installed = set()
            for group in re.findall(rb"(?m)^\s*D\s+([a-z0-9_,]+)\s", listing):
                installed.update(group.decode("ascii").split(","))
            if not installed:
                raise native_failure("The backend did not list any input formats.")
            names &= installed
        return sorted(names)

    def sample_video(self, audio: LocalFile, target: LocalFile) -> None:
        """Make a small test clip with both stream types in private scratch space."""
        limit = 1 << 20
        self.run("ffmpeg", [
            *ENCODE_OPTIONS, "-f", "lavfi", "-i", "color=blue:s=64x48:r=25:d=0.5",
            *INPUT_OPTIONS, "-i", str(audio.path), *OUTPUT_OPTIONS, "-t", "0.5",
            "-c:v", "rawvideo", "-c:a", "copy", "-fs", str(limit), "-f", "avi", str(target.path),
        ], (), file_limit=limit)

    def probe(self, source: LocalFile, *, formats: str | None = None, hashes: bool = False) -> dict:
        output = self.run("ffprobe", [
            "-v", "error", *MEMORY_OPTIONS, "-protocol_whitelist", "file",
            "-format_whitelist", formats or MEDIA_FORMATS, *INPUT_LIMITS, "-threads", "1", "-of", "json",
            "-show_format", "-show_streams", "-show_chapters",
            *(["-show_data_hash", "sha256"] if hashes else []),
            "-i", str(source.path),
        ], source.fds)
        try:
            return json.loads(output)
        except ValueError:
            raise native_failure("ffprobe returned invalid JSON.") from None

    def archive_probe(self, source: LocalFile) -> dict:
        from ._probe import MAX_READ, MAX_SEEKS, MAX_STREAMS
        worker = Path(__file__).with_name("_probe.py").resolve()
        try:
            data = self.run(sys.executable, ["-I", str(worker), str(source.path), MEDIA_FORMATS],
                            source.fds)
        except ToolError as exc:
            if "time limit" in str(exc):
                raise ToolError("resource_limit", "Probe exceeded its 30 second or job deadline.") from None
            if "response limit" in str(exc):
                raise ToolError("resource_limit", "Probe exceeded its response limit.") from None
            raise
        try:
            report = json.loads(data)
        except ValueError:
            raise native_failure("Invalid probe response.") from None
        if "limit" in report:
            bound = report["limit"]
            maximum = dict(bytes=MAX_READ, seeks=MAX_SEEKS, streams=MAX_STREAMS,
                           response_bytes=512 << 10)[bound]
            raise ToolError("resource_limit", f"Probe reached {bound} limit {maximum}.")
        if "error" in report:
            raise native_failure("FFmpeg could not inspect the media.")
        return report

    def similarity(self, source: LocalFile, stage: LocalFile) -> float:
        """Decode both videos. Keep diagnostics private and return the aggregate SSIM only."""
        report = self.run("ffmpeg", [
            *ENCODE_OPTIONS, "-hide_banner", "-nostats", "-v", "info",
            *INPUT_OPTIONS, "-threads", "1", "-i", str(source.path),
            *INPUT_OPTIONS, "-threads", "1", "-i", str(stage.path),
            "-filter_complex", "[0:v:0][1:v:0]ssim=shortest=1[checked]",
            "-map", "[checked]", "-an", "-threads", "1", "-f", "null", "-",
        ], (*source.fds, *stage.fds))
        scores = re.findall(rb"(?m)^\[Parsed_ssim_[^\r\n]+\] SSIM [^\r\n]* All:(-?\d+\.\d+)", report)
        if len(scores) != 1 or not -1 <= float(scores[0]) <= 1:
            raise native_failure("No unambiguous video similarity measurement.")
        return float(scores[0])

    def verify_jpeg(self, source: LocalFile) -> dict:
        """Decode a single still without image2 filename expansion or container detection."""
        with source.path.open("rb") as stream:
            if stream.read(3) != b"\xff\xd8\xff":
                raise native_failure("The still has no JPEG header.")
            stream.seek(-2, os.SEEK_END)
            if stream.read(2) != b"\xff\xd9":
                raise native_failure("The JPEG is incomplete.")
        report = self.run("ffmpeg", [
            *ENCODE_OPTIONS, "-protocol_whitelist", "file", *INPUT_LIMITS,
            "-err_detect", "explode", "-threads", "1", "-f", "mjpeg", "-i", str(source.path),
            "-map", "0:v:0", "-threads", "1", "-frames:v", "2", "-f", "framehash", "pipe:1",
        ], source.fds)
        geometry = re.search(rb"(?m)^#dimensions 0:\s*(\d+)x(\d+)", report)
        if not geometry or len(re.findall(rb"(?m)^0,", report)) != 1:
            raise native_failure("Expected one decodable JPEG frame.")
        width, height = map(int, geometry.groups())
        return {"streams": [{"index": 0, "codec_type": "video", "codec_name": "mjpeg",
                             "width": width, "height": height}],
                "format": {"format_name": "mjpeg", "size": source.path.stat().st_size}}

    def encode(self, source: LocalFile, target: LocalFile, args: list[str], seek: float,
               duration: float | None, output_budget: int, thumbnail: bool = False) -> bytes:
        before_input = ["-ss", fixed_seconds(seek)] if seek else []
        if thumbnail:
            # Seek near the frame. Keep media timestamps for the exact filter cut.
            before_input = ["-copyts", "-start_at_zero", "-ss", str(int(seek))]
        time_limit = ["-t", fixed_seconds(duration)] if duration is not None else []
        output_limit = ["-fs", str(output_budget)] if os.name != "posix" else []
        return self.run("ffmpeg", [
            *ENCODE_OPTIONS,
            *INPUT_OPTIONS, "-threads", "1", *before_input, "-i", str(source.path),
            *OUTPUT_OPTIONS, "-sn", "-dn", *time_limit,
            *output_limit, *args, str(target.path),
        ], (*source.fds, *target.fds), file_limit=output_budget)

    def run(self, executable: str, args: list[str], fds: tuple[int, ...],
            *, file_limit: int | None = None, cwd: Path | None = None) -> bytes:
        timeout = min(30 if executable in ("ffprobe", sys.executable) else MAX_JOB_SECONDS,
                      self.deadline - monotonic())
        if timeout <= 0:
            raise native_failure("The call reached its time limit.")
        binary = shutil.which(executable)
        if binary is None:
            raise ToolError("unsupported_capability", f"{executable} is not available.")
        command = [os.path.abspath(binary), *args]
        if file_limit is not None and os.name == "posix":
            command = [sys.executable, str(Path(__file__).with_name("_limit.py").resolve()),
                       str(file_limit), *command]

        output = bytearray()

        def read_output():
            with process.stdout as stream:
                output.extend(stream.read(MAX_CAPTURE_BYTES + 1))
            if len(output) > MAX_CAPTURE_BYTES:
                process.kill()

        options = {"pass_fds": fds} if fds else {}
        stderr = subprocess.STDOUT if executable == "ffmpeg" else subprocess.DEVNULL
        environment = os.environ.copy()
        environment.pop("FFREPORT", None)
        try:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=stderr, env=environment, cwd=cwd, **options) as process:
                reader = Thread(target=read_output)
                reader.start()
                try:
                    process.wait(timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise native_failure(f"{executable} reached its time limit.") from None
                finally:
                    reader.join()
        except OSError:
            raise native_failure(f"{executable} could not run.") from None
        if len(output) > MAX_CAPTURE_BYTES:
            raise native_failure(f"{executable} exceeded its response limit.")
        if process.returncode:
            if any(marker in output for marker in (b"Unknown encoder", b"No such filter",
                                                   b"is not a suitable output format")):
                raise ToolError("unsupported_capability", "FFmpeg lacks a feature required by the profile.")
            raise native_failure("The backend could not process the media.")
        return bytes(output)
