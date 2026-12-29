"""Implement fixed filters and ordered multi-input media workflows."""

import json
import os
import re
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

import mcp_fs_policy as fs

from .native import (
    ENCODE_OPTIONS, INPUT_LIMITS, INPUT_OPTIONS, MAX_SECONDS, MEDIA_FORMATS,
    OUTPUT_OPTIONS, Native, fixed_seconds, native_failure,
)
from .paths import LocalFile, ToolError, conflict, invalid, local_path, pinned, resolve
from . import workflows as core


class JoinRequest(core.ToolRequest):
    input: Annotated[list[core.PathText], Field(min_length=2, max_length=8)]
    output: core.PathText
    mode: Literal["normalize", "copy"] = "normalize"


class AudioRequest(core.WriteRequest):
    audio_index: core.StreamIndex | None = None


class NormalizeRequest(AudioRequest):
    preset: Literal["speech"] = "speech"


class SheetRequest(core.WriteRequest):
    video_index: core.StreamIndex | None = None
    columns: Annotated[int, Field(ge=1, le=6)] = 3
    rows: Annotated[int, Field(ge=1, le=6)] = 2

    @model_validator(mode="after")
    def validate_cells(self):
        if self.columns * self.rows > 24:
            raise ValueError("A contact sheet can have at most 24 cells.")
        return self


class RotateRequest(core.VideoAudioRequest):
    turn: Literal["clockwise_90", "half_turn", "counterclockwise_90"]


class SubtitleRequest(core.WriteRequest):
    subtitle_index: core.StreamIndex


class BurnRequest(core.VideoAudioRequest):
    subtitles: core.PathText


class SplitRequest(AudioRequest):
    mode: Literal["split", "mono"] = "split"


class WaveformRequest(AudioRequest):
    start_seconds: core.Seconds = 0
    duration_seconds: Annotated[float, Field(ge=0.000001, le=60)] | None = None
    width: Annotated[int, Field(ge=160, le=1920)] = 640
    height: Annotated[int, Field(ge=64, le=480)] = 160

    @model_validator(mode="after")
    def validate_range(self):
        if self.start_seconds + (self.duration_seconds or 0) > MAX_SECONDS:
            raise ValueError("The waveform range exceeds the input duration limit.")
        return self


class SilenceRequest(AudioRequest):
    edges: Literal["both", "leading", "trailing"] = "both"


TOOLS = {
    "join_clips": (JoinRequest, "Join two to eight clips in the supplied order as an MP4."),
    "normalize_audio": (NormalizeRequest, "Measure and normalize speech loudness to a PCM WAV."),
    "create_contact_sheet": (SheetRequest, "Sample a grid of video frames into one PNG."),
    "rotate_video": (RotateRequest, "Apply a quarter or half turn to the displayed video."),
    "extract_subtitles": (SubtitleRequest, "Save a selected text subtitle stream as plain SRT."),
    "burn_subtitles": (BurnRequest, "Render a local UTF-8 SRT file onto a playback MP4."),
    "split_audio_channels": (SplitRequest, "Save stereo channels separately or mix them to one mono WAV."),
    "create_waveform": (WaveformRequest, "Draw one PNG for up to 60 seconds of audio."),
    "trim_silence": (SilenceRequest, "Remove leading or trailing silence from up to 60 seconds of audio."),
}

EXTENSIONS = {
    JoinRequest: ".mp4", NormalizeRequest: ".wav", SheetRequest: ".png",
    RotateRequest: ".mp4", SubtitleRequest: ".srt", BurnRequest: ".mp4",
    SplitRequest: ".wav", WaveformRequest: ".png", SilenceRequest: ".wav",
}
PCM_WAV = ["-c:a", "pcm_s16le", "-ar", "48000", "-f", "wav"]
AAC_STEREO = ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
PNG = ["-frames:v", "1", "-c:v", "png", "-f", "image2", "-update", "1"]
SUBTITLE_LIMIT = 1 << 20
CUE_TIME = r"([0-9]{2,}:[0-5][0-9]:[0-5][0-9],[0-9]{3})"
CUE_RANGE = re.compile(rf"{CUE_TIME}[ \t]+-->[ \t]+{CUE_TIME}((?:[ \t]+[XY][12]:[0-9]{{1,5}})*)")
SRT_STYLE = re.compile(r"</?(?:b|i|u|s|font)(?:\s+[^<>]*)?>|\{\\[^{}]*\}", re.IGNORECASE)
LOUDNESS = "loudnorm=I=-16:LRA=7:TP=-1.5"
LOUDNESS_FIELDS = {
    "measured_I": "input_i", "measured_LRA": "input_lra", "measured_TP": "input_tp",
    "measured_thresh": "input_thresh", "offset": "target_offset",
}


def srt_text(path: Path, *, plain: bool = False) -> str:
    with path.open("rb") as stream:
        data = stream.read(SUBTITLE_LIMIT + 1)
    if len(data) > SUBTITLE_LIMIT:
        raise invalid("The SRT file exceeds 1 MiB.")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    except UnicodeDecodeError:
        raise invalid("The subtitle file must use UTF-8.") from None
    if any(ord(character) < 32 and character not in "\n\t" for character in text):
        raise invalid("The SRT file contains a control character.")

    def milliseconds(value):
        hours, minutes, seconds, fraction = map(int, re.split("[:,]", value))
        return 1000 * (3600 * hours + 60 * minutes + seconds) + fraction

    cues = []
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.splitlines()
        if len(lines) < 3 or not re.fullmatch(r"[0-9]{1,9}", lines[0].strip()):
            raise invalid("Use numbered SRT cues with a time range and text.")
        time_range = CUE_RANGE.fullmatch(lines[1].strip())
        if (not time_range or any(len(value) > 15 for value in time_range.groups()[:2])
                or milliseconds(time_range[1]) >= milliseconds(time_range[2])):
            raise invalid("An SRT cue has an invalid time range.")
        caption = "\n".join(lines[2:])
        if plain:
            caption = SRT_STYLE.sub("", caption)
            if not caption.strip():
                continue
        position = "" if plain else time_range[3]
        cues.append(f"{len(cues) + 1}\n{time_range[1]} --> {time_range[2]}{position}\n{caption}")
    if not cues:
        raise invalid("The SRT file has no text cues.")
    return "\n\n".join(cues) + "\n"


def input_args(source: LocalFile, *, start: float = 0, duration: float | None = None) -> list[str]:
    seek = ["-ss", fixed_seconds(start)] if start else []
    limit = ["-t", fixed_seconds(duration)] if duration is not None else []
    return [*INPUT_OPTIONS, "-threads", "1", *seek, *limit, "-i", str(source.path)]


def padded(video: dict, width: int, height: int) -> str:
    w, h = core.fit(video, width, height, upscale=True)
    return f"scale={w}:{h},pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"


def selected(media: dict, **streams: dict | None) -> dict:
    return {
        "selected_streams": {kind: stream["index"] for kind, stream in streams.items() if stream is not None},
        "discarded_subtitle_indices": [
            stream["index"] for stream in media["streams"]
            if stream["type"] == "subtitle" and stream is not streams.get("subtitle")
        ],
        "discarded_chapter_ids": media["chapter_ids"],
    }


def output_paths(request) -> tuple[Path, Path, list[Path]]:
    output_root, output = local_path(request.output, output=True)
    suffix = EXTENSIONS[type(request)]
    if output == output_root or output.suffix.lower() != suffix or request.output.endswith(("/", "\\")):
        raise invalid(f"Use an output file with the {suffix} extension.")
    directory = resolve(output.parent, output_root)
    output = directory / output.name
    if isinstance(request, SplitRequest) and request.mode == "split":
        return output_root, directory, [output.with_name(f"{output.stem}-{channel}.wav") for channel in ("left", "right")]
    return output_root, directory, [output]


class Job:
    def __init__(self, directory: Path, parent: LocalFile, outputs: list[Path]):
        self.directory = directory
        self.parent = parent
        self.outputs = outputs
        self.native = Native()
        self.budget = core.MAX_OUTPUT_BYTES
        self.stages: list[tuple[Path, dict]] = []

    def render(self, sources: list[LocalFile], inputs: list[str], options: list[str],
               suffix: str, *, output_limit: int | None = None) -> LocalFile:
        if self.budget <= 0:
            raise native_failure("The call reached its output size limit.")
        path = self.directory / f"artifact-{len(self.stages)}{suffix}"
        budget = min(self.budget, output_limit) if output_limit is not None else self.budget
        file_options = ["-fs", str(budget)] if os.name != "posix" else []
        fds = tuple(dict.fromkeys(fd for source in [self.parent, *sources] for fd in source.fds))
        args = [*ENCODE_OPTIONS, *inputs, *OUTPUT_OPTIONS, *file_options, *options, str(path)]
        self.native.run("ffmpeg", args, fds, file_limit=budget, cwd=self.directory)
        return LocalFile(path, self.parent.fds)

    def inspect(self, stage: LocalFile, codecs: list[str], container: str) -> dict:
        if not stage.path.is_file():
            raise native_failure("FFmpeg did not produce an artifact.")
        size = stage.path.stat().st_size
        if not 0 < size < self.budget:
            raise native_failure("The staged artifact is empty or reached the output size limit.")
        formats = container if container in ("png_pipe", "srt") else None
        artifact = core.describe(self.native.probe(stage, formats=formats))
        if ([stream["codec"] for stream in artifact["streams"]] != codecs
                or container not in (artifact["container"] or "").split(",")
                or artifact["chapter_ids"]):
            raise native_failure("The staged artifact does not match the requested profile.")
        artifact["size_bytes"] = size
        self.budget -= size
        self.stages.append((stage.path, artifact))
        return artifact

    def publish(self, output_root: Path) -> dict:
        written = []
        try:
            for (stage, artifact), output in zip(self.stages, self.outputs, strict=True):
                destination = self.parent.path / output.name
                try:
                    identity = stage.stat()
                    fs.publish(stage, destination)
                except FileExistsError:
                    raise conflict() from None
                written.append((identity, destination, {
                    "output": output.relative_to(output_root).as_posix(), "artifact": artifact,
                }))
        except (ToolError, OSError):
            for identity, destination, _ in reversed(written):
                try:
                    if os.path.samestat(identity, destination.lstat()):
                        destination.unlink()
                except FileNotFoundError:
                    pass
            raise
        artifacts = [record for _, _, record in written]
        return artifacts[0] if len(artifacts) == 1 else {"artifacts": artifacts}


def require_duration(stream: dict, media: dict) -> float:
    value = core.stream_end(stream, media)
    if value is None or not 0.000001 <= value <= MAX_SECONDS:
        raise invalid("The selected stream must have a known duration within the service limit.")
    return value


def verify_video(artifact: dict, dimensions: tuple[int, int] | None = None) -> None:
    video = artifact["streams"][0]
    if (video["rotation_degrees"] or 0) % 360 or video["pixel_format"] != "yuv420p":
        raise native_failure("The output has unexpected rotation metadata or pixel format.")
    if dimensions and (video["width"], video["height"]) != dimensions:
        raise native_failure("The staged video has unexpected dimensions.")
    if len(artifact["streams"]) > 1:
        verify_audio(artifact["streams"][1], 2)


def verify_audio(stream: dict, channels: int) -> None:
    if stream["channels"] != channels or stream["sample_rate"] != 48000:
        raise native_failure("The staged audio has unexpected channel or sample rate settings.")


def inspect_image(job: Job, stage: LocalFile, width: int, height: int) -> None:
    video = job.inspect(stage, ["png"], "png_pipe")["streams"][0]
    if (video["width"], video["height"]) != (width, height):
        raise native_failure("The staged image has unexpected dimensions.")


def concat_copy(job: Job, sources: list[LocalFile], raw: list[dict], media: list[dict],
                tracks: list[tuple[dict, dict | None]]) -> LocalFile:
    def signature(probe, video, audio):
        streams = probe["streams"]
        indices = [video["index"]] + ([audio["index"]] if audio else [])
        selected_streams = [stream for stream in streams if stream["index"] in indices]
        if (video["codec"] != "h264" or (audio and audio["codec"] != "aac")
                or any(not stream.get("extradata_hash") for stream in selected_streams)):
            raise ToolError("unsupported_capability", "Copy requires H.264 and optional AAC streams.")
        fields = (
            "codec_type", "codec_name", "extradata_hash", "time_base", "profile", "level",
            "width", "height", "sample_aspect_ratio", "pix_fmt", "field_order", "r_frame_rate",
            "color_range", "color_space", "color_primaries", "color_transfer", "chroma_location",
            "sample_rate", "channels", "channel_layout",
        )
        video_stream = next(stream for stream in streams if stream["index"] == video["index"])
        display_matrix = tuple(item["displaymatrix"] for item in video_stream.get("side_data_list", [])
                               if "displaymatrix" in item)
        topology = [(stream["index"], stream["codec_type"], stream.get("codec_name")) for stream in streams]
        configuration = [tuple(stream.get(field) for field in fields) for stream in selected_streams]
        return topology, indices, configuration, display_matrix

    signatures = [signature(probe, *streams) for probe, streams in zip(raw, tracks)]
    if any(item != signatures[0] for item in signatures[1:]):
        raise ToolError("unsupported_capability", "Copy requires matching stream and display configuration.")

    manifest = job.directory / "clips.ffconcat"
    lines = ["ffconcat version 1.0"]
    timeline = 0.0
    for index, (source, details, (video, audio)) in enumerate(zip(sources, media, tracks)):
        duration = max(details["duration_seconds"] or 0, require_duration(video, details))
        if audio:
            duration = max(duration, require_duration(audio, details))
            if index < len(sources) - 1:
                # Leave room for the next clip's AAC priming packet at the boundary.
                duration += 1024 / audio["sample_rate"] + 0.000001
        timeline += duration
        name = f"clip-{index}"
        link = job.directory / name
        if source.fds:
            link.symlink_to(source.path)
        else:
            try:
                os.link(source.path, link)
            except OSError:
                raise ToolError("unsupported_capability", "Copy requires a filesystem that can stage the inputs.") from None
        lines.append(f"file {name}")
        lines.append(f"duration {fixed_seconds(duration)}")
    if timeline > MAX_SECONDS:
        raise invalid("The copy timeline exceeds 1800 seconds after AAC priming.")
    manifest.write_text("\n".join(lines) + "\n", encoding="ascii")
    video, audio = tracks[0]
    inputs = ["-f", "concat", "-safe", "1", "-protocol_whitelist", "file",
              "-format_whitelist", "concat," + MEDIA_FORMATS, *INPUT_LIMITS, "-i", str(manifest)]
    maps = ["-map", f"0:{video['index']}"]
    if audio:
        maps += ["-map", f"0:{audio['index']}"]
    return job.render(sources, inputs, [
        *maps, "-c", "copy", "-t", fixed_seconds(MAX_SECONDS), "-movflags", "+faststart", "-f", "mp4",
    ], ".mp4")


def concat_normalized(job: Job, sources: list[LocalFile], media: list[dict],
                      tracks: list[tuple[dict, dict | None]]) -> LocalFile:
    include_audio = tracks[0][1] is not None
    inputs, filters, labels = [], [], []
    for index, (source, details, (video, audio)) in enumerate(zip(sources, media, tracks)):
        duration = max(require_duration(stream, details) for stream in (video, audio) if stream is not None)
        inputs += input_args(source, duration=duration)
        filters.append(f"[{index}:{video['index']}]{padded(video, 1280, 720)},"
                       f"setpts=PTS-STARTPTS,fps=25,format=yuv420p[v{index}]")
        labels.append(f"[v{index}]")
        if audio:
            filters.append(f"[{index}:{audio['index']}]aformat=sample_rates=48000:"
                           f"channel_layouts=stereo,asetpts=PTS-STARTPTS[a{index}]")
            labels.append(f"[a{index}]")
    filters.append(f"{''.join(labels)}concat=n={len(sources)}:v=1:a={int(include_audio)}[video]"
                   + ("[audio]" if include_audio else ""))
    args = ["-filter_complex", ";".join(filters), "-map", "[video]"]
    if include_audio:
        args += ["-map", "[audio]", *AAC_STEREO]
    video_args, _, _ = core.video_args("mp4_playback", None)
    return job.render(sources, inputs, [*args, *video_args, "-t", fixed_seconds(MAX_SECONDS)], ".mp4")


def join(job: Job, request: JoinRequest, sources: list[LocalFile],
         probes: list[dict], media: list[dict]) -> dict:
    tracks = [(core.select(item, "video", None), core.select(item, "audio", None, optional=True))
              for item in media]
    audio = tracks[0][1] is not None
    if any((track[1] is not None) != audio for track in tracks):
        raise invalid("All clips must have the same audio presence.")
    if request.mode == "copy":
        stage = concat_copy(job, sources, probes, media, tracks)
    else:
        stage = concat_normalized(job, sources, media, tracks)
    artifact = job.inspect(stage, ["h264", "aac"] if audio else ["h264"], "mp4")
    if not 0 < (artifact["duration_seconds"] or 0) <= MAX_SECONDS:
        raise native_failure("The joined clip has no usable duration or exceeds the duration limit.")
    if request.mode == "normalize":
        verify_video(artifact, (1280, 720))
        if artifact["streams"][0]["frame_rate"] != 25:
            raise native_failure("The joined clip has an unexpected frame rate.")
    else:
        output = artifact["streams"]
        if core.video_geometry(output[0]) != core.video_geometry(tracks[0][0]):
            raise native_failure("Stream copy changed the video geometry.")
        if audio and any(output[1][field] != tracks[0][1][field]
                         for field in ("channels", "sample_rate")):
            raise native_failure("Stream copy changed the audio parameters.")
    return {
        "requested": {"mode": request.mode},
        "sources": [selected(details, video=video, audio=audio)
                    for details, (video, audio) in zip(media, tracks)],
    }


def measure_loudness(job: Job, source: LocalFile, inputs: list[str], index: int,
                     *, final: bool = False) -> dict:
    output = job.native.run("ffmpeg", [
        *ENCODE_OPTIONS, "-v", "info", "-nostats", *inputs, "-map", f"0:{index}",
        "-af", f"aresample=48000,{LOUDNESS}:print_format=json", "-f", "null", "-",
    ], source.fds)
    try:
        report = json.loads(output[output.rindex(b"{"):])
        values = {key: core.number(report[field]) for key, field in LOUDNESS_FIELDS.items()}
    except (ValueError, KeyError, TypeError):
        raise native_failure("FFmpeg did not return loudness measurements.") from None
    if any(value is None for value in values.values()):
        if final:
            raise native_failure("The staged output has no finite loudness measurement.")
        raise invalid("The selected audio has no finite loudness measurement.")
    return values


def normalize(job: Job, request: NormalizeRequest, source: LocalFile, media: dict) -> dict:
    audio = core.select(media, "audio", request.audio_index)
    inputs = input_args(source, duration=require_duration(audio, media))
    index = audio["index"]
    before = measure_loudness(job, source, inputs, index)
    parameters = ":".join(f"{key}={value:.6f}" for key, value in before.items())
    stage = job.render([source], inputs, [
        "-map", f"0:{index}", "-af", f"aresample=48000,{LOUDNESS}:{parameters}:linear=true", *PCM_WAV,
    ], ".wav")
    artifact = job.inspect(stage, ["pcm_s16le"], "wav")
    verify_audio(artifact["streams"][0], audio["channels"])
    after = measure_loudness(job, stage, input_args(stage, duration=MAX_SECONDS), 0, final=True)

    def measurements(values):
        return {"integrated_lufs": values["measured_I"], "loudness_range_lu": values["measured_LRA"],
                "true_peak_dbtp": values["measured_TP"]}

    return {
        **selected(media, audio=audio),
        "requested": {"preset": request.preset, "integrated_lufs": -16, "loudness_range_lu": 7,
                      "true_peak_dbtp": -1.5},
        "before": measurements(before), "after": measurements(after),
    }


def contact_sheet(job: Job, request: SheetRequest, source: LocalFile, media: dict) -> dict:
    video = core.select(media, "video", request.video_index)
    duration = require_duration(video, media)
    # Sample across the video itself when the stream duration is available.
    sampling_duration = video["duration_seconds"] or 0
    if sampling_duration < 0.000001:
        sampling_duration = duration
    cells = request.columns * request.rows
    filters = (
        f"setpts=PTS-STARTPTS,fps=fps={cells}/{fixed_seconds(sampling_duration)}:start_time=0,"
        f"{padded(video, 160, 90)},tpad=stop_mode=clone:stop={cells},tile={request.columns}x{request.rows}"
    )
    stage = job.render([source], input_args(source, duration=duration), [
        "-map", f"0:{video['index']}", "-vf", filters, *PNG,
    ], ".png")
    inspect_image(job, stage, 160 * request.columns, 90 * request.rows)
    return {**selected(media, video=video), "requested": {"columns": request.columns, "rows": request.rows}}


def transcode_video(job: Job, request: RotateRequest | BurnRequest, source: LocalFile,
                    media: dict, captions: str | None) -> dict:
    video = core.select(media, "video", request.video_index)
    audio = core.select(media, "audio", request.audio_index, optional=True)
    width, height = video["width"], video["height"]
    if video["rotation_degrees"] in (90, -90, 270, -270):
        width, height = height, width
    width, height = max(2, width // 2 * 2), max(2, height // 2 * 2)
    filters = f"scale={width}:{height}"
    if isinstance(request, BurnRequest):
        (job.directory / "captions.srt").write_text(captions, encoding="utf-8", newline="\n")
        filters += ",subtitles=filename=captions.srt"
        requested = {"subtitle_treatment": "burned"}
    else:
        turns = {"clockwise_90": "transpose=clock", "half_turn": "hflip,vflip",
                 "counterclockwise_90": "transpose=cclock"}
        filters += "," + turns[request.turn]
        if request.turn != "half_turn":
            width, height = height, width
        requested = {"requested": {"turn": request.turn}}
    options, codec, container = core.video_args("mp4_playback", filters)
    maps = ["-map", f"0:{video['index']}"]
    if audio:
        maps += ["-map", f"0:{audio['index']}"]
        options += AAC_STEREO
    stage = job.render([source], input_args(source), [
        *maps, *options, "-t", fixed_seconds(MAX_SECONDS),
    ], ".mp4")
    artifact = job.inspect(stage, [codec, "aac"] if audio else [codec], container)
    verify_video(artifact, (width, height))
    return {**selected(media, video=video, audio=audio), **requested}


def extract_subtitles(job: Job, request: SubtitleRequest, source: LocalFile, media: dict) -> dict:
    subtitle = core.select(media, "subtitle", request.subtitle_index)
    if subtitle["codec"] not in ("subrip", "webvtt", "mov_text"):
        raise ToolError("unsupported_capability", "Extraction requires a compatible text subtitle stream.")
    stage = job.render([source], input_args(source), [
        "-map", f"0:{subtitle['index']}", "-t", fixed_seconds(MAX_SECONDS), "-c:s", "srt", "-f", "srt",
    ], ".srt", output_limit=SUBTITLE_LIMIT + 1)
    try:
        text = srt_text(stage.path, plain=True)
    except ToolError:
        raise native_failure("The selected stream produced no usable plain SRT text.") from None
    stage.path.write_text(text, encoding="utf-8", newline="\n")
    job.inspect(stage, ["subrip"], "srt")
    return {**selected(media, subtitle=subtitle), "subtitle_treatment": "plain_text"}


def split_channels(job: Job, request: SplitRequest, source: LocalFile, media: dict) -> dict:
    audio = core.select(media, "audio", request.audio_index)
    if audio["channels"] != 2 or audio["channel_layout"] not in ("stereo", None):
        raise invalid("Channel splitting and mixing require stereo audio.")
    duration = require_duration(audio, media)
    channels = ("c0", "c1") if request.mode == "split" else ("0.5*c0+0.5*c1",)
    for channel in channels:
        stage = job.render([source], input_args(source, duration=duration), [
            "-map", f"0:{audio['index']}", "-af", f"pan=mono|c0={channel}", *PCM_WAV,
        ], ".wav")
        artifact = job.inspect(stage, ["pcm_s16le"], "wav")
        verify_audio(artifact["streams"][0], 1)
    return {**selected(media, audio=audio), "requested": {"mode": request.mode}}


def waveform(job: Job, request: WaveformRequest, source: LocalFile, media: dict) -> dict:
    audio = core.select(media, "audio", request.audio_index)
    remaining = require_duration(audio, media) - request.start_seconds
    duration = request.duration_seconds if request.duration_seconds is not None else min(60, remaining)
    if duration < 0.000001 or duration > remaining + 0.0000005:
        raise invalid("The waveform range is outside the selected stream.")
    filters = (
        f"[0:{audio['index']}]asetpts=PTS-STARTPTS,atrim=duration={fixed_seconds(duration)},"
        f"showwavespic=s={request.width}x{request.height}:split_channels=0,"
        "format=rgb24[wave]"
    )
    stage = job.render([source], input_args(source, start=request.start_seconds, duration=duration), [
        "-filter_complex", filters, "-map", "[wave]", *PNG,
    ], ".png")
    inspect_image(job, stage, request.width, request.height)
    return {
        **selected(media, audio=audio),
        "requested": {"start_seconds": request.start_seconds, "duration_seconds": request.duration_seconds,
                      "width": request.width, "height": request.height},
        "processed_range_seconds": {"start": request.start_seconds, "duration": duration},
    }


def trim_silence(job: Job, request: SilenceRequest, source: LocalFile, media: dict) -> dict:
    audio = core.select(media, "audio", request.audio_index)
    original = require_duration(audio, media)
    if original > 60:
        raise invalid("Silence trim requires an input of at most 60 seconds.")
    lead = "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB"
    filters = ["aresample=48000", f"asetpts=PTS-STARTPTS,atrim=duration={fixed_seconds(original)}"]
    if request.edges in ("both", "leading"):
        filters.append(lead)
    if request.edges in ("both", "trailing"):
        filters += ["areverse", lead, "areverse"]
    stage = job.render([source], input_args(source, duration=original), [
        "-map", f"0:{audio['index']}", "-af", ",".join(filters), *PCM_WAV,
    ], ".wav")
    artifact = job.inspect(stage, ["pcm_s16le"], "wav")
    verify_audio(artifact["streams"][0], audio["channels"])
    duration = artifact["duration_seconds"]
    if duration is None or duration <= 0:
        raise invalid("The selected range contains no audio above the activity threshold.")
    if duration > original + 1 / 48000:
        raise native_failure("The trimmed audio exceeds the input duration.")
    return {
        **selected(media, audio=audio), "requested": {"edges": request.edges},
        "original_duration_seconds": original, "final_duration_seconds": duration,
        "removed_seconds": max(0, original - duration),
    }


SINGLE_OPERATIONS = {
    NormalizeRequest: normalize, SheetRequest: contact_sheet, SubtitleRequest: extract_subtitles,
    SplitRequest: split_channels, WaveformRequest: waveform, SilenceRequest: trim_silence,
}


def run(request) -> dict:
    joining = isinstance(request, JoinRequest)
    inputs = request.input if joining else [request.input]
    labels = [local_path(value) for value in inputs]
    output_root, directory, outputs = output_paths(request)
    for output in outputs:
        fs.check(output, output=True)
    try:
        with ExitStack() as stack:
            parent = stack.enter_context(pinned(directory, directory=True))
            duplicate_targets = Counter(outputs)
            canonical = [
                core.preflight(label, input_root, outputs[0], parent, duplicate_targets)
                for input_root, label in labels
            ]
            if any(os.path.lexists(parent.path / output.name) for output in outputs[1:]):
                raise conflict()
            sources = [stack.enter_context(pinned(path)) for path in canonical]
            captions = None
            if isinstance(request, BurnRequest):
                subtitle_root, subtitle_path = local_path(request.subtitles)
                path = resolve(subtitle_path, subtitle_root)
                if path.suffix.lower() != ".srt":
                    raise invalid("Use a local SRT file for subtitles.")
                with pinned(path) as subtitle:
                    captions = srt_text(subtitle.path)
            staging = stack.enter_context(tempfile.TemporaryDirectory(prefix=".ffmpeg-mcp-", dir=parent.path))
            job = Job(Path(staging), parent, outputs)
            probes = [job.native.probe(source, hashes=joining and request.mode == "copy") for source in sources]
            media = [core.describe(probe) for probe in probes]
            durations = [core.check_limits(details) for details in media]
            if joining:
                if any(value is None for value in durations) or sum(durations) > MAX_SECONDS:
                    raise invalid("Join requires known durations with a total of at most 1800 seconds.")
                result = join(job, request, sources, probes, media)
                for (input_root, label), record in zip(labels, result["sources"]):
                    record["input"] = label.relative_to(input_root).as_posix()
            else:
                input_root, label = labels[0]
                result = {"input": label.relative_to(input_root).as_posix()}
                if isinstance(request, (RotateRequest, BurnRequest)):
                    result.update(transcode_video(job, request, sources[0], media[0], captions))
                else:
                    result.update(SINGLE_OPERATIONS[type(request)](job, request, sources[0], media[0]))
            return {"ok": True, **result, **job.publish(output_root)}
    except OSError:
        raise native_failure("The local file operation failed.") from None
