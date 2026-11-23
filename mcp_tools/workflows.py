"""Implement the six bounded media tools and publish verified outputs."""

import os
import tempfile
from collections import Counter
from contextlib import nullcontext
from fractions import Fraction
from math import isfinite
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .native import MAX_OUTPUT_BYTES, MAX_SECONDS, Native, fixed_seconds, native_failure
from .paths import (
    MAX_PATH_LENGTH, LocalFile, ToolError, conflict, expand, invalid, is_glob,
    local_path, pinned, resolve, root,
)

PathText = Annotated[str, Field(min_length=1, max_length=MAX_PATH_LENGTH)]
StreamIndex = Annotated[int, Field(ge=0, le=31)]
Seconds = Annotated[float, Field(ge=0, le=MAX_SECONDS)]
Duration = Annotated[float, Field(ge=0.000001, le=MAX_SECONDS)]
AudioProfile = Literal["flac_lossless", "mp3_podcast"]


class ProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    input: PathText


class WriteRequest(ProbeRequest):
    output: PathText


class ConvertVideoRequest(WriteRequest):
    profile: Literal["mp4_playback", "mpeg2_ps"] = "mp4_playback"
    video_index: StreamIndex | None = None
    audio_index: StreamIndex | None = None


class ConvertAudioRequest(WriteRequest):
    profile: AudioProfile = "flac_lossless"
    audio_index: StreamIndex | None = None


class ExtractAudioRequest(ConvertAudioRequest):
    start_seconds: Seconds = 0
    duration_seconds: Duration | None = None


class ThumbnailRequest(WriteRequest):
    timestamp_seconds: Seconds
    video_index: StreamIndex | None = None


class CompressVideoRequest(WriteRequest):
    profile: Literal["mp4_share"] = "mp4_share"
    video_index: StreamIndex | None = None
    audio_index: StreamIndex | None = None


TOOLS = {
    "probe": (ProbeRequest, "Inspect a local media file or a bounded glob."),
    "convert_video": (ConvertVideoRequest, "Make a playback MP4 or legacy MPEG program stream."),
    "convert_audio": (ConvertAudioRequest, "Convert one audio file or a bounded glob to FLAC or MP3."),
    "extract_audio": (ExtractAudioRequest, "Extract a selected audio stream or time range."),
    "generate_thumbnail": (ThumbnailRequest, "Save one JPEG frame at a time in seconds."),
    "compress_video": (CompressVideoRequest, "Make a smaller sharing MP4 with the fixed sharing profile."),
}

EXTENSIONS = {
    "mp4_playback": ".mp4", "mpeg2_ps": ".mpg", "mp4_share": ".mp4",
    "flac_lossless": ".flac", "mp3_podcast": ".mp3", "thumbnail": ".jpg",
}


def number(value) -> float | None:
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if isfinite(result) else None


def ratio(value: str) -> float | None:
    try:
        return number(Fraction(value.replace(":", "/")))
    except (ValueError, ZeroDivisionError):
        return None


def describe_stream(stream: dict) -> dict:
    kind = stream["codec_type"]
    disposition = stream.get("disposition", {})
    result = {
        "index": stream["index"], "type": kind,
        "codec": stream.get("codec_name"), "time_base": stream.get("time_base"),
        "start_seconds": number(stream.get("start_time")),
        "duration_seconds": number(stream.get("duration")),
        "default": bool(disposition.get("default")),
        "attached_picture": bool(disposition.get("attached_pic")),
    }
    if kind == "video":
        rotation = next((number(side["rotation"]) for side in stream.get("side_data_list", [])
                         if "rotation" in side), None)
        width, height = stream.get("width"), stream.get("height")
        sar = ratio(stream.get("sample_aspect_ratio", "")) or 1
        display_width = max(1, round(width * sar)) if width else None
        display = (height, display_width) if rotation in (90, -90, 270, -270) else (display_width, height)
        result.update(
            width=width, height=height, display_width=display[0], display_height=display[1],
            sample_aspect_ratio=stream.get("sample_aspect_ratio"), rotation_degrees=rotation,
            frame_rate=ratio(stream.get("avg_frame_rate", "")) or ratio(stream.get("r_frame_rate", "")),
            pixel_format=stream.get("pix_fmt"),
        )
    if kind == "audio":
        bits = number(stream.get("bits_per_raw_sample")) or number(stream.get("bits_per_sample"))
        result.update(
            channels=stream.get("channels"), channel_layout=stream.get("channel_layout"),
            sample_rate=number(stream.get("sample_rate")), bits_per_sample=bits,
        )
    return result


def describe(probe: dict) -> dict:
    media_format = probe.get("format", {})
    return {
        "container": media_format.get("format_name"),
        "start_seconds": number(media_format.get("start_time")),
        "duration_seconds": number(media_format.get("duration")),
        "size_bytes": number(media_format.get("size")),
        "streams": [describe_stream(stream) for stream in probe.get("streams", [])],
        "chapter_ids": [chapter["id"] for chapter in probe.get("chapters", [])],
    }


def check_limits(media: dict) -> float | None:
    if len(media["streams"]) > 32 or len(media["chapter_ids"]) > 100:
        raise invalid("The input exceeds the stream or chapter limit.")
    durations = [media["duration_seconds"], *(stream["duration_seconds"] for stream in media["streams"])]
    duration = max((value for value in durations if value is not None and value > 0), default=None)
    if duration is not None and duration > MAX_SECONDS:
        raise invalid("The input exceeds the duration limit.")
    for stream in media["streams"]:
        if stream["type"] == "video":
            short, long = sorted((stream["width"] or 0, stream["height"] or 0))
            if short > 2160 or long > 3840 or (stream["frame_rate"] or 0) > 60:
                raise invalid("The input exceeds the video dimensions or frame-rate limit.")
    return duration


def select(media: dict, kind: str, index: int | None, *, optional: bool = False) -> dict | None:
    choices = [stream for stream in media["streams"]
               if stream["type"] == kind and not stream["attached_picture"]]
    if index is None:
        stream = min(choices, key=lambda item: (not item["default"], item["index"]), default=None)
    else:
        stream = next((item for item in choices if item["index"] == index), None)
    if stream is None and (index is not None or not optional):
        raise invalid(f"Select an available {kind} stream.")
    if stream and kind == "audio":
        if stream["channels"] not in (1, 2) or not 0 < (stream["sample_rate"] or 0) <= 96000:
            raise invalid("The selected audio must use one or two channels at up to 96 kHz.")
    if stream and kind == "video" and not (stream["width"] and stream["height"]):
        raise invalid("The selected video stream has no usable dimensions.")
    return stream


def fit(stream: dict, width: int, height: int) -> str:
    display_width = stream["display_width"]
    display_height = stream["display_height"]
    factor = min(1, width / display_width, height / display_height)
    fitted_width = max(2, int(display_width * factor) // 2 * 2)
    fitted_height = max(2, int(display_height * factor) // 2 * 2)
    return f"scale={fitted_width}:{fitted_height},setsar=1"


def video_args(profile: str, video: dict) -> tuple[list[str], str, str]:
    if profile == "mpeg2_ps":
        return [
            "-vf", fit(video, 720, 576), "-r", "25", "-c:v", "mpeg2video", "-b:v", "2M",
            "-pix_fmt", "yuv420p", "-f", "vob",
        ], "mpeg2video", "mpeg"
    scale = fit(video, 1280, 720) if profile == "mp4_share" else "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    crf = "28" if profile == "mp4_share" else "20"
    return [
        "-vf", scale, "-c:v", "libx264", "-preset", "medium", "-crf", crf,
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4",
    ], "h264", "mp4"


def audio_args(profile: str, audio: dict, *, extract: bool) -> tuple[list[str], str]:
    if profile == "mp3_podcast":
        return ["-c:a", "libmp3lame", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-f", "mp3"], "mp3"
    if extract:
        return ["-c:a", "flac", "-sample_fmt", "s16", "-ar", "48000", "-ac", "2", "-f", "flac"], "flac"
    codec, bits = audio["codec"], audio["bits_per_sample"]
    pcm = codec in ("pcm_u8", "pcm_s8", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be",
                    "pcm_s32le", "pcm_s32be")
    if not (codec == "flac" or pcm) or bits is None or not 0 < bits <= 24:
        raise ToolError("unsupported_capability", "Lossless conversion requires integer PCM or FLAC up to 24 bits.")
    sample_format = "s16" if bits <= 16 else "s32"
    return ["-c:a", "flac", "-sample_fmt", sample_format, "-f", "flac"], "flac"


class Encoding:
    def __init__(self, request: WriteRequest, media: dict):
        self.request = request
        self.video = None
        self.audio = None
        self.seek = 0
        self.time_request = {}
        maximum = media["duration_seconds"]
        if isinstance(request, (ConvertVideoRequest, CompressVideoRequest, ThumbnailRequest)):
            self.video = select(media, "video", request.video_index)
            maximum = self.video["duration_seconds"] or maximum
            if isinstance(request, ThumbnailRequest):
                self.seek = request.timestamp_seconds
                self.time_request = {"timestamp_seconds": self.seek}
        if isinstance(request, (ConvertVideoRequest, CompressVideoRequest, ConvertAudioRequest)):
            self.audio = select(media, "audio", request.audio_index, optional=self.video is not None)
        if isinstance(request, ConvertAudioRequest):
            maximum = self.audio["duration_seconds"] or maximum
        if isinstance(request, ExtractAudioRequest):
            self.seek = request.start_seconds
            self.time_request = {"start_seconds": self.seek, "duration_seconds": request.duration_seconds}
        if maximum is None or self.seek >= maximum:
            raise invalid("The requested time is outside the available stream duration.")
        requested_duration = self.time_request.get("duration_seconds")
        if requested_duration is not None and self.seek + requested_duration > maximum + 0.0000005:
            raise invalid("The requested range ends after the selected stream.")
        # Keep optional video audio when it extends past the selected video.
        if isinstance(request, (ConvertVideoRequest, CompressVideoRequest)) and self.audio:
            maximum = max(maximum, self.audio["duration_seconds"] or media["duration_seconds"] or maximum)
        self.duration = requested_duration or (maximum - self.seek)
        if self.duration < 0.000001:
            raise invalid("The available range is shorter than one microsecond.")

    def arguments(self) -> tuple[list[str], list[str], str]:
        request = self.request
        args = []
        codecs = []
        if self.video:
            args.extend(["-map", f"0:{self.video['index']}"])
        if self.audio:
            args.extend(["-map", f"0:{self.audio['index']}"])
        if isinstance(request, ThumbnailRequest):
            args.extend(["-vf", fit(self.video, 1280, 1280), "-frames:v", "1", "-c:v", "mjpeg",
                         "-f", "image2", "-update", "1"])
            return args, ["mjpeg"], "jpeg_pipe"
        if isinstance(request, ConvertAudioRequest):
            audio, codec = audio_args(request.profile, self.audio, extract=isinstance(request, ExtractAudioRequest))
            return args + audio, [codec], request.profile.split("_")[0]

        video, codec, container = video_args(request.profile, self.video)
        args.extend(video)
        codecs.append(codec)
        if self.audio:
            audio_codec, bitrate = ("mp2", "192k") if container == "mpeg" else ("aac", "128k")
            args.extend(["-c:a", audio_codec, "-b:a", bitrate, "-ar", "48000", "-ac", "2"])
            codecs.append(audio_codec)
        return args, codecs, container


def preflight(source: Path, input_root: Path, output: Path | None, output_parent: LocalFile | None,
              duplicate_targets: Counter) -> Path:
    source = resolve(source, input_root)
    with pinned(source):
        pass
    if output:
        target = output_parent.path / output.name
        if duplicate_targets[output] > 1 or os.path.lexists(target):
            raise conflict()
    return source


def publish(native: Native, source: LocalFile, output: Path, parent: LocalFile,
            request: WriteRequest, media: dict, budget: int) -> dict:
    if budget <= 0:
        raise native_failure("The call reached its output size limit.")
    encoding = Encoding(request, media)
    args, codecs, container = encoding.arguments()
    with tempfile.TemporaryDirectory(prefix=".ffmpeg-mcp-", dir=parent.path) as directory:
        stage = LocalFile(Path(directory) / ("artifact" + output.suffix), parent.fds)
        native.encode(source, stage, args, encoding.seek, encoding.duration, budget)
        if not stage.path.is_file():
            if isinstance(request, ThumbnailRequest):
                raise invalid("There is no video frame at or after the requested time.")
            raise native_failure("FFmpeg did not produce an artifact.")
        size = stage.path.stat().st_size
        if not 0 < size < budget:
            raise native_failure("The staged artifact is empty or reached the output size limit.")
        artifact = describe(native.probe(stage))
        streams = artifact["streams"]
        if ([stream["codec"] for stream in streams] != codecs
                or container not in (artifact["container"] or "").split(",")):
            raise native_failure("The staged artifact does not match the requested profile.")
        try:
            os.link(stage.path, parent.path / output.name)
        except FileExistsError:
            raise conflict() from None
        return {
            "artifact": {**artifact, "size_bytes": size},
            "selected_streams": {kind: stream["index"] for kind, stream in (
                ("video", encoding.video), ("audio", encoding.audio),
            ) if stream is not None},
            "discarded_subtitle_indices": [stream["index"] for stream in media["streams"] if stream["type"] == "subtitle"],
            "discarded_chapter_ids": media["chapter_ids"],
            **({"requested": encoding.time_request} if encoding.time_request else {}),
        }


def run(request: ProbeRequest) -> dict:
    input_root = root("FFMPEG_MCP_INPUT_ROOT")
    pattern = local_path(request.input, input_root, glob=True)
    batch = is_glob(pattern)
    if batch and type(request) not in (ProbeRequest, ConvertAudioRequest):
        raise invalid("This tool requires a single input file.")
    sources = expand(pattern, input_root)

    outputs = [None] * len(sources)
    parent = nullcontext(None)
    if isinstance(request, WriteRequest):
        output_root = root("FFMPEG_MCP_OUTPUT_ROOT")
        output = local_path(request.output, output_root)
        profile = "thumbnail" if isinstance(request, ThumbnailRequest) else request.profile
        suffix = EXTENSIONS[profile]
        if batch:
            output_dir = resolve(output, output_root)
            outputs = [output_dir / (source.stem + suffix) for source in sources]
        else:
            if output == output_root or output.suffix.lower() != suffix or request.output.endswith(("/", "\\")):
                raise invalid(f"Use an output file with the {suffix} extension.")
            output_dir = resolve(output.parent, output_root)
            outputs = [output_dir / output.name]
        parent = pinned(output_dir, directory=True)

    native = Native()
    duplicate_targets = Counter(outputs)
    outcomes = []
    elapsed_media = 0.0
    budget = MAX_OUTPUT_BYTES
    try:
        with parent as output_parent:
            candidates = []
            for source, output in zip(sources, outputs):
                label = {"input": source.relative_to(input_root).as_posix()}
                if output:
                    label["output"] = output.relative_to(output_root).as_posix()
                try:
                    canonical = preflight(source, input_root, output, output_parent, duplicate_targets)
                    candidates.append((label, canonical, output, None))
                except (ToolError, OSError) as error:
                    problem = error if isinstance(error, ToolError) else invalid("The input cannot be opened.")
                    candidates.append((label, None, output, problem))
            for label, source, output, problem in candidates:
                try:
                    if problem:
                        raise problem
                    with pinned(source) as local:
                        media = describe(native.probe(local))
                        duration = check_limits(media)
                        if batch and duration is None:
                            raise invalid("Batch input requires a known duration.")
                        elapsed_media += duration or 0
                        if elapsed_media > MAX_SECONDS:
                            raise invalid("The call exceeds the aggregate input duration limit.")
                        details = {"media": media}
                        if output:
                            details = publish(native, local, output, output_parent, request, media, budget)
                            budget -= details["artifact"]["size_bytes"]
                    outcomes.append({**label, "ok": True, **details})
                except (ToolError, OSError) as error:
                    problem = error if isinstance(error, ToolError) else native_failure("The local file operation failed.")
                    if not batch:
                        raise problem
                    outcomes.append({**label, "ok": False, "error": problem.result()})
    except OSError:
        raise invalid("The output directory cannot be opened.") from None
    return {"results": outcomes} if batch else outcomes[0]
