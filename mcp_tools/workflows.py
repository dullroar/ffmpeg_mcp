"""Implement bounded media tools and publish verified outputs."""

import os
import re
import tempfile
import wave
from collections import Counter
from collections.abc import Mapping
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from fractions import Fraction
from math import floor, isfinite
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal, get_args
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, Field, model_validator

import mcp_fs_policy as fs

from .native import INPUT_EXTENSIONS, MAX_OUTPUT_BYTES, MAX_SECONDS, Native, fixed_seconds, native_failure
from .paths import (
    MAX_BATCH_FILES, MAX_DIRECTORY_ENTRIES, MAX_INPUT_BYTES, MAX_PATH_LENGTH,
    LocalFile, ToolError, conflict, expand, invalid, is_glob,
    local_path, pinned, resolve,
)

PathText = Annotated[str, Field(min_length=1, max_length=MAX_PATH_LENGTH)]
StreamIndex = Annotated[int, Field(ge=0, le=31)]
Seconds = Annotated[float, Field(ge=0, le=MAX_SECONDS)]
Duration = Annotated[float, Field(ge=0.000001, le=MAX_SECONDS)]
AudioProfile = Literal["flac_lossless", "mp3_podcast"]
EvenDimension = Annotated[int, Field(ge=64, le=1920, multiple_of=2)]


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class ProbeRequest(ToolRequest):
    input: PathText


class WriteRequest(ProbeRequest):
    output: PathText


class VideoAudioRequest(WriteRequest):
    video_index: StreamIndex | None = None
    audio_index: StreamIndex | None = None


class ConvertVideoRequest(VideoAudioRequest):
    profile: Literal["mp4_playback", "mpeg2_ps", "mp4_hevc"] = "mp4_playback"


class ConvertAudioRequest(WriteRequest):
    profile: AudioProfile = "flac_lossless"
    audio_index: StreamIndex | None = None


class ExtractAudioRequest(ConvertAudioRequest):
    start_seconds: Seconds = 0
    duration_seconds: Duration | None = None

    @model_validator(mode="after")
    def validate_range(self):
        if self.duration_seconds is not None and self.start_seconds + self.duration_seconds > MAX_SECONDS:
            raise ValueError("The extraction range exceeds the input duration limit.")
        return self


class ThumbnailRequest(WriteRequest):
    timestamp_seconds: Seconds
    video_index: StreamIndex | None = None


class CompressVideoRequest(VideoAudioRequest):
    profile: Literal["mp4_share"] = "mp4_share"


class TrimRequest(VideoAudioRequest):
    start_seconds: Seconds
    end_seconds: Seconds

    @model_validator(mode="after")
    def validate_range(self):
        if self.end_seconds - self.start_seconds < 0.000001:
            raise ValueError("The end must be at least one microsecond after the start.")
        return self


class ResizeRequest(VideoAudioRequest):
    width: EvenDimension = 1280
    height: EvenDimension = 720
    mode: Literal["fit", "pad"] = "fit"

    @model_validator(mode="after")
    def validate_area(self):
        if self.width * self.height > 2_073_600:
            raise ValueError("The resize box exceeds 2,073,600 pixels.")
        return self


class RemuxRequest(VideoAudioRequest):
    profile: Literal["mp4_copy"] = "mp4_copy"


TOOLS = {
    "probe": (ProbeRequest, "Inspect local video/audio or a glob, including large WMV/ASF, MOV, MP4, 3GP, AVI and WebM. Check detection_partial. Use stream indices for edits up to 1 GiB. Pass a generated JPEG to VIPS get_info."),
    "convert_video": (ConvertVideoRequest, "Convert one video or a bounded glob to MP4 or MPEG. mp4_hevc measures similarity for simple SDR viewing copies. Keep originals. Check list_media_formats."),
    "convert_audio": (ConvertAudioRequest, "Convert one audio file or a bounded glob to FLAC or MP3. Use an existing output directory for a glob. Check list_media_formats."),
    "extract_audio": (ExtractAudioRequest, "Extract a selected audio stream or time range."),
    "generate_thumbnail": (ThumbnailRequest, "Save a verified JPEG frame. Report requested and actual seconds and oriented dimensions."),
    "compress_video": (CompressVideoRequest, "Make a smaller sharing MP4 with the fixed sharing profile."),
    "trim_media": (TrimRequest, "Accurately cut a time range to playback MP4 or audio-only PCM WAV."),
    "resize_video": (ResizeRequest, "Fit video within an even-sized box or pad it to the box size."),
    "remux_video": (RemuxRequest, "Copy compatible H.264 and optional AAC streams to MP4."),
}

EXTENSIONS = {
    "mp4_playback": ".mp4", "mpeg2_ps": ".mpg", "mp4_share": ".mp4", "mp4_hevc": ".mp4",
    "flac_lossless": ".flac", "mp3_podcast": ".mp3", "thumbnail": ".jpg",
    "mp4_copy": ".mp4", "wav_pcm": ".wav",
}


def number(value) -> float | None:
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if isfinite(result) else None


def fraction(value: str | None) -> Fraction | None:
    try:
        return Fraction(value.replace(":", "/")) if value else None
    except (ValueError, ZeroDivisionError):
        return None


def ratio(value: str | None) -> float | None:
    return number(fraction(value))


def display_size(width: int, height: int, sar: str | None,
                 rotation: float | None) -> tuple[Fraction, Fraction]:
    pixel_aspect = fraction(sar)
    display_width = width * pixel_aspect if pixel_aspect and pixel_aspect > 0 else Fraction(width)
    if rotation in (90, -90, 270, -270):
        return Fraction(height), display_width
    return display_width, Fraction(height)


def video_geometry(video: dict) -> tuple:
    return (video["width"], video["height"],
            fraction(video["sample_aspect_ratio"]) or 1,
            (video["rotation_degrees"] or 0) % 360)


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
        sar = stream.get("sample_aspect_ratio")
        display = display_size(width, height, sar, rotation) if width and height else (None, None)
        result.update(
            width=width, height=height,
            display_width=max(1, round(display[0])) if display[0] else None,
            display_height=max(1, round(display[1])) if display[1] else None,
            sample_aspect_ratio=sar, rotation_degrees=rotation,
            frame_rate=ratio(stream.get("avg_frame_rate", "")) or ratio(stream.get("r_frame_rate", "")),
            pixel_format=stream.get("pix_fmt"),
            color_transfer=stream.get("color_transfer"), color_primaries=stream.get("color_primaries"),
            color_space=stream.get("color_space"), color_range=stream.get("color_range"),
            field_order=stream.get("field_order"), frame_count=number(stream.get("nb_frames")),
            codec_tag=stream.get("codec_tag_string"),
            has_side_data=bool(stream.get("side_data_list")),
            profile=stream.get("profile"),
        )
    if kind == "audio":
        bits = number(stream.get("bits_per_raw_sample")) or number(stream.get("bits_per_sample"))
        result.update(
            channels=stream.get("channels"), channel_layout=stream.get("channel_layout"),
            sample_rate=number(stream.get("sample_rate")), bits_per_sample=bits,
            profile=stream.get("profile"),
        )
    return result


def date_evidence(probe: dict) -> dict:
    """Retain ffprobe date values. Only compare instants with explicit offsets."""
    rows = []
    instants = set()
    omitted = 0
    sources = [("format", probe.get("format", {}))]
    sources.extend((f"stream:{s['index']}", s) for s in probe.get("streams", []))
    for source, record in sources:
        for tag, raw in record.get("tags", {}).items():
            if tag.lower() not in {"creation_time", "date", "com.apple.quicktime.creationdate"}:
                continue
            if not isinstance(raw, str) or len(raw) > 80 or not raw.isprintable():
                omitted += 1
                continue
            offset = re.search(r"(Z|[+-][0-9]{2}:?[0-9]{2})$", raw) if ":" in raw else None
            utc = None
            if offset:
                try:
                    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                    if value.tzinfo is not None:
                        utc = value.astimezone(timezone.utc).isoformat()
                        instants.add(utc)
                except (ValueError, OverflowError):
                    pass
            rows.append({"source": source, "tag": tag, "raw": raw,
                         "offset": offset[0] if offset else None, "utc": utc})
    return {"observations": rows, "omitted": omitted, "disagreement": len(instants) > 1,
            "unresolved": sum(row["utc"] is None for row in rows)}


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


def fit(stream: dict, width: int, height: int, *, upscale: bool = False) -> tuple[int, int]:
    display_width, display_height = display_size(
        stream["width"], stream["height"], stream["sample_aspect_ratio"], stream["rotation_degrees"],
    )
    factor = min(width / display_width, height / display_height)
    if not upscale:
        factor = min(1, factor)
    even = round if upscale else floor
    return (max(2, even(display_width * factor / 2) * 2),
            max(2, even(display_height * factor / 2) * 2))


def video_args(profile: str, scale: str | None) -> tuple[list[str], str, str]:
    if profile == "mp4_hevc":
        return [
            "-c:v", "libx265", "-preset", "medium", "-crf", "20",
            "-x265-params", "pools=none:frame-threads=1:log-level=error",
            "-tag:v", "hvc1", "-fps_mode", "passthrough", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-f", "mp4",
        ], "hevc", "mp4"
    if profile == "mpeg2_ps":
        return [
            "-vf", scale, "-r", "25", "-c:v", "mpeg2video", "-b:v", "2M",
            "-pix_fmt", "yuv420p", "-f", "vob",
        ], "mpeg2video", "mpeg"
    crf = "28" if profile == "mp4_share" else "20"
    return [
        *(["-vf", scale] if scale else []), "-c:v", "libx264", "-preset", "medium", "-crf", crf,
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4",
    ], "h264", "mp4"


def audio_args(profile: str, audio: dict, *, extract: bool) -> tuple[list[str], str]:
    if profile == "mp3_podcast":
        return ["-c:a", "libmp3lame", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-f", "mp3"], "mp3"
    if extract:
        return ["-c:a", "flac", "-sample_fmt", "s16", "-ar", "48000", "-ac", "2", "-f", "flac"], "flac"
    codec, bits = audio["codec"], audio["bits_per_sample"]
    pcm = codec in ("pcm_u8", "pcm_s8", "pcm_s16le", "pcm_s16be", "pcm_s16le_planar",
                    "pcm_s24le", "pcm_s24be", "pcm_s24le_planar", "pcm_s24daud",
                    "pcm_s32le", "pcm_s32be", "pcm_s32le_planar")
    if not (codec == "flac" or pcm) or bits is None or not 0 < bits <= 24:
        raise ToolError("unsupported_capability", "Lossless conversion requires integer PCM or FLAC up to 24 bits.")
    sample_format = "s16" if bits <= 16 else "s32"
    args = ["-c:a", "flac", "-sample_fmt", sample_format, "-f", "flac"]
    if sample_format == "s32":
        args.extend(["-bits_per_raw_sample", "24"])
    return args, "flac"


def stream_end(stream: dict, media: dict) -> float | None:
    duration = stream["duration_seconds"]
    if duration is None or duration <= 0:
        return media["duration_seconds"]
    start, origin = stream["start_seconds"], media["start_seconds"]
    return duration + (start - origin if start is not None and origin is not None else 0)


def output_suffixes(request: WriteRequest) -> tuple[str, ...]:
    if isinstance(request, TrimRequest):
        return (EXTENSIONS["mp4_playback"], EXTENSIONS["wav_pcm"])
    if isinstance(request, (ResizeRequest, ThumbnailRequest)):
        profile = "thumbnail" if isinstance(request, ThumbnailRequest) else "mp4_playback"
        return (EXTENSIONS[profile],)
    return (EXTENSIONS[request.profile],)


class Encoding:
    def __init__(self, request: WriteRequest, media: dict, suffix: str):
        self.request = request
        self.video = None
        self.audio = None
        self.seek = 0
        self.duration = MAX_SECONDS
        self.time_request = {}
        self.dimensions = None
        self.geometry_request = {}
        if isinstance(request, (VideoAudioRequest, ThumbnailRequest)):
            self.video = select(media, "video", request.video_index, optional=isinstance(request, TrimRequest))
        if isinstance(request, (VideoAudioRequest, ConvertAudioRequest)):
            self.audio = select(media, "audio", request.audio_index, optional=self.video is not None)
        if isinstance(request, ConvertVideoRequest) and request.profile == "mp4_hevc":
            video = self.video
            self.source_duration = media["duration_seconds"]
            if (len(media["streams"]) != 1 + int(self.audio is not None) or media["chapter_ids"]
                    or not self.source_duration or self.source_duration <= 0
                    or video["codec"] in {None, "hevc", "av1", "vp9"}
                    or video["has_side_data"] or video["pixel_format"] != "yuv420p"
                    or video["color_transfer"] not in {None, "bt709", "smpte170m", "bt470bg", "iec61966-2-1"}
                    or video["color_primaries"] not in {None, "bt709", "smpte170m", "bt470bg"}
                    or video["field_order"] not in {None, "progressive"}
                    or any(value % 2 or value < 16 for value in (video["width"], video["height"]))):
                raise ToolError("unsupported_capability", "Keep this source. HEVC requires simple 8-bit SDR video, "
                                "even dimensions, optional audio, known duration and no extra tracks or chapters.")
            self.dimensions = (video["width"], video["height"])
            self.duration = None
        if isinstance(request, RemuxRequest):
            if self.video["codec"] != "h264" or (self.audio and self.audio["codec"] != "aac"):
                raise ToolError("unsupported_capability", "MP4 copy requires H.264 video and optional AAC audio.")
            self.duration = None
        if isinstance(request, TrimRequest):
            if suffix != (".mp4" if self.video else ".wav"):
                raise invalid("Use MP4 for a video trim or WAV for an audio-only trim.")
            self.set_range(media, request.start_seconds, request.end_seconds - request.start_seconds)
            self.time_request = {"start_seconds": request.start_seconds, "end_seconds": request.end_seconds}
        if isinstance(request, ExtractAudioRequest):
            self.set_range(media, request.start_seconds, request.duration_seconds)
            self.time_request = {
                "start_seconds": request.start_seconds, "duration_seconds": request.duration_seconds,
            }
        if isinstance(request, ThumbnailRequest):
            self.set_range(media, request.timestamp_seconds)
            self.time_request = {"timestamp_seconds": request.timestamp_seconds}
        if isinstance(request, ResizeRequest):
            self.geometry_request = {"width": request.width, "height": request.height, "mode": request.mode}

    def set_range(self, media: dict, start: float, duration: float | None = None) -> None:
        maximum = stream_end(self.video or self.audio, media)
        if maximum is None or start >= maximum:
            raise invalid("The requested time is outside the available stream duration.")
        if duration is not None and start + duration > maximum + 0.0000005:
            raise invalid("The requested range ends after the selected stream.")
        self.seek = start
        self.duration = duration if duration is not None else min(MAX_SECONDS, maximum - start)
        if self.duration < 0.000001:
            raise invalid("The available range is shorter than one microsecond.")

    def scale(self, profile: str) -> str:
        request = self.request
        if isinstance(request, ResizeRequest):
            box = (request.width, request.height)
        else:
            box = {"mpeg2_ps": (720, 576), "mp4_share": (1280, 720), "thumbnail": (1280, 1280)}.get(profile)
        if box is None:
            return "scale='max(2,trunc(iw/2)*2)':'max(2,trunc(ih/2)*2)'"
        width, height = fit(self.video, *box, upscale=isinstance(request, ResizeRequest))
        filters = f"scale={width}:{height}"
        self.dimensions = (width, height)
        if isinstance(request, ResizeRequest) and request.mode == "pad":
            filters += f",pad={request.width}:{request.height}:(ow-iw)/2:(oh-ih)/2:color=black"
            self.dimensions = box
        return filters + ",setsar=1"

    def arguments(self) -> tuple[list[str], list[str], str]:
        request = self.request
        args = []
        codecs = []
        if self.video:
            args.extend(["-map", f"0:{self.video['index']}"])
        if self.audio:
            args.extend(["-map", f"0:{self.audio['index']}"])
        if isinstance(request, ThumbnailRequest):
            # Emit timing for the exact frame that enters the JPEG encoder.
            filters = (f"settb=AVTB,trim=start={fixed_seconds(self.seek)},trim=end_frame=1,"
                       + self.scale("thumbnail") + ","
                       "metadata=mode=add:key=mcp_frame:value=1,metadata=mode=print:key=mcp_frame:file=-,setpts=PTS-STARTPTS")
            args.extend(["-vf", filters, "-frames:v", "1", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p",
                         "-f", "image2", "-update", "1"])
            return args, ["mjpeg"], "mjpeg"
        if isinstance(request, ConvertAudioRequest):
            audio, codec = audio_args(request.profile, self.audio, extract=isinstance(request, ExtractAudioRequest))
            return args + audio, [codec], request.profile.split("_")[0]
        if isinstance(request, RemuxRequest):
            codecs = ["h264", "aac"] if self.audio else ["h264"]
            return args + ["-c", "copy", "-movflags", "+faststart", "-f", "mp4"], codecs, "mp4"
        if isinstance(request, TrimRequest) and not self.video:
            return args + ["-c:a", "pcm_s16le", "-ar", "48000", "-f", "wav"], ["pcm_s16le"], "wav"

        profile = "mp4_playback" if isinstance(request, (TrimRequest, ResizeRequest)) else request.profile
        video, codec, container = video_args(profile, self.scale(profile))
        args.extend(video)
        codecs.append(codec)
        if self.audio:
            if profile == "mp4_hevc":
                args.extend(["-c:a", "copy"] if self.audio["codec"] == "aac"
                            else ["-c:a", "aac", "-b:a", "192k"])
                return args, [codec, "aac"], container
            audio_codec, bitrate = ("mp2", "192k") if container == "mpeg" else ("aac", "128k")
            args.extend(["-c:a", audio_codec, "-b:a", bitrate, "-ar", "48000", "-ac", "2"])
            codecs.append(audio_codec)
        return args, codecs, container

    def verify(self, artifact: dict, codecs: list[str], container: str) -> None:
        streams = artifact["streams"]
        if ([stream["codec"] for stream in streams] != codecs
                or container not in (artifact["container"] or "").split(",")
                or artifact["chapter_ids"]
                or any(stream["type"] == "subtitle" for stream in streams)):
            raise native_failure("The staged artifact does not match the requested profile.")
        if self.dimensions and (streams[0]["width"], streams[0]["height"]) != self.dimensions:
            raise native_failure("The staged video has unexpected dimensions.")
        if isinstance(self.request, ConvertVideoRequest) and self.request.profile == "mp4_hevc":
            video = streams[0]
            if (video["codec_tag"] != "hvc1" or video["pixel_format"] != "yuv420p"
                    or video_geometry(video) != video_geometry(self.video)
                    or any(self.video[key] is not None and self.video[key] != video[key] for key in
                           ("frame_count", "color_range", "color_transfer", "color_space", "color_primaries"))
                    or not artifact["duration_seconds"]
                    or abs(artifact["duration_seconds"] - self.source_duration) > 0.15
                    or (self.audio and any(streams[1][key] != self.audio[key] for key in ("channels", "sample_rate")))):
                raise native_failure("HEVC verification failed. Check color, timing, geometry and audio.")
        if isinstance(self.request, RemuxRequest):
            if video_geometry(streams[0]) != video_geometry(self.video):
                raise native_failure("Stream copy changed the video geometry.")
            if self.audio and any(streams[1][field] != self.audio[field] for field in ("channels", "sample_rate")):
                raise native_failure("Stream copy changed the audio parameters.")
            duration = artifact["duration_seconds"]
            if duration is None or not 0 < duration <= MAX_SECONDS:
                raise native_failure("The copied media has no usable duration or exceeds the duration limit.")


def preflight(source: Path, input_root: Path, output: Path | None, output_parent: LocalFile | None,
              duplicate_targets: Mapping[Path, int], *, batch=False) -> Path:
    fs.check(source, discover=batch)
    source = resolve(source, input_root)
    with pinned(source, probe=output is None):
        pass
    if output:
        fs.check(output, output=True)
        target = output_parent.path / output.name
        if duplicate_targets[output] > 1 or os.path.lexists(target):
            raise conflict()
    return source


@contextmanager
def thumbnail_stage(request, name):
    try:
        yield
    except (ToolError, OSError) as exc:
        if not isinstance(request, ThumbnailRequest):
            raise
        error = exc if isinstance(exc, ToolError) else native_failure("The local file operation failed.")
        error.stage = name
        raise error


def publish(native: Native, source: LocalFile, output: Path, parent: LocalFile,
            request: WriteRequest, media: dict, budget: int) -> dict:
    if budget <= 0:
        raise native_failure("The call reached its output size limit.")
    with thumbnail_stage(request, "seek"):
        encoding = Encoding(request, media, output.suffix.lower())
    args, codecs, container = encoding.arguments()
    with tempfile.TemporaryDirectory(prefix=".ffmpeg-mcp-", dir=parent.path) as directory:
        stage = LocalFile(Path(directory) / ("artifact" + output.suffix), parent.fds)
        with thumbnail_stage(request, "encode"):
            report = native.encode(source, stage, args, encoding.seek, encoding.duration, budget,
                                   isinstance(request, ThumbnailRequest))
        timing = {}
        if isinstance(request, ThumbnailRequest):
            with thumbnail_stage(request, "seek"):
                if not stage.path.is_file():
                    raise invalid("There is no video frame at or after the requested time.")
                stamps = re.findall(rb"(?m)^frame:0\s+pts:\s*(\d+)\s+pts_time:", report)
                actual = int(stamps[0]) / 1_000_000 if len(stamps) == 1 else None
                if actual is None or not encoding.seek - 1e-6 <= actual <= encoding.seek + encoding.duration:
                    raise native_failure("The selected frame has no valid timestamp.")
                timing["actual"] = {"timestamp_seconds": actual}
        with thumbnail_stage(request, "derivative_probe"):
            if not stage.path.is_file():
                raise native_failure("FFmpeg did not produce an artifact.")
            size = stage.path.stat().st_size
            if not 0 < size < budget:
                raise native_failure("The staged artifact is empty or reached the output size limit.")
            if isinstance(request, ThumbnailRequest):
                artifact = describe(native.verify_jpeg(stage))
                artifact["verifier"] = "ffmpeg_framehash"
                timing["actual"].update(width=encoding.dimensions[0], height=encoding.dimensions[1])
            else:
                artifact = describe(native.probe(stage))
            encoding.verify(artifact, codecs, container)
            if isinstance(request, ConvertVideoRequest) and request.profile == "mp4_hevc":
                timing["comparison"] = {
                    "ssim": native.similarity(source, stage),
                    "bytes_saved": source.path.stat().st_size - size,
                    "audio_copied": bool(encoding.audio and encoding.audio["codec"] == "aac"),
                    "metadata_preserved": False,
                }
        with thumbnail_stage(request, "publish"):
            try:
                fs.publish(stage.path, parent.path / output.name)
            except FileExistsError:
                raise conflict() from None
        return {
            **timing,
            "artifact": {**artifact, "size_bytes": size},
            "selected_streams": {kind: stream["index"] for kind, stream in (
                ("video", encoding.video), ("audio", encoding.audio),
            ) if stream is not None},
            "discarded_subtitle_indices": [stream["index"] for stream in media["streams"] if stream["type"] == "subtitle"],
            "discarded_chapter_ids": media["chapter_ids"],
            **({"requested": encoding.time_request or encoding.geometry_request}
               if encoding.time_request or encoding.geometry_request else {}),
        }


def list_media_formats() -> dict:
    """Try each converter with its real encoder, muxer and staged verification."""
    native = Native()
    native.deadline = min(native.deadline, monotonic() + 30)
    inputs = native.conversion_inputs()
    profiles = {}
    outputs = set()
    try:
        with tempfile.TemporaryDirectory(prefix="ffmpeg-mcp-formats-") as directory:
            root = Path(directory)
            audio = LocalFile(root / "sample.wav")
            with wave.open(str(audio.path), "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", ""))
                stream.writeframes(b"\0\0" * 4000)
            for tool in ("convert_audio", "convert_video"):
                model, _ = TOOLS[tool]
                field = model.model_fields["profile"]
                source = audio if tool == "convert_audio" else LocalFile(root / "sample.avi")
                try:
                    if tool == "convert_video":
                        native.sample_video(audio, source)
                    media = describe(native.probe(source))
                    check_limits(media)
                    select(media, "audio", None)
                except ToolError:
                    media = None
                for name in get_args(field.annotation):
                    suffix = EXTENSIONS[name]
                    target = root / (name + suffix)
                    request = model(input=source.path.name, output=target.name, profile=name)
                    row = profiles[name] = dict(tool=tool, format=suffix[1:], extension=suffix, batch=True,
                                                default=name == field.default, available=False)
                    if name == "mp4_hevc":
                        row["requires"] = "Simple 8-bit SDR yuv420p, optional audio, libx265 and SSIM"
                    elif tool == "convert_video":
                        row["requires"] = "Video with optional audio"
                    elif name == "flac_lossless":
                        row["requires"] = "Integer PCM or FLAC audio up to 24 bits"
                    else:
                        row["requires"] = "Audio"
                    if media is None:
                        row["reason"] = "sample_unavailable"
                        continue
                    try:
                        result = publish(native, source, target, LocalFile(root), request, media, 1 << 20)
                    except ToolError as error:
                        row["reason"] = error.code
                        continue
                    artifact = result["artifact"]
                    row.update(available=True, container=artifact["container"],
                               codecs=[stream["codec"] for stream in artifact["streams"]])
                    outputs.add(row["format"])
    except OSError:
        raise native_failure("The format check could not use temporary storage.") from None
    return dict(ok=True, inputs=inputs, input_extensions={name: INPUT_EXTENSIONS[name] for name in inputs},
                outputs=sorted(outputs), profiles=profiles,
                limits=dict(max_batch_files=MAX_BATCH_FILES, max_directory_entries=MAX_DIRECTORY_ENTRIES,
                            max_input_bytes=MAX_INPUT_BYTES, max_output_bytes=MAX_OUTPUT_BYTES,
                            max_total_seconds=MAX_SECONDS))


def run(request: ProbeRequest) -> dict:
    input_root, pattern = local_path(request.input, glob=True)
    batch = is_glob(pattern)
    if batch and type(request) not in (ProbeRequest, ConvertAudioRequest, ConvertVideoRequest):
        raise invalid("This tool requires a single input file.")
    sources = expand(pattern, input_root, probe=type(request) is ProbeRequest)

    outputs = [None] * len(sources)
    parent = nullcontext(None)
    if isinstance(request, WriteRequest):
        output_root, output = local_path(request.output, output=True)
        suffixes = output_suffixes(request)
        if batch:
            output_dir = resolve(output, output_root)
            outputs = [output_dir / (source.stem + suffixes[0]) for source in sources]
        else:
            if output == output_root or output.suffix.lower() not in suffixes or request.output.endswith(("/", "\\")):
                raise invalid(f"Use an output file with the {' or '.join(suffixes)} extension.")
            output_dir = resolve(output.parent, output_root)
            outputs = [output_dir / output.name]
        parent = pinned(output_dir, directory=True)

    native = Native()
    # A Windows volume can also be mounted on a case-sensitive host.
    names = {path: normalize("NFC", path.name).casefold() for path in outputs if path}
    counts = Counter(names[path] for path in outputs if path)
    duplicate_targets = {path: counts[name] for path, name in names.items()}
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
                    canonical = preflight(source, input_root, output, output_parent, duplicate_targets, batch=batch)
                    candidates.append((label, canonical, output, None))
                except fs.Denied as exc:
                    if not batch:
                        raise
                    code = "hydration_required" if exc.code == "hydration_required" else "invalid_input"
                    candidates.append((label, None, output, ToolError(code, "The file is not available for this batch.")))
                except (ToolError, OSError) as error:
                    problem = error if isinstance(error, ToolError) else invalid("The input cannot be opened.")
                    if isinstance(request, ThumbnailRequest):
                        problem.stage = "publish" if problem.code == "conflict" else "source_probe"
                    candidates.append((label, None, output, problem))
            for label, source, output, problem in candidates:
                try:
                    if problem:
                        raise problem
                    with pinned(source, probe=output is None) as local:
                        with thumbnail_stage(request, "source_probe"):
                            if output is None and local.path.stat().st_size > 32 << 20:
                                raw = native.archive_probe(local)
                            elif type(request) is ProbeRequest and source.suffix.lower() in (".jpg", ".jpeg"):
                                try:
                                    raw = native.probe(local)
                                except ToolError as exc:
                                    if exc.code != "native_failure":
                                        raise
                                    raw = native.verify_jpeg(local)
                            else:
                                raw = native.probe(local)
                            media = describe(raw)
                            duration = check_limits(media) if output else None
                        if not output:
                            media["date_evidence"] = date_evidence(raw)
                            media["detection_partial"] = "io" in raw or not media["duration_seconds"] or any(
                                not stream["codec"] for stream in media["streams"])
                            if "io" in raw:
                                media["io"] = raw["io"]
                        if output and batch and duration is None:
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
