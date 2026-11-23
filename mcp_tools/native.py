"""Run bounded, shell-free native operations."""

import json
import os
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
MEDIA_FORMATS = "avi,mov,matroska,webm,mpeg,mpegts,wav,flac,mp3,aac,ogg,jpeg_pipe"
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

    def encode(self, source: LocalFile, target: LocalFile, args: list[str], seek: float,
               duration: float | None, output_budget: int) -> None:
        before_input = ["-ss", fixed_seconds(seek)] if seek else []
        time_limit = ["-t", fixed_seconds(duration)] if duration is not None else []
        output_limit = ["-fs", str(output_budget)] if os.name != "posix" else []
        self.run("ffmpeg", [
            *ENCODE_OPTIONS,
            *INPUT_OPTIONS, "-threads", "1", *before_input, "-i", str(source.path),
            *OUTPUT_OPTIONS, "-sn", "-dn", *time_limit,
            *output_limit, *args, str(target.path),
        ], (*source.fds, *target.fds), file_limit=output_budget)

    def run(self, executable: str, args: list[str], fds: tuple[int, ...],
            *, file_limit: int | None = None, cwd: Path | None = None) -> bytes:
        timeout = min(30 if executable == "ffprobe" else MAX_JOB_SECONDS,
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
            raise native_failure(f"{executable} could not process the media.")
        return bytes(output)
